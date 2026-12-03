import asyncio
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from app.database import SessionLocal
from app.routes.auth import limiter
from app.auth_cookies import clear_session_cookies, verificar_csrf
from app.models import Usuario
from app.rutas_seguras import (
    EXTENSIONES_IMAGEN_PERMITIDAS,
    MEDIA_TYPES_IMAGEN,
    RutaNoPermitida,
    ruta_bajo,
    sanitizar_carpeta_ruta,
    validar_ruta_relativa,
)
from app.security import (
    get_contexto_archivo,
    get_current_user,
    obtener_permisos_usuario,
    requerir_admin,
    requerir_permiso,
)
from app.routes import importacion, clientes, contenedores, facturas, despachos, pagos, auth, legacy, respaldos
from app.security_tenant import es_usuario_tenant, obtener_codigos_tenant, requerir_no_tenant
from app.services.horario_acceso import HorarioAccesoError
from app.services.legacy_db import (
    CARPETA_FOTOS_ELIMINADAS,
    asegurar_legacy_en_bd,
    legacy_sqlite_disponible,
    obtener_dir_firmas_legacy,
)
from app.services.respaldo_manager import (
    bucle_scheduler_respaldos,
    recuperar_respaldos_interrumpidos,
)

load_dotenv()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Deja Legacy listo y activa el scheduler ligero de respaldos antes de atender peticiones.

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

    # Marcar respaldos interrumpidos por reinicios previos sin bloquear si la tabla aún no fue migrada.
    db_resp = SessionLocal()
    try:
        recuperar_respaldos_interrumpidos(db_resp)
    except Exception:
        db_resp.rollback()
    finally:
        db_resp.close()

    scheduler_task = None
    deshabilitar_scheduler = os.getenv("DISABLE_BACKUP_SCHEDULER", "").strip().lower() in {"1", "true", "yes"}
    if not deshabilitar_scheduler and "pytest" not in sys.modules:
        scheduler_task = asyncio.create_task(bucle_scheduler_respaldos())

    try:
        yield
    finally:
        if scheduler_task is not None:
            scheduler_task.cancel()
            try:
                await scheduler_task
            except asyncio.CancelledError:
                pass


# El esquema se gestiona con Alembic: ejecutar `alembic upgrade head` antes de arrancar.
app = FastAPI(
    title="WMS Logística API",
    dependencies=[Depends(verificar_csrf)],
    lifespan=lifespan,
)

# Integración de SlowAPI para Rate Limiting
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


@app.exception_handler(HorarioAccesoError)
async def manejar_horario_acceso_error(_request: Request, exc: HorarioAccesoError):
    response = JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=exc.headers,
    )
    clear_session_cookies(response)
    response.headers["Cache-Control"] = "no-store"
    return response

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
    request: Request,
    path: str,
    contexto: tuple[Usuario, str] = Depends(get_contexto_archivo),
):
    """Sirve un archivo de ``static/images`` o de las firmas legacy.

    La autorización se decide sobre la **ruta ya resuelta** (realpath), no sobre
    el segmento crudo de la URL. Así un ``..`` (o su forma codificada ``%2e%2e``)
    no puede hacer que el control de tenant vea una carpeta y el sistema abra
    otra.
    """
    current_user, token_type = contexto

    raw_path = request.scope.get("raw_path") or b""
    if isinstance(raw_path, bytes):
        raw_path = raw_path.decode("latin-1", errors="ignore")
    raw_path = str(raw_path).lower()
    if any(marca in raw_path for marca in ("%2f", "%5c", "%00")):
        raise HTTPException(status_code=400, detail="Ruta de archivo inválida.")

    ruta_solicitada = path.lstrip("/")
    try:
        relativo = validar_ruta_relativa(ruta_solicitada)
    except RutaNoPermitida:
        raise HTTPException(status_code=400, detail="Ruta de archivo inválida.")

    partes = relativo.split("/")
    if len(partes) < 4 or partes[0] != "static":
        raise HTTPException(status_code=403, detail="Acceso denegado: ruta fuera de static/images/.")

    tipo = partes[1].casefold()
    if tipo == "images":
        base = Path("static", "images")
        es_legacy_firma = False
    elif tipo == "facturas_firmadas":
        base = Path(obtener_dir_firmas_legacy())
        es_legacy_firma = True
    else:
        raise HTTPException(status_code=403, detail="Acceso denegado: ruta fuera de static/images/.")

    # Estructura mínima: <cliente>/<archivo>. Para imágenes suele ser
    # <cliente>/<factura>/<archivo>, pero se mantiene la compatibilidad.
    relativo_base = "/".join(partes[2:])
    if len(relativo_base.split("/")) < 2:
        raise HTTPException(status_code=403, detail="Estructura de archivo no autorizada.")

    try:
        base_resuelta = base.resolve()
        ruta_fisica = ruta_bajo(base_resuelta, relativo_base)
    except (RutaNoPermitida, OSError, RuntimeError):
        raise HTTPException(status_code=400, detail="Ruta de archivo inválida.")

    try:
        relativo_resuelto = ruta_fisica.relative_to(base_resuelta)
    except ValueError:
        raise HTTPException(status_code=400, detail="Ruta de archivo inválida.")

    if len(relativo_resuelto.parts) < 2:
        raise HTTPException(status_code=403, detail="Estructura de archivo no autorizada.")

    extension = ruta_fisica.suffix.lower()
    if extension not in EXTENSIONES_IMAGEN_PERMITIDAS:
        raise HTTPException(status_code=403, detail="Tipo de archivo no permitido.")

    # La carpeta del cliente sale del path RESUELTO, nunca del segmento crudo.
    carpeta_cliente = relativo_resuelto.parts[0]
    carpeta_cliente_norm = carpeta_cliente.casefold()
    nombre_archivo = ruta_fisica.name.upper()
    permisos = obtener_permisos_usuario(current_user)

    if es_legacy_firma and carpeta_cliente_norm == CARPETA_FOTOS_ELIMINADAS.casefold():
        raise HTTPException(status_code=403, detail="No tienes acceso a fotos archivadas.")

    if carpeta_cliente_norm == "_huerfanas":
        if es_usuario_tenant(current_user):
            raise HTTPException(status_code=403, detail="No tienes acceso a fotos huérfanas.")
    elif es_usuario_tenant(current_user):
        codigos_permitidos = obtener_codigos_tenant(current_user)
        codigos_sanitizados = {
            sanitizar_carpeta_ruta(cod, "")
            for cod in codigos_permitidos
        } | set(codigos_permitidos)
        codigos_sanitizados.discard("")
        if carpeta_cliente not in codigos_sanitizados:
            raise HTTPException(status_code=403, detail="No tienes permiso para ver archivos de este cliente.")

    es_firma = (
        es_legacy_firma
        or nombre_archivo.startswith("FIRMA_")
        or any(parte.casefold() == "firmas" for parte in relativo_resuelto.parts[:-1])
    )
    if token_type == "visor" and not es_firma:
        raise HTTPException(status_code=403, detail="El token del visor solo permite visualizar firmas.")

    if es_firma:
        if not permisos.get("ver_firmas", False):
            raise HTTPException(status_code=403, detail="No tienes permiso para visualizar firmas.")
    elif nombre_archivo.startswith("ITEM_"):
        if not permisos.get("ver_foto_item", False):
            raise HTTPException(status_code=403, detail="No tienes permiso para ver fotos de cajas.")
    elif nombre_archivo.startswith(("INV_", "PDF_INV_")):
        if not permisos.get("ver_foto_factura", False):
            raise HTTPException(status_code=403, detail="No tienes permiso para ver fotos de facturas.")
    elif nombre_archivo.startswith("PAGO_"):
        if not (permisos.get("editar", False) or permisos.get("ver_foto_factura", False)):
            raise HTTPException(status_code=403, detail="No tienes permiso para ver comprobantes de pago.")
    elif carpeta_cliente_norm != "_huerfanas":
        if not permisos.get("ver_foto_factura", False):
            raise HTTPException(status_code=403, detail="No tienes permiso para ver este archivo.")

    if not ruta_fisica.is_file():
        raise HTTPException(status_code=404, detail="Archivo no encontrado.")

    return FileResponse(
        ruta_fisica,
        media_type=MEDIA_TYPES_IMAGEN[extension],
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )

app.include_router(auth.router)
app.include_router(
    facturas.router,
    dependencies=[
        Depends(
            requerir_permiso(
                "mod_facturas", "mod_contenedores", "mod_inventario", "mod_despachos"
            )
        )
    ],
)
app.include_router(legacy.router)
app.include_router(respaldos.router)

app.include_router(
    importacion.router,
    dependencies=[Depends(requerir_permiso("crear")), Depends(requerir_no_tenant)],
)
app.include_router(
    clientes.router,
    dependencies=[
        Depends(
            requerir_permiso(
                "mod_clientes", "mod_usuarios", "mod_contenedores", "mod_inventario", "crear"
            )
        )
    ],
)
app.include_router(
    contenedores.router,
    dependencies=[Depends(requerir_permiso("mod_contenedores", "mod_inventario"))],
)
app.include_router(despachos.router, dependencies=[Depends(requerir_permiso("mod_despachos"))])
app.include_router(
    pagos.router,
    dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)],
)
@app.get("/")
def read_root():
    return {"status": "Servidor WMS modular inicializado", "framework": "FastAPI"}
