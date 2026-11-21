"""Cliente ligero para Google OAuth 2.0 y Google Drive API v3 sobre httpx.

Evita cargar ``google-api-python-client`` para mantener un consumo mínimo de RAM
(< 5 MB durante subidas) acorde al límite ``MemoryMax=700M`` de producción.
Soporta cargas *multipart* (archivos <= 2 MiB) y *resumable* por bloques de
2 MiB en streaming desde disco para archivos grandes.
"""

from __future__ import annotations

import json
import mimetypes
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import httpx

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_DRIVE_API_BASE = "https://www.googleapis.com/drive/v3"
GOOGLE_DRIVE_UPLOAD_BASE = "https://www.googleapis.com/upload/drive/v3"

# Scope no restringido: crea y administra su propia carpeta dedicada sin acceder al resto del Drive.
GDRIVE_OAUTH_SCOPE = "https://www.googleapis.com/auth/drive.file"

# 2 MiB (múltiplo exacto de 256 KiB exigido por la especificación resumable de Google Drive)
RESUMABLE_CHUNK_BYTES = 2 * 1024 * 1024
MULTIPART_MAX_BYTES = 2 * 1024 * 1024
FOLDER_MIME_TYPE = "application/vnd.google-apps.folder"
DEFAULT_TIMEOUT = httpx.Timeout(connect=15.0, read=60.0, write=60.0, pool=15.0)
RETRIABLE_STATUS = {429, 500, 502, 503, 504}


class ErrorGoogleDrive(Exception):
    """Error controlado en la comunicación con Google OAuth 2.0 o Drive API v3."""

    def __init__(self, mensaje: str, status_code: Optional[int] = None, revocado: bool = False):
        super().__init__(mensaje)
        self.status_code = status_code
        self.revocado = revocado


def construir_url_autorizacion(client_id: str, redirect_uri: str, state: str) -> str:
    params = {
        "client_id": client_id.strip(),
        "redirect_uri": redirect_uri.strip(),
        "response_type": "code",
        "scope": GDRIVE_OAUTH_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"


def _escapar_query_drive(valor: str) -> str:
    return str(valor).replace("\\", "\\\\").replace("'", "\\'")


def _extraer_error_google(resp: httpx.Response) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict):
            if "error_description" in data:
                return f"{data.get('error', 'error')}: {data['error_description']}"
            err = data.get("error")
            if isinstance(err, dict):
                return str(err.get("message") or err)
            if err:
                return str(err)
    except Exception:
        pass
    texto = (resp.text or "").strip()
    return texto[:240] if texto else f"HTTP {resp.status_code}"


def _crear_cliente(transport: Optional[httpx.BaseTransport] = None) -> httpx.Client:
    return httpx.Client(timeout=DEFAULT_TIMEOUT, transport=transport, follow_redirects=False)


def _request_con_reintento(
    client: httpx.Client,
    method: str,
    url: str,
    max_reintentos: int = 3,
    **kwargs,
) -> httpx.Response:
    ultimo_error: Optional[Exception] = None
    for intento in range(max_reintentos + 1):
        try:
            resp = client.request(method, url, **kwargs)
            if resp.status_code in RETRIABLE_STATUS and intento < max_reintentos:
                espera = min(8.0, float(2 ** intento))
                retry_after = resp.headers.get("Retry-After")
                if retry_after and retry_after.isdigit():
                    espera = min(15.0, float(retry_after))
                time.sleep(espera)
                continue
            return resp
        except httpx.TransportError as exc:
            ultimo_error = exc
            if intento < max_reintentos:
                time.sleep(min(8.0, float(2 ** intento)))
                continue
            raise ErrorGoogleDrive(f"Error de red al conectar con Google Drive: {exc}") from exc
    raise ErrorGoogleDrive(f"Error de red al conectar con Google Drive: {ultimo_error}")


def intercambiar_codigo_oauth(
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    transport: Optional[httpx.BaseTransport] = None,
) -> dict:
    with _crear_cliente(transport) as client:
        resp = _request_con_reintento(
            client,
            "POST",
            GOOGLE_TOKEN_URL,
            data={
                "code": code.strip(),
                "client_id": client_id.strip(),
                "client_secret": client_secret.strip(),
                "redirect_uri": redirect_uri.strip(),
                "grant_type": "authorization_code",
            },
        )
    if resp.status_code >= 400:
        detalle = _extraer_error_google(resp)
        raise ErrorGoogleDrive(
            f"No se pudo completar la autorización con Google: {detalle}",
            status_code=resp.status_code,
        )
    datos = resp.json()
    if not datos.get("access_token"):
        raise ErrorGoogleDrive("Google no devolvió un access_token válido.")
    return datos


def refrescar_access_token(
    client_id: str,
    client_secret: str,
    refresh_token: str,
    transport: Optional[httpx.BaseTransport] = None,
) -> dict:
    with _crear_cliente(transport) as client:
        resp = _request_con_reintento(
            client,
            "POST",
            GOOGLE_TOKEN_URL,
            data={
                "client_id": client_id.strip(),
                "client_secret": client_secret.strip(),
                "refresh_token": refresh_token.strip(),
                "grant_type": "refresh_token",
            },
        )
    if resp.status_code >= 400:
        detalle = _extraer_error_google(resp)
        revocado = "invalid_grant" in detalle.lower() or resp.status_code in (400, 401)
        msg = (
            "La autorización de Google Drive caducó o fue revocada. "
            "Vuelve a pulsar 'Conectar con Google Drive' para renovarla."
            if revocado
            else f"No se pudo renovar el token de Google Drive: {detalle}"
        )
        raise ErrorGoogleDrive(msg, status_code=resp.status_code, revocado=revocado)
    datos = resp.json()
    if not datos.get("access_token"):
        raise ErrorGoogleDrive("Respuesta inválida al renovar el token de Google Drive.")
    return datos


class GoogleDriveClient:
    """Sesión autenticada con renovación automática de ``access_token``."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        access_token: Optional[str] = None,
        expires_in: int = 0,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.client_id = client_id.strip()
        self.client_secret = client_secret.strip()
        self.refresh_token = refresh_token.strip()
        self._access_token = access_token
        self._expires_at = (time.monotonic() + max(0, int(expires_in) - 60)) if access_token else 0.0
        self._transport = transport
        self._client = _crear_cliente(transport)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "GoogleDriveClient":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def obtener_access_token(self, forzar: bool = False) -> str:
        ahora = time.monotonic()
        if not forzar and self._access_token and ahora < self._expires_at:
            return self._access_token
        datos = refrescar_access_token(
            self.client_id,
            self.client_secret,
            self.refresh_token,
            transport=self._transport,
        )
        self._access_token = datos["access_token"]
        self._expires_at = time.monotonic() + max(60, int(datos.get("expires_in", 3600)) - 60)
        return self._access_token

    def _headers_auth(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {"Authorization": f"Bearer {self.obtener_access_token()}"}
        if extra:
            headers.update(extra)
        return headers

    def _api_request(self, method: str, url: str, **kwargs) -> httpx.Response:
        extra_headers = kwargs.pop("headers", None)
        headers = self._headers_auth(extra_headers)
        resp = _request_con_reintento(self._client, method, url, headers=headers, **kwargs)
        if resp.status_code == 401:
            self.obtener_access_token(forzar=True)
            headers = self._headers_auth(extra_headers)
            resp = _request_con_reintento(self._client, method, url, headers=headers, **kwargs)
        if resp.status_code >= 400:
            detalle = _extraer_error_google(resp)
            raise ErrorGoogleDrive(
                f"Google Drive API error ({resp.status_code}): {detalle}",
                status_code=resp.status_code,
            )
        return resp

    def obtener_info_cuenta(self) -> dict:
        resp = self._api_request(
            "GET",
            f"{GOOGLE_DRIVE_API_BASE}/about",
            params={"fields": "user(emailAddress,displayName),storageQuota(limit,usage,usageInDrive)"},
        )
        data = resp.json()
        user = data.get("user") or {}
        quota = data.get("storageQuota") or {}
        limit_raw = quota.get("limit")
        usage_raw = quota.get("usage")
        usage_drive_raw = quota.get("usageInDrive")
        limit_bytes = int(limit_raw) if limit_raw is not None and str(limit_raw).isdigit() else None
        usage_bytes = int(usage_raw) if usage_raw is not None and str(usage_raw).isdigit() else 0
        usage_drive = int(usage_drive_raw) if usage_drive_raw is not None and str(usage_drive_raw).isdigit() else 0
        return {
            "email": user.get("emailAddress") or "",
            "nombre": user.get("displayName") or "",
            "cuota_limite_bytes": limit_bytes,
            "cuota_usada_bytes": usage_bytes,
            "cuota_drive_bytes": usage_drive,
            "cuota_libre_bytes": max(0, limit_bytes - usage_bytes) if limit_bytes is not None else None,
        }

    def verificar_carpeta_existe(self, folder_id: str) -> bool:
        if not folder_id:
            return False
        try:
            resp = self._api_request(
                "GET",
                f"{GOOGLE_DRIVE_API_BASE}/files/{urllib.parse.quote(folder_id, safe='')}",
                params={"fields": "id,name,mimeType,trashed"},
            )
            data = resp.json()
            return (
                data.get("mimeType") == FOLDER_MIME_TYPE
                and not bool(data.get("trashed", False))
            )
        except ErrorGoogleDrive as exc:
            if exc.status_code in (404, 403):
                return False
            raise

    def asegurar_carpeta(self, nombre: str, parent_id: Optional[str] = None) -> str:
        nombre_limpio = str(nombre or "").strip() or "DafangWMS_Backups"
        filtros = [
            f"name = '{_escapar_query_drive(nombre_limpio)}'",
            f"mimeType = '{FOLDER_MIME_TYPE}'",
            "trashed = false",
        ]
        if parent_id:
            filtros.append(f"'{_escapar_query_drive(parent_id)}' in parents")
        else:
            filtros.append("'root' in parents")

        resp = self._api_request(
            "GET",
            f"{GOOGLE_DRIVE_API_BASE}/files",
            params={
                "q": " and ".join(filtros),
                "fields": "files(id,name)",
                "pageSize": 5,
            },
        )
        archivos = resp.json().get("files") or []
        if archivos:
            return str(archivos[0]["id"])

        body: Dict[str, Any] = {"name": nombre_limpio, "mimeType": FOLDER_MIME_TYPE}
        if parent_id:
            body["parents"] = [parent_id]
        creada = self._api_request(
            "POST",
            f"{GOOGLE_DRIVE_API_BASE}/files",
            params={"fields": "id,name"},
            json=body,
        )
        return str(creada.json()["id"])

    def listar_archivos_carpeta(self, folder_id: str, prefijo: Optional[str] = None) -> List[dict]:
        filtros = [
            f"'{_escapar_query_drive(folder_id)}' in parents",
            "trashed = false",
            f"mimeType != '{FOLDER_MIME_TYPE}'",
        ]
        if prefijo:
            filtros.append(f"name contains '{_escapar_query_drive(prefijo)}'")

        archivos: List[dict] = []
        page_token: Optional[str] = None
        while True:
            params: Dict[str, Any] = {
                "q": " and ".join(filtros),
                "fields": "nextPageToken,files(id,name,size,createdTime,modifiedTime)",
                "orderBy": "createdTime desc",
                "pageSize": 100,
            }
            if page_token:
                params["pageToken"] = page_token
            resp = self._api_request("GET", f"{GOOGLE_DRIVE_API_BASE}/files", params=params)
            data = resp.json()
            archivos.extend(data.get("files") or [])
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return archivos

    def eliminar_archivo(self, file_id: str) -> None:
        if not file_id:
            return
        try:
            self._api_request(
                "DELETE",
                f"{GOOGLE_DRIVE_API_BASE}/files/{urllib.parse.quote(file_id, safe='')}",
            )
        except ErrorGoogleDrive as exc:
            if exc.status_code == 404:
                return
            raise

    def subir_archivo_streaming(
        self,
        ruta_local: Path,
        nombre_remoto: str,
        parent_id: str,
        existing_file_id: Optional[str] = None,
        mime_type: Optional[str] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> dict:
        """Sube un archivo desde disco usando multipart (<= 2 MiB) o resumable en chunks de 2 MiB."""
        archivo = Path(ruta_local)
        if not archivo.is_file():
            raise ErrorGoogleDrive(f"Archivo local no encontrado para subir: {archivo}")

        tamano = archivo.stat().st_size
        tipo_mime = mime_type or mimetypes.guess_type(nombre_remoto)[0] or "application/octet-stream"

        if tamano <= MULTIPART_MAX_BYTES:
            return self._subir_multipart(archivo, nombre_remoto, parent_id, existing_file_id, tipo_mime)
        return self._subir_resumable(
            archivo,
            tamano,
            nombre_remoto,
            parent_id,
            existing_file_id,
            tipo_mime,
            cancel_check=cancel_check,
        )

    def _subir_multipart(
        self,
        archivo: Path,
        nombre_remoto: str,
        parent_id: str,
        existing_file_id: Optional[str],
        mime_type: str,
    ) -> dict:
        metadata: Dict[str, Any] = {"name": nombre_remoto}
        if not existing_file_id:
            metadata["parents"] = [parent_id]

        boundary = "dafang_wms_drive_boundary_7f3a"
        meta_bytes = json.dumps(metadata, ensure_ascii=False).encode("utf-8")
        contenido = archivo.read_bytes()

        cuerpo = (
            f"--{boundary}\r\n"
            f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
        ).encode("utf-8") + meta_bytes + (
            f"\r\n--{boundary}\r\n"
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("utf-8") + contenido + f"\r\n--{boundary}--\r\n".encode("utf-8")

        if existing_file_id:
            method = "PATCH"
            url = f"{GOOGLE_DRIVE_UPLOAD_BASE}/files/{urllib.parse.quote(existing_file_id, safe='')}"
        else:
            method = "POST"
            url = f"{GOOGLE_DRIVE_UPLOAD_BASE}/files"

        resp = self._api_request(
            method,
            url,
            params={"uploadType": "multipart", "fields": "id,name,size,webViewLink"},
            headers={"Content-Type": f"multipart/related; boundary={boundary}"},
            content=cuerpo,
        )
        return resp.json()

    def _subir_resumable(
        self,
        archivo: Path,
        tamano: int,
        nombre_remoto: str,
        parent_id: str,
        existing_file_id: Optional[str],
        mime_type: str,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> dict:
        metadata: Dict[str, Any] = {"name": nombre_remoto}
        if not existing_file_id:
            metadata["parents"] = [parent_id]

        if existing_file_id:
            init_method = "PATCH"
            init_url = f"{GOOGLE_DRIVE_UPLOAD_BASE}/files/{urllib.parse.quote(existing_file_id, safe='')}"
        else:
            init_method = "POST"
            init_url = f"{GOOGLE_DRIVE_UPLOAD_BASE}/files"

        init_resp = self._api_request(
            init_method,
            init_url,
            params={"uploadType": "resumable", "fields": "id,name,size,webViewLink"},
            headers={
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Type": mime_type,
                "X-Upload-Content-Length": str(tamano),
            },
            json=metadata,
        )
        session_uri = init_resp.headers.get("Location") or init_resp.headers.get("location")
        if not session_uri:
            raise ErrorGoogleDrive("Google Drive no devolvió la URL de sesión resumable (Location).")

        offset = 0
        with open(archivo, "rb") as f:
            while offset < tamano:
                if cancel_check and cancel_check():
                    raise ErrorGoogleDrive("Subida cancelada por el administrador.")
                chunk = f.read(RESUMABLE_CHUNK_BYTES)
                if not chunk:
                    break
                fin = offset + len(chunk) - 1
                resp = _request_con_reintento(
                    self._client,
                    "PUT",
                    session_uri,
                    headers={
                        "Content-Type": mime_type,
                        "Content-Length": str(len(chunk)),
                        "Content-Range": f"bytes {offset}-{fin}/{tamano}",
                    },
                    content=chunk,
                )
                if resp.status_code in (200, 201):
                    return resp.json()
                if resp.status_code == 308:
                    offset += len(chunk)
                    continue
                detalle = _extraer_error_google(resp)
                raise ErrorGoogleDrive(
                    f"Error subiendo bloque a Google Drive ({resp.status_code}): {detalle}",
                    status_code=resp.status_code,
                )

        raise ErrorGoogleDrive("La carga resumable finalizó sin respuesta de confirmación de Google Drive.")
