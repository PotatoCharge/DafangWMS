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
import os
import secrets
import threading
import time
from typing import Dict, Tuple

from cryptography.fernet import Fernet, InvalidToken

from app.security import SECRET_KEY

_FERNET_DOMAIN_SALT = b"dafang-wms-respaldos-fernet-v1"
_STATE_DOMAIN_SALT = b"dafang-wms-respaldos-oauth-state-v1"
_OAUTH_STATE_TTL_SECONDS = 600  # 10 minutos

import json


_oauth_states_lock = threading.Lock()
# nonce -> expires_at_epoch (control anti-replay en proceso)
_oauth_states_consumidos: Dict[str, float] = {}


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


# Cachea el objeto Fernet por clave para no recomputar PBKDF2 en cada llamada.
_fernet_cache_lock = threading.Lock()
_fernet_cache: Dict[str, Fernet] = {}


def _obtener_clave_maestra_respaldos() -> str:
    clave_backup = (os.getenv("BACKUP_ENCRYPTION_KEY") or "").strip()
    if clave_backup:
        return clave_backup
    return SECRET_KEY


def _fernet_para_clave(clave: str) -> Fernet:
    with _fernet_cache_lock:
        inst = _fernet_cache.get(clave)
        if inst is None:
            inst = _obtener_fernet(clave)
            if len(_fernet_cache) >= 8:
                _fernet_cache.clear()
            _fernet_cache[clave] = inst
        return inst


def _fernet_actual() -> Fernet:
    return _fernet_para_clave(_obtener_clave_maestra_respaldos())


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
    raw_bytes = str(token_cifrado).encode("ascii")
    try:
        return _fernet_actual().decrypt(raw_bytes).decode("utf-8")
    except InvalidToken as exc:
        clave_backup = (os.getenv("BACKUP_ENCRYPTION_KEY") or "").strip()
        if clave_backup and clave_backup != SECRET_KEY:
            try:
                return _fernet_para_clave(SECRET_KEY).decrypt(raw_bytes).decode("utf-8")
            except (InvalidToken, ValueError, TypeError):
                pass
        raise ErrorDescifradoSecreto(
            "No se pudieron descifrar las credenciales guardadas de Google Drive "
            "(es posible que haya cambiado BACKUP_ENCRYPTION_KEY o SECRET_KEY). Vuelve a guardar las credenciales y reconectar."
        ) from exc
    except (ValueError, TypeError) as exc:
        raise ErrorDescifradoSecreto(
            "No se pudieron descifrar las credenciales guardadas de Google Drive "
            "(es posible que haya cambiado BACKUP_ENCRYPTION_KEY o SECRET_KEY). Vuelve a guardar las credenciales y reconectar."
        ) from exc


def _firmar_payload(payload_b64: str) -> str:
    clave = hashlib.sha256(_STATE_DOMAIN_SALT + SECRET_KEY.encode("utf-8")).digest()
    return hmac.new(clave, payload_b64.encode("ascii"), hashlib.sha256).hexdigest()


def _purgar_consumidos_expirados(ahora_epoch: float) -> None:
    expirados = [k for k, exp in _oauth_states_consumidos.items() if exp <= ahora_epoch]
    for k in expirados:
        _oauth_states_consumidos.pop(k, None)


def generar_oauth_state(admin_user_id: int, redirect_uri: str) -> str:
    """Genera un parámetro ``state`` autocontenido firmado con HMAC (compatible multi-worker, TTL 10 min)."""
    payload = {
        "n": secrets.token_urlsafe(18),
        "u": int(admin_user_id),
        "r": str(redirect_uri),
        "e": int(time.time()) + _OAUTH_STATE_TTL_SECONDS,
    }
    raw_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    payload_b64 = base64.urlsafe_b64encode(raw_bytes).decode("ascii").rstrip("=")
    firma = _firmar_payload(payload_b64)
    return f"{payload_b64}.{firma}"


def consumir_oauth_state(state: str, admin_user_id: int) -> str:
    """Valida y consume un ``state`` OAuth. Devuelve el ``redirect_uri`` asociado o lanza ValueError."""
    raw = str(state or "").strip()
    if "." not in raw:
        raise ValueError("Estado OAuth inválido o mal formado.")
    payload_b64, firma_recibida = raw.split(".", 1)
    if not payload_b64 or not firma_recibida:
        raise ValueError("Estado OAuth incompleto.")

    try:
        payload_b64.encode("ascii")
        firma_bytes = firma_recibida.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError("Estado OAuth contiene caracteres inválidos.") from exc

    firma_esperada = _firmar_payload(payload_b64).encode("ascii")
    if not hmac.compare_digest(firma_bytes, firma_esperada):
        raise ValueError("Firma del estado OAuth inválida.")

    try:
        pad = "=" * (-len(payload_b64) % 4)
        datos = json.loads(base64.urlsafe_b64decode(payload_b64 + pad).decode("utf-8"))
        nonce = str(datos["n"])
        owner_id = int(datos["u"])
        redirect_uri = str(datos["r"])
        expira = float(datos["e"])
    except Exception as exc:
        raise ValueError("Estado OAuth corrupto o mal formado.") from exc

    ahora = time.time()
    if expira <= ahora:
        raise ValueError("La solicitud de autorización expiró. Intenta conectar nuevamente.")

    if owner_id != int(admin_user_id):
        raise ValueError("El estado OAuth no corresponde al administrador en sesión.")

    with _oauth_states_lock:
        _purgar_consumidos_expirados(ahora)
        if nonce in _oauth_states_consumidos:
            raise ValueError("La solicitud de autorización expiró o ya fue utilizada. Intenta conectar nuevamente.")
        _oauth_states_consumidos[nonce] = expira

    return redirect_uri


def limpiar_oauth_states() -> None:
    """Utilidad para pruebas unitarias."""
    with _oauth_states_lock:
        _oauth_states_consumidos.clear()
