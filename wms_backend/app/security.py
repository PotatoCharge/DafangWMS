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

def get_current_user(
    request: Request,
    token_header: Optional[str] = Depends(oauth2_scheme),
    token_query: Optional[str] = Query(None, alias="token"),
    db: Session = Depends(get_db)
):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Credenciales inválidas",
        headers={"WWW-Authenticate": "Bearer"},
    )
    # Prioridad: Bearer (visor/API) -> ?token= (imágenes del visor) -> cookie HttpOnly.
    token = token_header or token_query or request.cookies.get(ACCESS_COOKIE)
    if not token:
        raise credentials_exception

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get("type") == "refresh":
            raise credentials_exception
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=401,
            detail="token_expired",
            headers={"WWW-Authenticate": "Bearer", "X-Token-Error": "token_expired"},
        )
    except jwt.InvalidTokenError:
        raise credentials_exception
    
    user = db.query(Usuario).filter(Usuario.username == username).first()
    if user is None or not user.activo:
        raise credentials_exception
    verificar_horario_acceso(user, db)
    return user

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