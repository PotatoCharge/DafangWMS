"""Rutas administrativas para configuración, ejecución, descarga e integración Google Drive de Respaldos.

Acceso estrictamente restringido a usuarios con rol ``admin`` mediante ``requerir_rol_admin``.
"""

from __future__ import annotations

import os
import urllib.parse
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import HistorialRespaldo, Usuario
from app.rutas_seguras import RutaNoPermitida, ruta_bajo
from app.security import requerir_rol_admin
from app.services.gdrive_client import (
    ErrorGoogleDrive,
    construir_url_autorizacion,
    intercambiar_codigo_oauth,
)
from app.services.respaldo_crypto import consumir_oauth_state, generar_oauth_state
from app.services.respaldo_manager import (
    completar_conexion_gdrive,
    crear_cliente_gdrive_desde_bd,
    desconectar_gdrive,
    es_archivo_respaldo_gestionado,
    guardar_config_respaldos,
    guardar_credenciales_gdrive,
    iniciar_respaldo,
    invalidar_cache_almacenamiento,
    obtener_credenciales_oauth_descifradas,
    obtener_cuota_gdrive_cache,
    obtener_dir_respaldos,
    obtener_estado_almacenamiento,
    obtener_estado_ejecucion,
    probar_conexion_gdrive,
    reiniciar_indice_sincronizacion,
    serializar_config,
    serializar_historial_item,
    solicitar_cancelacion,
)

router = APIRouter(prefix="/api/respaldos", tags=["Respaldos y Google Drive"])


class ConfigRespaldosUpdate(BaseModel):
    programacion_habilitada: bool = False
    dias_semana: List[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4, 5, 6])
    hora_programada: str = "03:00"
    subir_a_gdrive: bool = True
    sincronizar_imagenes: bool = True
    sincronizar_firmas_legacy: bool = False
    retencion_local: int = 14
    retencion_gdrive: int = 30


class GDriveCredencialesUpdate(BaseModel):
    client_id: str
    client_secret: Optional[str] = None
    gdrive_folder_name: Optional[str] = "DafangWMS_Backups"


class OAuthIniciarRequest(BaseModel):
    origin: Optional[str] = None


class EjecutarRespaldoRequest(BaseModel):
    subir_a_gdrive: Optional[bool] = None
    sincronizar_imagenes: Optional[bool] = None
    sincronizar_firmas_legacy: Optional[bool] = None


def _origenes_permitidos_lista() -> list[str]:
    origenes: list[str] = []
    pub = (os.getenv("PUBLIC_BASE_URL") or "").strip().rstrip("/")
    if pub:
        origenes.append(pub)
    cors_env = os.getenv("CORS_ORIGINS", "https://dafang.felgve.com")
    for o in cors_env.split(","):
        limpio = o.strip().rstrip("/")
        if limpio and limpio not in origenes:
            origenes.append(limpio)
    if not origenes:
        origenes.append("https://dafang.felgve.com")
    return origenes


def _origenes_permitidos() -> set[str]:
    return set(_origenes_permitidos_lista())


def _resolver_redirect_uri(request: Request, origin_solicitado: Optional[str] = None) -> str:
    """Calcula el Redirect URI autorizado respetando PUBLIC_BASE_URL y la lista blanca de orígenes."""
    permitidos_lista = _origenes_permitidos_lista()
    permitidos = set(permitidos_lista)

    if origin_solicitado:
        limpio = origin_solicitado.strip().rstrip("/")
        if limpio in permitidos:
            return f"{limpio}/api/respaldos/gdrive/oauth/callback"

    pub = (os.getenv("PUBLIC_BASE_URL") or "").strip().rstrip("/")
    if pub:
        return f"{pub}/api/respaldos/gdrive/oauth/callback"

    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip().lower()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc).split(",")[0].strip()
    if proto in ("http", "https") and host:
        candidato = f"{proto}://{host}".rstrip("/")
        if candidato in permitidos:
            return f"{candidato}/api/respaldos/gdrive/oauth/callback"

    return f"{permitidos_lista[0]}/api/respaldos/gdrive/oauth/callback"


def _url_retorno_frontend(redirect_uri: str, params: dict) -> str:
    parsed = urllib.parse.urlparse(redirect_uri)
    origen = (
        f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
        if parsed.scheme in ("http", "https") and parsed.netloc
        else ""
    )
    base = f"{origen}/respaldos" if origen and origen in _origenes_permitidos() else "/respaldos"
    query = urllib.parse.urlencode(params)
    return f"{base}?{query}" if query else base


@router.get("/resumen")
def obtener_resumen_respaldos(
    request: Request,
    forzar_escaneo: bool = Query(False),
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    cfg = serializar_config(db)
    estado = obtener_estado_ejecucion(db)
    almacenamiento = obtener_estado_almacenamiento(db, forzar=forzar_escaneo)
    ultimo = (
        db.query(HistorialRespaldo)
        .order_by(HistorialRespaldo.id.desc())
        .first()
    )
    return {
        "config": cfg,
        "estado_ejecucion": estado,
        "almacenamiento": almacenamiento,
        "ultimo_respaldo": serializar_historial_item(ultimo) if ultimo else None,
        "gdrive_cuota": obtener_cuota_gdrive_cache() if cfg.get("gdrive_conectado") else None,
        "redirect_uri_sugerido": _resolver_redirect_uri(request),
    }


@router.get("/estado")
def obtener_estado_actual_respaldos(
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    return obtener_estado_ejecucion(db)


@router.put("/config")
def actualizar_config_respaldos(
    datos: ConfigRespaldosUpdate,
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    return guardar_config_respaldos(
        db,
        programacion_habilitada=datos.programacion_habilitada,
        dias_semana=datos.dias_semana,
        hora_programada=datos.hora_programada,
        subir_a_gdrive=datos.subir_a_gdrive,
        sincronizar_imagenes=datos.sincronizar_imagenes,
        sincronizar_firmas_legacy=datos.sincronizar_firmas_legacy,
        retencion_local=datos.retencion_local,
        retencion_gdrive=datos.retencion_gdrive,
    )


@router.put("/gdrive/credenciales")
def actualizar_credenciales_gdrive(
    datos: GDriveCredencialesUpdate,
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    return guardar_credenciales_gdrive(
        db,
        client_id=datos.client_id,
        client_secret=datos.client_secret,
        folder_name=datos.gdrive_folder_name,
    )


@router.post("/gdrive/oauth/iniciar")
def iniciar_oauth_gdrive(
    request: Request,
    datos: Optional[OAuthIniciarRequest] = None,
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    client_id, _, _, _ = obtener_credenciales_oauth_descifradas(db)
    redirect_uri = _resolver_redirect_uri(request, origin_solicitado=datos.origin if datos else None)
    state = generar_oauth_state(current_admin.id, redirect_uri)
    auth_url = construir_url_autorizacion(client_id, redirect_uri, state)
    return {
        "auth_url": auth_url,
        "redirect_uri": redirect_uri,
    }


@router.get("/gdrive/oauth/callback", name="gdrive_oauth_callback")
def callback_oauth_gdrive(
    request: Request,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    fallback_redirect = _resolver_redirect_uri(request)

    if error:
        return RedirectResponse(
            url=_url_retorno_frontend(
                fallback_redirect,
                {"gdrive": "error", "detalle": f"Autorización cancelada o rechazada por Google ({error})."},
            ),
            status_code=302,
        )

    if not code or not state:
        return RedirectResponse(
            url=_url_retorno_frontend(
                fallback_redirect,
                {"gdrive": "error", "detalle": "Faltan parámetros de autorización (code/state)."},
            ),
            status_code=302,
        )

    try:
        redirect_uri = consumir_oauth_state(state, current_admin.id)
    except ValueError as exc:
        return RedirectResponse(
            url=_url_retorno_frontend(fallback_redirect, {"gdrive": "error", "detalle": str(exc)}),
            status_code=302,
        )

    try:
        client_id, client_secret, _, _ = obtener_credenciales_oauth_descifradas(db)
        tokens = intercambiar_codigo_oauth(client_id, client_secret, code, redirect_uri)
        completar_conexion_gdrive(
            db,
            refresh_token=tokens.get("refresh_token"),
            access_token=tokens["access_token"],
            expires_in=int(tokens.get("expires_in") or 3600),
        )
    except (ErrorGoogleDrive, HTTPException) as exc:
        detalle = exc.detail if isinstance(exc, HTTPException) else str(exc)
        return RedirectResponse(
            url=_url_retorno_frontend(redirect_uri, {"gdrive": "error", "detalle": str(detalle)[:260]}),
            status_code=302,
        )

    return RedirectResponse(
        url=_url_retorno_frontend(redirect_uri, {"gdrive": "conectado"}),
        status_code=302,
    )


@router.post("/gdrive/probar")
def probar_gdrive(
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    return probar_conexion_gdrive(db)


@router.post("/gdrive/desconectar")
def desconectar_cuenta_gdrive(
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    return {
        "mensaje": "Cuenta de Google Drive desconectada.",
        "config": desconectar_gdrive(db),
    }


@router.post("/sync/reiniciar-indice")
def reiniciar_indice_sync(
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    res = reiniciar_indice_sincronizacion(db)
    return {
        "mensaje": "Índice de sincronización incremental reiniciado. El próximo respaldo verificará y volverá a subir los archivos.",
        **res,
    }


@router.post("/ejecutar")
def ejecutar_respaldo_manual(
    datos: Optional[EjecutarRespaldoRequest] = None,
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    return iniciar_respaldo(
        db,
        tipo="manual",
        iniciado_por=current_admin.username,
        subir_a_gdrive=datos.subir_a_gdrive if datos else None,
        sincronizar_imagenes=datos.sincronizar_imagenes if datos else None,
        sincronizar_firmas_legacy=datos.sincronizar_firmas_legacy if datos else None,
    )


@router.post("/cancelar")
def cancelar_respaldo_en_curso(
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    return solicitar_cancelacion()


@router.get("/historial")
def listar_historial_respaldos(
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    total = int(db.query(HistorialRespaldo).count() or 0)
    filas = (
        db.query(HistorialRespaldo)
        .order_by(HistorialRespaldo.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    bdir = obtener_dir_respaldos()
    return {
        "items": [serializar_historial_item(f, backup_dir=bdir) for f in filas],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/historial/{respaldo_id}/descargar")
def descargar_respaldo_bd(
    respaldo_id: int,
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    item = db.query(HistorialRespaldo).filter(HistorialRespaldo.id == respaldo_id).first()
    if not item or not item.archivo_local:
        raise HTTPException(status_code=404, detail="Respaldo no encontrado.")

    if not es_archivo_respaldo_gestionado(item.archivo_local):
        raise HTTPException(status_code=400, detail="Nombre de archivo de respaldo inválido.")

    bdir = obtener_dir_respaldos()
    try:
        ruta = ruta_bajo(bdir, item.archivo_local)
    except RutaNoPermitida as exc:
        raise HTTPException(status_code=400, detail="Ruta de archivo no permitida.") from exc

    if not ruta.is_file():
        raise HTTPException(
            status_code=404,
            detail="El archivo local ya fue purgado por retención o eliminado del servidor.",
        )

    return FileResponse(
        path=ruta,
        filename=ruta.name,
        media_type="application/gzip",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/historial/{respaldo_id}")
def eliminar_respaldo_historial(
    respaldo_id: int,
    eliminar_en_drive: bool = Query(False),
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    item = db.query(HistorialRespaldo).filter(HistorialRespaldo.id == respaldo_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Respaldo no encontrado.")
    if item.estado == "en_progreso":
        raise HTTPException(status_code=409, detail="No puedes eliminar un respaldo mientras está en curso.")

    bdir = obtener_dir_respaldos()
    archivo_borrado = False
    if item.archivo_local and es_archivo_respaldo_gestionado(item.archivo_local):
        try:
            ruta = ruta_bajo(bdir, item.archivo_local)
            if ruta.is_file():
                ruta.unlink()
                archivo_borrado = True
        except (RutaNoPermitida, OSError):
            pass

    drive_borrado = False
    aviso_drive = None
    if eliminar_en_drive and item.gdrive_bd_file_id:
        try:
            drive, _ = crear_cliente_gdrive_desde_bd(db)
            with drive:
                drive.eliminar_archivo(item.gdrive_bd_file_id)
                drive_borrado = True
        except (ErrorGoogleDrive, HTTPException) as exc:
            aviso_drive = exc.detail if isinstance(exc, HTTPException) else str(exc)

    db.delete(item)
    db.commit()
    invalidar_cache_almacenamiento()

    return {
        "mensaje": "Registro de respaldo eliminado.",
        "archivo_local_eliminado": archivo_borrado,
        "archivo_drive_eliminado": drive_borrado,
        "aviso_drive": aviso_drive,
    }
