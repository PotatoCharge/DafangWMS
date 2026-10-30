import os
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent

CARPETA_FOTOS_ELIMINADAS = "_Eliminadas"
EXTENSIONES_IMAGEN = (".jpg", ".jpeg", ".png", ".webp")
MAX_FOTO_BYTES = 15 * 1024 * 1024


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


def legacy_db_disponible() -> bool:
    return obtener_ruta_legacy_db().is_file()


@contextmanager
def conectar_legacy_ro():
    ruta_db = obtener_ruta_legacy_db()
    if not ruta_db.is_file():
        raise FileNotFoundError(f"Base de datos legacy no encontrada en {ruta_db}")

    uri = f"{ruta_db.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def variantes_numero_factura(numero_factura: str) -> List[str]:
    """Devuelve variantes con y sin prefijo 'NO.' manteniendo orden de prioridad."""
    limpio = str(numero_factura or "").strip()
    if not limpio:
        return []
    variantes = [limpio]
    upper = limpio.upper()
    if upper.startswith("NO."):
        sin_pref = limpio[3:].strip()
        if sin_pref and sin_pref not in variantes:
            variantes.append(sin_pref)
    else:
        con_pref = f"NO.{limpio}"
        if con_pref not in variantes:
            variantes.append(con_pref)
    return variantes


def normalizar_factura_legacy(numero_factura: str) -> str:
    limpio = str(numero_factura or "").strip().upper()
    if not limpio:
        return ""
    if not limpio.startswith("NO."):
        return f"NO.{limpio}"
    return f"NO.{limpio[3:].strip()}"


class IndiceFotosClienteCache:
    """Cachea por petición los archivos de imagen por carpeta de cliente en Facturas_Firmadas."""

    def __init__(self, base_dir: Optional[Path] = None):
        self.base_dir = base_dir or obtener_dir_firmas_legacy()
        self._cache: Dict[str, Dict[str, List[str]]] = {}
        try:
            self.prefijo_relativo = self.base_dir.resolve().relative_to(BACKEND_DIR.resolve()).as_posix()
        except ValueError:
            self.prefijo_relativo = "static/Facturas_Firmadas"

    def _cargar_cliente(self, cliente: str) -> Dict[str, List[str]]:
        cliente_str = str(cliente or "").strip()
        if not cliente_str or cliente_str == CARPETA_FOTOS_ELIMINADAS:
            return {}
        if cliente_str in self._cache:
            return self._cache[cliente_str]

        carpeta = self.base_dir / cliente_str
        mapa: Dict[str, List[Tuple[float, str]]] = {}
        if carpeta.is_dir():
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
                        clave = stem.lower()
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
        return f"{self.prefijo_relativo}/{cliente}/{nombre_archivo}"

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


def enriquecer_factura_y_despachos(
    fac_row: sqlite3.Row,
    despachos_rows: List[sqlite3.Row],
    cache_fotos: IndiceFotosClienteCache,
) -> dict:
    cliente = str(fac_row["cliente_nombre"])
    numero_factura = str(fac_row["numero_factura"])
    cont_factura = fac_row["container"]

    despachos_out = []
    todas_firmas: List[str] = []
    firmas_vistas = set()
    contenedores_vistos = []

    if cont_factura is not None and str(cont_factura).strip() != "":
        contenedores_vistos.append(str(cont_factura))

    total_cajas = 0

    for idx, d in enumerate(despachos_rows):
        es_primero = idx == 0
        d_id = d["id"]
        d_cont = d["container"] if d["container"] is not None else cont_factura
        if d_cont is not None and str(d_cont).strip() != "" and str(d_cont) not in contenedores_vistos:
            contenedores_vistos.append(str(d_cont))

        cant = int(d["cantidad"] or 0)
        total_cajas += cant

        fotos_d = cache_fotos.fotos_de_despacho(cliente, numero_factura, d_id, es_primero)
        for f_url in fotos_d:
            if f_url not in firmas_vistas:
                firmas_vistas.add(f_url)
                todas_firmas.append(f_url)

        despachos_out.append({
            "id": d_id,
            "numero_orden": idx + 1,
            "fecha_despacho": d["fecha_despacho"] or "",
            "cantidad": cant,
            "container": d_cont,
            "foto_firma_url": fotos_d[0] if fotos_d else None,
            "fotos_firma": fotos_d,
        })

    if not despachos_rows:
        fotos_gen = cache_fotos.fotos_generales_factura(cliente, numero_factura)
        for f_url in fotos_gen:
            if f_url not in firmas_vistas:
                firmas_vistas.add(f_url)
                todas_firmas.append(f_url)

    return {
        "id": fac_row["id"],
        "cliente_id": fac_row["cliente_id"],
        "cliente_codigo": cliente,
        "numero_factura": numero_factura,
        "monto_total": float(fac_row["monto_total"] or 0.0),
        "container": cont_factura,
        "contenedores": contenedores_vistos,
        "hora_registro": fac_row["hora_registro"] or "",
        "creado_en": fac_row["creado_en"] or "",
        "total_cajas": total_cajas,
        "despachos": despachos_out,
        "tiene_firma": len(todas_firmas) > 0,
        "cantidad_firmas": len(todas_firmas),
        "foto_firma_principal": todas_firmas[0] if todas_firmas else None,
        "fotos_firma": todas_firmas,
    }


def _cargar_todas_facturas_enriquecidas(
    codigos_tenant: Optional[List[str]] = None,
) -> List[dict]:
    if not legacy_db_disponible():
        return []

    cache_fotos = IndiceFotosClienteCache()
    with conectar_legacy_ro() as conn:
        params: list = []
        where_clauses = []
        if codigos_tenant is not None:
            if not codigos_tenant:
                return []
            placeholders = ",".join("?" for _ in codigos_tenant)
            where_clauses.append(f"UPPER(c.nombre) IN ({placeholders})")
            params.extend(c.strip().upper() for c in codigos_tenant)

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        facturas_rows = conn.execute(
            f"""
            SELECT f.id, f.cliente_id, c.nombre AS cliente_nombre,
                   f.numero_factura, f.monto_total, f.container,
                   f.hora_registro, f.creado_en
            FROM facturas f
            JOIN clientes c ON c.id = f.cliente_id
            {where_sql}
            ORDER BY f.id DESC
            """,
            params,
        ).fetchall()

        if not facturas_rows:
            return []

        despachos_rows = conn.execute(
            """
            SELECT id, factura_id, fecha_despacho, cantidad, container, creado_en
            FROM despachos
            ORDER BY id ASC
            """
        ).fetchall()

    desp_por_factura: Dict[int, List[sqlite3.Row]] = {}
    for d in despachos_rows:
        desp_por_factura.setdefault(d["factura_id"], []).append(d)

    items = []
    for f in facturas_rows:
        items.append(
            enriquecer_factura_y_despachos(
                f, desp_por_factura.get(f["id"], []), cache_fotos
            )
        )
    return items


def obtener_resumen_legacy(codigos_tenant: Optional[List[str]] = None) -> dict:
    items = _cargar_todas_facturas_enriquecidas(codigos_tenant=codigos_tenant)
    clientes_set = {it["cliente_codigo"] for it in items}
    contenedores_set = {c for it in items for c in it["contenedores"] if c}
    total_despachos = sum(len(it["despachos"]) for it in items)
    con_firma = sum(1 for it in items if it["tiene_firma"])
    sin_firma = len(items) - con_firma

    return {
        "disponible": legacy_db_disponible(),
        "total_clientes": len(clientes_set),
        "total_facturas": len(items),
        "total_despachos": total_despachos,
        "total_contenedores": len(contenedores_set),
        "facturas_con_firma": con_firma,
        "facturas_sin_firma": sin_firma,
    }


def obtener_filtros_legacy(codigos_tenant: Optional[List[str]] = None) -> dict:
    items = _cargar_todas_facturas_enriquecidas(codigos_tenant=codigos_tenant)
    clientes = sorted({it["cliente_codigo"] for it in items})
    contenedores = sorted(
        {str(c) for it in items for c in it["contenedores"] if str(c).strip()},
        key=lambda x: (0, int(x)) if x.isdigit() else (1, x),
    )
    return {
        "clientes": clientes,
        "contenedores": contenedores,
    }


def listar_facturas_legacy(
    q: Optional[str] = None,
    cliente: Optional[str] = None,
    container: Optional[str] = None,
    fecha_despacho: Optional[str] = None,
    estado_firma: Optional[str] = None,
    offset: int = 0,
    limit: int = 50,
    codigos_tenant: Optional[List[str]] = None,
) -> dict:
    items = _cargar_todas_facturas_enriquecidas(codigos_tenant=codigos_tenant)

    if cliente and cliente.strip():
        cli_norm = cliente.strip().upper()
        items = [it for it in items if it["cliente_codigo"].upper() == cli_norm]

    if container and str(container).strip():
        cont_norm = str(container).strip().upper()
        items = [
            it
            for it in items
            if any(str(c).upper() == cont_norm for c in it["contenedores"])
        ]

    if fecha_despacho and fecha_despacho.strip():
        fecha_norm = fecha_despacho.strip()
        items = [
            it
            for it in items
            if any(fecha_norm in (d["fecha_despacho"] or "") for d in it["despachos"])
        ]

    if estado_firma == "con_firma":
        items = [it for it in items if it["tiene_firma"]]
    elif estado_firma == "sin_firma":
        items = [it for it in items if not it["tiene_firma"]]

    if q and q.strip():
        termino = q.strip().upper()
        termino_sin_no = termino[3:].strip() if termino.startswith("NO.") else termino
        filtrados = []
        for it in items:
            fac_up = it["numero_factura"].upper()
            cli_up = it["cliente_codigo"].upper()
            conts_up = " ".join(str(c).upper() for c in it["contenedores"])
            fechas_up = " ".join((d["fecha_despacho"] or "").upper() for d in it["despachos"])
            if (
                termino in fac_up
                or (termino_sin_no and termino_sin_no in fac_up)
                or termino in cli_up
                or termino in conts_up
                or termino in fechas_up
            ):
                filtrados.append(it)
        items = filtrados

    total = len(items)
    if limit and limit > 0:
        paginados = items[offset : offset + limit]
    else:
        paginados = items[offset:] if offset else items

    return {
        "items": paginados,
        "total": total,
        "offset": offset,
        "limit": limit,
    }


def _archivar_foto_existente(ruta_archivo: Path, cliente: str, dir_firmas: Path) -> None:
    if not ruta_archivo.is_file():
        return
    destino_dir = dir_firmas / CARPETA_FOTOS_ELIMINADAS / cliente
    destino_dir.mkdir(parents=True, exist_ok=True)
    nombre, ext = os.path.splitext(ruta_archivo.name)
    sello = datetime.now().strftime("%Y%m%d_%H%M%S")
    destino = destino_dir / f"{nombre}_{sello}{ext}"
    n = 1
    while destino.exists():
        n += 1
        destino = destino_dir / f"{nombre}_{sello}_{n}{ext}"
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
    factura_id: int,
    file_bytes: bytes,
    despacho_id: Optional[int] = None,
    codigos_tenant: Optional[List[str]] = None,
) -> dict:
    if not file_bytes:
        raise ValueError("El archivo de imagen está vacío.")
    if len(file_bytes) > MAX_FOTO_BYTES:
        raise ValueError("La imagen supera el tamaño máximo permitido (15 MB).")

    ext = detectar_extension_imagen(file_bytes)
    if not ext:
        raise ValueError("Formato no admitido: solo se aceptan imágenes JPG, PNG o WEBP.")

    with conectar_legacy_ro() as conn:
        fac_row = conn.execute(
            """
            SELECT f.id, f.cliente_id, c.nombre AS cliente_nombre,
                   f.numero_factura, f.monto_total, f.container,
                   f.hora_registro, f.creado_en
            FROM facturas f
            JOIN clientes c ON c.id = f.cliente_id
            WHERE f.id = ?
            """,
            (factura_id,),
        ).fetchone()
        if not fac_row:
            raise LookupError(f"No existe la factura legacy con ID {factura_id}.")

        cliente = str(fac_row["cliente_nombre"]).strip()
        if codigos_tenant is not None:
            codigos_up = {c.strip().upper() for c in codigos_tenant}
            if cliente.upper() not in codigos_up:
                raise PermissionError("No tienes permiso para modificar archivos de este cliente.")

        despachos_rows = conn.execute(
            """
            SELECT id, factura_id, fecha_despacho, cantidad, container, creado_en
            FROM despachos
            WHERE factura_id = ?
            ORDER BY id ASC
            """,
            (factura_id,),
        ).fetchall()

    factura_norm = normalizar_factura_legacy(fac_row["numero_factura"])
    variantes = variantes_numero_factura(factura_norm)

    dir_firmas = obtener_dir_firmas_legacy()
    carpeta_cliente = dir_firmas / cliente
    carpeta_cliente.mkdir(parents=True, exist_ok=True)

    # Determinar si va asociada a un despacho específico o como foto general de la factura
    usar_sufijo_despacho = False
    desp_target_id: Optional[int] = None

    if len(despachos_rows) > 1:
        ids_validos = [d["id"] for d in despachos_rows]
        if despacho_id is not None:
            if despacho_id not in ids_validos:
                raise ValueError(f"El despacho {despacho_id} no pertenece a la factura {factura_norm}.")
            desp_target_id = despacho_id
        else:
            # Buscar el primer despacho sin foto; si todos tienen, usar el primero
            cache_tmp = IndiceFotosClienteCache(dir_firmas)
            for idx, d in enumerate(despachos_rows):
                if not cache_tmp.fotos_de_despacho(cliente, factura_norm, d["id"], idx == 0):
                    desp_target_id = d["id"]
                    break
            if desp_target_id is None:
                desp_target_id = despachos_rows[0]["id"]
        usar_sufijo_despacho = True
    elif len(despachos_rows) == 1 and despacho_id is not None:
        if despacho_id != despachos_rows[0]["id"]:
            raise ValueError(f"El despacho {despacho_id} no pertenece a la factura {factura_norm}.")

    if usar_sufijo_despacho and desp_target_id is not None:
        base_foto = f"{factura_norm}__D{desp_target_id}"
        bases_a_archivar = [f"{v}__D{desp_target_id}".lower() for v in variantes]
        # Si es el primer despacho y había una foto general antigua sin __D, también archivarla
        if desp_target_id == despachos_rows[0]["id"]:
            bases_a_archivar.extend(v.lower() for v in variantes)
    else:
        base_foto = factura_norm
        bases_a_archivar = [v.lower() for v in variantes]
        if len(despachos_rows) == 1:
            d0 = despachos_rows[0]["id"]
            bases_a_archivar.extend(f"{v}__d{d0}".lower() for v in variantes)

    # Archivar fotos previas que coincidan con el mismo slot en _Eliminadas/<cliente>/
    try:
        for entry in list(os.scandir(carpeta_cliente)):
            if not entry.is_file():
                continue
            stem, e_ext = os.path.splitext(entry.name)
            if e_ext.lower() in EXTENSIONES_IMAGEN and stem.lower() in bases_a_archivar:
                _archivar_foto_existente(Path(entry.path), cliente, dir_firmas)
    except OSError:
        pass

    ruta_destino = carpeta_cliente / f"{base_foto}{ext}"
    with open(ruta_destino, "wb") as f_out:
        f_out.write(file_bytes)

    cache_nuevo = IndiceFotosClienteCache(dir_firmas)
    return enriquecer_factura_y_despachos(fac_row, despachos_rows, cache_nuevo)


def poblar_datos_excel_global_legacy(
    datos_por_cliente: dict,
    codigos_tenant: Optional[List[str]] = None,
) -> None:
    """
    Inyecta todas las facturas y despachos de gestor_despachos.db dentro del
    diccionario `datos_por_cliente` usado por `/api/despachos/excel-firmas-global/todos`.
    Ordena las facturas en orden ascendente de ID tal como hacía Programa.py.
    """
    items = _cargar_todas_facturas_enriquecidas(codigos_tenant=codigos_tenant)
    # _cargar_todas_facturas_enriquecidas ordena por id DESC; para el Excel usamos orden cronológico ASC
    items.reverse()

    for it in items:
        cliente_codigo = it["cliente_codigo"]
        num_fac = it["numero_factura"]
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
        legacy_key = f"legacy_{it['id']}"
        if legacy_key not in info_fac["facturas_ids"]:
            info_fac["facturas_ids"].add(legacy_key)
            info_fac["Monto Total"] = round(info_fac["Monto Total"] + monto, 2)
            for c in contenedores_fac:
                c_str = str(c)
                if c_str and c_str not in info_fac["contenedores"]:
                    info_fac["contenedores"].append(c_str)

        for f_url in it["fotos_firma"]:
            info_fac["firmas_urls"].add(f_url)

        for d in it["despachos"]:
            info_fac["envios"].append({
                "fecha": d["fecha_despacho"] or "S/F",
                "cantidad": d["cantidad"],
            })


def obtener_firmas_visor_legacy(
    factura: str,
    cliente: Optional[str] = None,
    codigos_tenant: Optional[List[str]] = None,
) -> Optional[dict]:
    """
    Busca una factura en gestor_despachos.db para el visor seguro (`/api/auth/firmas-factura`).
    Acepta búsqueda con o sin prefijo 'NO.'.
    """
    if not legacy_db_disponible():
        return None

    variantes = [v.upper() for v in variantes_numero_factura(factura)]
    if not variantes:
        return None

    with conectar_legacy_ro() as conn:
        placeholders_fac = ",".join("?" for _ in variantes)
        params: list = list(variantes)
        where_extra = []

        if cliente and cliente.strip() and cliente.strip() != "S/N":
            where_extra.append("UPPER(c.nombre) = ?")
            params.append(cliente.strip().upper())

        if codigos_tenant is not None:
            if not codigos_tenant:
                return None
            ph_tenant = ",".join("?" for _ in codigos_tenant)
            where_extra.append(f"UPPER(c.nombre) IN ({ph_tenant})")
            params.extend(c.strip().upper() for c in codigos_tenant)

        extra_sql = f" AND {' AND '.join(where_extra)}" if where_extra else ""
        fac_rows = conn.execute(
            f"""
            SELECT f.id, f.cliente_id, c.nombre AS cliente_nombre,
                   f.numero_factura, f.monto_total, f.container,
                   f.hora_registro, f.creado_en
            FROM facturas f
            JOIN clientes c ON c.id = f.cliente_id
            WHERE UPPER(f.numero_factura) IN ({placeholders_fac})
            {extra_sql}
            ORDER BY f.id ASC
            """,
            params,
        ).fetchall()

        if not fac_rows:
            return None

        cache_fotos = IndiceFotosClienteCache()
        firmas = []
        contenedores = []
        rutas_vistas = set()

        for fac_row in fac_rows:
            desp_rows = conn.execute(
                """
                SELECT id, factura_id, fecha_despacho, cantidad, container, creado_en
                FROM despachos
                WHERE factura_id = ?
                ORDER BY id ASC
                """,
                (fac_row["id"],),
            ).fetchall()

            enriq = enriquecer_factura_y_despachos(fac_row, desp_rows, cache_fotos)
            for c in enriq["contenedores"]:
                if c not in contenedores:
                    contenedores.append(c)

            for d in enriq["despachos"]:
                for f_url in d["fotos_firma"]:
                    ruta_norm = f_url.lstrip("/")
                    if ruta_norm in rutas_vistas:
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
                        "url_firma": f"/archivos/{ruta_norm}",
                    })

            if not enriq["despachos"]:
                for f_url in enriq["fotos_firma"]:
                    ruta_norm = f_url.lstrip("/")
                    if ruta_norm in rutas_vistas:
                        continue
                    rutas_vistas.add(ruta_norm)
                    firmas.append({
                        "contenedor": str(enriq["container"] or "S/N"),
                        "codigo_despacho": "Histórico (Legacy)",
                        "fecha": "Registrada en Legacy",
                        "hora": enriq["hora_registro"] or "",
                        "responsable": f"Cliente {enriq['cliente_codigo']}",
                        "cajas_enviadas": 0,
                        "url_firma": f"/archivos/{ruta_norm}",
                    })

        primera = fac_rows[0]
        return {
            "numero_factura": str(primera["numero_factura"]),
            "cliente_nombre": f"Cliente {primera['cliente_nombre']}",
            "cliente_codigo": str(primera["cliente_nombre"]),
            "contenedores": contenedores or ["S/N"],
            "firmas": firmas,
        }
