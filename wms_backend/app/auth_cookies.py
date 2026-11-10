"""Cookies de sesión HttpOnly y protección CSRF (DEUDA-09).

La cookie de acceso viaja en todas las rutas (incluido /archivos) y la de
refresco queda acotada a /api/auth. El token CSRF implementa double-submit:
el navegador envía la cookie automáticamente y el frontend replica su valor
en el header X-CSRF-Token.
"""

import hmac
import os
import secrets

from dotenv import load_dotenv
from fastapi import HTTPException, Request, Response

load_dotenv()

ACCESS_COOKIE = "wms_access"
REFRESH_COOKIE = "wms_refresh"
CSRF_COOKIE = "wms_csrf"
CSRF_HEADER = "X-CSRF-Token"

ACCESS_TOKEN_TTL_SECONDS = 60 * 60
# Ventana de inactividad: cada renovación reinicia este plazo. Si no hay
# actividad ni renovaciones durante una hora, hay que iniciar sesión de nuevo.
REFRESH_TOKEN_TTL_SECONDS = 60 * 60

COOKIE_SAMESITE = os.getenv("COOKIE_SAMESITE", "none").strip().lower()
if COOKIE_SAMESITE not in {"lax", "strict", "none"}:
    COOKIE_SAMESITE = "none"
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").strip().lower() in {"1", "true", "yes", "on"}

_METODOS_SEGUROS = {"GET", "HEAD", "OPTIONS", "TRACE"}
_RUTAS_SIN_CSRF = {
    "/api/auth/login",      # Aún no hay sesión que proteger.
    "/api/auth/refresh",    # No modifica estado y evita bloqueos al recargar.
    "/api/auth/setup-inicial",  # Se protege con su propio SETUP_TOKEN.
}


def nuevo_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def set_session_cookies(response: Response, access_token: str, refresh_token: str, csrf_token: str) -> None:
    set_access_cookie(response, access_token)
    set_refresh_cookie(response, refresh_token)
    set_csrf_cookie(response, csrf_token)


def set_access_cookie(response: Response, access_token: str) -> None:
    response.set_cookie(
        key=ACCESS_COOKIE,
        value=access_token,
        max_age=ACCESS_TOKEN_TTL_SECONDS,
        httponly=True,
        samesite=COOKIE_SAMESITE,
        secure=COOKIE_SECURE,
        path="/",
    )


def set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=refresh_token,
        max_age=REFRESH_TOKEN_TTL_SECONDS,
        httponly=True,
        samesite=COOKIE_SAMESITE,
        secure=COOKIE_SECURE,
        path="/api/auth",
    )


def set_csrf_cookie(response: Response, csrf_token: str) -> None:
    response.set_cookie(
        key=CSRF_COOKIE,
        value=csrf_token,
        max_age=REFRESH_TOKEN_TTL_SECONDS,
        httponly=False,
        samesite=COOKIE_SAMESITE,
        secure=COOKIE_SECURE,
        path="/",
    )


def clear_session_cookies(response: Response) -> None:
    response.delete_cookie(
        key=ACCESS_COOKIE,
        path="/",
        httponly=True,
        samesite=COOKIE_SAMESITE,
        secure=COOKIE_SECURE,
    )
    response.delete_cookie(
        key=REFRESH_COOKIE,
        path="/api/auth",
        httponly=True,
        samesite=COOKIE_SAMESITE,
        secure=COOKIE_SECURE,
    )
    response.delete_cookie(
        key=CSRF_COOKIE,
        path="/",
        httponly=False,
        samesite=COOKIE_SAMESITE,
        secure=COOKIE_SECURE,
    )


def verificar_csrf(request: Request) -> None:
    """Dependencia global para métodos que modifican estado.

    - GET/HEAD/OPTIONS/TRACE no necesitan CSRF.
    - Los clientes con Authorization Bearer (visor, API) están exentos.
    - Solo se exige cuando hay cookie de sesión; sin sesión, el endpoint
      responderá 401 por su cuenta.
    """
    if request.method in _METODOS_SEGUROS:
        return
    if request.headers.get("authorization"):
        return

    ruta = request.url.path.rstrip("/") or "/"
    if ruta in _RUTAS_SIN_CSRF:
        return

    tiene_sesion = bool(request.cookies.get(ACCESS_COOKIE) or request.cookies.get(REFRESH_COOKIE))
    if not tiene_sesion:
        return

    enviado = request.headers.get(CSRF_HEADER)
    esperado = request.cookies.get(CSRF_COOKIE)
    if not enviado or not esperado:
        raise HTTPException(status_code=403, detail="CSRF token inválido o ausente.")
    if not hmac.compare_digest(enviado.encode("utf-8"), esperado.encode("utf-8")):
        raise HTTPException(status_code=403, detail="CSRF token inválido o ausente.")
