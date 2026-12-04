import os
import secrets
import sys
from dotenv import load_dotenv
import json
import jwt
import bcrypt
from datetime import datetime, timedelta, timezone
from typing import Optional
from fastapi import Depends, HTTPException, Query, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from app.auth_cookies import ACCESS_COOKIE, ACCESS_TOKEN_TTL_SECONDS, REFRESH_TOKEN_TTL_SECONDS
from app.database import get_db
from app.models import Usuario
from app.services.horario_acceso import verificar_horario_acceso

load_dotenv()

SECRET_KEY = os.getenv("SECRET_KEY")

if not SECRET_KEY:
    print("ERROR FATAL: La variable de entorno SECRET_KEY no está configurada en el archivo .env", file=sys.stderr)
    sys.exit(1)
    
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = ACCESS_TOKEN_TTL_SECONDS // 60
REFRESH_TOKEN_EXPIRE_SECONDS = REFRESH_TOKEN_TTL_SECONDS

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)

# Plantilla base de permisos
PERMISOS_BASE = {
    "mod_facturas": True,
    "mod_faltantes": False,
    "mod_inventario": False,
    "mod_clientes": False,
    "mod_contenedores": False,
    "mod_despachos": False,
    "mod_legacy": False,
    "mod_usuarios": False,
    "ver_foto_factura": True,
    "ver_foto_item": True,
    "ver_firmas": False,
    "crear": False,
    "editar": False,
    "eliminar": False,
}

TIPOS_ROL_VALIDOS = frozenset({"admin", "visor", "cliente"})
PERMISOS_CLIENTE_PERMITIDOS = frozenset({
    "mod_facturas",
    "mod_faltantes",
    "mod_legacy",
    "ver_foto_factura",
    "ver_foto_item",
    "ver_firmas",
})


def sanear_permisos_por_rol(
    rol: str,
    permisos_entrada: Optional[dict],
    puede_ver_firmas: bool = False,
) -> tuple[dict, bool]:
    """Normaliza permisos según el rol, impidiendo otorgar escritura o admin a clientes."""
    if rol == "admin":
        return ({k: True for k in PERMISOS_BASE}, True)

    origen = permisos_entrada if isinstance(permisos_entrada, dict) else {}
    resultado = {k: False for k in PERMISOS_BASE}
    if rol == "cliente":
        for k in PERMISOS_CLIENTE_PERMITIDOS:
            if k in origen:
                resultado[k] = bool(origen[k])
            elif k in ("mod_facturas", "ver_foto_factura", "ver_foto_item"):
                resultado[k] = PERMISOS_BASE[k]
    else:
        for k in PERMISOS_BASE:
            if k in origen:
                resultado[k] = bool(origen[k])
            else:
                resultado[k] = PERMISOS_BASE[k]

    permiso_firmas = bool(origen.get("ver_firmas", puede_ver_firmas))
    resultado["ver_firmas"] = permiso_firmas
    return (resultado, permiso_firmas)


def obtener_permisos_usuario(user: Usuario) -> dict:
    """Devuelve el diccionario completo de permisos efectivos del usuario."""
    if user.rol == "admin":
        return {k: True for k in PERMISOS_BASE}
    
    permisos = PERMISOS_BASE.copy()
    if getattr(user, "permisos", None):
        try:
            guardados = json.loads(user.permisos) if isinstance(user.permisos, str) else user.permisos
            if isinstance(guardados, dict):
                for k in PERMISOS_BASE:
                    if k in guardados:
                        permisos[k] = bool(guardados[k])
        except Exception:
            pass
            
    # Sincronizar retrocompatibilidad con puede_ver_firmas
    if getattr(user, "puede_ver_firmas", False):
        permisos["ver_firmas"] = True

    # Los usuarios cliente nunca deben conservar permisos operativos de escritura o gestión.
    if user.rol == "cliente":
        for k in ("crear", "editar", "eliminar", "mod_usuarios", "mod_inventario"):
            permisos[k] = False

    return permisos

def tiene_permiso(user: Usuario, clave: str) -> bool:
    if user.rol == "admin":
        return True
    return obtener_permisos_usuario(user).get(clave, False)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))

def get_password_hash(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')

def obtener_token_version(user: Usuario) -> int:
    return int(getattr(user, "token_version", 0) or 0)


def incrementar_token_version(user: Usuario) -> int:
    nueva = obtener_token_version(user) + 1
    user.token_version = nueva
    return nueva


def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire, "type": "access"})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def create_refresh_token(data: dict):
    to_encode = data.copy()
    ahora = datetime.now(timezone.utc)
    to_encode.update({
        "exp": ahora + timedelta(seconds=REFRESH_TOKEN_EXPIRE_SECONDS),
        "iat": ahora,
        # Identificador único: permite distinguir cada rotación y, en el
        # futuro, revocar tokens concretos.
        "jti": secrets.token_urlsafe(16),
        "type": "refresh",
    })
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def _decodificar_usuario_desde_token(
    request: Request,
    token_header: Optional[str],
    token_query: Optional[str],
    db: Session,
    *,
    permitir_visor: bool = False,
) -> tuple[Usuario, str]:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Credenciales inválidas",
        headers={"WWW-Authenticate": "Bearer"},
    )
    # Prioridad: Bearer -> ?token= (solo en rutas habilitadas para visor/archivos) -> cookie HttpOnly.
    token = token_header or (token_query if permitir_visor else None) or request.cookies.get(ACCESS_COOKIE)
    if not token:
        raise credentials_exception

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        token_type = payload.get("type") or "access"
        if token_type == "refresh":
            raise credentials_exception
        if token_type == "visor" and not permitir_visor:
            raise credentials_exception
        if token_type not in ("access", "visor"):
            raise credentials_exception
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
        token_tv = int(payload.get("tv", 0))
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=401,
            detail="token_expired",
            headers={"WWW-Authenticate": "Bearer", "X-Token-Error": "token_expired"},
        )
    except (jwt.InvalidTokenError, TypeError, ValueError):
        raise credentials_exception

    user = db.query(Usuario).filter(Usuario.username == username).first()
    if user is None or not user.activo:
        raise credentials_exception
    if token_tv != obtener_token_version(user):
        raise credentials_exception
    verificar_horario_acceso(user, db)
    return user, token_type


def get_current_user(
    request: Request,
    token_header: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    user, _ = _decodificar_usuario_desde_token(
        request, token_header, None, db, permitir_visor=False
    )
    return user


def get_current_user_o_visor(
    request: Request,
    token_header: Optional[str] = Depends(oauth2_scheme),
    token_query: Optional[str] = Query(None, alias="token"),
    db: Session = Depends(get_db),
):
    """Acepta tokens de acceso o tokens temporales exclusivos del visor de firmas."""
    user, _ = _decodificar_usuario_desde_token(
        request, token_header, token_query, db, permitir_visor=True
    )
    return user


def get_contexto_archivo(
    request: Request,
    token_header: Optional[str] = Depends(oauth2_scheme),
    token_query: Optional[str] = Query(None, alias="token"),
    db: Session = Depends(get_db),
) -> tuple[Usuario, str]:
    """Devuelve ``(usuario, tipo_token)`` para aplicar restricciones extra a tokens de visor."""
    return _decodificar_usuario_desde_token(
        request, token_header, token_query, db, permitir_visor=True
    )

def requerir_admin(current_user: Usuario = Depends(get_current_user)):
    if current_user.rol != "admin" and not tiene_permiso(current_user, "mod_usuarios"):
        raise HTTPException(status_code=403, detail="Acceso denegado. Se requiere permiso de Administrador.")
    return current_user


def requerir_rol_admin(current_user: Usuario = Depends(get_current_user)):
    """Acceso estricto solo para usuarios con rol 'admin' (no delegable vía mod_usuarios)."""
    if current_user.rol != "admin":
        raise HTTPException(
            status_code=403,
            detail="Acceso denegado. Esta sección es exclusiva para Administradores.",
        )
    return current_user

def requerir_permiso(*claves_permiso: str):
    """Permite el paso si el usuario es Admin o tiene AL MENOS UNO de los permisos indicados."""
    def Validador(current_user: Usuario = Depends(get_current_user)):
        if current_user.rol == "admin":
            return current_user
        permisos_usr = obtener_permisos_usuario(current_user)
        if not any(permisos_usr.get(k, False) for k in claves_permiso):
            raise HTTPException(
                status_code=403,
                detail=f"No tienes permiso para realizar esta acción ({', '.join(claves_permiso)})."
            )
        return current_user
    return Validador