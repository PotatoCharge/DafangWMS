import os
import re
from uuid import uuid4
from fastapi import UploadFile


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
    cliente_limpio = "".join(c for c in str(carpeta_cliente) if c.isalnum() or c in " -_").strip()
    factura_limpia = "".join(c for c in str(carpeta_factura) if c.isalnum() or c in " -_").strip()
    base_path = os.path.join("static", "images", cliente_limpio, factura_limpia)
    os.makedirs(base_path, exist_ok=True)
    nombre = f"{prefijo}_{uuid4().hex[:8]}.jpg"
    ruta_fisica = os.path.join(base_path, nombre)
    try:
        contenido = await upload_file.read()
        with open(ruta_fisica, "wb") as f:
            f.write(contenido)
        return ruta_fisica.replace("\\", "/")
    except Exception:
        return None