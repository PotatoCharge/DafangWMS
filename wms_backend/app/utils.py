import os
from uuid import uuid4
from fastapi import UploadFile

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