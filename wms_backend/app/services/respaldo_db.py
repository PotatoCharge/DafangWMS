"""Motor de volcado lógico consistente y restauración verificada de la base de datos.

Diseñado para funcionar tanto con PostgreSQL 18 (Neon, incluso detrás de pooler y
sin permisos de superusuario ni ``pg_dump``/``psql`` instalados en el servidor)
como con SQLite en desarrollo y pruebas automatizadas.

Características clave:
- Lectura consistente en PostgreSQL mediante ``REPEATABLE READ READ ONLY``.
- Consumo constante de RAM (< 10 MB): lee por lotes de 500 filas y escribe
  directamente en un archivo ``.sql.gz`` temporal con reemplazo atómico.
- Orden topológico de claves foráneas (``Base.metadata.sorted_tables``) para
  restaurar sin requerir ``SET session_replication_role = replica``.
- Manifiesto JSON embebido al final del archivo y verificación SHA-256.
"""

from __future__ import annotations

import gzip
import hashlib
import hmac
import io
import json
import math
import os
import re
from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.database import Base

BATCH_READ_SIZE = 500
INSERT_GROUP_SIZE = 50

# Tablas internas de caché/configuración/historial de respaldos que no conviene congelar dentro
# de cada volcado (evita grabar secretos OAuth cifrados, cachés Drive o filas 'en_progreso').
TABLAS_EXCLUIDAS_DUMP = frozenset({
    "configuracion_respaldos",
    "historial_respaldos",
    "respaldos_archivos_sync",
    "respaldos_drive_carpetas",
    "sqlite_sequence",
})

MANIFEST_PREFIX = "-- DAFANG_WMS_MANIFEST:"
_MANIFEST_PREFIX_BYTES = MANIFEST_PREFIX.encode("utf-8")
_RE_SHA256_HEX = re.compile(r"^[0-9a-fA-F]{64}$")


class ErrorRespaldoBD(Exception):
    """Error controlado al generar, verificar o restaurar un respaldo de base de datos."""


def _quote_ident(nombre: str) -> str:
    limpio = str(nombre).replace('"', '""')
    return f'"{limpio}"'


def _formatear_texto_sql(texto: str, dialect: str) -> str:
    """Escapa cadenas SQL sin emitir saltos de línea literales que puedan interferir con el manifiesto."""
    limpio = texto.replace("\x00", "")
    if "\n" not in limpio and "\r" not in limpio:
        return "'" + limpio.replace("'", "''") + "'"

    if dialect == "postgresql":
        escapado = (
            limpio.replace("\\", "\\\\")
            .replace("'", "''")
            .replace("\r", "\\r")
            .replace("\n", "\\n")
        )
        return f"E'{escapado}'"

    # SQLite: concatenación segura con char(10)/char(13), libre de colisiones
    partes: List[str] = []
    acum: List[str] = []
    for ch in limpio:
        if ch == "\n":
            if acum:
                partes.append("'" + "".join(acum).replace("'", "''") + "'")
                acum.clear()
            partes.append("char(10)")
        elif ch == "\r":
            if acum:
                partes.append("'" + "".join(acum).replace("'", "''") + "'")
                acum.clear()
            partes.append("char(13)")
        else:
            acum.append(ch)
    if acum:
        partes.append("'" + "".join(acum).replace("'", "''") + "'")
    return "(" + " || ".join(partes) + ")"


def formatear_literal_sql(valor: Any, dialect: str = "postgresql") -> str:
    """Convierte un valor Python en un literal SQL seguro para PostgreSQL y SQLite."""
    if valor is None:
        return "NULL"
    if isinstance(valor, bool):
        if dialect == "postgresql":
            return "TRUE" if valor else "FALSE"
        return "1" if valor else "0"
    if isinstance(valor, int):
        return str(valor)
    if isinstance(valor, float):
        if math.isnan(valor) or math.isinf(valor):
            return "NULL"
        return repr(valor)
    if isinstance(valor, Decimal):
        if valor.is_nan() or valor.is_infinite():
            return "NULL"
        return str(valor)
    if isinstance(valor, (datetime, date, time)):
        texto = valor.isoformat()
        return "'" + texto.replace("'", "''") + "'"
    if isinstance(valor, (bytes, bytearray, memoryview)):
        hex_data = bytes(valor).hex()
        if dialect == "postgresql":
            return f"'\\x{hex_data}'::bytea"
        return f"X'{hex_data}'"
    if isinstance(valor, (dict, list)):
        texto = json.dumps(valor, ensure_ascii=False)
        return _formatear_texto_sql(texto, dialect)

    return _formatear_texto_sql(str(valor), dialect)


def _obtener_tablas_ordenadas(conn) -> List[str]:
    """Devuelve las tablas existentes en orden topológico de claves foráneas."""
    try:
        import app.models  # noqa: F401
    except ImportError:
        pass

    inspector = inspect(conn)
    existentes = set(inspector.get_table_names())
    ordenadas: List[str] = []
    vistas = set()

    # 1. Orden real por claves foráneas inspeccionadas en la BD conectada.
    try:
        for nombre, _fkc in inspector.get_sorted_table_and_fkc_names():
            if (
                nombre
                and nombre in existentes
                and nombre not in vistas
                and nombre not in TABLAS_EXCLUIDAS_DUMP
                and nombre != "alembic_version"
            ):
                ordenadas.append(nombre)
                vistas.add(nombre)
    except Exception:
        pass

    # 2. Complementar con Base.metadata.sorted_tables por si alguna relación solo existe en ORM.
    for tabla in Base.metadata.sorted_tables:
        nombre = tabla.name
        if nombre in existentes and nombre not in vistas and nombre not in TABLAS_EXCLUIDAS_DUMP and nombre != "alembic_version":
            ordenadas.append(nombre)
            vistas.add(nombre)

    # 3. Incluye cualquier tabla adicional de usuario restante.
    for nombre in sorted(existentes):
        if nombre in vistas or nombre in TABLAS_EXCLUIDAS_DUMP or nombre == "alembic_version":
            continue
        ordenadas.append(nombre)

    return ordenadas


def _obtener_version_motor(conn, dialect: str) -> str:
    try:
        if dialect == "postgresql":
            return str(conn.execute(text("SELECT version()")).scalar() or "postgresql")
        if dialect == "sqlite":
            return f"SQLite {conn.execute(text('SELECT sqlite_version()')).scalar()}"
    except Exception:
        pass
    return dialect


def _obtener_revision_alembic(conn, existentes: set[str]) -> Optional[str]:
    if "alembic_version" not in existentes:
        return None
    try:
        fila = conn.execute(text('SELECT "version_num" FROM "alembic_version" LIMIT 1')).fetchone()
        return str(fila[0]) if fila and fila[0] else None
    except Exception:
        return None


def generar_respaldo_bd_sql_gz(destino_path: Path, engine: Engine) -> dict:
    """Genera un volcado lógico consistente comprimido en ``.sql.gz`` de forma atómica.

    Devuelve un diccionario con métricas del archivo generado y el manifiesto.
    """
    destino = Path(destino_path)
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.parent / f".{destino.name}.{os.getpid()}.tmp"

    dialect = engine.dialect.name
    ahora_utc = datetime.now(timezone.utc)
    ahora_local = datetime.now().astimezone()

    detalle_tablas: Dict[str, int] = {}
    filas_totales = 0
    alembic_rev: Optional[str] = None
    motor_version = dialect
    hasher_sql = hashlib.sha256()

    try:
        with engine.connect() as conn:
            if dialect == "postgresql":
                conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))

            inspector = inspect(conn)
            existentes = set(inspector.get_table_names())
            tablas = _obtener_tablas_ordenadas(conn)
            motor_version = _obtener_version_motor(conn, dialect)
            alembic_rev = _obtener_revision_alembic(conn, existentes)

            with open(temporal, "wb") as raw_out:
                with gzip.GzipFile(filename=destino.stem, mode="wb", fileobj=raw_out, compresslevel=6) as gz:

                    def escribir(texto_sql: str) -> None:
                        datos = texto_sql.encode("utf-8")
                        hasher_sql.update(datos)
                        gz.write(datos)

                    escribir("-- ============================================================\n")
                    escribir("-- DAFANG WMS - Respaldo Lógico de Base de Datos (v1)\n")
                    escribir(f"-- Fecha UTC: {ahora_utc.isoformat()}\n")
                    escribir(f"-- Fecha Servidor: {ahora_local.isoformat()}\n")
                    escribir(f"-- Dialecto: {dialect}\n")
                    escribir(f"-- Motor: {motor_version.splitlines()[0]}\n")
                    escribir(f"-- Alembic Revision: {alembic_rev or 'desconocida'}\n")
                    escribir("-- ============================================================\n\n")

                    if dialect == "postgresql":
                        escribir("SET standard_conforming_strings = on;\n")
                        escribir("SET client_encoding = 'UTF8';\n")
                    elif dialect == "sqlite":
                        escribir("PRAGMA foreign_keys = OFF;\n")

                    escribir("BEGIN;\n\n")

                    # Limpieza previa en orden inverso a claves foráneas
                    if tablas:
                        if dialect == "postgresql":
                            lista_trunc = ", ".join(_quote_ident(t) for t in reversed(tablas))
                            escribir(f"TRUNCATE TABLE {lista_trunc} RESTART IDENTITY CASCADE;\n\n")
                        else:
                            for t in reversed(tablas):
                                escribir(f"DELETE FROM {_quote_ident(t)};\n")
                            escribir("\n")

                    # Volcado por tabla en orden topológico FK
                    for tabla in tablas:
                        cols_meta = inspector.get_columns(tabla)
                        col_names = [c["name"] for c in cols_meta]
                        if not col_names:
                            detalle_tablas[tabla] = 0
                            continue

                        cols_sql = ", ".join(_quote_ident(c) for c in col_names)
                        order_clause = ""
                        pk_info = inspector.get_pk_constraint(tabla) or {}
                        pk_cols = pk_info.get("constrained_columns") or []
                        if pk_cols:
                            order_clause = " ORDER BY " + ", ".join(_quote_ident(c) for c in pk_cols)

                        query = text(f"SELECT {cols_sql} FROM {_quote_ident(tabla)}{order_clause}")
                        if dialect == "postgresql":
                            # Cursor server-side para no cargar toda la tabla en RAM (MemoryMax=700M)
                            result = conn.execution_options(
                                stream_results=True,
                                max_row_buffer=BATCH_READ_SIZE,
                            ).execute(query)
                        else:
                            result = conn.execute(query)

                        escribir(f"-- Tabla: {tabla}\n")
                        conteo_tabla = 0
                        buffer_valores: List[str] = []

                        def vaciar_buffer() -> None:
                            if not buffer_valores:
                                return
                            valores_unidos = ",\n".join(buffer_valores)
                            escribir(f"INSERT INTO {_quote_ident(tabla)} ({cols_sql}) VALUES\n{valores_unidos};\n")
                            buffer_valores.clear()

                        try:
                            while True:
                                lote = result.fetchmany(BATCH_READ_SIZE)
                                if not lote:
                                    break
                                for fila in lote:
                                    literales = ", ".join(
                                        formatear_literal_sql(v, dialect=dialect) for v in fila
                                    )
                                    buffer_valores.append(f"  ({literales})")
                                    conteo_tabla += 1
                                    if len(buffer_valores) >= INSERT_GROUP_SIZE:
                                        vaciar_buffer()
                        finally:
                            result.close()

                        vaciar_buffer()
                        escribir(f"-- Fin tabla {tabla} ({conteo_tabla} filas)\n\n")
                        detalle_tablas[tabla] = conteo_tabla
                        filas_totales += conteo_tabla

                    # Resincronizar secuencias serial/identity en PostgreSQL
                    if dialect == "postgresql" and tablas:
                        escribir("-- Sincronización de secuencias PostgreSQL\n")
                        for tabla in tablas:
                            cols_meta = inspector.get_columns(tabla)
                            col_names = {c["name"] for c in cols_meta}
                            if "id" in col_names:
                                t_q = _quote_ident(tabla)
                                t_lit = tabla.replace("'", "''")
                                escribir(
                                    f"SELECT setval(pg_get_serial_sequence('{t_lit}', 'id'), "
                                    f"COALESCE((SELECT MAX(\"id\") FROM {t_q}), 1), "
                                    f"(SELECT COUNT(*) > 0 FROM {t_q})) "
                                    f"WHERE pg_get_serial_sequence('{t_lit}', 'id') IS NOT NULL;\n"
                                )
                        escribir("\n")

                    escribir("COMMIT;\n")
                    if dialect == "sqlite":
                        escribir("PRAGMA foreign_keys = ON;\n")

                    manifest = {
                        "version": 1,
                        "fecha_utc": ahora_utc.isoformat(),
                        "fecha_servidor": ahora_local.isoformat(),
                        "dialect": dialect,
                        "alembic_revision": alembic_rev,
                        "tablas_respaldadas": len(tablas),
                        "filas_respaldadas": filas_totales,
                        "detalle_tablas": detalle_tablas,
                        "sha256_sql": hasher_sql.hexdigest(),
                    }
                    # El manifiesto se escribe tras calcular sha256_sql para que la verificación
                    # pueda comprobar exactamente el hash del contenido SQL previo a esta línea.
                    gz.write(f"\n{MANIFEST_PREFIX} {json.dumps(manifest, ensure_ascii=False, sort_keys=True)}\n".encode("utf-8"))

            if dialect == "postgresql":
                conn.rollback()

        os.replace(temporal, destino)
    except Exception:
        try:
            if temporal.exists():
                temporal.unlink()
        except OSError:
            pass
        raise

    tamano_gz = destino.stat().st_size
    sha256_gz = calcular_sha256_archivo(destino)

    return {
        "archivo": destino.name,
        "ruta": str(destino),
        "tamano_bytes": tamano_gz,
        "sha256": sha256_gz,
        "alembic_revision": alembic_rev,
        "tablas_respaldadas": len(detalle_tablas),
        "filas_respaldadas": filas_totales,
        "detalle_tablas": detalle_tablas,
    }


def calcular_sha256_archivo(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        while True:
            bloque = f.read(1024 * 1024)
            if not bloque:
                break
            h.update(bloque)
    return h.hexdigest()


class _ReaderSha256(io.RawIOBase):
    """Envuelve un stream binario calculando su SHA-256 en una sola lectura."""

    def __init__(self, stream):
        self._stream = stream
        self.hasher = hashlib.sha256()

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        data = self._stream.read(size)
        if data:
            self.hasher.update(data)
        return data

    def readinto(self, b) -> int:
        data = self._stream.read(len(b))
        if not data:
            return 0
        n = len(data)
        self.hasher.update(data)
        b[:n] = data
        return n


def verificar_respaldo_sql_gz(ruta: Path) -> dict:
    """Verifica integridad gzip, extrae el manifiesto final y valida el SHA-256 interno (fail-closed)."""
    archivo = Path(ruta)
    if not archivo.is_file():
        raise ErrorRespaldoBD(f"Archivo de respaldo no encontrado: {archivo}")

    hasher = hashlib.sha256()
    manifest: Optional[dict] = None
    manifest_linea: Optional[bytes] = None
    prev_line: Optional[bytes] = None
    lineas = 0
    sha256_archivo = ""

    try:
        with open(archivo, "rb") as raw_f:
            reader = _ReaderSha256(raw_f)
            with gzip.GzipFile(fileobj=reader, mode="rb") as gz:
                for linea_bytes in gz:
                    lineas += 1
                    if manifest_linea is not None:
                        # Solo se permiten espacios/saltos en blanco tras el manifiesto;
                        # cualquier otro contenido (p. ej. SQL inyectado) invalida el archivo.
                        if linea_bytes.strip():
                            raise ErrorRespaldoBD(
                                "Error de integridad: se detectó contenido no autorizado después del manifiesto."
                            )
                        continue

                    if linea_bytes.startswith(_MANIFEST_PREFIX_BYTES):
                        texto = linea_bytes.decode("utf-8", errors="strict")
                        raw_json = texto[len(MANIFEST_PREFIX):].strip()
                        candidato = json.loads(raw_json)
                        if not isinstance(candidato, dict):
                            raise ErrorRespaldoBD("El manifiesto del respaldo no es un objeto JSON válido.")
                        # El salto de línea separador ('\n') anterior al manifiesto se escribió fuera del hash
                        if prev_line is not None and prev_line != b"\n":
                            hasher.update(prev_line)
                        prev_line = None
                        manifest = candidato
                        manifest_linea = linea_bytes
                        continue

                    if prev_line is not None:
                        hasher.update(prev_line)
                    prev_line = linea_bytes
            # Asegura hashear cualquier byte residual del archivo comprimido tras el flujo gzip.
            while reader.read(65536):
                pass
            sha256_archivo = reader.hasher.hexdigest()
    except ErrorRespaldoBD:
        raise
    except (OSError, gzip.BadGzipFile, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ErrorRespaldoBD(f"El archivo de respaldo está corrupto o no es válido: {exc}") from exc

    if not manifest:
        raise ErrorRespaldoBD("El archivo no contiene un manifiesto válido de Dafang WMS.")

    sha_esperado = manifest.get("sha256_sql")
    if not isinstance(sha_esperado, str) or not _RE_SHA256_HEX.match(sha_esperado.strip()):
        raise ErrorRespaldoBD(
            "Error de integridad: el manifiesto no contiene un hash SHA-256 interno válido."
        )

    sha_calculado = hasher.hexdigest()
    if not hmac.compare_digest(sha_calculado, sha_esperado.strip().lower()):
        raise ErrorRespaldoBD(
            "Error de integridad: el hash SHA-256 interno del volcado SQL no coincide con el manifiesto."
        )

    return {
        "valido": True,
        "archivo": archivo.name,
        "tamano_bytes": archivo.stat().st_size,
        "sha256_archivo": sha256_archivo,
        "lineas_sql": lineas,
        "sha_interno_verificado": True,
        "manifest": manifest,
    }


def _verificar_sha_sql_exacto(archivo: Path, sha_esperado: str) -> bool:
    """Comprueba el hash del cuerpo SQL exacto previo al bloque del manifiesto."""
    if not isinstance(sha_esperado, str) or not _RE_SHA256_HEX.match(sha_esperado.strip()):
        return False
    hasher = hashlib.sha256()
    prev_line: Optional[bytes] = None
    manifest_visto = False
    with gzip.open(archivo, "rb") as gz:
        for linea_bytes in gz:
            if manifest_visto:
                if linea_bytes.strip():
                    return False
                continue
            if linea_bytes.startswith(_MANIFEST_PREFIX_BYTES):
                if prev_line is not None and prev_line != b"\n":
                    hasher.update(prev_line)
                manifest_visto = True
                continue
            if prev_line is not None:
                hasher.update(prev_line)
            prev_line = linea_bytes
    if not manifest_visto:
        return False
    return hmac.compare_digest(hasher.hexdigest(), sha_esperado.strip().lower())


def iterar_sentencias_sql(lineas: Iterable[str]) -> Iterator[str]:
    """Separa sentencias SQL terminadas en ``;`` respetando literales entre comillas y comentarios.

    Se detiene de forma estricta al encontrar la línea ``-- DAFANG_WMS_MANIFEST:`` para no
    ejecutar jamás ningún contenido posterior al manifiesto.
    """
    buffer: List[str] = []
    en_comilla_simple = False
    en_comilla_doble = False

    for linea in lineas:
        if not en_comilla_simple and not en_comilla_doble:
            if linea.startswith(MANIFEST_PREFIX):
                break
            stripped = linea.lstrip()
            if stripped.startswith("--"):
                continue

        i = 0
        n = len(linea)
        while i < n:
            ch = linea[i]
            if en_comilla_simple:
                buffer.append(ch)
                if ch == "'":
                    if i + 1 < n and linea[i + 1] == "'":
                        buffer.append(linea[i + 1])
                        i += 2
                        continue
                    en_comilla_simple = False
                i += 1
                continue

            if en_comilla_doble:
                buffer.append(ch)
                if ch == '"':
                    if i + 1 < n and linea[i + 1] == '"':
                        buffer.append(linea[i + 1])
                        i += 2
                        continue
                    en_comilla_doble = False
                i += 1
                continue

            if ch == "-" and i + 1 < n and linea[i + 1] == "-":
                break
            if ch == "'":
                en_comilla_simple = True
                buffer.append(ch)
                i += 1
                continue
            if ch == '"':
                en_comilla_doble = True
                buffer.append(ch)
                i += 1
                continue
            if ch == ";":
                sentencia = "".join(buffer).strip()
                buffer.clear()
                if sentencia:
                    yield sentencia
                i += 1
                continue

            buffer.append(ch)
            i += 1

    resto = "".join(buffer).strip()
    if resto:
        yield resto


def _info_verificada_es_valida(ruta: Path, info: Optional[dict]) -> bool:
    if not isinstance(info, dict) or info.get("valido") is not True or info.get("sha_interno_verificado") is not True:
        return False
    archivo = Path(ruta)
    if not archivo.is_file():
        return False
    if info.get("archivo") != archivo.name or info.get("tamano_bytes") != archivo.stat().st_size:
        return False
    manifest = info.get("manifest")
    if not isinstance(manifest, dict):
        return False
    sha_sql = manifest.get("sha256_sql")
    return isinstance(sha_sql, str) and bool(_RE_SHA256_HEX.match(sha_sql.strip()))


def restaurar_respaldo_sql_gz(
    ruta: Path,
    engine: Engine,
    ignorar_revision: bool = False,
    info_verificada: Optional[dict] = None,
) -> dict:
    """Restaura un archivo ``.sql.gz`` generado por Dafang WMS dentro de una sola transacción."""
    archivo = Path(ruta)
    info = info_verificada if _info_verificada_es_valida(archivo, info_verificada) else verificar_respaldo_sql_gz(archivo)
    manifest = info["manifest"]
    dialect_origen = manifest.get("dialect")
    dialect_destino = engine.dialect.name
    rev_origen = manifest.get("alembic_revision")

    if dialect_origen and dialect_origen != dialect_destino:
        raise ErrorRespaldoBD(
            f"El respaldo fue creado para '{dialect_origen}' pero la base destino es '{dialect_destino}'."
        )

    with engine.connect() as conn:
        existentes = set(inspect(conn).get_table_names())
        rev_destino = _obtener_revision_alembic(conn, existentes)
        if not ignorar_revision and rev_origen:
            if not rev_destino:
                raise ErrorRespaldoBD(
                    f"La base destino no tiene historial de Alembic ('alembic_version'), pero el respaldo "
                    f"requiere la revisión '{rev_origen}'. Ejecuta `alembic upgrade head` o usa --ignorar-revision."
                )
            if rev_origen != rev_destino:
                raise ErrorRespaldoBD(
                    f"Revisión Alembic distinta: respaldo='{rev_origen}', base destino='{rev_destino}'. "
                    "Ejecuta `alembic upgrade` o usa --ignorar-revision solo si estás seguro."
                )

    sentencias_ejecutadas = 0
    raw_conn = engine.raw_connection()
    cursor = None
    fk_desactivadas = False
    try:
        cursor = raw_conn.cursor()
        if dialect_destino == "sqlite":
            # SQLite maneja PRAGMA foreign_keys fuera de la transacción explícita.
            cursor.execute("PRAGMA foreign_keys = OFF")
            fk_desactivadas = True

        with gzip.open(archivo, "rt", encoding="utf-8", newline="") as gz:
            for stmt in iterar_sentencias_sql(gz):
                upper = stmt.strip().upper()
                if upper in {"BEGIN", "COMMIT", "PRAGMA FOREIGN_KEYS = OFF", "PRAGMA FOREIGN_KEYS = ON"}:
                    continue
                cursor.execute(stmt)
                sentencias_ejecutadas += 1

        raw_conn.commit()
    except Exception as exc:
        try:
            raw_conn.rollback()
        except Exception:
            pass
        raise ErrorRespaldoBD(f"Error al restaurar el respaldo (rollback aplicado): {exc}") from exc
    finally:
        if fk_desactivadas and cursor is not None:
            try:
                cursor.execute("PRAGMA foreign_keys = ON")
            except Exception:
                pass
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        raw_conn.close()

    return {
        "restaurado": True,
        "sentencias_ejecutadas": sentencias_ejecutadas,
        "manifest": manifest,
    }


def obtener_tamano_bd_bytes(engine: Engine) -> Optional[int]:
    """Obtiene el tamaño actual de la BD (PostgreSQL o archivo SQLite)."""
    dialect = engine.dialect.name
    try:
        if dialect == "postgresql":
            with engine.connect() as conn:
                val = conn.execute(text("SELECT pg_database_size(current_database())")).scalar()
                return int(val) if val is not None else None
        if dialect == "sqlite":
            db_path = engine.url.database
            if db_path and db_path != ":memory:" and Path(db_path).is_file():
                return Path(db_path).stat().st_size
    except Exception:
        return None
    return None
