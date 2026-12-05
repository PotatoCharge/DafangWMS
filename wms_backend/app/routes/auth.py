import hmac
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, Dict, List, Literal
from urllib.parse import quote, unquote
import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, status, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.security import OAuth2PasswordRequestForm
from fastapi import Header
from slowapi import Limiter
from slowapi.util import get_remote_address
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload, selectinload

limiter = Limiter(key_func=get_remote_address)

from app.database import get_db
from app.models import Usuario, FacturaInventario, Cliente, DetalleDespacho, DespachoCamion
from app.services.horario_acceso import (
    evaluar_acceso_usuario,
    guardar_bloqueo_total,
    guardar_config_horario,
    obtener_config_horario,
    verificar_horario_acceso,
)
from app.services.legacy_db import (
    obtener_firmas_visor_legacy,
    variantes_numero_factura,
)
from app.utils import formatear_hora_12h
from app.auth_cookies import (
    ACCESS_COOKIE,
    CSRF_COOKIE,
    REFRESH_COOKIE,
    REFRESH_TOKEN_TTL_SECONDS,
    clear_session_cookies,
    nuevo_csrf_token,
    set_access_cookie,
    set_csrf_cookie,
    set_refresh_cookie,
    set_session_cookies,
)
from app.security import (
    SECRET_KEY,
    ALGORITHM,
    TIPOS_ROL_VALIDOS,
    verify_password,
    get_password_hash,
    create_access_token,
    create_refresh_token,
    get_current_user,
    get_current_user_o_visor,
    requerir_admin,
    requerir_rol_admin,
    obtener_permisos_usuario,
    sanear_permisos_por_rol,
    obtener_token_version,
    incrementar_token_version,
)

router = APIRouter(prefix="/api/auth", tags=["Autenticación y Usuarios"])

VISOR_TIMEOUT_MINUTES = 5  # Debe coincidir con los textos del visor ("5 min")
VISOR_TEMPLATE = Path(__file__).resolve().parents[2] / "templates" / "visor_firmas.html"


class UsuarioCreate(BaseModel):
    username: str
    password: str
    rol: Literal["admin", "visor", "cliente"] = "visor"
    codigo_cliente_asignado: Optional[str] = None
    puede_ver_firmas: bool = False
    permisos: Optional[Dict[str, bool]] = None
    activo: bool = True
    exceptuar_horario: bool = False


class UsuarioUpdate(BaseModel):
    username: str
    password: Optional[str] = None
    rol: Literal["admin", "visor", "cliente"]
    codigo_cliente_asignado: Optional[str] = None
    puede_ver_firmas: bool = False
    permisos: Optional[Dict[str, bool]] = None
    activo: bool = True
    exceptuar_horario: bool = False


class HorarioVisoresUpdate(BaseModel):
    habilitado: bool = False
    bloqueo_total: Optional[bool] = None
    hora_inicio: str = "08:00"
    hora_fin: str = "18:00"
    dias_semana: List[int] = [0, 1, 2, 3, 4]


class BloqueoTotalVisoresUpdate(BaseModel):
    bloqueo_total: bool

def crear_token_temporal_visor(user: Usuario, minutos: int = VISOR_TIMEOUT_MINUTES) -> str:
    """Genera un JWT temporal de 5 minutos exclusivo del visor de firmas (type='visor')."""
    permiso_firmas = obtener_permisos_usuario(user).get("ver_firmas", False)
    payload = {
        "sub": user.username,
        "type": "visor",
        "tv": obtener_token_version(user),
        "rol": user.rol,
        "codigo_cliente": user.codigo_cliente_asignado,
        "puede_ver_firmas": permiso_firmas,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=minutos),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


@router.post("/login")
@limiter.limit("5/minute")
def login(
    request: Request,
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    user = db.query(Usuario).filter(Usuario.username == form_data.username.strip()).first()

    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario o contraseña incorrectos",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.activo:
        raise HTTPException(status_code=400, detail="Este usuario ha sido desactivado por el administrador.")

    horario_info = verificar_horario_acceso(user, db)

    permisos_dict = obtener_permisos_usuario(user)
    permiso_firmas = permisos_dict.get("ver_firmas", False)
    tv = obtener_token_version(user)

    access_token = create_access_token(data={
        "sub": user.username,
        "tv": tv,
        "rol": user.rol,
        "codigo_cliente": user.codigo_cliente_asignado,
        "puede_ver_firmas": permiso_firmas,
    })
    refresh_token = create_refresh_token(data={"sub": user.username, "tv": tv})
    csrf_token = nuevo_csrf_token()

    # El refresh token queda solo en cookie HttpOnly; no se devuelve en el body.
    set_session_cookies(response, access_token, refresh_token, csrf_token)
    response.headers["Cache-Control"] = "no-store"

    return {
        "access_token": access_token,
        "visor_token": crear_token_temporal_visor(user, VISOR_TIMEOUT_MINUTES),
        "csrf_token": csrf_token,
        "token_type": "bearer",
        "rol": user.rol,
        "username": user.username,
        "codigo_cliente_asignado": user.codigo_cliente_asignado,
        "puede_ver_firmas": permiso_firmas,
        "permisos": permisos_dict,
        "horario_acceso": horario_info,
    }


class RefreshTokenRequest(BaseModel):
    refresh_token: str


@router.post("/refresh")
@limiter.limit("30/minute")
def refrescar_access_token(
    request: Request,
    response: Response,
    datos: Optional[RefreshTokenRequest] = None,
    db: Session = Depends(get_db),
):
    token_refresh = request.cookies.get(REFRESH_COOKIE)
    if not token_refresh and datos and datos.refresh_token:
        token_refresh = datos.refresh_token.strip()
    if not token_refresh:
        raise HTTPException(status_code=401, detail="Token de refresco inválido.")

    try:
        payload = jwt.decode(token_refresh, SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get("type") != "refresh":
            raise HTTPException(status_code=401, detail="Token de refresco inválido.")
        username = payload.get("sub")
        if not username:
            raise HTTPException(status_code=401, detail="Token de refresco inválido.")
        token_tv = int(payload.get("tv", 0))
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="La sesión ha expirado. Inicia sesión nuevamente.")
    except (jwt.InvalidTokenError, TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Token de refresco inválido.")

    # Los tokens anteriores al cambio de ventana no traen iat o tienen una
    # vida útil mayor que la vigente. Se rechazan para que la sesión no pueda
    # prolongarse más allá de la ventana de inactividad actual.
    emitido = payload.get("iat")
    expira = payload.get("exp")
    if not emitido or not expira:
        raise HTTPException(status_code=401, detail="La sesión ha expirado. Inicia sesión nuevamente.")
    if float(expira) - float(emitido) > REFRESH_TOKEN_TTL_SECONDS:
        raise HTTPException(status_code=401, detail="La sesión ha expirado. Inicia sesión nuevamente.")

    user = db.query(Usuario).filter(Usuario.username == username).first()
    if not user or not user.activo:
        raise HTTPException(status_code=401, detail="Usuario inactivo o no encontrado.")
    if token_tv != obtener_token_version(user):
        raise HTTPException(status_code=401, detail="La sesión fue revocada. Inicia sesión nuevamente.")

    horario_info = verificar_horario_acceso(user, db)

    permisos_dict = obtener_permisos_usuario(user)
    permiso_firmas = permisos_dict.get("ver_firmas", False)
    tv = obtener_token_version(user)
    nuevo_access_token = create_access_token(data={
        "sub": user.username,
        "tv": tv,
        "rol": user.rol,
        "codigo_cliente": user.codigo_cliente_asignado,
        "puede_ver_firmas": permiso_firmas,
    })
    # Rotación deslizante: cada renovación emite un refresh nuevo y reinicia
    # la ventana de inactividad de una hora.
    nuevo_refresh_token = create_refresh_token(data={"sub": user.username, "tv": tv})

    csrf_token = request.cookies.get(CSRF_COOKIE) or nuevo_csrf_token()
    set_access_cookie(response, nuevo_access_token)
    set_refresh_cookie(response, nuevo_refresh_token)
    set_csrf_cookie(response, csrf_token)
    response.headers["Cache-Control"] = "no-store"

    return {
        "access_token": nuevo_access_token,
        "token_type": "bearer",
        "permisos": permisos_dict,
        "csrf_token": csrf_token,
        "horario_acceso": horario_info,
    }


@router.get("/me")
def obtener_sesion_actual(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    """Datos de la sesión actual para reconstruir el estado del frontend tras recargar."""
    permisos_dict = obtener_permisos_usuario(current_user)
    csrf_token = request.cookies.get(CSRF_COOKIE)
    if not csrf_token:
        csrf_token = nuevo_csrf_token()
        set_csrf_cookie(response, csrf_token)
    response.headers["Cache-Control"] = "no-store"

    return {
        "username": current_user.username,
        "rol": current_user.rol,
        "codigo_cliente_asignado": current_user.codigo_cliente_asignado,
        "puede_ver_firmas": permisos_dict.get("ver_firmas", False),
        "permisos": permisos_dict,
        "csrf_token": csrf_token,
        "horario_acceso": evaluar_acceso_usuario(current_user, db),
    }


@router.post("/logout")
def cerrar_sesion(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    auth_header = (request.headers.get("authorization") or "").strip()
    token_bearer = (
        auth_header[7:].strip()
        if auth_header.lower().startswith("bearer ") and auth_header[7:].strip()
        else None
    )
    for candidato in (
        token_bearer,
        request.cookies.get(ACCESS_COOKIE),
        request.cookies.get(REFRESH_COOKIE),
    ):
        if not candidato:
            continue
        try:
            payload = jwt.decode(
                candidato,
                SECRET_KEY,
                algorithms=[ALGORITHM],
                options={"verify_exp": False},
            )
            username = payload.get("sub")
            if username:
                usuario = db.query(Usuario).filter(Usuario.username == username).first()
                if usuario:
                    incrementar_token_version(usuario)
                    db.commit()
                break
        except jwt.InvalidTokenError:
            continue

    clear_session_cookies(response)
    response.headers["Cache-Control"] = "no-store"
    return {"mensaje": "Sesión cerrada."}


@router.post("/renovar-token-visor")
@limiter.limit("30/minute")
def renovar_token_visor(
    request: Request,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user_o_visor),
):
    """Renueva por otros 5 minutos el token del visor cuando se detecta actividad del usuario."""
    if not current_user.activo:
        raise HTTPException(status_code=403, detail="Usuario desactivado.")
    tiene_permiso_firmas = obtener_permisos_usuario(current_user).get("ver_firmas", False)
    if not tiene_permiso_firmas:
        raise HTTPException(status_code=403, detail="Sin permiso para ver firmas.")
    return {
        "visor_token": crear_token_temporal_visor(current_user, VISOR_TIMEOUT_MINUTES),
        "timeout_seconds": VISOR_TIMEOUT_MINUTES * 60,
        "horario_acceso": evaluar_acceso_usuario(current_user, db),
    }


# ==========================================
# ENDPOINT PROTEGIDO: OBTENER TODAS LAS FIRMAS DE UNA FACTURA
# ==========================================
@router.get("/firmas-factura")
def obtener_firmas_factura(
    factura: str = Query(..., description="Número de la factura"),
    cliente: Optional[str] = Query(None, description="Código del cliente"),
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user_o_visor),
):
    if not current_user.activo:
        raise HTTPException(status_code=403, detail="Tu usuario está desactivado.")

    tiene_permiso_firmas = obtener_permisos_usuario(current_user).get("ver_firmas", False)
    if not tiene_permiso_firmas:
        raise HTTPException(
            status_code=403,
            detail="Acceso denegado: Tu cuenta no tiene permiso para visualizar fotos de guías firmadas.",
        )

    variantes_fac = [v.upper() for v in variantes_numero_factura(factura)]
    if not variantes_fac:
        raise HTTPException(status_code=400, detail="Número de factura inválido.")

    num_fac_norm = func.upper(func.trim(FacturaInventario.numero_factura))
    query = db.query(FacturaInventario).filter(
        (num_fac_norm.in_(variantes_fac))
        | (func.ltrim(num_fac_norm, "0").in_(variantes_fac))
    )

    lista_codigos = None
    if current_user.rol == "cliente" or current_user.codigo_cliente_asignado:
        cod_asignado = (current_user.codigo_cliente_asignado or "").strip()
        if not cod_asignado:
            raise HTTPException(status_code=403, detail="No tienes un código de cliente asignado.")

        lista_codigos = [c.strip() for c in cod_asignado.split(",") if c.strip()]
        codigos_up = [c.upper() for c in lista_codigos]

        if cliente and cliente.strip() and cliente.strip() != "S/N":
            if cliente.strip().upper() not in codigos_up:
                raise HTTPException(
                    status_code=403,
                    detail="Acceso denegado: Esta guía no pertenece a tus clientes asignados."
                )
            query = query.join(Cliente).filter(
                func.upper(func.trim(Cliente.codigo_cliente)) == cliente.strip().upper()
            )
        else:
            query = query.join(Cliente).filter(
                func.upper(func.trim(Cliente.codigo_cliente)).in_(codigos_up)
            )
    else:
        if cliente and cliente.strip() and cliente.strip() != "S/N":
            query = query.join(Cliente).filter(
                func.upper(func.trim(Cliente.codigo_cliente)) == cliente.strip().upper()
            )

    facturas_db = (
        query.options(
            joinedload(FacturaInventario.contenedor),
            joinedload(FacturaInventario.cliente),
            selectinload(FacturaInventario.detalles_despacho)
            .joinedload(DetalleDespacho.despacho)
            .joinedload(DespachoCamion.chofer),
        )
        .order_by(FacturaInventario.id.asc())
        .all()
    )
    datos_legacy = obtener_firmas_visor_legacy(
        db=db,
        factura=factura.strip(),
        cliente=cliente,
        codigos_tenant=lista_codigos,
    )

    if not facturas_db and not datos_legacy:
        raise HTTPException(status_code=404, detail=f"No se encontró la factura {factura}.")

    firmas = []
    rutas_vistas = set()

    for fac in facturas_db:
        cont_num = fac.contenedor.numero_interno if fac.contenedor else "S/N"
        cli_nom = fac.cliente.nombre if fac.cliente else "Desconocido"

        for det in fac.detalles_despacho:
            if det.foto_firma_url:
                ruta_norm = str(det.foto_firma_url).strip().replace("\\", "/").lstrip("/")
                if ruta_norm.lower().startswith("archivos/"):
                    ruta_norm = ruta_norm[len("archivos/"):].lstrip("/")
                if not ruta_norm or ruta_norm in rutas_vistas:
                    continue
                rutas_vistas.add(ruta_norm)
                desp = det.despacho
                responsable = (
                    "Retiro Personal (Cliente)"
                    if (desp and desp.retiro_cliente)
                    else (desp.chofer.nombre if (desp and desp.chofer) else "N/A")
                )
                firmas.append({
                    "contenedor": cont_num,
                    "codigo_despacho": desp.codigo_despacho if desp else "S/N",
                    "fecha": desp.fecha.strftime("%Y-%m-%d") if (desp and desp.fecha) else "N/A",
                    "hora": formatear_hora_12h(desp.hora) if desp else "",
                    "responsable": responsable,
                    "cajas_enviadas": det.cajas_enviadas,
                    "url_firma": f"/archivos/{quote(ruta_norm, safe='/')}",
                })

        if fac.foto_guia_firmada_url:
            ruta_norm = str(fac.foto_guia_firmada_url).strip().replace("\\", "/").lstrip("/")
            if ruta_norm.lower().startswith("archivos/"):
                ruta_norm = ruta_norm[len("archivos/"):].lstrip("/")
            if ruta_norm and ruta_norm not in rutas_vistas:
                rutas_vistas.add(ruta_norm)
                firmas.append({
                    "contenedor": cont_num,
                    "codigo_despacho": "Guía General",
                    "fecha": "Registrada en Factura",
                    "hora": "",
                    "responsable": cli_nom,
                    "cajas_enviadas": fac.cantidad_despachada or fac.cantidad_recibida or fac.cantidad_esperada,
                    "url_firma": f"/archivos/{quote(ruta_norm, safe='/')}",
                })

    if datos_legacy:
        for f_leg in datos_legacy.get("firmas", []):
            url_f = str(f_leg.get("url_firma", ""))
            ruta_norm = unquote(url_f).replace("\\", "/").lstrip("/")
            if ruta_norm.lower().startswith("archivos/"):
                ruta_norm = ruta_norm[len("archivos/"):].lstrip("/")
            if ruta_norm and ruta_norm not in rutas_vistas:
                rutas_vistas.add(ruta_norm)
                firmas.append(f_leg)

    if facturas_db:
        primera = facturas_db[0]
        cliente_nombre = primera.cliente.nombre if primera.cliente else "Desconocido"
        cliente_codigo = primera.cliente.codigo_cliente if primera.cliente else (cliente or "S/N")
        contenedores = [f.contenedor.numero_interno if f.contenedor else "S/N" for f in facturas_db]
        if datos_legacy:
            for c_leg in datos_legacy.get("contenedores", []):
                if c_leg not in contenedores:
                    contenedores.append(c_leg)
    else:
        cliente_nombre = datos_legacy["cliente_nombre"]
        cliente_codigo = datos_legacy["cliente_codigo"]
        contenedores = datos_legacy["contenedores"]

    return {
        "numero_factura": factura.strip(),
        "cliente_nombre": cliente_nombre,
        "cliente_codigo": cliente_codigo,
        "contenedores": contenedores,
        "usuario_autenticado": current_user.username,
        "rol": current_user.rol,
        "firmas": firmas,
        "visor_token_renovado": crear_token_temporal_visor(current_user, VISOR_TIMEOUT_MINUTES),
        "horario_acceso": evaluar_acceso_usuario(current_user, db),
    }


# ==========================================
# VISOR WEB SEGURO CON SESIÓN DE 5 MINUTOS POR INACTIVIDAD
# ==========================================
@router.get("/visor-firmas", response_class=HTMLResponse)
def visor_firmas_html(
    factura: str = Query(""),
    cliente: str = Query(""),
):
    html_content = VISOR_TEMPLATE.read_text(encoding="utf-8").replace(
        "__VISOR_TIMEOUT_MINUTES__", str(VISOR_TIMEOUT_MINUTES)
    )
    return HTMLResponse(
        content=html_content,
        headers={
            "Content-Security-Policy": (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; "
                "object-src 'none'; "
                "base-uri 'none'; "
                "frame-ancestors 'none'; "
                "form-action 'self'"
            ),
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
        },
    )


# ==========================================
# PANEL DE ADMINISTRACIÓN DE USUARIOS (SOLO ADMIN)
# ==========================================
@router.get("/horario-visores")
def obtener_horario_visores(
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    return obtener_config_horario(db)


@router.put("/horario-visores")
def actualizar_horario_visores(
    datos: HorarioVisoresUpdate,
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    return guardar_config_horario(
        db=db,
        habilitado=datos.habilitado,
        hora_inicio=datos.hora_inicio,
        hora_fin=datos.hora_fin,
        dias_semana=datos.dias_semana,
        bloqueo_total=datos.bloqueo_total,
    )


@router.patch("/horario-visores/bloqueo-total")
def actualizar_bloqueo_total_visores(
    datos: BloqueoTotalVisoresUpdate,
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_rol_admin),
):
    return guardar_bloqueo_total(db=db, bloqueo_total=datos.bloqueo_total)


@router.get("/usuarios")
def listar_usuarios(db: Session = Depends(get_db), current_admin: Usuario = Depends(requerir_admin)):
    usuarios = db.query(Usuario).order_by(Usuario.id.asc()).all()
    return [{
        "id": u.id,
        "username": u.username,
        "rol": u.rol,
        "codigo_cliente_asignado": u.codigo_cliente_asignado,
        "puede_ver_firmas": obtener_permisos_usuario(u).get("ver_firmas", False),
        "permisos": obtener_permisos_usuario(u),
        "activo": u.activo,
        "exceptuar_horario": bool(getattr(u, "exceptuar_horario", False)),
    } for u in usuarios]

@router.post("/usuarios")
def crear_usuario(datos: UsuarioCreate, db: Session = Depends(get_db), current_admin: Usuario = Depends(requerir_admin)):
    if datos.rol not in TIPOS_ROL_VALIDOS:
        raise HTTPException(400, "Rol de usuario inválido.")

    if current_admin.rol != "admin":
        if datos.rol == "admin":
            raise HTTPException(403, "Solo un Administrador puede crear cuentas con rol administrador.")
        if bool(datos.exceptuar_horario):
            raise HTTPException(403, "Solo un Administrador puede otorgar excepciones de horario.")

    username_limpio = datos.username.strip()
    if not username_limpio:
        raise HTTPException(400, "El nombre de usuario no puede estar vacío.")
    if db.query(Usuario).filter(Usuario.username == username_limpio).first():
        raise HTTPException(400, "Ese nombre de usuario ya está registrado.")

    if datos.rol == "cliente" and not (datos.codigo_cliente_asignado and datos.codigo_cliente_asignado.strip()):
        raise HTTPException(400, "Debes indicar el código de cliente para un usuario de tipo Cliente.")

    if len(datos.password) < 8:
        raise HTTPException(400, "La contraseña debe tener al menos 8 caracteres.")

    codigo_final = datos.codigo_cliente_asignado.strip() if (datos.rol == "cliente" and datos.codigo_cliente_asignado) else None
    permisos_dict, permiso_firmas = sanear_permisos_por_rol(
        datos.rol, datos.permisos, datos.puede_ver_firmas
    )

    nuevo = Usuario(
        username=username_limpio,
        password_hash=get_password_hash(datos.password),
        rol=datos.rol,
        codigo_cliente_asignado=codigo_final,
        puede_ver_firmas=permiso_firmas,
        permisos=json.dumps(permisos_dict),
        activo=datos.activo,
        exceptuar_horario=bool(datos.exceptuar_horario) if (datos.rol == "visor" and current_admin.rol == "admin") else False,
    )
    db.add(nuevo)
    db.commit()
    return {"mensaje": f"Usuario '{username_limpio}' creado exitosamente."}

@router.put("/usuarios/{usuario_id}")
def actualizar_usuario(
    usuario_id: int,
    datos: UsuarioUpdate,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_admin: Usuario = Depends(requerir_admin),
):
    if datos.rol not in TIPOS_ROL_VALIDOS:
        raise HTTPException(400, "Rol de usuario inválido.")

    u = db.query(Usuario).filter(Usuario.id == usuario_id).first()
    if not u:
        raise HTTPException(404, "Usuario no encontrado.")

    username_limpio = datos.username.strip()
    if not username_limpio:
        raise HTTPException(400, "El nombre de usuario no puede estar vacío.")

    nueva_excepcion = bool(datos.exceptuar_horario) if datos.rol == "visor" else False
    if current_admin.rol != "admin":
        if u.rol == "admin" or datos.rol == "admin":
            raise HTTPException(403, "Solo un Administrador puede gestionar cuentas de administrador.")
        if u.id == current_admin.id and datos.rol != u.rol:
            raise HTTPException(403, "No puedes cambiar tu propio rol.")
        if nueva_excepcion != bool(getattr(u, "exceptuar_horario", False)):
            raise HTTPException(403, "Solo un Administrador puede modificar la excepción de horario.")

    if u.id == current_admin.id and not datos.activo:
        raise HTTPException(400, "No puedes desactivar tu propio usuario.")
    if u.id == current_admin.id and current_admin.rol == "admin" and datos.rol != "admin":
        raise HTTPException(400, "No puedes quitarte el permiso de administrador.")

    if datos.rol == "cliente" and not (datos.codigo_cliente_asignado and datos.codigo_cliente_asignado.strip()):
        raise HTTPException(400, "Debes asignar un código de cliente para el rol 'cliente'.")

    cambio_sensible = (
        username_limpio != u.username
        or datos.rol != u.rol
        or (not datos.activo and u.activo)
    )
    if username_limpio != u.username:
        if db.query(Usuario).filter(Usuario.username == username_limpio).first():
            raise HTTPException(400, "Ese nombre de usuario ya está en uso.")
        u.username = username_limpio

    permisos_dict, permiso_firmas = sanear_permisos_por_rol(
        datos.rol, datos.permisos, datos.puede_ver_firmas
    )

    u.rol = datos.rol
    u.codigo_cliente_asignado = datos.codigo_cliente_asignado.strip() if (datos.rol == "cliente" and datos.codigo_cliente_asignado) else None
    u.puede_ver_firmas = permiso_firmas
    u.permisos = json.dumps(permisos_dict)
    u.activo = datos.activo
    u.exceptuar_horario = nueva_excepcion

    if datos.password and datos.password.strip():
        if len(datos.password.strip()) < 8:
            raise HTTPException(400, "La contraseña debe tener al menos 8 caracteres.")
        u.password_hash = get_password_hash(datos.password.strip())
        cambio_sensible = True

    if cambio_sensible:
        incrementar_token_version(u)

    db.commit()

    if u.id == current_admin.id and cambio_sensible and u.activo:
        tv_nuevo = obtener_token_version(u)
        nuevo_access = create_access_token(data={
            "sub": u.username,
            "tv": tv_nuevo,
            "rol": u.rol,
            "codigo_cliente": u.codigo_cliente_asignado,
            "puede_ver_firmas": permiso_firmas,
        })
        nuevo_refresh = create_refresh_token(data={"sub": u.username, "tv": tv_nuevo})
        csrf_token = request.cookies.get(CSRF_COOKIE) or nuevo_csrf_token()
        set_session_cookies(response, nuevo_access, nuevo_refresh, csrf_token)
        response.headers["Cache-Control"] = "no-store"
        return {
            "mensaje": "Usuario actualizado correctamente.",
            "sesion_actualizada": True,
            "username": u.username,
            "csrf_token": csrf_token,
        }

    return {"mensaje": "Usuario actualizado correctamente."}


@router.delete("/usuarios/{usuario_id}")
def eliminar_usuario(usuario_id: int, db: Session = Depends(get_db), current_admin: Usuario = Depends(requerir_admin)):
    u = db.query(Usuario).filter(Usuario.id == usuario_id).first()
    if not u:
        raise HTTPException(404, "Usuario no encontrado.")
    if u.id == current_admin.id:
        raise HTTPException(400, "No puedes eliminar tu propio usuario en sesión.")
    if current_admin.rol != "admin" and u.rol == "admin":
        raise HTTPException(403, "Solo un Administrador puede eliminar cuentas de administrador.")

    db.delete(u)
    db.commit()
    return {"mensaje": "Usuario eliminado exitosamente."}


@router.post("/setup-inicial")
def crear_usuarios_iniciales(db: Session = Depends(get_db), setup_token: Optional[str] = Header(None)):
    token_real = os.getenv("SETUP_TOKEN")

    # Se utiliza 404 en lugar de 401/403 para ocultar la existencia de la ruta a escaneadores.
    # hmac.compare_digest evita filtrar el token por diferencias de tiempo de comparación;
    # se codifica a bytes porque compare_digest rechaza str con caracteres no ASCII.
    recibido = (setup_token or "").encode("utf-8")
    esperado = (token_real or "").encode("utf-8")
    if not token_real or not hmac.compare_digest(recibido, esperado):
        raise HTTPException(status_code=404, detail="Not Found")

    if not db.query(Usuario).filter(Usuario.username == "admin").first():
        db.add(Usuario(username="admin", password_hash=get_password_hash("admin"), rol="admin", puede_ver_firmas=True))
        db.commit()
        return {"mensaje": "Admin creado (admin / admin)"}
    return {"mensaje": "El usuario admin ya existe."}