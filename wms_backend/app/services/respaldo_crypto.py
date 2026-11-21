"""Cifrado en reposo de credenciales de Google Drive y protección del estado OAuth 2.0.

Usa Fernet (AES-128-CBC + HMAC-SHA256) con clave derivada determinísticamente
de ``SECRET_KEY`` y separación de dominio fija. También administra los tokens
``state`` de un solo uso (con TTL de 10 minutos y firma HMAC) para prevenir
CSRF durante el callback OAuth de Google.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from typing import Dict, Tuple

from cryptography.fernet import Fernet, InvalidToken

from app.security import SECRET_KEY

_FERNET_DOMAIN_SALT = b"dafang-wms-respaldos-fernet-v1"
_STATE_DOMAIN_SALT = b"dafang-wms-respaldos-oauth-state-v1"
_OAUTH_STATE_TTL_SECONDS = 600  # 10 minutos

_oauth_states_lock = threading.Lock()
# nonce -> (admin_user_id, redirect_uri, expires_at_monotonic)
_oauth_states: Dict[str, Tuple[int, str, float]] = {}


class ErrorDescifradoSecreto(Exception):
    """Se lanza cuando no se puede descifrar un secreto guardado (p. ej. cambió SECRET_KEY)."""


def _obtener_fernet(secret_key: str | None = None) -> Fernet:
    clave_base = (secret_key if secret_key is not None else SECRET_KEY).encode("utf-8")
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        clave_base,
        _FERNET_DOMAIN_SALT,
        iterations=120_000,
        dklen=32,
    )
    return Fernet(base64.urlsafe_b64encode(digest))


# Cachea el objeto Fernet por hash de SECRET_KEY para no recomputar PBKDF2 en cada llamada.
_fernet_cache_lock = threading.Lock()
_fernet_cache: Dict[str, Fernet] = {}


def _fernet_actual() -> Fernet:
    clave = SECRET_KEY
    with _fernet_cache_lock:
        inst = _fernet_cache.get(clave)
        if inst is None:
            inst = _obtener_fernet(clave)
            _fernet_cache.clear()
            _fernet_cache[clave] = inst
        return inst


def cifrar_secreto(texto: str) -> str:
    """Cifra un secreto sensible para almacenarlo en base de datos."""
    valor = str(texto or "")
    if not valor:
        return ""
    return _fernet_actual().encrypt(valor.encode("utf-8")).decode("ascii")


def descifrar_secreto(token_cifrado: str | None) -> str:
    """Descifra un secreto previamente cifrado con ``cifrar_secreto``."""
    if not token_cifrado:
        return ""
    try:
        return _fernet_actual().decrypt(str(token_cifrado).encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError) as exc:
        raise ErrorDescifradoSecreto(
            "No se pudieron descifrar las credenciales guardadas de Google Drive "
            "(es posible que haya cambiado SECRET_KEY). Vuelve a guardar las credenciales y reconectar."
        ) from exc


def _firmar_nonce(nonce: str, admin_user_id: int) -> str:
    clave = hashlib.sha256(_STATE_DOMAIN_SALT + SECRET_KEY.encode("utf-8")).digest()
    payload = f"{nonce}:{admin_user_id}".encode("utf-8")
    return hmac.new(clave, payload, hashlib.sha256).hexdigest()


def _purgar_states_expirados(ahora: float) -> None:
    expirados = [k for k, (_, _, exp) in _oauth_states.items() if exp <= ahora]
    for k in expirados:
        _oauth_states.pop(k, None)


def generar_oauth_state(admin_user_id: int, redirect_uri: str) -> str:
    """Genera un parámetro ``state`` firmado y de un solo uso válido por 10 minutos."""
    nonce = secrets.token_urlsafe(24)
    firma = _firmar_nonce(nonce, admin_user_id)
    ahora = time.monotonic()
    with _oauth_states_lock:
        _purgar_states_expirados(ahora)
        _oauth_states[nonce] = (int(admin_user_id), str(redirect_uri), ahora + _OAUTH_STATE_TTL_SECONDS)
    return f"{nonce}.{firma}"


def consumir_oauth_state(state: str, admin_user_id: int) -> str:
    """Valida y consume un ``state`` OAuth. Devuelve el ``redirect_uri`` asociado o lanza ValueError."""
    raw = str(state or "").strip()
    if "." not in raw:
        raise ValueError("Estado OAuth inválido o mal formado.")
    nonce, firma_recibida = raw.split(".", 1)
    if not nonce or not firma_recibida:
        raise ValueError("Estado OAuth incompleto.")

    ahora = time.monotonic()
    with _oauth_states_lock:
        _purgar_states_expirados(ahora)
        registro = _oauth_states.get(nonce)
        if not registro:
            raise ValueError("La solicitud de autorización expiró o ya fue utilizada. Intenta conectar nuevamente.")

        owner_id, redirect_uri, expira = registro
        if expira <= ahora:
            _oauth_states.pop(nonce, None)
            raise ValueError("La solicitud de autorización expiró. Intenta conectar nuevamente.")

        if int(owner_id) != int(admin_user_id):
            raise ValueError("El estado OAuth no corresponde al administrador en sesión.")

        firma_esperada = _firmar_nonce(nonce, owner_id)
        if not hmac.compare_digest(firma_recibida.encode("ascii", errors="ignore"), firma_esperada.encode("ascii")):
            raise ValueError("Firma del estado OAuth inválida.")

        _oauth_states.pop(nonce, None)

    return redirect_uri


def limpiar_oauth_states() -> None:
    """Utilidad para pruebas unitarias."""
    with _oauth_states_lock:
        _oauth_states.clear()
