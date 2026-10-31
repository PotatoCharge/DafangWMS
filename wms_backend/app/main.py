import os
import sys
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from app.database import SessionLocal
from app.routes.auth import limiter
from app.auth_cookies import verificar_csrf
from app.models import Usuario
from app.security import requerir_admin, requerir_permiso, get_current_user, obtener_permisos_usuario
from app.routes import importacion, clientes, contenedores, facturas, despachos, pagos, auth, legacy
from app.security_tenant import es_usuario_tenant, obtener_codigos_tenant
from app.services.legacy_db import (
    CARPETA_FOTOS_ELIMINADAS,
    asegurar_legacy_en_bd,
    legacy_sqlite_disponible,
    obtener_dir_firmas_legacy,
)

load_dotenv()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Deja Legacy listo antes de atender peticiones.

    Si las tablas legacy están vacías y existe gestor_despachos.db, la migración
    ocurre aquí (una sola vez) en lugar de bloquear la primera visita a la pestaña.
    Si no hay SQLite, no se abre conexión ni se hace trabajo adicional.
    """
    if legacy_sqlite_disponible():
        db = SessionLocal()
        try:
            asegurar_legacy_en_bd(db)
        except Exception as exc:  # No impedir el arranque si el histórico no está disponible.
            db.rollback()
            print(f"AVISO: no se pudo preparar el módulo Legacy al iniciar: {exc}", file=sys.stderr)
        finally:
            db.close()
    yield


# El esquema se gestiona con Alembic: ejecutar `alembic upgrade head` antes de arrancar.
app = FastAPI(
    title="WMS Logística API",
    dependencies=[Depends(verificar_csrf)],
    lifespan=lifespan,
)

# Integración de SlowAPI para Rate Limiting
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

cors_origins_env = os.getenv("CORS_ORIGINS", "https://dafang.felgve.com")
cors_origins = [origin.strip() for origin in cors_origins_env.split(",") if origin.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "X-CSRF-Token", "setup_token"],
    expose_headers=["X-Token-Error"],
)

os.makedirs(os.path.join("static", "images"), exist_ok=True)
os.makedirs(os.path.join("static", "Facturas_Firmadas"), exist_ok=True)


@app.get("/archivos/{path:path}")
def obtener_archivo_protegido(
    path: str,
    current_user: Usuario = Depends(get_current_user)
):
    ruta_limpia = path.lstrip("/").replace("\\", "/")
    es_legacy_firma = ruta_limpia.startswith("static/Facturas_Firmadas/") or ruta_limpia.startswith("static/facturas_firmadas/")

    if not ruta_limpia.startswith("static/images/") and not es_legacy_firma:
        raise HTTPException(status_code=403, detail="Acceso denegado: ruta fuera de static/images/.")

    if es_legacy_firma:
        dir_firmas = str(obtener_dir_firmas_legacy())
        base_dir = os.path.realpath(dir_firmas)
        rel_subpath = "/".join(ruta_limpia.split("/")[2:])
        ruta_fisica = os.path.realpath(os.path.join(dir_firmas, rel_subpath))
    else:
        base_dir = os.path.realpath(os.path.join("static", "images"))
        ruta_fisica = os.path.realpath(ruta_limpia)

    if os.path.commonpath([base_dir, ruta_fisica]) != base_dir:
        raise HTTPException(status_code=400, detail="Ruta de archivo inválida.")

    partes = ruta_limpia.split("/")
    # Estructura esperada:
    # - static/images/<codigo_cliente>/<numero_factura>/...
    # - static/Facturas_Firmadas/<codigo_cliente>/<archivo>
    if len(partes) < 4:
        raise HTTPException(status_code=403, detail="Estructura de archivo no autorizada.")

    carpeta_cliente = partes[2]
    nombre_archivo = partes[-1].upper()
    permisos = obtener_permisos_usuario(current_user)

    if es_legacy_firma and carpeta_cliente == CARPETA_FOTOS_ELIMINADAS:
        raise HTTPException(status_code=403, detail="No tienes acceso a fotos archivadas.")

    if carpeta_cliente == "_huerfanas":
        if es_usuario_tenant(current_user):
            raise HTTPException(status_code=403, detail="No tienes acceso a fotos huérfanas.")
    else:
        if es_usuario_tenant(current_user):
            codigos_permitidos = obtener_codigos_tenant(current_user)
            codigos_sanitizados = {
                "".join(c for c in str(cod) if c.isalnum() or c in " -_").strip()
                for cod in codigos_permitidos
            } | set(codigos_permitidos)
            if carpeta_cliente not in codigos_sanitizados:
                raise HTTPException(status_code=403, detail="No tienes permiso para ver archivos de este cliente.")

    if es_legacy_firma or "/firmas/" in ruta_limpia or nombre_archivo.startswith("FIRMA_"):
        if not permisos.get("ver_firmas", False):
            raise HTTPException(status_code=403, detail="No tienes permiso para visualizar firmas.")
    elif nombre_archivo.startswith("ITEM_"):
        if not permisos.get("ver_foto_item", False):
            raise HTTPException(status_code=403, detail="No tienes permiso para ver fotos de cajas.")
    elif nombre_archivo.startswith("INV_"):
        if not permisos.get("ver_foto_factura", False):
            raise HTTPException(status_code=403, detail="No tienes permiso para ver fotos de facturas.")

    if not os.path.isfile(ruta_fisica):
        raise HTTPException(status_code=404, detail="Archivo no encontrado.")

    return FileResponse(ruta_fisica)

app.include_router(auth.router)
app.include_router(facturas.router)
app.include_router(legacy.router)

app.include_router(importacion.router, dependencies=[Depends(requerir_permiso("crear", "editar"))])
app.include_router(clientes.router, dependencies=[Depends( get_current_user )])
app.include_router(contenedores.router, dependencies=[Depends( get_current_user )])
app.include_router(despachos.router, dependencies=[Depends(requerir_permiso("mod_despachos", "editar"))])
app.include_router(pagos.router, dependencies=[Depends(requerir_permiso("editar"))])
@app.get("/")
def read_root():
    return {"status": "Servidor WMS modular inicializado", "framework": "FastAPI"}
