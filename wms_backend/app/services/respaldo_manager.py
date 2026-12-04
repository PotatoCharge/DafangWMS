"""Orquestador de respaldos, sincronización incremental a Google Drive y scheduler automático."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from sqlalchemy import func, text
from sqlalchemy.orm import Session, sessionmaker

_PG_BACKUP_ADVISORY_LOCK_KEY = 742091847

from app.database import SessionLocal
from app.models import (
    ConfiguracionRespaldos,
    HistorialRespaldo,
    RespaldoArchivoSync,
    RespaldoDriveCarpeta,
    utcnow,
)
from app.rutas_seguras import RutaNoPermitida, ruta_bajo
from app.services.gdrive_client import ErrorGoogleDrive, GoogleDriveClient
from app.services.horario_acceso import (
    DIAS_SEMANA_LABELS,
    _formatear_zona_servidor,
    _parsear_dias_crudo,
    formatear_dias_texto,
    normalizar_hora_hhmm,
    obtener_hora_servidor,
    parsear_hora_hhmm,
)
from app.services.legacy_db import BACKEND_DIR, obtener_dir_firmas_legacy
from app.services.respaldo_crypto import (
    ErrorDescifradoSecreto,
    cifrar_secreto,
    descifrar_secreto,
)
from app.services.respaldo_db import (
    generar_respaldo_bd_sql_gz,
    obtener_tamano_bd_bytes,
)
from app.utils import formatear_hora_12h

PREFIX_DB_BACKUP = "dafang_db_"
SUFFIX_DB_BACKUP = ".sql.gz"
DEFAULT_FOLDER_NAME = "DafangWMS_Backups"
MIN_FREE_DISK_BYTES = 512 * 1024 * 1024       # 512 MiB mínimo para escribir respaldo local
WARN_FREE_DISK_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB aviso preventivo en UI
STORAGE_CACHE_TTL_SECONDS = 60.0
ARCHIVOS_IGNORADOS = {".gitkeep", ".ds_store", "thumbs.db"}
SYNC_COMMIT_BATCH = 25

CONFIG_DEFAULT = {
    "programacion_habilitada": False,
    "dias_semana": [0, 1, 2, 3, 4, 5, 6],
    "hora_programada": "03:00",
    "subir_a_gdrive": True,
    "sincronizar_imagenes": True,
    "sincronizar_firmas_legacy": False,
    "retencion_local": 14,
    "retencion_gdrive": 30,
    "gdrive_folder_name": DEFAULT_FOLDER_NAME,
}

# Estado de ejecución en proceso (single worker en producción)
_run_lock = threading.Lock()
_active_thread: Optional[threading.Thread] = None
_active_historial_id: Optional[int] = None
_cancel_event = threading.Event()

# Caché breve de métricas de disco para no recorrer 5,700+ archivos en cada request
_storage_cache_lock = threading.Lock()
_storage_cache: Tuple[float, Optional[dict]] = (0.0, None)
_gdrive_quota_cache: Optional[dict] = None


def obtener_dir_respaldos() -> Path:
    """Resuelve y asegura el directorio local donde se guardan los snapshots de BD."""
    env_dir = (os.getenv("BACKUP_DIR") or "").strip()
    if env_dir:
        ruta = Path(env_dir)
        ruta.mkdir(parents=True, exist_ok=True)
        return ruta

    prod_dir = Path("/opt/wms/backups")
    if prod_dir.is_dir() and os.access(prod_dir, os.W_OK | os.X_OK):
        return prod_dir

    local_dir = BACKEND_DIR / "backups"
    local_dir.mkdir(parents=True, exist_ok=True)
    return local_dir


def obtener_dir_imagenes() -> Path:
    env_dir = (os.getenv("WMS_IMAGES_DIR") or "").strip()
    if env_dir:
        p = Path(env_dir)
        return p if p.is_absolute() else (BACKEND_DIR / p)
    return BACKEND_DIR / "static" / "images"


def es_archivo_respaldo_gestionado(nombre: str) -> bool:
    return (
        bool(nombre)
        and "/" not in nombre
        and "\\" not in nombre
        and nombre.startswith(PREFIX_DB_BACKUP)
        and nombre.endswith(SUFFIX_DB_BACKUP)
    )


def _leer_o_crear_config(db: Session, crear: bool = False) -> Optional[ConfiguracionRespaldos]:
    cfg = (
        db.query(ConfiguracionRespaldos)
        .order_by(ConfiguracionRespaldos.id.asc())
        .first()
    )
    if not cfg and crear:
        cfg = ConfiguracionRespaldos(
            id=1,
            programacion_habilitada=CONFIG_DEFAULT["programacion_habilitada"],
            dias_semana=json.dumps(CONFIG_DEFAULT["dias_semana"]),
            hora_programada=CONFIG_DEFAULT["hora_programada"],
            subir_a_gdrive=CONFIG_DEFAULT["subir_a_gdrive"],
            sincronizar_imagenes=CONFIG_DEFAULT["sincronizar_imagenes"],
            sincronizar_firmas_legacy=CONFIG_DEFAULT["sincronizar_firmas_legacy"],
            retencion_local=CONFIG_DEFAULT["retencion_local"],
            retencion_gdrive=CONFIG_DEFAULT["retencion_gdrive"],
            gdrive_folder_name=CONFIG_DEFAULT["gdrive_folder_name"],
        )
        db.add(cfg)
        db.flush()
    return cfg


def _resolver_zona_local() -> Optional[ZoneInfo]:
    """Intenta resolver la zona horaria IANA del sistema para respetar cambios DST."""
    candidatos: List[str] = []
    tz_env = (os.getenv("TZ") or "").strip().lstrip(":")
    if tz_env:
        candidatos.append(tz_env)

    tz_file = Path("/etc/timezone")
    if tz_file.is_file():
        try:
            contenido = tz_file.read_text(encoding="utf-8", errors="ignore").strip()
            if contenido:
                candidatos.append(contenido)
        except OSError:
            pass

    localtime = Path("/etc/localtime")
    if localtime.exists():
        try:
            resuelto = os.path.realpath(localtime)
            marcador = "/zoneinfo/"
            if marcador in resuelto:
                candidatos.append(resuelto.split(marcador, 1)[1])
        except OSError:
            pass

    for nombre in candidatos:
        try:
            return ZoneInfo(nombre)
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return None


def _asegurar_ahora_local_con_zona(ahora: Optional[datetime] = None) -> datetime:
    tz_local = _resolver_zona_local()
    if ahora is None:
        return datetime.now(tz_local) if tz_local is not None else obtener_hora_servidor()
    if ahora.tzinfo is None:
        if tz_local is not None:
            return ahora.replace(tzinfo=tz_local)
        return ahora.astimezone()
    return ahora


def calcular_proxima_ejecucion_utc(
    dias_semana: List[int],
    hora_programada: str,
    ahora: Optional[datetime] = None,
) -> Optional[datetime]:
    """Calcula el siguiente instante futuro (UTC naive) que coincide con ``dias_semana`` y ``hora_programada``."""
    dias_set = {d for d in dias_semana if isinstance(d, int) and 0 <= d <= 6}
    if not dias_set:
        return None
    t_obj = parsear_hora_hhmm(hora_programada)
    ahora_local = _asegurar_ahora_local_con_zona(ahora)

    for offset in range(0, 8):
        fecha_cand = ahora_local.date() + timedelta(days=offset)
        if fecha_cand.weekday() not in dias_set:
            continue
        candidato = datetime(
            fecha_cand.year,
            fecha_cand.month,
            fecha_cand.day,
            t_obj.hour,
            t_obj.minute,
            0,
            tzinfo=ahora_local.tzinfo,
        )
        if candidato > ahora_local:
            return candidato.astimezone(timezone.utc).replace(tzinfo=None)
    return None


def _formatear_utc_a_local_texto(dt_utc_naive: Optional[datetime], ahora_local: datetime) -> Optional[str]:
    if not dt_utc_naive:
        return None
    dt_aware = dt_utc_naive.replace(tzinfo=timezone.utc).astimezone(ahora_local.tzinfo)
    dia = DIAS_SEMANA_LABELS.get(dt_aware.weekday(), "")
    hora_12 = formatear_hora_12h(dt_aware.strftime("%H:%M"))
    return f"{dia} {dt_aware.strftime('%d/%m/%Y')} · {hora_12}"


def _dt_utc_iso(dt_naive: Optional[datetime]) -> Optional[str]:
    if not dt_naive:
        return None
    return dt_naive.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def serializar_config(db: Session, ahora: Optional[datetime] = None) -> dict:
    """Devuelve la configuración pública de respaldos sin exponer secretos."""
    cfg = _leer_o_crear_config(db, crear=False)
    ahora_local = _asegurar_ahora_local_con_zona(ahora)
    hora_srv_hhmm = ahora_local.strftime("%H:%M")

    if cfg:
        dias = _parsear_dias_crudo(cfg.dias_semana, estricto=False)
        try:
            hora_prog = normalizar_hora_hhmm(cfg.hora_programada)
        except HTTPException:
            hora_prog = CONFIG_DEFAULT["hora_programada"]
        programacion_habilitada = bool(cfg.programacion_habilitada)
        proxima_utc = cfg.proxima_ejecucion_utc if programacion_habilitada else None
        if programacion_habilitada and not proxima_utc and dias:
            proxima_utc = calcular_proxima_ejecucion_utc(dias, hora_prog, ahora=ahora_local)
        folder_id = cfg.gdrive_folder_id or None
        folder_url = f"https://drive.google.com/drive/folders/{folder_id}" if folder_id else None
        return {
            "programacion_habilitada": programacion_habilitada,
            "dias_semana": dias,
            "dias_texto": formatear_dias_texto(dias),
            "hora_programada": hora_prog,
            "hora_programada_12h": formatear_hora_12h(hora_prog),
            "proxima_ejecucion_utc": _dt_utc_iso(proxima_utc),
            "proxima_ejecucion_local": _formatear_utc_a_local_texto(proxima_utc, ahora_local),
            "subir_a_gdrive": bool(cfg.subir_a_gdrive),
            "sincronizar_imagenes": bool(cfg.sincronizar_imagenes),
            "sincronizar_firmas_legacy": bool(cfg.sincronizar_firmas_legacy),
            "retencion_local": int(cfg.retencion_local or CONFIG_DEFAULT["retencion_local"]),
            "retencion_gdrive": int(cfg.retencion_gdrive or CONFIG_DEFAULT["retencion_gdrive"]),
            "gdrive_client_id": cfg.gdrive_client_id or "",
            "tiene_gdrive_client_secret": bool(cfg.gdrive_client_secret_enc),
            "gdrive_conectado": bool(cfg.gdrive_conectado and cfg.gdrive_refresh_token_enc),
            "gdrive_email": cfg.gdrive_email or "",
            "gdrive_folder_name": cfg.gdrive_folder_name or DEFAULT_FOLDER_NAME,
            "gdrive_folder_id": folder_id,
            "gdrive_folder_url": folder_url,
            "gdrive_conectado_en": _dt_utc_iso(cfg.gdrive_conectado_en),
            "hora_servidor_actual": hora_srv_hhmm,
            "hora_servidor_12h": formatear_hora_12h(hora_srv_hhmm),
            "zona_horaria_servidor": _formatear_zona_servidor(ahora_local),
            "actualizado_en": _dt_utc_iso(cfg.actualizado_en),
        }

    dias_def = list(CONFIG_DEFAULT["dias_semana"])
    return {
        "programacion_habilitada": False,
        "dias_semana": dias_def,
        "dias_texto": formatear_dias_texto(dias_def),
        "hora_programada": CONFIG_DEFAULT["hora_programada"],
        "hora_programada_12h": formatear_hora_12h(CONFIG_DEFAULT["hora_programada"]),
        "proxima_ejecucion_utc": None,
        "proxima_ejecucion_local": None,
        "subir_a_gdrive": CONFIG_DEFAULT["subir_a_gdrive"],
        "sincronizar_imagenes": CONFIG_DEFAULT["sincronizar_imagenes"],
        "sincronizar_firmas_legacy": CONFIG_DEFAULT["sincronizar_firmas_legacy"],
        "retencion_local": CONFIG_DEFAULT["retencion_local"],
        "retencion_gdrive": CONFIG_DEFAULT["retencion_gdrive"],
        "gdrive_client_id": "",
        "tiene_gdrive_client_secret": False,
        "gdrive_conectado": False,
        "gdrive_email": "",
        "gdrive_folder_name": DEFAULT_FOLDER_NAME,
        "gdrive_folder_id": None,
        "gdrive_folder_url": None,
        "gdrive_conectado_en": None,
        "hora_servidor_actual": hora_srv_hhmm,
        "hora_servidor_12h": formatear_hora_12h(hora_srv_hhmm),
        "zona_horaria_servidor": _formatear_zona_servidor(ahora_local),
        "actualizado_en": None,
    }


def guardar_config_respaldos(
    db: Session,
    *,
    programacion_habilitada: bool,
    dias_semana: List[int],
    hora_programada: str,
    subir_a_gdrive: bool,
    sincronizar_imagenes: bool,
    sincronizar_firmas_legacy: bool,
    retencion_local: int,
    retencion_gdrive: int,
    ahora: Optional[datetime] = None,
) -> dict:
    hora_norm = normalizar_hora_hhmm(hora_programada)
    dias_limpios = _parsear_dias_crudo(dias_semana, estricto=True)
    if programacion_habilitada and not dias_limpios:
        raise HTTPException(
            status_code=400,
            detail="Debes seleccionar al menos un día de la semana cuando la programación está activada.",
        )

    if not (1 <= int(retencion_local) <= 90):
        raise HTTPException(status_code=400, detail="La retención local debe estar entre 1 y 90 copias.")
    if not (1 <= int(retencion_gdrive) <= 365):
        raise HTTPException(status_code=400, detail="La retención en Google Drive debe estar entre 1 y 365 copias.")

    cfg = _leer_o_crear_config(db, crear=True)
    dias_anteriores = _parsear_dias_crudo(cfg.dias_semana, estricto=False)
    cambio_programacion = (
        bool(cfg.programacion_habilitada) != bool(programacion_habilitada)
        or (cfg.hora_programada or "") != hora_norm
        or dias_anteriores != dias_limpios
    )
    cfg.programacion_habilitada = bool(programacion_habilitada)
    cfg.dias_semana = json.dumps(dias_limpios)
    cfg.hora_programada = hora_norm
    cfg.subir_a_gdrive = bool(subir_a_gdrive)
    cfg.sincronizar_imagenes = bool(sincronizar_imagenes)
    cfg.sincronizar_firmas_legacy = bool(sincronizar_firmas_legacy)
    cfg.retencion_local = int(retencion_local)
    cfg.retencion_gdrive = int(retencion_gdrive)
    if cambio_programacion:
        cfg.ultima_fecha_programada = None
    ahora_local = _asegurar_ahora_local_con_zona(ahora)
    cfg.proxima_ejecucion_utc = (
        calcular_proxima_ejecucion_utc(dias_limpios, hora_norm, ahora=ahora_local)
        if cfg.programacion_habilitada
        else None
    )
    cfg.actualizado_en = utcnow()
    db.commit()
    db.refresh(cfg)
    return serializar_config(db, ahora=ahora_local)


def _verificar_sin_respaldo_activo(db: Session) -> None:
    """Impide mutar credenciales, carpeta o índice Drive mientras haya un respaldo en curso."""
    with _run_lock:
        if _active_thread and _active_thread.is_alive():
            raise HTTPException(
                status_code=409,
                detail="Hay un respaldo en curso. Espera a que finalice o cancélalo antes de modificar la configuración de Google Drive.",
            )
    engine = db.get_bind()
    if engine is not None and engine.dialect.name == "postgresql":
        conn = _adquirir_pg_advisory_lock(engine)
        _liberar_pg_advisory_lock(conn)


def guardar_credenciales_gdrive(
    db: Session,
    *,
    client_id: str,
    client_secret: Optional[str],
    folder_name: Optional[str],
) -> dict:
    _verificar_sin_respaldo_activo(db)
    cid = str(client_id or "").strip()
    if not cid:
        raise HTTPException(status_code=400, detail="Debes indicar el Client ID de OAuth 2.0.")

    cfg = _leer_o_crear_config(db, crear=True)
    secret_limpio = str(client_secret or "").strip()
    if not secret_limpio and not cfg.gdrive_client_secret_enc:
        raise HTTPException(status_code=400, detail="Debes indicar el Client Secret de OAuth 2.0.")

    cambio_client_id = bool(cfg.gdrive_client_id and cfg.gdrive_client_id != cid)
    cfg.gdrive_client_id = cid
    if secret_limpio:
        cfg.gdrive_client_secret_enc = cifrar_secreto(secret_limpio)

    nuevo_folder = str(folder_name or "").strip() or DEFAULT_FOLDER_NAME
    if len(nuevo_folder) > 120 or "/" in nuevo_folder or "\\" in nuevo_folder:
        raise HTTPException(
            status_code=400,
            detail="El nombre de carpeta de Google Drive no puede estar vacío ni contener barras ('/' o '\\').",
        )

    cambio_carpeta = (cfg.gdrive_folder_name or DEFAULT_FOLDER_NAME) != nuevo_folder
    cfg.gdrive_folder_name = nuevo_folder

    if cambio_client_id:
        # Si cambió el proyecto/Client ID de OAuth, el refresh_token anterior ya no sirve.
        cfg.gdrive_refresh_token_enc = None
        cfg.gdrive_conectado = False
        cfg.gdrive_email = None
        cfg.gdrive_conectado_en = None
        cambio_carpeta = True

    if cambio_carpeta:
        cfg.gdrive_folder_id = None
        cfg.gdrive_db_folder_id = None
        cfg.gdrive_archivos_folder_id = None
        db.query(RespaldoDriveCarpeta).delete()
        db.query(RespaldoArchivoSync).delete()

    cfg.actualizado_en = utcnow()
    db.commit()
    return serializar_config(db)


def obtener_credenciales_oauth_descifradas(db: Session) -> Tuple[str, str, Optional[str], ConfiguracionRespaldos]:
    cfg = _leer_o_crear_config(db, crear=False)
    if not cfg or not cfg.gdrive_client_id or not cfg.gdrive_client_secret_enc:
        raise HTTPException(
            status_code=400,
            detail="Primero guarda el Client ID y Client Secret de Google Cloud Console.",
        )
    try:
        secret = descifrar_secreto(cfg.gdrive_client_secret_enc)
        refresh = descifrar_secreto(cfg.gdrive_refresh_token_enc) if cfg.gdrive_refresh_token_enc else None
    except ErrorDescifradoSecreto as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return cfg.gdrive_client_id, secret, refresh, cfg


def crear_cliente_gdrive_desde_bd(
    db: Session,
    transport=None,
) -> Tuple[GoogleDriveClient, ConfiguracionRespaldos]:
    cid, secret, refresh, cfg = obtener_credenciales_oauth_descifradas(db)
    if not cfg.gdrive_conectado or not refresh:
        raise HTTPException(
            status_code=400,
            detail="Google Drive no está conectado. Pulsa 'Conectar con Google Drive' primero.",
        )
    client = GoogleDriveClient(cid, secret, refresh, transport=transport)
    return client, cfg


def asegurar_estructura_carpetas_drive(
    db: Session,
    cfg: ConfiguracionRespaldos,
    drive: GoogleDriveClient,
) -> Tuple[str, str, str]:
    """Asegura DafangWMS_Backups/, db/ y archivos/ en Google Drive y guarda sus IDs."""
    root_name = (cfg.gdrive_folder_name or DEFAULT_FOLDER_NAME).strip() or DEFAULT_FOLDER_NAME
    root_id = cfg.gdrive_folder_id
    reiniciar_sync = False
    if not root_id or not drive.verificar_carpeta_existe(root_id):
        root_id = drive.asegurar_carpeta(root_name, parent_id=None)
        cfg.gdrive_folder_id = root_id
        cfg.gdrive_db_folder_id = None
        cfg.gdrive_archivos_folder_id = None
        reiniciar_sync = True

    db_folder_id = cfg.gdrive_db_folder_id
    if not db_folder_id or not drive.verificar_carpeta_existe(db_folder_id):
        db_folder_id = drive.asegurar_carpeta("db", parent_id=root_id)
        cfg.gdrive_db_folder_id = db_folder_id

    archivos_folder_id = cfg.gdrive_archivos_folder_id
    if not archivos_folder_id or not drive.verificar_carpeta_existe(archivos_folder_id):
        archivos_folder_id = drive.asegurar_carpeta("archivos", parent_id=root_id)
        cfg.gdrive_archivos_folder_id = archivos_folder_id
        reiniciar_sync = True

    if reiniciar_sync:
        db.query(RespaldoDriveCarpeta).delete()
        db.query(RespaldoArchivoSync).delete()

    db.commit()
    return root_id, db_folder_id, archivos_folder_id


def completar_conexion_gdrive(
    db: Session,
    *,
    refresh_token: Optional[str],
    access_token: str,
    expires_in: int = 3600,
    transport=None,
) -> dict:
    cid, secret, refresh_existente, cfg = obtener_credenciales_oauth_descifradas(db)
    refresh_nuevo = (refresh_token or "").strip()
    refresh_previo = (refresh_existente or "").strip()
    if not refresh_nuevo and not refresh_previo:
        raise ErrorGoogleDrive(
            "Google no devolvió un refresh_token. Revoca el acceso anterior en tu cuenta de Google "
            "y vuelve a conectar para conceder acceso sin conexión."
        )

    with GoogleDriveClient(
        cid,
        secret,
        refresh_nuevo,
        access_token=access_token,
        expires_in=expires_in,
        transport=transport,
    ) as drive:
        info = drive.obtener_info_cuenta()
        email_anterior = (cfg.gdrive_email or "").strip().lower()
        email_nuevo = (info.get("email") or "").strip().lower()
        cambio_cuenta = bool(email_anterior and email_nuevo and email_anterior != email_nuevo)

        if email_anterior and (not email_nuevo or cambio_cuenta) and not refresh_nuevo:
            raise ErrorGoogleDrive(
                "Cambiaste de cuenta de Google (o no se pudo confirmar el correo), pero Google no "
                "devolvió un nuevo refresh_token. Revoca el acceso anterior en la nueva cuenta de "
                "Google y vuelve a conectar."
            )

        refresh_final = refresh_nuevo or refresh_previo
        if not refresh_nuevo:
            drive.refresh_token = refresh_final

        if cambio_cuenta:
            # Cambió la cuenta de Google: reiniciar IDs de carpetas y caché incremental
            cfg.gdrive_folder_id = None
            cfg.gdrive_db_folder_id = None
            cfg.gdrive_archivos_folder_id = None
            db.query(RespaldoDriveCarpeta).delete()
            db.query(RespaldoArchivoSync).delete()

        cfg.gdrive_refresh_token_enc = cifrar_secreto(refresh_final)
        cfg.gdrive_conectado = True
        cfg.gdrive_email = info.get("email") or cfg.gdrive_email
        cfg.gdrive_conectado_en = utcnow()
        cfg.actualizado_en = utcnow()
        db.commit()

        asegurar_estructura_carpetas_drive(db, cfg, drive)

    _guardar_cuota_gdrive_cache(info)
    return {
        "conectado": True,
        "cuenta": info,
        "config": serializar_config(db),
    }


def _guardar_cuota_gdrive_cache(info: Optional[dict]) -> None:
    global _gdrive_quota_cache
    with _storage_cache_lock:
        _gdrive_quota_cache = dict(info) if info else None


def obtener_cuota_gdrive_cache() -> Optional[dict]:
    with _storage_cache_lock:
        return dict(_gdrive_quota_cache) if _gdrive_quota_cache else None


def desconectar_gdrive(db: Session) -> dict:
    _verificar_sin_respaldo_activo(db)
    cfg = _leer_o_crear_config(db, crear=False)
    if cfg:
        cfg.gdrive_refresh_token_enc = None
        cfg.gdrive_conectado = False
        cfg.gdrive_email = None
        cfg.gdrive_folder_id = None
        cfg.gdrive_db_folder_id = None
        cfg.gdrive_archivos_folder_id = None
        cfg.gdrive_conectado_en = None
        cfg.actualizado_en = utcnow()
    db.query(RespaldoDriveCarpeta).delete()
    db.query(RespaldoArchivoSync).delete()
    db.commit()
    _guardar_cuota_gdrive_cache(None)
    invalidar_cache_almacenamiento()
    return serializar_config(db)


def reiniciar_indice_sincronizacion(db: Session) -> dict:
    _verificar_sin_respaldo_activo(db)
    eliminados_archivos = db.query(RespaldoArchivoSync).delete()
    eliminadas_carpetas = db.query(RespaldoDriveCarpeta).delete()
    db.commit()
    invalidar_cache_almacenamiento()
    return {
        "archivos_reiniciados": int(eliminados_archivos or 0),
        "carpetas_reiniciadas": int(eliminadas_carpetas or 0),
    }


def probar_conexion_gdrive(db: Session, transport=None) -> dict:
    drive, cfg = crear_cliente_gdrive_desde_bd(db, transport=transport)
    try:
        with drive:
            info = drive.obtener_info_cuenta()
            root_id, _, _ = asegurar_estructura_carpetas_drive(db, cfg, drive)
            if info.get("email"):
                cfg.gdrive_email = info["email"]
                db.commit()
            _guardar_cuota_gdrive_cache(info)
            return {
                "ok": True,
                "cuenta": info,
                "gdrive_folder_id": root_id,
                "gdrive_folder_url": f"https://drive.google.com/drive/folders/{root_id}",
            }
    except ErrorGoogleDrive as exc:
        if exc.revocado:
            cfg.gdrive_conectado = False
            _guardar_cuota_gdrive_cache(None)
            db.commit()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _escanear_directorio_rapido(base: Path) -> Tuple[int, int]:
    """Devuelve (cantidad_archivos, bytes_totales) recorriendo con os.scandir sin seguir symlinks."""
    if not base.is_dir():
        return 0, 0
    total_archivos = 0
    total_bytes = 0
    pila = [base]
    while pila:
        actual = pila.pop()
        try:
            with os.scandir(actual) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            pila.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            nombre_low = entry.name.lower()
                            if nombre_low in ARCHIVOS_IGNORADOS or nombre_low.endswith((".tmp", ".part")):
                                continue
                            st = entry.stat(follow_symlinks=False)
                            total_archivos += 1
                            total_bytes += int(st.st_size)
                    except OSError:
                        continue
        except OSError:
            continue
    return total_archivos, total_bytes


def invalidar_cache_almacenamiento() -> None:
    global _storage_cache
    with _storage_cache_lock:
        _storage_cache = (0.0, None)


def obtener_estado_almacenamiento(db: Session, forzar: bool = False) -> dict:
    global _storage_cache
    ahora = time.monotonic()
    with _storage_cache_lock:
        ts, cached = _storage_cache
        if not forzar and cached is not None and (ahora - ts) < STORAGE_CACHE_TTL_SECONDS:
            # Refresca contadores rápidos desde BD sin re-escanear disco
            resultado = dict(cached)
        else:
            resultado = None

    if resultado is None:
        backup_dir = obtener_dir_respaldos()
        images_dir = obtener_dir_imagenes()
        legacy_dir = obtener_dir_firmas_legacy()

        img_count, img_bytes = _escanear_directorio_rapido(images_dir)
        leg_count, leg_bytes = _escanear_directorio_rapido(legacy_dir)

        locales_count = 0
        locales_bytes = 0
        try:
            with os.scandir(backup_dir) as it:
                for entry in it:
                    if entry.is_file(follow_symlinks=False) and es_archivo_respaldo_gestionado(entry.name):
                        locales_count += 1
                        locales_bytes += int(entry.stat(follow_symlinks=False).st_size)
        except OSError:
            pass

        uso_disco = shutil.disk_usage(backup_dir)
        bd_bytes = obtener_tamano_bd_bytes(db.get_bind())

        resultado = {
            "backup_dir": str(backup_dir),
            "disco_total_bytes": int(uso_disco.total),
            "disco_usado_bytes": int(uso_disco.used),
            "disco_libre_bytes": int(uso_disco.free),
            "disco_bajo": bool(uso_disco.free < WARN_FREE_DISK_BYTES),
            "bd_bytes": bd_bytes,
            "imagenes_archivos": img_count,
            "imagenes_bytes": img_bytes,
            "firmas_legacy_archivos": leg_count,
            "firmas_legacy_bytes": leg_bytes,
            "respaldos_locales_cantidad": locales_count,
            "respaldos_locales_bytes": locales_bytes,
        }
        with _storage_cache_lock:
            _storage_cache = (ahora, dict(resultado))

    sync_stats = db.query(
        func.count(RespaldoArchivoSync.id),
        func.coalesce(func.sum(RespaldoArchivoSync.tamano_bytes), 0),
    ).one()
    resultado["archivos_sincronizados_drive"] = int(sync_stats[0] or 0)
    resultado["bytes_sincronizados_drive"] = int(sync_stats[1] or 0)
    return resultado


def serializar_historial_item(item: HistorialRespaldo, backup_dir: Optional[Path] = None) -> dict:
    bdir = backup_dir or obtener_dir_respaldos()
    disponible_local = False
    if item.archivo_local and es_archivo_respaldo_gestionado(item.archivo_local):
        try:
            disponible_local = ruta_bajo(bdir, item.archivo_local).is_file()
        except RutaNoPermitida:
            disponible_local = False

    procesados = int(item.archivos_subidos or 0) + int(item.archivos_omitidos or 0) + int(item.archivos_error or 0)
    totales = int(item.archivos_totales or 0)
    porcentaje_archivos = round((procesados / totales) * 100, 1) if totales > 0 else None

    return {
        "id": item.id,
        "tipo": item.tipo,
        "iniciado_por": item.iniciado_por,
        "estado": item.estado,
        "fase_actual": item.fase_actual,
        "iniciado_en": _dt_utc_iso(item.iniciado_en),
        "finalizado_en": _dt_utc_iso(item.finalizado_en),
        "duracion_segundos": round(float(item.duracion_segundos), 2) if item.duracion_segundos is not None else None,
        "incluye_bd": bool(item.incluye_bd),
        "archivo_local": item.archivo_local,
        "disponible_local": disponible_local,
        "tamano_bd_bytes": int(item.tamano_bd_bytes or 0),
        "sha256_bd": item.sha256_bd,
        "alembic_revision": item.alembic_revision,
        "tablas_respaldadas": int(item.tablas_respaldadas or 0),
        "filas_respaldadas": int(item.filas_respaldadas or 0),
        "subido_gdrive_bd": bool(item.subido_gdrive_bd),
        "gdrive_bd_file_id": item.gdrive_bd_file_id,
        "incluye_imagenes": bool(item.incluye_imagenes),
        "incluye_firmas_legacy": bool(item.incluye_firmas_legacy),
        "archivos_totales": totales,
        "archivos_subidos": int(item.archivos_subidos or 0),
        "archivos_omitidos": int(item.archivos_omitidos or 0),
        "archivos_error": int(item.archivos_error or 0),
        "archivos_procesados": procesados,
        "porcentaje_archivos": porcentaje_archivos,
        "bytes_subidos": int(item.bytes_subidos or 0),
        "detalle": item.detalle,
    }


def obtener_estado_ejecucion(db: Session) -> dict:
    with _run_lock:
        activo = bool(_active_thread and _active_thread.is_alive())
        hid = _active_historial_id if activo else None
        cancelando = bool(activo and _cancel_event.is_set())

    registro = None
    if hid is not None:
        registro = db.query(HistorialRespaldo).filter(HistorialRespaldo.id == hid).first()
    if registro is None and not activo:
        registro = (
            db.query(HistorialRespaldo)
            .filter(HistorialRespaldo.estado == "en_progreso")
            .order_by(HistorialRespaldo.id.desc())
            .first()
        )
    return {
        "en_curso": activo,
        "cancelando": cancelando,
        "respaldo_actual": serializar_historial_item(registro) if registro else None,
    }


def solicitar_cancelacion() -> dict:
    with _run_lock:
        activo = bool(_active_thread and _active_thread.is_alive())
        if not activo:
            raise HTTPException(status_code=400, detail="No hay ningún respaldo en curso para cancelar.")
        _cancel_event.set()
        return {"cancelacion_solicitada": True, "historial_id": _active_historial_id}


def esperar_respaldo_actual(timeout: float = 15.0) -> None:
    """Espera a que termine el hilo activo de respaldo (útil para pruebas automatizadas)."""
    with _run_lock:
        hilo = _active_thread
    if hilo and hilo.is_alive():
        hilo.join(timeout=timeout)


def _generar_nombre_snapshot_bd(backup_dir: Path) -> Path:
    sello = obtener_hora_servidor().strftime("%Y%m%d_%H%M%S")
    candidato = backup_dir / f"{PREFIX_DB_BACKUP}{sello}{SUFFIX_DB_BACKUP}"
    n = 2
    while candidato.exists():
        candidato = backup_dir / f"{PREFIX_DB_BACKUP}{sello}_{n}{SUFFIX_DB_BACKUP}"
        n += 1
    return candidato


def aplicar_retencion_local(backup_dir: Path, retencion: int) -> int:
    """Conserva los ``retencion`` snapshots ``dafang_db_*.sql.gz`` más recientes y borra los excedentes."""
    limite = max(1, int(retencion))
    archivos: List[Tuple[float, Path]] = []
    try:
        with os.scandir(backup_dir) as it:
            for entry in it:
                if entry.is_file(follow_symlinks=False) and es_archivo_respaldo_gestionado(entry.name):
                    st = entry.stat(follow_symlinks=False)
                    archivos.append((st.st_mtime, Path(entry.path)))
    except OSError:
        return 0

    archivos.sort(key=lambda x: (x[0], x[1].name), reverse=True)
    eliminados = 0
    for _, ruta in archivos[limite:]:
        try:
            ruta.unlink(missing_ok=True)
            eliminados += 1
        except OSError:
            continue
    return eliminados


def aplicar_retencion_gdrive(drive: GoogleDriveClient, db_folder_id: str, retencion: int) -> int:
    """Elimina en Google Drive los snapshots ``dafang_db_*.sql.gz`` más antiguos fuera de retención."""
    limite = max(1, int(retencion))
    archivos = drive.listar_archivos_carpeta(db_folder_id, prefijo=PREFIX_DB_BACKUP)
    gestionados = [a for a in archivos if es_archivo_respaldo_gestionado(str(a.get("name") or ""))]
    # Orden por fecha de creación descendente y nombre como desempate
    gestionados.sort(key=lambda a: (str(a.get("createdTime") or ""), str(a.get("name") or "")), reverse=True)
    eliminados = 0
    for archivo in gestionados[limite:]:
        fid = archivo.get("id")
        if fid:
            drive.eliminar_archivo(str(fid))
            eliminados += 1
    return eliminados


def _listar_archivos_para_sync(ambito: str, raiz: Path) -> List[Tuple[str, str, Path, int, int]]:
    """Devuelve lista ordenada de (ambito, ruta_relativa_posix, abs_path, size, mtime_ns)."""
    if not raiz.is_dir():
        return []
    encontrados: List[Tuple[str, str, Path, int, int]] = []
    base_resuelta = raiz.resolve()
    pila = [base_resuelta]
    while pila:
        actual = pila.pop()
        try:
            with os.scandir(actual) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            pila.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            nombre_low = entry.name.lower()
                            if nombre_low in ARCHIVOS_IGNORADOS or nombre_low.endswith((".tmp", ".part")):
                                continue
                            abs_path = Path(entry.path)
                            rel = abs_path.relative_to(base_resuelta).as_posix()
                            st = entry.stat(follow_symlinks=False)
                            encontrados.append((ambito, rel, abs_path, int(st.st_size), int(st.st_mtime_ns)))
                    except (OSError, ValueError):
                        continue
        except OSError:
            continue
    encontrados.sort(key=lambda x: x[1])
    return encontrados


def _asegurar_ruta_carpeta_drive(
    db: Session,
    drive: GoogleDriveClient,
    archivos_root_id: str,
    cache_carpetas: Dict[str, str],
    partes_dir: List[str],
) -> str:
    """Garantiza la jerarquía de subcarpetas en Drive bajo ``archivos/`` usando caché persistente."""
    parent_id = archivos_root_id
    acumulado: List[str] = []
    for segmento in partes_dir:
        acumulado.append(segmento)
        clave = "/".join(acumulado)
        cached_id = cache_carpetas.get(clave)
        if cached_id:
            parent_id = cached_id
            continue
        folder_id = drive.asegurar_carpeta(segmento, parent_id=parent_id)
        cache_carpetas[clave] = folder_id
        existente = (
            db.query(RespaldoDriveCarpeta)
            .filter(RespaldoDriveCarpeta.clave_ruta == clave)
            .first()
        )
        if existente:
            existente.drive_folder_id = folder_id
            existente.actualizado_en = utcnow()
        else:
            db.add(RespaldoDriveCarpeta(clave_ruta=clave, drive_folder_id=folder_id))
        db.flush()
        parent_id = folder_id
    return parent_id


def _sincronizar_archivos_incremental(
    db: Session,
    hist: HistorialRespaldo,
    drive: GoogleDriveClient,
    archivos_root_id: str,
    *,
    incluir_imagenes: bool,
    incluir_firmas_legacy: bool,
) -> Tuple[int, int, int, int, bool]:
    """Sincroniza solo archivos nuevos o modificados hacia Drive en streaming.

    Devuelve (subidos, omitidos, errores, bytes_subidos, cancelado).
    """
    candidatos: List[Tuple[str, str, Path, int, int]] = []
    ambitos_activos: List[str] = []

    if incluir_imagenes:
        ambitos_activos.append("images")
        candidatos.extend(_listar_archivos_para_sync("images", obtener_dir_imagenes()))
    if incluir_firmas_legacy:
        ambitos_activos.append("facturas_firmadas")
        candidatos.extend(_listar_archivos_para_sync("facturas_firmadas", obtener_dir_firmas_legacy()))

    hist.archivos_totales = len(candidatos)
    hist.fase_actual = (
        f"Sincronizando archivos (0/{len(candidatos)})"
        if candidatos
        else "Sin archivos multimedia para sincronizar"
    )
    db.commit()

    if not candidatos:
        return 0, 0, 0, 0, False

    # Carga del índice actual para detección incremental O(1)
    indice_rows = (
        db.query(RespaldoArchivoSync)
        .filter(RespaldoArchivoSync.ambito.in_(ambitos_activos))
        .all()
    )
    indice: Dict[Tuple[str, str], RespaldoArchivoSync] = {
        (row.ambito, row.ruta_relativa): row for row in indice_rows
    }

    cache_carpetas: Dict[str, str] = {
        c.clave_ruta: c.drive_folder_id for c in db.query(RespaldoDriveCarpeta).all()
    }
    # Caché por ejecución de archivos ya presentes en cada carpeta remota para evitar
    # duplicados masivos en Drive cuando el índice local fue reiniciado (prev is None).
    remotos_por_carpeta: Dict[str, Dict[str, str]] = {}

    def _buscar_remoto_existente(folder_id: str, nombre_archivo: str) -> Optional[str]:
        if folder_id not in remotos_por_carpeta:
            mapa: Dict[str, str] = {}
            try:
                for item_remoto in drive.listar_archivos_carpeta(folder_id):
                    nom = str(item_remoto.get("name") or "")
                    fid = str(item_remoto.get("id") or "")
                    if nom and fid and nom not in mapa:
                        mapa[nom] = fid
            except ErrorGoogleDrive:
                # Si la carpeta acaba de borrarse, el intento de subida activará recuperación 404
                return None
            remotos_por_carpeta[folder_id] = mapa
        return remotos_por_carpeta[folder_id].get(nombre_archivo)

    def _invalidar_cadena_carpetas(partes_dir: List[str]) -> None:
        acum = ""
        claves_a_borrar: List[str] = []
        for parte in partes_dir:
            acum = f"{acum}/{parte}" if acum else parte
            claves_a_borrar.append(acum)
            fid_viejo = cache_carpetas.pop(acum, None)
            if fid_viejo:
                remotos_por_carpeta.pop(fid_viejo, None)
        if claves_a_borrar:
            db.query(RespaldoDriveCarpeta).filter(
                RespaldoDriveCarpeta.clave_ruta.in_(claves_a_borrar)
            ).delete(synchronize_session=False)

    subidos = 0
    omitidos = 0
    errores = 0
    bytes_subidos = 0
    pendientes_commit = 0
    ultimo_progreso_ts = time.monotonic()
    cancelado = False

    for idx, (ambito, rel_posix, abs_path, tamano, mtime_ns) in enumerate(candidatos, start=1):
        if _cancel_event.is_set():
            cancelado = True
            break

        prev = indice.get((ambito, rel_posix))
        if prev is not None and int(prev.tamano_bytes) == tamano and int(prev.mtime_ns) == mtime_ns:
            omitidos += 1
        else:
            carpeta_raiz_ambito = "images" if ambito == "images" else "Facturas_Firmadas"
            partes = [p for p in rel_posix.split("/") if p]
            nombre_archivo = partes[-1]
            partes_dir = [carpeta_raiz_ambito, *partes[:-1]]

            try:
                folder_id = _asegurar_ruta_carpeta_drive(
                    db, drive, archivos_root_id, cache_carpetas, partes_dir
                )
                prev_file_id = prev.drive_file_id if prev else _buscar_remoto_existente(folder_id, nombre_archivo)
                try:
                    subido = drive.subir_archivo_streaming(
                        abs_path,
                        nombre_remoto=nombre_archivo,
                        parent_id=folder_id,
                        existing_file_id=prev_file_id,
                        cancel_check=_cancel_event.is_set,
                    )
                except ErrorGoogleDrive as exc_up:
                    if exc_up.status_code == 404:
                        # El archivo o algún ancestro de la carpeta fue borrado manualmente en Drive:
                        # invalidar toda la cadena de ancestros y recrear desde archivos_root_id.
                        _invalidar_cadena_carpetas(partes_dir)
                        folder_id = _asegurar_ruta_carpeta_drive(
                            db, drive, archivos_root_id, cache_carpetas, partes_dir
                        )
                        subido = drive.subir_archivo_streaming(
                            abs_path,
                            nombre_remoto=nombre_archivo,
                            parent_id=folder_id,
                            existing_file_id=None,
                            cancel_check=_cancel_event.is_set,
                        )
                    else:
                        raise

                nuevo_file_id = str(subido["id"])
                if folder_id in remotos_por_carpeta:
                    remotos_por_carpeta[folder_id][nombre_archivo] = nuevo_file_id
                if prev is not None:
                    prev.tamano_bytes = tamano
                    prev.mtime_ns = mtime_ns
                    prev.drive_file_id = nuevo_file_id
                    prev.drive_folder_id = folder_id
                    prev.sincronizado_en = utcnow()
                else:
                    nuevo_reg = RespaldoArchivoSync(
                        ambito=ambito,
                        ruta_relativa=rel_posix,
                        tamano_bytes=tamano,
                        mtime_ns=mtime_ns,
                        drive_file_id=nuevo_file_id,
                        drive_folder_id=folder_id,
                        sincronizado_en=utcnow(),
                    )
                    db.add(nuevo_reg)
                    indice[(ambito, rel_posix)] = nuevo_reg

                subidos += 1
                bytes_subidos += tamano
                pendientes_commit += 1
            except ErrorGoogleDrive as exc_err:
                if _cancel_event.is_set():
                    cancelado = True
                    break
                if exc_err.revocado:
                    raise
                errores += 1
            except Exception:
                # Evitar sesión SQLAlchemy envenenada (PendingRollbackError) tras fallo de BD/flush
                db.rollback()
                errores += 1

        ahora_ts = time.monotonic()
        if pendientes_commit >= SYNC_COMMIT_BATCH or (ahora_ts - ultimo_progreso_ts) >= 2.5 or idx == len(candidatos):
            hist = db.query(HistorialRespaldo).filter(HistorialRespaldo.id == hist.id).first() or hist
            hist.archivos_subidos = subidos
            hist.archivos_omitidos = omitidos
            hist.archivos_error = errores
            hist.bytes_subidos = bytes_subidos
            hist.fase_actual = f"Sincronizando archivos ({idx}/{len(candidatos)})"
            db.commit()
            pendientes_commit = 0
            ultimo_progreso_ts = ahora_ts

    hist = db.query(HistorialRespaldo).filter(HistorialRespaldo.id == hist.id).first() or hist
    hist.archivos_subidos = subidos
    hist.archivos_omitidos = omitidos
    hist.archivos_error = errores
    hist.bytes_subidos = bytes_subidos
    db.commit()
    return subidos, omitidos, errores, bytes_subidos, cancelado


def _adquirir_pg_advisory_lock(engine):
    """Intenta adquirir un advisory lock en PostgreSQL para exclusión mutua multi-worker."""
    if engine.dialect.name != "postgresql":
        return None
    conn = engine.connect()
    try:
        adquirido = bool(
            conn.execute(
                text("SELECT pg_try_advisory_lock(:clave)"),
                {"clave": _PG_BACKUP_ADVISORY_LOCK_KEY},
            ).scalar()
        )
        if not adquirido:
            conn.close()
            raise HTTPException(
                status_code=409,
                detail="Ya hay un respaldo en curso en otro worker. Espera a que termine.",
            )
        return conn
    except HTTPException:
        raise
    except Exception:
        conn.close()
        return None


def _liberar_pg_advisory_lock(lock_conn) -> None:
    if lock_conn is None:
        return
    try:
        lock_conn.execute(
            text("SELECT pg_advisory_unlock(:clave)"),
            {"clave": _PG_BACKUP_ADVISORY_LOCK_KEY},
        )
    except Exception:
        pass
    finally:
        try:
            lock_conn.close()
        except Exception:
            pass


def _ejecutar_trabajo_respaldo(
    historial_id: int,
    session_factory: Callable[[], Session],
    *,
    subir_a_gdrive: bool,
    sincronizar_imagenes: bool,
    sincronizar_firmas_legacy: bool,
    min_free_disk_bytes: int = MIN_FREE_DISK_BYTES,
    gdrive_transport=None,
    pg_lock_conn=None,
) -> None:
    global _active_historial_id
    inicio_mono = time.monotonic()
    db = session_factory()
    notas: List[str] = []
    hubo_advertencia = False
    estado_final = "error"
    fase_final = "Error inesperado"
    detalle_final: Optional[str] = None

    try:
        hist = db.query(HistorialRespaldo).filter(HistorialRespaldo.id == historial_id).first()
        if not hist:
            estado_final = "no_encontrado"
            return
        cfg = _leer_o_crear_config(db, crear=True)
        backup_dir = obtener_dir_respaldos()

        # Guardrail de espacio libre en disco
        libre = shutil.disk_usage(backup_dir).free
        if libre < min_free_disk_bytes:
            mb_libre = round(libre / (1024 * 1024), 1)
            mb_min = round(min_free_disk_bytes / (1024 * 1024), 1)
            raise RuntimeError(
                f"Espacio libre insuficiente en disco ({mb_libre} MiB disponibles; mínimo requerido: {mb_min} MiB)."
            )

        # FASE 1: Volcado consistente de la base de datos
        hist.fase_actual = "Volcando base de datos (.sql.gz)"
        db.commit()

        destino_bd = _generar_nombre_snapshot_bd(backup_dir)
        res_bd = generar_respaldo_bd_sql_gz(destino_bd, db.get_bind())
        hist.archivo_local = res_bd["archivo"]
        hist.tamano_bd_bytes = int(res_bd["tamano_bytes"])
        hist.sha256_bd = res_bd["sha256"]
        hist.alembic_revision = res_bd["alembic_revision"]
        hist.tablas_respaldadas = int(res_bd["tablas_respaldadas"])
        hist.filas_respaldadas = int(res_bd["filas_respaldadas"])
        db.commit()

        podados_local = aplicar_retencion_local(backup_dir, int(cfg.retencion_local or 14))
        if podados_local:
            notas.append(f"Retención local: {podados_local} copia(s) antigua(s) eliminada(s).")

        if _cancel_event.is_set():
            estado_final = "cancelado"
            fase_final = "Cancelado tras respaldo local de BD"
            detalle_final = "Respaldo cancelado por el administrador (snapshot local de BD conservado)."
            hist.estado = estado_final
            hist.fase_actual = fase_final
            hist.detalle = detalle_final
            return

        # FASE 2 y 3: Google Drive (BD y/o sincronización incremental de archivos)
        necesita_drive = subir_a_gdrive or sincronizar_imagenes or sincronizar_firmas_legacy
        if necesita_drive:
            if not (cfg.gdrive_conectado and cfg.gdrive_refresh_token_enc and cfg.gdrive_client_id and cfg.gdrive_client_secret_enc):
                hubo_advertencia = True
                notas.append("Google Drive no conectado: se guardó únicamente el respaldo local de BD.")
            else:
                try:
                    drive, cfg = crear_cliente_gdrive_desde_bd(db, transport=gdrive_transport)
                    with drive:
                        hist.fase_actual = "Conectando con Google Drive"
                        db.commit()
                        _, db_folder_id, archivos_folder_id = asegurar_estructura_carpetas_drive(db, cfg, drive)

                        if subir_a_gdrive:
                            hist.fase_actual = "Subiendo respaldo de BD a Google Drive"
                            db.commit()
                            subido_bd = drive.subir_archivo_streaming(
                                destino_bd,
                                nombre_remoto=destino_bd.name,
                                parent_id=db_folder_id,
                                mime_type="application/gzip",
                                cancel_check=_cancel_event.is_set,
                            )
                            hist.subido_gdrive_bd = True
                            hist.gdrive_bd_file_id = str(subido_bd.get("id") or "")
                            db.commit()

                            if not _cancel_event.is_set():
                                try:
                                    podados_drive = aplicar_retencion_gdrive(
                                        drive, db_folder_id, int(cfg.retencion_gdrive or 30)
                                    )
                                    if podados_drive:
                                        notas.append(f"Retención Drive: {podados_drive} snapshot(s) de BD purgado(s).")
                                except ErrorGoogleDrive as exc_ret:
                                    if exc_ret.revocado:
                                        raise
                                    hubo_advertencia = True
                                    notas.append(f"Aviso en retención Drive: {exc_ret}")

                        if (sincronizar_imagenes or sincronizar_firmas_legacy) and not _cancel_event.is_set():
                            subidos, omitidos, errs, _, cancelado_sync = _sincronizar_archivos_incremental(
                                db,
                                hist,
                                drive,
                                archivos_folder_id,
                                incluir_imagenes=sincronizar_imagenes,
                                incluir_firmas_legacy=sincronizar_firmas_legacy,
                            )
                            hist = db.query(HistorialRespaldo).filter(HistorialRespaldo.id == historial_id).first() or hist
                            notas.append(
                                f"Archivos Drive: {subidos} subido(s), {omitidos} sin cambios"
                                + (f", {errs} error(es)." if errs else ".")
                            )
                            if errs > 0:
                                hubo_advertencia = True
                            if cancelado_sync:
                                estado_final = "cancelado"
                                fase_final = "Cancelado durante sincronización de archivos"
                                detalle_final = " ".join(notas) + " (El progreso guardado se reanudará en el próximo respaldo)."
                                hist.estado = estado_final
                                hist.fase_actual = fase_final
                                hist.detalle = detalle_final
                                return
                except ErrorGoogleDrive as exc_drive:
                    if _cancel_event.is_set():
                        estado_final = "cancelado"
                        fase_final = "Cancelado durante operación en Google Drive"
                        detalle_final = " ".join(
                            notas + ["Respaldo cancelado por el administrador."]
                        ).strip()
                        hist = db.query(HistorialRespaldo).filter(HistorialRespaldo.id == historial_id).first() or hist
                        hist.estado = estado_final
                        hist.fase_actual = fase_final
                        hist.detalle = detalle_final
                        return
                    if exc_drive.revocado:
                        cfg.gdrive_conectado = False
                        db.commit()
                    hubo_advertencia = True
                    notas.append(f"Error en Google Drive: {exc_drive}")
                except HTTPException as exc_http:
                    hubo_advertencia = True
                    notas.append(f"Google Drive omitido: {exc_http.detail}")

        hist = db.query(HistorialRespaldo).filter(HistorialRespaldo.id == historial_id).first() or hist
        if _cancel_event.is_set():
            estado_final = "cancelado"
            fase_final = "Cancelado por el administrador"
            detalle_final = " ".join(
                notas + ["Respaldo cancelado por el administrador."]
            ).strip()
        else:
            estado_final = "parcial" if hubo_advertencia else "completado"
            fase_final = "Finalizado con avisos" if hubo_advertencia else "Completado"
            detalle_final = " ".join(notas).strip() or "Respaldo completado correctamente."
        hist.estado = estado_final
        hist.fase_actual = fase_final
        hist.detalle = detalle_final
    except Exception as exc:
        estado_final = "error"
        fase_final = "Error"
        detalle_final = str(exc)[:1000]
        try:
            db.rollback()
            hist = db.query(HistorialRespaldo).filter(HistorialRespaldo.id == historial_id).first()
            if hist:
                hist.estado = estado_final
                hist.fase_actual = fase_final
                hist.detalle = detalle_final
        except Exception:
            pass
    finally:
        duracion = max(0.01, time.monotonic() - inicio_mono)
        fin_ts = utcnow()
        commit_ok = False
        try:
            if estado_final == "no_encontrado":
                commit_ok = True
            else:
                hist = db.query(HistorialRespaldo).filter(HistorialRespaldo.id == historial_id).first()
                if hist:
                    hist.estado = estado_final
                    hist.fase_actual = fase_final
                    if detalle_final is not None:
                        hist.detalle = detalle_final
                    hist.finalizado_en = fin_ts
                    hist.duracion_segundos = duracion
                    db.commit()
                commit_ok = True
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
        finally:
            db.close()

        if not commit_ok:
            db_retry = session_factory()
            try:
                hist_retry = (
                    db_retry.query(HistorialRespaldo)
                    .filter(HistorialRespaldo.id == historial_id)
                    .first()
                )
                if hist_retry:
                    hist_retry.estado = estado_final
                    hist_retry.fase_actual = fase_final
                    if detalle_final is not None:
                        hist_retry.detalle = detalle_final
                    hist_retry.finalizado_en = fin_ts
                    hist_retry.duracion_segundos = duracion
                    db_retry.commit()
            except Exception:
                try:
                    db_retry.rollback()
                except Exception:
                    pass
            finally:
                db_retry.close()

        _liberar_pg_advisory_lock(pg_lock_conn)
        invalidar_cache_almacenamiento()
        with _run_lock:
            if _active_historial_id == historial_id:
                _active_historial_id = None
            _cancel_event.clear()


def iniciar_respaldo(
    db: Session,
    *,
    tipo: str = "manual",
    iniciado_por: str = "admin",
    subir_a_gdrive: Optional[bool] = None,
    sincronizar_imagenes: Optional[bool] = None,
    sincronizar_firmas_legacy: Optional[bool] = None,
    min_free_disk_bytes: int = MIN_FREE_DISK_BYTES,
    gdrive_transport=None,
    ejecutar_en_hilo: bool = True,
) -> dict:
    """Inicia un respaldo en segundo plano garantizando exclusión mutua (single-flight)."""
    global _active_thread, _active_historial_id

    cfg = _leer_o_crear_config(db, crear=True)
    usar_drive = bool(cfg.subir_a_gdrive) if subir_a_gdrive is None else bool(subir_a_gdrive)
    usar_img = bool(cfg.sincronizar_imagenes) if sincronizar_imagenes is None else bool(sincronizar_imagenes)
    usar_leg = bool(cfg.sincronizar_firmas_legacy) if sincronizar_firmas_legacy is None else bool(sincronizar_firmas_legacy)

    engine = db.get_bind()
    pg_lock_conn = None

    with _run_lock:
        if _active_thread and _active_thread.is_alive():
            raise HTTPException(
                status_code=409,
                detail="Ya hay un respaldo en curso. Espera a que termine o cancélalo primero.",
            )
        pg_lock_conn = _adquirir_pg_advisory_lock(engine)
        _cancel_event.clear()

        try:
            hist = HistorialRespaldo(
                tipo=tipo,
                iniciado_por=iniciado_por,
                estado="en_progreso",
                fase_actual="Iniciando respaldo...",
                iniciado_en=utcnow(),
                incluye_bd=True,
                incluye_imagenes=usar_img,
                incluye_firmas_legacy=usar_leg,
            )
            db.add(hist)
            db.commit()
            db.refresh(hist)
            historial_id = hist.id
            _active_historial_id = historial_id
        except Exception:
            _liberar_pg_advisory_lock(pg_lock_conn)
            raise

        session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

        if ejecutar_en_hilo:
            hilo = threading.Thread(
                target=_ejecutar_trabajo_respaldo,
                args=(historial_id, session_factory),
                kwargs={
                    "subir_a_gdrive": usar_drive,
                    "sincronizar_imagenes": usar_img,
                    "sincronizar_firmas_legacy": usar_leg,
                    "min_free_disk_bytes": min_free_disk_bytes,
                    "gdrive_transport": gdrive_transport,
                    "pg_lock_conn": pg_lock_conn,
                },
                daemon=True,
                name=f"dafang-backup-{historial_id}",
            )
            _active_thread = hilo
            hilo.start()

    if not ejecutar_en_hilo:
        _ejecutar_trabajo_respaldo(
            historial_id,
            session_factory,
            subir_a_gdrive=usar_drive,
            sincronizar_imagenes=usar_img,
            sincronizar_firmas_legacy=usar_leg,
            min_free_disk_bytes=min_free_disk_bytes,
            gdrive_transport=gdrive_transport,
            pg_lock_conn=pg_lock_conn,
        )
        db.expire_all()
        hist = db.query(HistorialRespaldo).filter(HistorialRespaldo.id == historial_id).first()

    return serializar_historial_item(hist)


def recuperar_respaldos_interrumpidos(db: Session) -> int:
    """Marca respaldos que quedaron 'en_progreso' tras un reinicio abrupto del servidor."""
    huerfanos = (
        db.query(HistorialRespaldo)
        .filter(HistorialRespaldo.estado == "en_progreso")
        .all()
    )
    ahora = utcnow()
    for item in huerfanos:
        item.estado = "interrumpido"
        item.fase_actual = "Interrumpido por reinicio del servidor"
        item.finalizado_en = ahora
        if not item.detalle:
            item.detalle = (
                "El servicio se reinició mientras este respaldo estaba en curso. "
                "El progreso de archivos ya subidos a Google Drive se conserva."
            )
    if huerfanos:
        db.commit()
    return len(huerfanos)


def evaluar_y_disparar_programacion(
    db: Session,
    ahora: Optional[datetime] = None,
    gdrive_transport=None,
    ejecutar_en_hilo: bool = True,
) -> Optional[dict]:
    """Evalúa si corresponde ejecutar un respaldo programado en el instante ``ahora``."""
    cfg = _leer_o_crear_config(db, crear=False)
    if not cfg or not cfg.programacion_habilitada:
        return None

    ahora_local = _asegurar_ahora_local_con_zona(ahora)
    ahora_utc_naive = ahora_local.astimezone(timezone.utc).replace(tzinfo=None)
    hoy_str = ahora_local.date().isoformat()
    dias = _parsear_dias_crudo(cfg.dias_semana, estricto=False)
    if not dias:
        return None

    proxima = cfg.proxima_ejecucion_utc
    if proxima is None:
        cfg.proxima_ejecucion_utc = calcular_proxima_ejecucion_utc(dias, cfg.hora_programada, ahora=ahora_local)
        db.commit()
        return None

    if ahora_utc_naive < proxima:
        return None

    if cfg.ultima_fecha_programada == hoy_str:
        cfg.proxima_ejecucion_utc = calcular_proxima_ejecucion_utc(
            dias,
            cfg.hora_programada,
            ahora=ahora_local + timedelta(minutes=1),
        )
        db.commit()
        return None

    with _run_lock:
        if _active_thread and _active_thread.is_alive():
            return None

    try:
        res = iniciar_respaldo(
            db,
            tipo="automatico",
            iniciado_por="programador",
            gdrive_transport=gdrive_transport,
            ejecutar_en_hilo=ejecutar_en_hilo,
        )
    except HTTPException:
        return None

    cfg_act = _leer_o_crear_config(db, crear=False)
    if cfg_act:
        cfg_act.ultima_fecha_programada = hoy_str
        cfg_act.proxima_ejecucion_utc = calcular_proxima_ejecucion_utc(
            dias,
            cfg_act.hora_programada,
            ahora=ahora_local + timedelta(minutes=1),
        )
        db.commit()

    return res


def _tick_scheduler_respaldos() -> None:
    """Ejecuta una iteración del scheduler en hilo worker para no bloquear el event loop."""
    db = SessionLocal()
    try:
        evaluar_y_disparar_programacion(db)
    finally:
        db.close()


async def bucle_scheduler_respaldos(intervalo_segundos: float = 30.0) -> None:
    """Tarea asyncio liviana que revisa periódicamente si toca lanzar un respaldo automático."""
    while True:
        try:
            await asyncio.sleep(intervalo_segundos)
            await asyncio.to_thread(_tick_scheduler_respaldos)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"AVISO: error en scheduler de respaldos: {exc}", file=sys.stderr)
