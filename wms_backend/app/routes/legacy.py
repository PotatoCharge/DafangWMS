from typing import Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Usuario
from app.pagination import normalizar_limit
from app.routes.despachos import exportar_firmas_jefe_global
from app.security import get_current_user, obtener_permisos_usuario, requerir_permiso
from app.security_tenant import es_usuario_tenant, obtener_codigos_tenant, requerir_no_tenant
from app.services.legacy_db import (
    guardar_firma_legacy,
    listar_facturas_legacy,
    migrar_sqlite_a_bd_principal,
    obtener_filtros_legacy,
    obtener_panel_legacy,
    obtener_resumen_legacy,
)
from app.utils import MAX_UPLOAD_IMAGE_BYTES, leer_upload_con_limite

router = APIRouter(
    prefix="/api/legacy",
    tags=["Legacy / Histórico"],
    dependencies=[Depends(requerir_permiso("mod_legacy"))],
)


def _codigos_tenant_opcional(current_user: Usuario):
    if es_usuario_tenant(current_user):
        return obtener_codigos_tenant(current_user)
    return None


@router.get("/resumen")
def resumen_legacy(
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    codigos = _codigos_tenant_opcional(current_user)
    return obtener_resumen_legacy(db=db, codigos_tenant=codigos)


@router.get("/filtros")
def filtros_legacy(
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    codigos = _codigos_tenant_opcional(current_user)
    return obtener_filtros_legacy(db=db, codigos_tenant=codigos)


@router.get("/panel")
def panel_legacy(
    q: Optional[str] = Query(None, description="Buscar por N° factura, cliente, contenedor o fecha"),
    cliente: Optional[str] = Query(None, description="Filtrar por código de cliente"),
    container: Optional[str] = Query(None, description="Filtrar por número de contenedor"),
    fecha_despacho: Optional[str] = Query(None, description="Filtrar por fecha de despacho (YYYY-MM-DD)"),
    estado_firma: Optional[str] = Query(None, description="con_firma | sin_firma"),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=0),
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    """Resumen, filtros y página de facturas en una sola llamada."""
    codigos = _codigos_tenant_opcional(current_user)
    ver_firmas = bool(obtener_permisos_usuario(current_user).get("ver_firmas", False))
    eff_limit = normalizar_limit(limit) if limit > 0 else 50
    return obtener_panel_legacy(
        db=db,
        q=q,
        cliente=cliente,
        container=container,
        fecha_despacho=fecha_despacho,
        estado_firma=estado_firma,
        offset=offset,
        limit=eff_limit,
        codigos_tenant=codigos,
        ver_firmas=ver_firmas,
    )


@router.get("/facturas")
def obtener_facturas_legacy(
    q: Optional[str] = Query(None, description="Buscar por N° factura, cliente, contenedor o fecha"),
    cliente: Optional[str] = Query(None, description="Filtrar por código de cliente"),
    container: Optional[str] = Query(None, description="Filtrar por número de contenedor"),
    fecha_despacho: Optional[str] = Query(None, description="Filtrar por fecha de despacho (YYYY-MM-DD)"),
    estado_firma: Optional[str] = Query(None, description="con_firma | sin_firma"),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=0),
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    codigos = _codigos_tenant_opcional(current_user)
    ver_firmas = bool(obtener_permisos_usuario(current_user).get("ver_firmas", False))
    eff_limit = normalizar_limit(limit) if limit > 0 else 50
    return listar_facturas_legacy(
        db=db,
        q=q,
        cliente=cliente,
        container=container,
        fecha_despacho=fecha_despacho,
        estado_firma=estado_firma,
        offset=offset,
        limit=eff_limit,
        codigos_tenant=codigos,
        ver_firmas=ver_firmas,
    )


@router.post(
    "/facturas/{factura_id}/firma",
    dependencies=[Depends(requerir_permiso("editar", "crear")), Depends(requerir_no_tenant)],
)
async def subir_firma_factura_legacy(
    factura_id: int,
    foto: UploadFile = File(...),
    despacho_id: Optional[int] = Form(None),
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    codigos = _codigos_tenant_opcional(current_user)
    ver_firmas = bool(obtener_permisos_usuario(current_user).get("ver_firmas", False))
    contenido = await leer_upload_con_limite(foto, MAX_UPLOAD_IMAGE_BYTES, "La imagen de firma")
    try:
        actualizada = guardar_firma_legacy(
            db=db,
            factura_id=factura_id,
            file_bytes=contenido,
            despacho_id=despacho_id,
            codigos_tenant=codigos,
            ver_firmas=ver_firmas,
        )
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    return {
        "mensaje": "Firma guardada correctamente en la base de datos y en Facturas_Firmadas.",
        "factura": actualizada,
    }


@router.post(
    "/sincronizar-sqlite",
    dependencies=[Depends(requerir_permiso("editar", "crear")), Depends(requerir_no_tenant)],
)
def sincronizar_sqlite_legacy(
    forzar: bool = Query(True, description="Actualizar/sincronizar todos los registros desde gestor_despachos.db"),
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    if es_usuario_tenant(current_user):
        raise HTTPException(status_code=403, detail="Solo administradores u operadores globales pueden sincronizar la base de datos.")
    return migrar_sqlite_a_bd_principal(db=db, forzar=forzar)


@router.get(
    "/excel-firmas-global",
    dependencies=[Depends(requerir_permiso("ver_firmas"))],
)
def descargar_excel_firmas_global_desde_legacy(
    request: Request,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    permisos = obtener_permisos_usuario(current_user)
    return exportar_firmas_jefe_global(
        request=request,
        db=db,
        current_user=current_user,
        incluir_vivos=bool(permisos.get("mod_despachos", False)),
        incluir_legacy=True,
    )
