import os
import re
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4
from fastapi import HTTPException, UploadFile

from app.rutas_seguras import (
    EXTENSIONES_IMAGEN_PERMITIDAS,
    sanitizar_carpeta_ruta,
    sanitizar_prefijo_archivo,
    validar_bytes_imagen,
)

MAX_UPLOAD_IMAGE_BYTES = 15 * 1024 * 1024  # 15 MB
_UPLOAD_CHUNK_BYTES = 64 * 1024
_EXCEL_PREFIJOS_PELIGROSOS = ("=", "+", "-", "@", "\t", "\r")


def sanitizar_celda_excel(valor):
    """Neutraliza fórmulas peligrosas (CSV/Excel Formula Injection) en cadenas de texto."""
    if not isinstance(valor, str) or not valor:
        return valor
    if valor[0] in _EXCEL_PREFIJOS_PELIGROSOS:
        return f"'{valor}"
    return valor


def sanitizar_nombre_hoja_excel(nombre: str, usados: set[str], fallback: str = "Hoja") -> str:
    """Genera un título válido para openpyxl (<=31 chars, sin \\ / * ? : [ ]) y sin duplicados."""
    limpio = re.sub(r"[\\/*?:\[\]]+", "_", str(nombre or "")).strip() or fallback
    base = limpio[:31]
    candidato = base
    indice = 2
    while candidato.casefold() in usados:
        sufijo = f"_{indice}"
        candidato = f"{base[:31 - len(sufijo)]}{sufijo}"
        indice += 1
    usados.add(candidato.casefold())
    return candidato


def header_content_disposition(nombre_archivo: str) -> str:
    """Construye un Content-Disposition seguro (ASCII + RFC 5987) resistente a inyección y Unicode."""
    limpio = re.sub(r'[\r\n"\\/]+', "_", str(nombre_archivo or "archivo")).strip() or "archivo"
    ascii_safe = "".join(c if (32 <= ord(c) < 127 and c not in ';,"') else "_" for c in limpio).strip("._ ")
    if not ascii_safe:
        ascii_safe = "archivo"
    encoded = quote(limpio, safe="")
    return f'attachment; filename="{ascii_safe}"; filename*=UTF-8\'\'{encoded}'


async def leer_upload_con_limite(
    upload_file: UploadFile,
    max_bytes: int = MAX_UPLOAD_IMAGE_BYTES,
    etiqueta: str = "El archivo",
) -> bytes:
    """Lee un UploadFile por chunks rechazando con HTTP 413 en cuanto supera ``max_bytes``."""
    chunks: list[bytes] = []
    total = 0
    while True:
        try:
            trozo = await upload_file.read(_UPLOAD_CHUNK_BYTES)
        except TypeError:
            datos = await upload_file.read()
            if len(datos) > max_bytes:
                mb = max_bytes // (1024 * 1024)
                raise HTTPException(
                    status_code=413,
                    detail=f"{etiqueta} supera el tamaño máximo permitido ({mb} MB).",
                )
            return datos
        if not trozo:
            break
        total += len(trozo)
        if total > max_bytes:
            mb = max_bytes // (1024 * 1024)
            raise HTTPException(
                status_code=413,
                detail=f"{etiqueta} supera el tamaño máximo permitido ({mb} MB).",
            )
        chunks.append(trozo)
    return b"".join(chunks)


def formatear_hora_12h(hora):
    """Devuelve la hora de salida en formato de 12 horas con AM/PM.

    Acepta "HH:MM" o "hh:mm AM/PM" (también con puntos: "a.m."). Los registros
    antiguos guardados en formato de 24 horas se convierten, de modo que la
    interfaz, el PDF y el Excel muestren siempre la hora con AM/PM. Si el texto
    no se reconoce, se devuelve tal cual para no perder información.
    """
    texto = str(hora or "").strip()
    if not texto:
        return ""

    coincidencia = re.match(
        r"^(\d{1,2}):(\d{2})(?:\s*([AaPp])\.?[Mm]\.?)?$", texto
    )
    if not coincidencia:
        return texto

    horas = int(coincidencia.group(1))
    minutos = int(coincidencia.group(2))
    sufijo = (coincidencia.group(3) or "").upper()
    if sufijo == "P" and horas < 12:
        horas += 12
    elif sufijo == "A" and horas == 12:
        horas = 0

    if not (0 <= horas <= 23 and 0 <= minutos <= 59):
        return texto

    periodo = "AM" if horas < 12 else "PM"
    hora_12 = horas % 12 or 12
    return f"{hora_12:02d}:{minutos:02d} {periodo}"


async def guardar_uploadfile(upload_file: UploadFile, prefijo: str, carpeta_cliente: str, carpeta_factura: str):
    if not upload_file or not getattr(upload_file, "filename", None):
        return None

    ext = Path(str(upload_file.filename)).suffix.lower()
    if ext not in EXTENSIONES_IMAGEN_PERMITIDAS:
        raise HTTPException(
            status_code=415,
            detail="Tipo de archivo no permitido. Solo se aceptan imágenes JPG, PNG o WEBP.",
        )

    contenido = await leer_upload_con_limite(upload_file, MAX_UPLOAD_IMAGE_BYTES, "La imagen")
    if not contenido or not validar_bytes_imagen(contenido, ext):
        raise HTTPException(
            status_code=415,
            detail="El archivo no corresponde a una imagen válida (JPG, PNG o WEBP).",
        )

    cliente_limpio = sanitizar_carpeta_ruta(carpeta_cliente, "N_A")
    factura_limpia = sanitizar_carpeta_ruta(carpeta_factura, "SIN_FACTURA")
    prefijo_limpio = sanitizar_prefijo_archivo(prefijo, "IMG")
    base_path = os.path.join("static", "images", cliente_limpio, factura_limpia)
    os.makedirs(base_path, exist_ok=True)
    nombre = f"{prefijo_limpio}_{uuid4().hex[:8]}{ext}"
    ruta_fisica = os.path.join(base_path, nombre)
    try:
        with open(ruta_fisica, "wb") as f:
            f.write(contenido)
        return ruta_fisica.replace("\\", "/")
    except OSError as exc:
        raise HTTPException(status_code=500, detail="No se pudo guardar la imagen en disco.") from exc