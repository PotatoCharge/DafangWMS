import math
import os
import re
import shutil
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote
from uuid import uuid4

from sqlalchemy import String, and_, cast, func, or_, text
from sqlalchemy.orm import Session, selectinload

from app.models import LegacyCliente, LegacyDespacho, LegacyFactura
from app.pagination import coincide_sin_acentos, patron_like, patron_like_sin_acentos
from app.rutas_seguras import RutaNoPermitida, ruta_bajo

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent

CARPETA_FOTOS_ELIMINADAS = "_Eliminadas"
EXTENSIONES_IMAGEN = (".jpg", ".jpeg", ".png", ".webp")
MAX_FOTO_BYTES = 15 * 1024 * 1024
_INT32_MIN = -2_147_483_648
_INT32_MAX = 2_147_483_647
_PG_LEGACY_MIGRATION_LOCK_KEY = 742091848

# Evita que dos peticiones migren el SQLite a la vez (p. ej. al entrar por primera
# vez al módulo con tres llamadas concurrentes). Es reentrante porque la ruta de
# sincronización y la preparación automática comparten el mismo camino.
_migracion_lock = threading.RLock()


def _validar_segmento_cliente(cliente: Optional[str]) -> Optional[str]:
    """Valida que el nombre del cliente sea un único segmento seguro de directorio."""
    texto = str(cliente or "").strip()
    if (
        not texto
        or texto in {".", ".."}
        or "/" in texto
        or "\\" in texto
        or "\x00" in texto
        or texto.casefold() == CARPETA_FOTOS_ELIMINADAS.casefold()
    ):
        return None
    return texto


def _int32_seguro(valor, default: Optional[int] = None) -> Optional[int]:
    """Convierte un valor dinámico (SQLite) a int dentro del rango INTEGER (32 bits) de PostgreSQL."""
    if valor is None:
        return default
    if isinstance(valor, bool):
        return int(valor)
    try:
        if isinstance(valor, float):
            if not math.isfinite(valor):
                return default
            num = int(valor)
        else:
            texto = str(valor).strip()
            if not texto:
                return default
            num = int(float(texto)) if ("." in texto or "e" in texto.lower()) else int(texto)
    except (TypeError, ValueError, OverflowError):
        return default
    if not (_INT32_MIN <= num <= _INT32_MAX):
        return default
    return num


def _float_seguro(valor, default: float = 0.0) -> float:
    if valor is None:
        return default
    try:
        num = float(valor)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def obtener_ruta_legacy_db() -> Path:
    env_path = os.getenv("LEGACY_DB_PATH")
    if env_path:
        p = Path(env_path)
        return p if p.is_absolute() else (BACKEND_DIR / p)

    candidato_static = BACKEND_DIR / "static" / "gestor_despachos.db"
    if candidato_static.is_file():
        return candidato_static

    candidato_dafan = REPO_DIR / "DAFAN PROGRAMA" / "gestor_despachos.db"
    if candidato_dafan.is_file():
        return candidato_dafan

    return candidato_static


def obtener_dir_firmas_legacy() -> Path:
    env_dir = os.getenv("LEGACY_FIRMAS_DIR")
    if env_dir:
        p = Path(env_dir)
        return p if p.is_absolute() else (BACKEND_DIR / p)

    candidato_upper = BACKEND_DIR / "static" / "Facturas_Firmadas"
    candidato_lower = BACKEND_DIR / "static" / "facturas_firmadas"
    if candidato_lower.is_dir() and not candidato_upper.is_dir():
        return candidato_lower
    return candidato_upper


def legacy_sqlite_disponible() -> bool:
    return obtener_ruta_legacy_db().is_file()


@contextmanager
def conectar_legacy_ro():
    ruta_db = obtener_ruta_legacy_db()
    if not ruta_db.is_file():
        raise FileNotFoundError(f"Base de datos SQLite legacy no encontrada en {ruta_db}")

    uri = f"{ruta_db.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


_RE_PREFIJO_NO = re.compile(r"^(?:NO\.?|N[°º]\.?)\s*", re.IGNORECASE)


def limpiar_prefijo_factura(numero_factura: str) -> str:
    """Elimina prefijos 'NO.', 'NO ', 'N°', 'Nº' y espacios sobrantes."""
    limpio = " ".join(str(numero_factura or "").strip().split())
    if not limpio:
        return ""
    sin_pref = _RE_PREFIJO_NO.sub("", limpio, count=1).strip()
    return sin_pref or limpio


def normalizar_numero_factura_excel(
    numero_factura: str,
    con_prefijo: bool = True,
) -> str:
    """Uniforma el número de factura para agrupar y mostrar en el Excel global (siempre con 'NO.')."""
    base = limpiar_prefijo_factura(numero_factura).upper()
    if not base:
        return ""
    if base.isdigit():
        base = base.lstrip("0") or "0"
    return f"NO.{base}" if con_prefijo else base


def variantes_numero_factura(numero_factura: str) -> List[str]:
    """Devuelve variantes con y sin prefijo 'NO.' / 'N°' y sin ceros a la izquierda."""
    limpio = str(numero_factura or "").strip()
    if not limpio:
        return []
    base = limpiar_prefijo_factura(limpio)
    candidatos = [
        limpio,
        base,
        f"NO.{base}",
        f"NO. {base}",
        f"NO {base}",
        f"N°.{base}",
        f"N° {base}",
        f"Nº.{base}",
        f"Nº {base}",
    ]
    if base.isdigit():
        sin_ceros = base.lstrip("0") or "0"
        if sin_ceros != base:
            candidatos.extend([
                sin_ceros,
                f"NO.{sin_ceros}",
                f"NO. {sin_ceros}",
                f"NO {sin_ceros}",
            ])

    variantes: List[str] = []
    vistos = set()
    for c in candidatos:
        c_clean = c.strip()
        if c_clean and c_clean.upper() not in vistos:
            vistos.add(c_clean.upper())
            variantes.append(c_clean)
    return variantes


def normalizar_factura_legacy(numero_factura: str) -> str:
    base = limpiar_prefijo_factura(numero_factura).upper()
    return f"NO.{base}" if base else ""


def _normalizar_ruta_firma_legacy(ruta: Optional[str]) -> str:
    limpia = str(ruta or "").strip().replace("\\", "/").lstrip("/")
    if limpia.lower().startswith("archivos/"):
        limpia = limpia[len("archivos/"):].lstrip("/")
    return limpia


class IndiceFotosClienteCache:
    """Cachea por petición los archivos de imagen por carpeta de cliente en Facturas_Firmadas."""

    def __init__(self, base_dir: Optional[Path] = None):
        self.base_dir = base_dir or obtener_dir_firmas_legacy()
        self._cache: Dict[str, Dict[str, List[str]]] = {}
        self._carpetas_base: Optional[Dict[str, str]] = None
        self._carpeta_real: Dict[str, str] = {}
        self.prefijo_relativo = "static/Facturas_Firmadas"

    def _resolver_carpeta_cliente(self, cliente_str: str) -> Optional[Tuple[str, Path]]:
        try:
            carpeta = ruta_bajo(self.base_dir, cliente_str)
            if carpeta.is_dir():
                return cliente_str, carpeta
        except RutaNoPermitida:
            return None

        if self._carpetas_base is None:
            self._carpetas_base = {}
            if self.base_dir.is_dir():
                try:
                    with os.scandir(self.base_dir) as entries:
                        for entry in entries:
                            if (
                                entry.is_dir()
                                and entry.name.casefold() != CARPETA_FOTOS_ELIMINADAS.casefold()
                            ):
                                self._carpetas_base[entry.name.casefold()] = entry.name
                except OSError:
                    pass

        nombre_real = self._carpetas_base.get(cliente_str.casefold())
        if not nombre_real:
            return None
        try:
            carpeta_real = ruta_bajo(self.base_dir, nombre_real)
            if carpeta_real.is_dir():
                return nombre_real, carpeta_real
        except RutaNoPermitida:
            return None
        return None

    def _cargar_cliente(self, cliente: str) -> Dict[str, List[str]]:
        cliente_str = _validar_segmento_cliente(cliente)
        if not cliente_str:
            return {}
        if cliente_str in self._cache:
            return self._cache[cliente_str]

        resuelto = self._resolver_carpeta_cliente(cliente_str)
        mapa: Dict[str, List[Tuple[float, str]]] = {}
        if resuelto is not None:
            nombre_real, carpeta = resuelto
            self._carpeta_real[cliente_str] = nombre_real
            try:
                with os.scandir(carpeta) as entries:
                    for entry in entries:
                        if not entry.is_file():
                            continue
                        stem, ext = os.path.splitext(entry.name)
                        if ext.lower() not in EXTENSIONES_IMAGEN:
                            continue
                        try:
                            mtime = entry.stat().st_mtime
                        except OSError:
                            mtime = 0.0
                        clave = stem.strip().lower()
                        mapa.setdefault(clave, []).append((mtime, entry.name))
            except OSError:
                pass

        resultado: Dict[str, List[str]] = {}
        for clave, items in mapa.items():
            items.sort(key=lambda x: x[0], reverse=True)
            resultado[clave] = [nombre for _, nombre in items]

        self._cache[cliente_str] = resultado
        return resultado

    def ruta_relativa(self, cliente: str, nombre_archivo: str) -> str:
        cliente_str = _validar_segmento_cliente(cliente) or str(cliente).strip()
        carpeta = self._carpeta_real.get(cliente_str, cliente_str)
        return f"{self.prefijo_relativo}/{carpeta}/{nombre_archivo}"

    def fotos_de_despacho(
        self, cliente: str, numero_factura: str, despacho_id: int, es_primero: bool
    ) -> List[str]:
        indice = self._cargar_cliente(cliente)
        if not indice:
            return []

        variantes = variantes_numero_factura(numero_factura)
        # 1. Buscar foto específica del despacho (<factura>__D<id>)
        for var in variantes:
            clave_desp = f"{var}__d{despacho_id}".lower()
            if clave_desp in indice:
                return [self.ruta_relativa(cliente, arch) for arch in indice[clave_desp]]

        # 2. Si es el primer despacho, aceptar la foto general (<factura>.jpg)
        if es_primero:
            encontrados: List[str] = []
            vistos = set()
            for var in variantes:
                for arch in indice.get(var.lower(), []):
                    if arch not in vistos:
                        vistos.add(arch)
                        encontrados.append(self.ruta_relativa(cliente, arch))
            return encontrados

        return []

    def fotos_generales_factura(self, cliente: str, numero_factura: str) -> List[str]:
        indice = self._cargar_cliente(cliente)
        if not indice:
            return []
        encontrados: List[str] = []
        vistos = set()
        for var in variantes_numero_factura(numero_factura):
            for arch in indice.get(var.lower(), []):
                if arch not in vistos:
                    vistos.add(arch)
                    encontrados.append(self.ruta_relativa(cliente, arch))
        return encontrados


def migrar_sqlite_a_bd_principal(db: Session, forzar: bool = False) -> dict:
    """Punto de entrada serializado para migrar/sincronizar el SQLite legacy."""
    with _migracion_lock:
        return _migrar_sqlite_a_bd_principal(db, forzar=forzar)


def _migrar_sqlite_a_bd_principal(db: Session, forzar: bool = False) -> dict:
    """
    Migra los registros de gestor_despachos.db hacia las tablas legacy_clientes,
    legacy_facturas y legacy_despachos de la base de datos principal (PostgreSQL/SQLite),
    vinculando además las fotos existentes en static/Facturas_Firmadas.
    """
    if not legacy_sqlite_disponible():
        return {
            "migrado": False,
            "detalle": "Archivo gestor_despachos.db no encontrado en disco.",
            "clientes": 0,
            "facturas": 0,
            "despachos": 0,
        }

    existentes = db.query(func.count(LegacyFactura.id)).scalar() or 0
    if existentes > 0 and not forzar:
        return {
            "migrado": False,
            "detalle": "Las tablas legacy ya contienen datos en la base de datos principal.",
            "clientes": db.query(func.count(LegacyCliente.id)).scalar() or 0,
            "facturas": existentes,
            "despachos": db.query(func.count(LegacyDespacho.id)).scalar() or 0,
        }

    cache_fotos = IndiceFotosClienteCache()

    with conectar_legacy_ro() as conn:
        clientes_rows = conn.execute(
            "SELECT id, nombre, creado_en FROM clientes ORDER BY id ASC"
        ).fetchall()
        facturas_rows = conn.execute(
            """
            SELECT id, cliente_id, numero_factura, monto_total, container, hora_registro, creado_en
            FROM facturas
            ORDER BY id ASC
            """
        ).fetchall()
        despachos_rows = conn.execute(
            """
            SELECT id, factura_id, fecha_despacho, cantidad, container, creado_en
            FROM despachos
            ORDER BY id ASC
            """
        ).fetchall()

    clientes_map = {r["id"]: str(r["nombre"]).strip() for r in clientes_rows}
    desp_por_fac: Dict[int, List[sqlite3.Row]] = {}
    for d in despachos_rows:
        desp_por_fac.setdefault(d["factura_id"], []).append(d)

    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _PG_LEGACY_MIGRATION_LOCK_KEY})

    def _ruta_legacy_existe_en_disco(url_rel: Optional[str]) -> bool:
        if not url_rel:
            return False
        limpia = str(url_rel).strip().lstrip("/")
        pref = f"{cache_fotos.prefijo_relativo}/"
        if limpia.startswith(pref):
            rel = limpia[len(pref):]
        elif limpia.lower().startswith("static/facturas_firmadas/"):
            rel = limpia.split("/", 2)[2]
        else:
            return True
        try:
            return ruta_bajo(cache_fotos.base_dir, rel).is_file()
        except RutaNoPermitida:
            return False

    clientes_por_id: Dict[int, LegacyCliente] = {}
    clientes_por_nombre_cf: Dict[str, LegacyCliente] = {}
    for c in db.query(LegacyCliente).order_by(LegacyCliente.id.asc()).all():
        clientes_por_id[c.id] = c
        cf = (c.nombre or "").strip().casefold()
        if cf and cf not in clientes_por_nombre_cf:
            clientes_por_nombre_cf[cf] = c

    clientes_id_remap: Dict[int, int] = {}
    clientes_map: Dict[int, str] = {}
    for r in clientes_rows:
        cid = _int32_seguro(r["id"])
        if cid is None:
            continue
        nombre = str(r["nombre"] or "").strip() or f"CLIENTE_{cid}"
        creado_en = str(r["creado_en"] or "")
        nombre_cf = nombre.casefold()
        clientes_map[cid] = nombre

        existente_nombre = clientes_por_nombre_cf.get(nombre_cf)
        if existente_nombre is not None and existente_nombre.id != cid:
            clientes_id_remap[cid] = existente_nombre.id
            continue

        if cid in clientes_por_id:
            obj_c = clientes_por_id[cid]
            anterior_cf = (obj_c.nombre or "").strip().casefold()
            if anterior_cf in clientes_por_nombre_cf and clientes_por_nombre_cf[anterior_cf].id == cid:
                clientes_por_nombre_cf.pop(anterior_cf, None)
            obj_c.nombre = nombre
            obj_c.creado_en = creado_en
            clientes_por_nombre_cf[nombre_cf] = obj_c
            clientes_id_remap[cid] = cid
        else:
            nuevo_c = LegacyCliente(id=cid, nombre=nombre, creado_en=creado_en)
            db.add(nuevo_c)
            clientes_por_id[cid] = nuevo_c
            clientes_por_nombre_cf[nombre_cf] = nuevo_c
            clientes_id_remap[cid] = cid
    db.flush()

    facturas_existentes = {
        f.id: f for f in db.query(LegacyFactura).all()
    }
    despachos_existentes = {
        d.id: d for d in db.query(LegacyDespacho).all()
    }

    for f in facturas_rows:
        fid = _int32_seguro(f["id"])
        orig_cli_id = _int32_seguro(f["cliente_id"])
        if fid is None or orig_cli_id is None:
            continue
        cid_destino = clientes_id_remap.get(orig_cli_id)
        if cid_destino is None:
            continue
        cli_nombre = clientes_map.get(orig_cli_id, "")
        cli_canonico_nombre = clientes_por_id[cid_destino].nombre if cid_destino in clientes_por_id else cli_nombre
        num_fac = str(f["numero_factura"] or "").strip()
        d_rows = desp_por_fac.get(fid, [])

        fotos_fac: List[str] = []
        for idx, d in enumerate(d_rows):
            did = _int32_seguro(d["id"])
            if did is None:
                continue
            fotos_d = cache_fotos.fotos_de_despacho(cli_nombre, num_fac, did, idx == 0)
            if not fotos_d and cli_canonico_nombre and cli_canonico_nombre != cli_nombre:
                fotos_d = cache_fotos.fotos_de_despacho(cli_canonico_nombre, num_fac, did, idx == 0)
            foto_d_url = fotos_d[0] if fotos_d else None
            if foto_d_url and foto_d_url not in fotos_fac:
                fotos_fac.append(foto_d_url)

            d_cantidad = _int32_seguro(d["cantidad"], default=0) or 0
            d_container = _int32_seguro(d["container"])

            if did in despachos_existentes:
                obj_d = despachos_existentes[did]
                obj_d.factura_id = fid
                obj_d.fecha_despacho = str(d["fecha_despacho"] or "")
                obj_d.cantidad = d_cantidad
                obj_d.container = d_container
                obj_d.creado_en = str(d["creado_en"] or "")
                if foto_d_url:
                    obj_d.foto_firma_url = foto_d_url
                elif obj_d.foto_firma_url and cache_fotos.base_dir.is_dir() and not _ruta_legacy_existe_en_disco(obj_d.foto_firma_url):
                    obj_d.foto_firma_url = None
            else:
                db.add(
                    LegacyDespacho(
                        id=did,
                        factura_id=fid,
                        fecha_despacho=str(d["fecha_despacho"] or ""),
                        cantidad=d_cantidad,
                        container=d_container,
                        creado_en=str(d["creado_en"] or ""),
                        foto_firma_url=foto_d_url,
                    )
                )

        if not d_rows:
            fotos_gen = cache_fotos.fotos_generales_factura(cli_nombre, num_fac)
            if not fotos_gen and cli_canonico_nombre and cli_canonico_nombre != cli_nombre:
                fotos_gen = cache_fotos.fotos_generales_factura(cli_canonico_nombre, num_fac)
            if fotos_gen:
                fotos_fac.extend(fotos_gen)

        foto_principal = fotos_fac[0] if fotos_fac else None
        f_monto = _float_seguro(f["monto_total"], default=0.0)
        f_container = _int32_seguro(f["container"])

        if fid in facturas_existentes:
            obj_f = facturas_existentes[fid]
            obj_f.cliente_id = cid_destino
            obj_f.numero_factura = num_fac
            obj_f.monto_total = f_monto
            obj_f.container = f_container
            obj_f.hora_registro = str(f["hora_registro"] or "")
            obj_f.creado_en = str(f["creado_en"] or "")
            if foto_principal:
                obj_f.foto_firma_url = foto_principal
            elif obj_f.foto_firma_url and cache_fotos.base_dir.is_dir() and not _ruta_legacy_existe_en_disco(obj_f.foto_firma_url):
                obj_f.foto_firma_url = None
        else:
            db.add(
                LegacyFactura(
                    id=fid,
                    cliente_id=cid_destino,
                    numero_factura=num_fac,
                    monto_total=f_monto,
                    container=f_container,
                    hora_registro=str(f["hora_registro"] or ""),
                    creado_en=str(f["creado_en"] or ""),
                    foto_firma_url=foto_principal,
                )
            )

    db.flush()

    # Si el motor es PostgreSQL, sincronizar las secuencias de IDs autoincrementales
    if bind is not None and bind.dialect.name == "postgresql":
        for tabla in ("legacy_clientes", "legacy_facturas", "legacy_despachos"):
            db.execute(
                text(
                    f"SELECT setval(pg_get_serial_sequence('{tabla}', 'id'), "
                    f"COALESCE((SELECT MAX(id) FROM {tabla}), 1), true)"
                )
            )

    db.commit()

    return {
        "migrado": True,
        "detalle": "Datos migrados exitosamente desde gestor_despachos.db a la base de datos principal.",
        "clientes": len(clientes_rows),
        "facturas": len(facturas_rows),
        "despachos": len(despachos_rows),
    }


def asegurar_legacy_en_bd(db: Session) -> None:
    """Si las tablas legacy están vacías y existe el SQLite, migra automáticamente.

    La migración está serializada: si varias peticiones llegan a la vez con las
    tablas vacías, solo una migra y las demás esperan y reutilizan el resultado.
    """
    cuenta = db.query(func.count(LegacyFactura.id)).scalar() or 0
    if cuenta == 0 and legacy_sqlite_disponible():
        migrar_sqlite_a_bd_principal(db, forzar=False)


def _normalizar_codigos_tenant(codigos_tenant: Optional[List[str]]) -> Optional[List[str]]:
    if codigos_tenant is None:
        return None
    return [str(codigo).strip().upper() for codigo in codigos_tenant if str(codigo).strip()]


def _filtrar_tenant_cliente(query, codigos_up: Optional[List[str]]):
    """Aplica el filtro de tenants a una query que ya une ``LegacyCliente``."""
    if codigos_up is None:
        return query
    if not codigos_up:
        return query.filter(LegacyCliente.id == -1)
    return query.filter(func.upper(LegacyCliente.nombre).in_(codigos_up))


def _query_facturas_base(db: Session, codigos_tenant: Optional[List[str]] = None):
    query = (
        db.query(LegacyFactura)
        .join(LegacyCliente, LegacyFactura.cliente_id == LegacyCliente.id)
    )
    return _filtrar_tenant_cliente(query, _normalizar_codigos_tenant(codigos_tenant))


def _tiene_firma_expr():
    """Condición SQL para ``tiene_firma`` usando las rutas persistidas en la BD.

    La migración y las subidas mantienen ``foto_firma_url`` actualizada, por lo que
    el resumen y los filtros no necesitan recorrer ``Facturas_Firmadas`` al completo
    en cada petición.
    """
    return or_(
        and_(
            LegacyFactura.foto_firma_url.isnot(None),
            func.trim(LegacyFactura.foto_firma_url) != "",
        ),
        LegacyFactura.despachos.any(
            and_(
                LegacyDespacho.foto_firma_url.isnot(None),
                func.trim(LegacyDespacho.foto_firma_url) != "",
            )
        ),
    )


def _contenedores_legacy(
    db: Session, codigos_tenant: Optional[List[str]] = None
) -> List[str]:
    codigos_up = _normalizar_codigos_tenant(codigos_tenant)
    q_facturas = (
        db.query(LegacyFactura.container.label("container"))
        .join(LegacyCliente, LegacyFactura.cliente_id == LegacyCliente.id)
        .filter(LegacyFactura.container.isnot(None))
    )
    q_despachos = (
        db.query(LegacyDespacho.container.label("container"))
        .join(LegacyFactura, LegacyDespacho.factura_id == LegacyFactura.id)
        .join(LegacyCliente, LegacyFactura.cliente_id == LegacyCliente.id)
        .filter(LegacyDespacho.container.isnot(None))
    )
    q_facturas = _filtrar_tenant_cliente(q_facturas, codigos_up)
    q_despachos = _filtrar_tenant_cliente(q_despachos, codigos_up)

    filas = q_facturas.union(q_despachos).all()
    unicos = {
        str(fila[0])
        for fila in filas
        if fila[0] is not None and str(fila[0]).strip()
    }
    return sorted(unicos, key=lambda x: (0, int(x)) if x.isdigit() else (1, x))


def _parse_container(valor) -> Optional[int]:
    return _int32_seguro(valor, default=None)


def _aplicar_filtros_facturas(
    query,
    q: Optional[str] = None,
    cliente: Optional[str] = None,
    container: Optional[str] = None,
    fecha_despacho: Optional[str] = None,
    estado_firma: Optional[str] = None,
):
    if cliente and cliente.strip():
        query = query.filter(func.upper(LegacyCliente.nombre) == cliente.strip().upper())

    if container and str(container).strip():
        contenedor_num = _parse_container(container)
        if contenedor_num is None:
            return query.filter(LegacyFactura.id == -1)
        query = query.filter(
            or_(
                LegacyFactura.container == contenedor_num,
                LegacyFactura.despachos.any(LegacyDespacho.container == contenedor_num),
            )
        )

    if fecha_despacho and fecha_despacho.strip():
        patron_fecha = patron_like(fecha_despacho)
        query = query.filter(
            LegacyFactura.despachos.any(
                LegacyDespacho.fecha_despacho.ilike(patron_fecha, escape="\\")
            )
        )

    if estado_firma == "con_firma":
        query = query.filter(_tiene_firma_expr())
    elif estado_firma == "sin_firma":
        query = query.filter(~_tiene_firma_expr())

    if q and q.strip():
        termino = q.strip()
        patron = patron_like_sin_acentos(termino)
        condiciones = [
            coincide_sin_acentos(LegacyFactura.numero_factura, patron),
            coincide_sin_acentos(LegacyCliente.nombre, patron),
            coincide_sin_acentos(cast(LegacyFactura.container, String), patron),
            LegacyFactura.despachos.any(
                or_(
                    coincide_sin_acentos(cast(LegacyDespacho.container, String), patron),
                    coincide_sin_acentos(LegacyDespacho.fecha_despacho, patron),
                )
            ),
        ]

        termino_sin_prefijo = (
            termino[3:].strip()
            if termino.upper().startswith("NO.")
            else termino
        )
        if termino_sin_prefijo and termino_sin_prefijo.upper() != termino.upper():
            patron_sin_prefijo = patron_like_sin_acentos(termino_sin_prefijo)
            if patron_sin_prefijo:
                condiciones.append(
                    coincide_sin_acentos(LegacyFactura.numero_factura, patron_sin_prefijo)
                )

        query = query.filter(or_(*condiciones))

    return query


def enriquecer_factura_orm(
    fac: LegacyFactura,
    cache_fotos: IndiceFotosClienteCache,
    ver_firmas: bool = True,
) -> dict:
    cliente = str(fac.cliente.nombre if fac.cliente else "")
    numero_factura = str(fac.numero_factura)
    cont_factura = fac.container

    despachos_out = []
    todas_firmas: List[str] = []
    firmas_vistas = set()
    contenedores_vistos = []

    if cont_factura is not None and str(cont_factura).strip() != "":
        contenedores_vistos.append(str(cont_factura))

    total_cajas = 0
    despachos_ordenados = sorted(fac.despachos, key=lambda x: x.id)

    for idx, d in enumerate(despachos_ordenados):
        es_primero = idx == 0
        d_id = d.id
        d_cont = d.container if d.container is not None else cont_factura
        if d_cont is not None and str(d_cont).strip() != "" and str(d_cont) not in contenedores_vistos:
            contenedores_vistos.append(str(d_cont))

        cant = int(d.cantidad or 0)
        total_cajas += cant

        fotos_d: List[str] = []
        # 1. Revisar archivos físicos en Facturas_Firmadas/<cliente>/
        for f_disco in cache_fotos.fotos_de_despacho(cliente, numero_factura, d_id, es_primero):
            ruta_norm = _normalizar_ruta_firma_legacy(f_disco)
            if ruta_norm and ruta_norm not in fotos_d:
                fotos_d.append(ruta_norm)
        # 2. Incluir la URL registrada en la base de datos si no estaba ya
        d_url_norm = _normalizar_ruta_firma_legacy(d.foto_firma_url)
        if d_url_norm and d_url_norm not in fotos_d:
            fotos_d.insert(0, d_url_norm)

        for f_url in fotos_d:
            ruta_norm = _normalizar_ruta_firma_legacy(f_url)
            if ruta_norm and ruta_norm not in firmas_vistas:
                firmas_vistas.add(ruta_norm)
                todas_firmas.append(ruta_norm)

        despachos_out.append({
            "id": d_id,
            "numero_orden": idx + 1,
            "fecha_despacho": d.fecha_despacho or "",
            "cantidad": cant,
            "container": d_cont,
            "tiene_firma": len(fotos_d) > 0,
            "foto_firma_url": (fotos_d[0] if fotos_d else None) if ver_firmas else None,
            "fotos_firma": fotos_d if ver_firmas else [],
        })

    fotos_gen = cache_fotos.fotos_generales_factura(cliente, numero_factura)
    fac_url_norm = _normalizar_ruta_firma_legacy(fac.foto_firma_url)
    if fac_url_norm and fac_url_norm not in fotos_gen:
        fotos_gen.insert(0, fac_url_norm)
    for f_url in fotos_gen:
        ruta_norm = _normalizar_ruta_firma_legacy(f_url)
        if ruta_norm and ruta_norm not in firmas_vistas:
            firmas_vistas.add(ruta_norm)
            todas_firmas.append(ruta_norm)

    return {
        "id": fac.id,
        "cliente_id": fac.cliente_id,
        "cliente_codigo": cliente,
        "numero_factura": numero_factura,
        "monto_total": float(fac.monto_total or 0.0),
        "container": cont_factura,
        "contenedores": contenedores_vistos,
        "hora_registro": fac.hora_registro or "",
        "creado_en": fac.creado_en or "",
        "total_cajas": total_cajas,
        "despachos": despachos_out,
        "tiene_firma": len(todas_firmas) > 0,
        "cantidad_firmas": len(todas_firmas),
        "foto_firma_principal": (todas_firmas[0] if todas_firmas else None) if ver_firmas else None,
        "fotos_firma": todas_firmas if ver_firmas else [],
    }


def _cargar_todas_facturas_enriquecidas_bd(
    db: Session,
    codigos_tenant: Optional[List[str]] = None,
) -> List[dict]:
    """Carga completa usada por exportaciones (Excel); no se usa para la pestaña."""
    asegurar_legacy_en_bd(db)

    query = _query_facturas_base(db, codigos_tenant).options(
        selectinload(LegacyFactura.cliente),
        selectinload(LegacyFactura.despachos),
    )
    facturas_orm = query.order_by(LegacyFactura.id.desc()).all()
    if not facturas_orm:
        return []

    cache_fotos = IndiceFotosClienteCache()
    return [enriquecer_factura_orm(f, cache_fotos) for f in facturas_orm]


def obtener_resumen_legacy(
    db: Session,
    codigos_tenant: Optional[List[str]] = None,
    verificar: bool = True,
) -> dict:
    if verificar:
        asegurar_legacy_en_bd(db)
    codigos_up = _normalizar_codigos_tenant(codigos_tenant)

    base = _query_facturas_base(db, codigos_tenant)
    total_facturas, total_clientes = base.with_entities(
        func.count(LegacyFactura.id),
        func.count(func.distinct(LegacyFactura.cliente_id)),
    ).one()
    total_facturas = int(total_facturas or 0)
    total_clientes = int(total_clientes or 0)

    con_firma = int(base.filter(_tiene_firma_expr()).count() or 0)

    query_despachos = (
        db.query(func.count(LegacyDespacho.id))
        .join(LegacyFactura, LegacyDespacho.factura_id == LegacyFactura.id)
        .join(LegacyCliente, LegacyFactura.cliente_id == LegacyCliente.id)
    )
    total_despachos = int(
        _filtrar_tenant_cliente(query_despachos, codigos_up).scalar() or 0
    )

    return {
        "disponible": total_facturas > 0 or legacy_sqlite_disponible(),
        "fuente": "postgresql_principal",
        "total_clientes": total_clientes,
        "total_facturas": total_facturas,
        "total_despachos": total_despachos,
        "total_contenedores": len(_contenedores_legacy(db, codigos_tenant)),
        "facturas_con_firma": con_firma,
        "facturas_sin_firma": max(total_facturas - con_firma, 0),
    }


def obtener_filtros_legacy(
    db: Session,
    codigos_tenant: Optional[List[str]] = None,
    verificar: bool = True,
) -> dict:
    if verificar:
        asegurar_legacy_en_bd(db)
    codigos_up = _normalizar_codigos_tenant(codigos_tenant)

    query_clientes = (
        db.query(LegacyCliente.nombre)
        .join(LegacyFactura, LegacyFactura.cliente_id == LegacyCliente.id)
        .distinct()
    )
    query_clientes = _filtrar_tenant_cliente(query_clientes, codigos_up)
    clientes = sorted(
        {str(fila[0]) for fila in query_clientes.all() if fila[0] is not None}
    )

    return {
        "clientes": clientes,
        "contenedores": _contenedores_legacy(db, codigos_tenant),
    }


def listar_facturas_legacy(
    db: Session,
    q: Optional[str] = None,
    cliente: Optional[str] = None,
    container: Optional[str] = None,
    fecha_despacho: Optional[str] = None,
    estado_firma: Optional[str] = None,
    offset: int = 0,
    limit: int = 50,
    codigos_tenant: Optional[List[str]] = None,
    verificar: bool = True,
    ver_firmas: bool = True,
) -> dict:
    if verificar:
        asegurar_legacy_en_bd(db)

    offset = max(int(offset or 0), 0)
    query = _query_facturas_base(db, codigos_tenant)
    query = _aplicar_filtros_facturas(
        query,
        q=q,
        cliente=cliente,
        container=container,
        fecha_despacho=fecha_despacho,
        estado_firma=estado_firma,
    )

    total = int(query.count() or 0)
    if total == 0:
        return {"items": [], "total": 0, "offset": offset, "limit": limit}

    query = query.order_by(LegacyFactura.id.desc()).options(
        selectinload(LegacyFactura.cliente),
        selectinload(LegacyFactura.despachos),
    )
    if limit and limit > 0:
        facturas_orm = query.offset(offset).limit(limit).all()
    elif offset:
        facturas_orm = query.offset(offset).all()
    else:
        facturas_orm = query.all()

    cache_fotos = IndiceFotosClienteCache()
    items = [enriquecer_factura_orm(f, cache_fotos, ver_firmas=ver_firmas) for f in facturas_orm]

    return {
        "items": items,
        "total": total,
        "offset": offset,
        "limit": limit,
    }


def obtener_panel_legacy(
    db: Session,
    q: Optional[str] = None,
    cliente: Optional[str] = None,
    container: Optional[str] = None,
    fecha_despacho: Optional[str] = None,
    estado_firma: Optional[str] = None,
    offset: int = 0,
    limit: int = 50,
    codigos_tenant: Optional[List[str]] = None,
    ver_firmas: bool = True,
) -> dict:
    """Devuelve resumen, filtros y la página de facturas en una sola petición."""
    asegurar_legacy_en_bd(db)
    return {
        "resumen": obtener_resumen_legacy(
            db=db, codigos_tenant=codigos_tenant, verificar=False
        ),
        "filtros": obtener_filtros_legacy(
            db=db, codigos_tenant=codigos_tenant, verificar=False
        ),
        "facturas": listar_facturas_legacy(
            db=db,
            q=q,
            cliente=cliente,
            container=container,
            fecha_despacho=fecha_despacho,
            estado_firma=estado_firma,
            offset=offset,
            limit=limit,
            codigos_tenant=codigos_tenant,
            verificar=False,
            ver_firmas=ver_firmas,
        ),
    }


def _archivar_foto_existente(ruta_archivo: Path, cliente: str, dir_firmas: Path) -> None:
    if not ruta_archivo.is_file():
        return
    cliente_seg = _validar_segmento_cliente(cliente)
    if not cliente_seg:
        return
    try:
        destino_dir = ruta_bajo(dir_firmas, f"{CARPETA_FOTOS_ELIMINADAS}/{cliente_seg}")
    except RutaNoPermitida:
        return
    destino_dir.mkdir(parents=True, exist_ok=True)
    nombre, ext = os.path.splitext(ruta_archivo.name)
    sello = datetime.now().strftime("%Y%m%d_%H%M%S")
    destino = destino_dir / f"{nombre}_{sello}{ext}"
    n = 1
    while destino.exists():
        n += 1
        destino = destino_dir / f"{nombre}_{sello}_{n}{ext}"
    try:
        destino = ruta_bajo(destino_dir, destino.name)
    except RutaNoPermitida:
        return
    shutil.move(str(ruta_archivo), str(destino))


def detectar_extension_imagen(file_bytes: bytes) -> Optional[str]:
    if file_bytes[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if file_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if len(file_bytes) >= 12 and file_bytes[:4] == b"RIFF" and file_bytes[8:12] == b"WEBP":
        return ".webp"
    return None


def guardar_firma_legacy(
    db: Session,
    factura_id: int,
    file_bytes: bytes,
    despacho_id: Optional[int] = None,
    codigos_tenant: Optional[List[str]] = None,
    ver_firmas: bool = True,
) -> dict:
    if not file_bytes:
        raise ValueError("El archivo de imagen está vacío.")
    if len(file_bytes) > MAX_FOTO_BYTES:
        raise ValueError("La imagen supera el tamaño máximo permitido (15 MB).")

    ext = detectar_extension_imagen(file_bytes)
    if not ext:
        raise ValueError("Formato no admitido: solo se aceptan imágenes JPG, PNG o WEBP.")

    asegurar_legacy_en_bd(db)

    fac_orm = (
        db.query(LegacyFactura)
        .options(
            selectinload(LegacyFactura.cliente),
            selectinload(LegacyFactura.despachos),
        )
        .filter(LegacyFactura.id == factura_id)
        .first()
    )
    if not fac_orm:
        raise LookupError(f"No existe la factura legacy con ID {factura_id}.")

    cliente_raw = str(fac_orm.cliente.nombre if fac_orm.cliente else "").strip()
    if codigos_tenant is not None:
        codigos_up = {c.strip().upper() for c in codigos_tenant}
        if cliente_raw.upper() not in codigos_up:
            raise PermissionError("No tienes permiso para modificar archivos de este cliente.")

    cliente = _validar_segmento_cliente(cliente_raw)
    if not cliente:
        raise ValueError("El nombre del cliente no es válido para la carpeta de firmas.")

    despachos_orm = sorted(fac_orm.despachos, key=lambda x: x.id)
    factura_norm = normalizar_factura_legacy(fac_orm.numero_factura)
    variantes = variantes_numero_factura(factura_norm)

    dir_firmas = obtener_dir_firmas_legacy()
    try:
        carpeta_cliente = ruta_bajo(dir_firmas, cliente)
    except RutaNoPermitida as exc:
        raise ValueError("El nombre del cliente no es válido para la carpeta de firmas.") from exc
    carpeta_cliente.mkdir(parents=True, exist_ok=True)

    usar_sufijo_despacho = False
    desp_target_orm: Optional[LegacyDespacho] = None

    if len(despachos_orm) > 1:
        mapa_desp = {d.id: d for d in despachos_orm}
        if despacho_id is not None:
            if despacho_id not in mapa_desp:
                raise ValueError(f"El despacho {despacho_id} no pertenece a la factura {factura_norm}.")
            desp_target_orm = mapa_desp[despacho_id]
        else:
            cache_tmp = IndiceFotosClienteCache(dir_firmas)
            for idx, d in enumerate(despachos_orm):
                if not d.foto_firma_url and not cache_tmp.fotos_de_despacho(cliente, factura_norm, d.id, idx == 0):
                    desp_target_orm = d
                    break
            if desp_target_orm is None:
                desp_target_orm = despachos_orm[0]
        usar_sufijo_despacho = True
    elif len(despachos_orm) == 1:
        if despacho_id is not None and despacho_id != despachos_orm[0].id:
            raise ValueError(f"El despacho {despacho_id} no pertenece a la factura {factura_norm}.")
        desp_target_orm = despachos_orm[0]

    if usar_sufijo_despacho and desp_target_orm is not None:
        base_foto = f"{factura_norm}__D{desp_target_orm.id}"
        bases_a_archivar = [f"{v}__D{desp_target_orm.id}".lower() for v in variantes]
        if desp_target_orm.id == despachos_orm[0].id:
            bases_a_archivar.extend(v.lower() for v in variantes)
    else:
        base_foto = factura_norm
        bases_a_archivar = [v.lower() for v in variantes]
        if desp_target_orm is not None:
            bases_a_archivar.extend(f"{v}__d{desp_target_orm.id}".lower() for v in variantes)

    nombre_archivo = f"{base_foto}{ext}"
    if "/" in nombre_archivo or "\\" in nombre_archivo:
        raise ValueError("El número de factura no es válido para el nombre de archivo.")
    try:
        ruta_destino = ruta_bajo(carpeta_cliente, nombre_archivo)
    except RutaNoPermitida as exc:
        raise ValueError("La ruta de destino de la firma no es válida.") from exc

    # Recolectar firmas anteriores a archivar, validando antes de tocar disco
    previas_a_archivar: list[Path] = []
    try:
        for entry in list(os.scandir(carpeta_cliente)):
            if not entry.is_file():
                continue
            stem, e_ext = os.path.splitext(entry.name)
            if e_ext.lower() in EXTENSIONES_IMAGEN and stem.lower() in bases_a_archivar:
                previas_a_archivar.append(Path(entry.path))
    except OSError:
        pass

    cache_nuevo = IndiceFotosClienteCache(dir_firmas)
    ruta_rel = cache_nuevo.ruta_relativa(cliente, nombre_archivo)
    rutas_archivadas = {
        cache_nuevo.ruta_relativa(cliente, p.name) for p in previas_a_archivar
    }

    # Persistir primero en BD (con archivo temporal seguro si se sobrescribe el mismo nombre)
    ruta_tmp = carpeta_cliente / f".tmp_{uuid4().hex[:8]}_{nombre_archivo}"
    with open(ruta_tmp, "wb") as f_out:
        f_out.write(file_bytes)

    if desp_target_orm is not None:
        desp_target_orm.foto_firma_url = ruta_rel
    es_primer_despacho = bool(despachos_orm and desp_target_orm and desp_target_orm.id == despachos_orm[0].id)
    if (
        not fac_orm.foto_firma_url
        or not usar_sufijo_despacho
        or es_primer_despacho
        or fac_orm.foto_firma_url in rutas_archivadas
    ):
        fac_orm.foto_firma_url = ruta_rel

    try:
        db.commit()
    except Exception:
        db.rollback()
        try:
            ruta_tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    # Solo tras confirmar el commit en BD: archivar anteriores y mover la firma nueva a su ruta definitiva
    for previa in previas_a_archivar:
        if previa.is_file():
            try:
                _archivar_foto_existente(previa, cliente, dir_firmas)
            except OSError:
                pass

    os.replace(ruta_tmp, ruta_destino)
    cache_final = IndiceFotosClienteCache(dir_firmas)
    db.refresh(fac_orm)

    return enriquecer_factura_orm(fac_orm, cache_final, ver_firmas=ver_firmas)


def poblar_datos_excel_global_legacy(
    db: Session,
    datos_por_cliente: dict,
    codigos_tenant: Optional[List[str]] = None,
) -> None:
    """
    Inyecta todas las facturas y despachos desde las tablas legacy_* de la base de datos
    principal dentro de `datos_por_cliente` usado por `/api/despachos/excel-firmas-global/todos`.
    """
    items = _cargar_todas_facturas_enriquecidas_bd(db, codigos_tenant=codigos_tenant)
    items.reverse()  # Orden cronológico ascendente por ID

    indice_clientes = {str(k).strip().upper(): k for k in datos_por_cliente.keys()}

    for it in items:
        cli_raw = str(it["cliente_codigo"] or "S/N").strip() or "S/N"
        cli_upper = cli_raw.upper()
        cliente_codigo = indice_clientes.get(cli_upper, cli_raw)
        indice_clientes.setdefault(cli_upper, cliente_codigo)

        num_fac = normalizar_numero_factura_excel(it["numero_factura"])
        if not num_fac:
            continue

        monto = it["monto_total"]
        contenedores_fac = it["contenedores"] or (
            [str(it["container"])] if it["container"] is not None else ["S/N"]
        )

        if cliente_codigo not in datos_por_cliente:
            datos_por_cliente[cliente_codigo] = {}

        if num_fac not in datos_por_cliente[cliente_codigo]:
            datos_por_cliente[cliente_codigo][num_fac] = {
                "Monto Total": 0.0,
                "contenedores": [],
                "facturas_ids": set(),
                "firmas_urls": set(),
                "envios": [],
            }

        info_fac = datos_por_cliente[cliente_codigo][num_fac]
        tiene_datos_vivos = any(
            not str(fid).startswith("legacy_") for fid in info_fac["facturas_ids"]
        )
        legacy_key = f"legacy_{it['id']}"
        if legacy_key not in info_fac["facturas_ids"]:
            info_fac["facturas_ids"].add(legacy_key)
            if not tiene_datos_vivos:
                info_fac["Monto Total"] = round(info_fac["Monto Total"] + monto, 2)
            for c in contenedores_fac:
                c_str = str(c)
                if c_str and c_str not in info_fac["contenedores"]:
                    info_fac["contenedores"].append(c_str)

        for f_url in it["fotos_firma"]:
            ruta_norm = _normalizar_ruta_firma_legacy(f_url)
            if ruta_norm:
                info_fac["firmas_urls"].add(ruta_norm)

        envios_existentes = {
            (e.get("fecha"), e.get("cantidad")) for e in info_fac["envios"]
        }
        for d in it["despachos"]:
            for f_url in d.get("fotos_firma") or []:
                ruta_norm = _normalizar_ruta_firma_legacy(f_url)
                if ruta_norm:
                    info_fac["firmas_urls"].add(ruta_norm)
            clave_env = (d["fecha_despacho"] or "S/F", d["cantidad"])
            if tiene_datos_vivos and clave_env in envios_existentes:
                continue
            envios_existentes.add(clave_env)
            info_fac["envios"].append({
                "fecha": clave_env[0],
                "cantidad": clave_env[1],
            })


def obtener_firmas_visor_legacy(
    db: Session,
    factura: str,
    cliente: Optional[str] = None,
    codigos_tenant: Optional[List[str]] = None,
) -> Optional[dict]:
    """
    Busca una factura en las tablas legacy_* de la base de datos principal para el
    visor seguro (`/api/auth/firmas-factura`). Acepta búsqueda con o sin prefijo 'NO.'.
    """
    asegurar_legacy_en_bd(db)

    variantes = [v.upper() for v in variantes_numero_factura(factura)]
    if not variantes:
        return None

    query = (
        db.query(LegacyFactura)
        .join(LegacyCliente, LegacyFactura.cliente_id == LegacyCliente.id)
        .options(
            selectinload(LegacyFactura.cliente),
            selectinload(LegacyFactura.despachos),
        )
        .filter(func.upper(func.trim(LegacyFactura.numero_factura)).in_(variantes))
    )

    if cliente and cliente.strip() and cliente.strip() != "S/N":
        query = query.filter(
            func.upper(func.trim(LegacyCliente.nombre)) == cliente.strip().upper()
        )

    if codigos_tenant is not None:
        if not codigos_tenant:
            return None
        codigos_up = [c.strip().upper() for c in codigos_tenant if c.strip()]
        query = query.filter(func.upper(func.trim(LegacyCliente.nombre)).in_(codigos_up))

    fac_rows = query.order_by(LegacyFactura.id.asc()).all()
    if not fac_rows:
        return None

    cache_fotos = IndiceFotosClienteCache()
    firmas = []
    contenedores = []
    rutas_vistas = set()

    for fac_orm in fac_rows:
        enriq = enriquecer_factura_orm(fac_orm, cache_fotos)
        for c in enriq["contenedores"]:
            if c not in contenedores:
                contenedores.append(c)

        for d in enriq["despachos"]:
            for f_url in d["fotos_firma"]:
                ruta_norm = _normalizar_ruta_firma_legacy(f_url)
                if not ruta_norm or ruta_norm in rutas_vistas:
                    continue
                rutas_vistas.add(ruta_norm)
                firmas.append({
                    "contenedor": str(d["container"] or enriq["container"] or "S/N"),
                    "codigo_despacho": (
                        f"Histórico #{d['numero_orden']}"
                        if len(enriq["despachos"]) > 1
                        else "Histórico (Legacy)"
                    ),
                    "fecha": d["fecha_despacho"] or "Registrada en Legacy",
                    "hora": enriq["hora_registro"] or "",
                    "responsable": f"Cliente {enriq['cliente_codigo']}",
                    "cajas_enviadas": d["cantidad"],
                    "url_firma": f"/archivos/{quote(ruta_norm, safe='/')}",
                })

        for f_url in enriq["fotos_firma"]:
            ruta_norm = _normalizar_ruta_firma_legacy(f_url)
            if not ruta_norm or ruta_norm in rutas_vistas:
                continue
            rutas_vistas.add(ruta_norm)
            firmas.append({
                "contenedor": str(enriq["container"] or "S/N"),
                "codigo_despacho": "Histórico (Legacy)",
                "fecha": "Registrada en Legacy",
                "hora": enriq["hora_registro"] or "",
                "responsable": f"Cliente {enriq['cliente_codigo']}",
                "cajas_enviadas": 0,
                "url_firma": f"/archivos/{quote(ruta_norm, safe='/')}",
            })

    primera = fac_rows[0]
    cli_cod = str(primera.cliente.nombre if primera.cliente else (cliente or "S/N"))
    return {
        "numero_factura": str(primera.numero_factura),
        "cliente_nombre": f"Cliente {cli_cod}",
        "cliente_codigo": cli_cod,
        "contenedores": contenedores or ["S/N"],
        "firmas": firmas,
    }
