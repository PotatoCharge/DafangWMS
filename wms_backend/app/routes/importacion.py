import asyncio
from decimal import Decimal, ROUND_HALF_UP
import io
import json
import math
import os
import zipfile
from pathlib import Path
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Request
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import (
    Cliente,
    Contenedor,
    FacturaInventario,
    FotoComprobanteHuerfana,
    ItemFactura,
    PagoFactura,
    PaqueteImportado,
    utcnow,
)
from app.rutas_seguras import (
    EXTENSIONES_IMAGEN_PERMITIDAS,
    RutaNoPermitida,
    borrar_imagen_segura,
    ruta_bajo,
    ruta_bajo_prefijo,
    ruta_de_huerfana,
    validar_bytes_imagen,
)
from app.services.recalcular import recalcular_estado_factura
from app.utils import guardar_uploadfile, leer_upload_con_limite

router = APIRouter(prefix="/api/inventario", tags=["Importación"])

MAX_ZIP_BYTES = 500 * 1024 * 1024            # 500 MB comprimidos
MAX_ZIP_ENTRIES = 5000                       # Máximo de archivos dentro del ZIP
MAX_ZIP_UNCOMPRESSED_BYTES = 1500 * 1024 * 1024  # 1500 MB descomprimidos totales
MAX_ZIP_ENTRY_BYTES = 20 * 1024 * 1024       # 20 MB por entrada individual
MAX_ZIP_COMPRESSION_RATIO = 100.0            # Ratio máximo para entradas > 1 MB
_UMBRAL_RATIO_BYTES = 1024 * 1024


def _leer_miembro_zip_acotado(z: zipfile.ZipFile, info: zipfile.ZipInfo, max_bytes: int) -> bytes:
    """Lee una entrada del ZIP garantizando que el flujo real nunca exceda ``max_bytes``."""
    with z.open(info, "r") as stream:
        datos = stream.read(max_bytes + 1)
    if len(datos) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail="Una entrada del paquete ZIP excede el tamaño máximo permitido.",
        )
    return datos


def _validar_limites_zip(z: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    """Protege contra bombas ZIP validando conteo, tamaño y ratio antes de descomprimir."""
    infos = z.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        raise HTTPException(
            status_code=413,
            detail="El archivo ZIP contiene demasiadas entradas.",
        )
    total_descomprimido = 0
    mapa: dict[str, zipfile.ZipInfo] = {}
    for info in infos:
        if info.is_dir():
            continue
        if info.file_size > MAX_ZIP_ENTRY_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Una entrada del archivo ZIP supera el tamaño máximo permitido.",
            )
        total_descomprimido += info.file_size
        if total_descomprimido > MAX_ZIP_UNCOMPRESSED_BYTES:
            raise HTTPException(
                status_code=413,
                detail="El tamaño descomprimido del paquete ZIP excede el límite permitido.",
            )
        if info.file_size > _UMBRAL_RATIO_BYTES:
            if info.compress_size <= 0 or (info.file_size / info.compress_size) > MAX_ZIP_COMPRESSION_RATIO:
                raise HTTPException(
                    status_code=400,
                    detail="Ratio de compresión sospechoso detectado en el paquete ZIP.",
                )
        mapa[info.filename.lstrip("/")] = info
    return mapa


def _parsear_y_validar_zip(zip_bytes: bytes) -> tuple[dict, list[tuple[Path, bytes]]]:
    """Valida el ZIP, su manifiesto y los magic bytes de las imágenes en un hilo worker."""
    try:
        z = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
    except zipfile.BadZipFile as exc:
        raise HTTPException(status_code=400, detail="El archivo subido no es un ZIP válido.") from exc

    with z:
        infos_por_norm = _validar_limites_zip(z)
        nombres_zip = z.namelist()
        if "manifest.json" not in infos_por_norm:
            raise HTTPException(status_code=400, detail="El archivo ZIP no contiene un 'manifest.json' válido.")

        manifest_bytes = _leer_miembro_zip_acotado(z, infos_por_norm["manifest.json"], MAX_ZIP_ENTRY_BYTES)
        try:
            manifest = json.loads(manifest_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail="El archivo 'manifest.json' está corrupto o no es JSON UTF-8 válido.") from exc

        rutas_declaradas = _validar_rutas_manifest(manifest, set(infos_por_norm.keys()))

        # Validar todas las entradas bajo static/images/ antes de extraer nada
        for member in nombres_zip:
            if member.startswith("static/images/") and not member.endswith("/"):
                relativo = member[len("static/images/"):]
                try:
                    ruta_check = ruta_bajo(BASE_IMAGENES, relativo)
                except RutaNoPermitida as exc:
                    raise HTTPException(
                        status_code=400,
                        detail="Path traversal detectado en el archivo ZIP.",
                    ) from exc
                if ruta_check.suffix.lower() not in EXTENSIONES_IMAGEN_PERMITIDAS:
                    raise HTTPException(
                        status_code=400,
                        detail="El archivo ZIP contiene formatos de archivo no permitidos.",
                    )

        archivos_por_extraer: list[tuple[Path, bytes]] = []
        total_real = 0
        for ruta_norm in sorted(rutas_declaradas):
            info = infos_por_norm[ruta_norm]
            relativo = ruta_norm[len("static/images/"):]
            try:
                ruta_destino = ruta_bajo(BASE_IMAGENES, relativo)
            except RutaNoPermitida as exc:
                raise HTTPException(
                    status_code=400,
                    detail="Path traversal detectado en el archivo ZIP.",
                ) from exc
            contenido_img = _leer_miembro_zip_acotado(z, info, MAX_ZIP_ENTRY_BYTES)
            total_real += len(contenido_img)
            if total_real > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="El contenido descomprimido del paquete ZIP excede el límite permitido.",
                )
            if not validar_bytes_imagen(contenido_img, ruta_destino.suffix.lower()):
                raise HTTPException(
                    status_code=400,
                    detail="El paquete contiene una imagen inválida o corrupta.",
                )
            archivos_por_extraer.append((ruta_destino, contenido_img))

    return manifest, archivos_por_extraer


def _huella_items(items: list[dict]) -> tuple:
    return tuple(sorted((it.get("descripcion_original") or "", safe_int(it.get("cantidad")), it.get("medida") or "") for it in items))


def _huella_items_db(items_db) -> tuple:
    return tuple(sorted((it.descripcion_original or "", it.cantidad, it.medidas_caja or "") for it in items_db))

BASE_IMAGENES = Path("static", "images")
PREFIJO_IMAGENES = "static/images"

_PREFIJOS_FOTO_FACTURA = ("INV_", "PDF_INV_")
_PREFIJOS_FOTO_ITEM = ("ITEM_",)
_PREFIJOS_HUERFANA = ("HUERFANA_", "PDF_HUERFANA_PAG_")
_CARPETAS_RESERVADAS_FACTURA = frozenset({"_huerfanas", "firmas"})


def _nombre_archivo(ruta: str) -> str:
    return str(ruta or "").replace("\\", "/").rsplit("/", 1)[-1].upper()


def _exigir_nombre_generado(ruta: str, prefijos) -> None:
    if not _nombre_archivo(ruta).startswith(tuple(prefijos)):
        raise HTTPException(
            status_code=400,
            detail="El paquete contiene nombres de archivo no generados por el servidor.",
        )


def _validar_ruta_imagen_manifest(
    ruta_raw,
    prefijos,
    miembros_zip: set[str],
    *,
    es_huerfana: bool = False,
) -> str:
    if not isinstance(ruta_raw, str) or not ruta_raw.strip():
        raise HTTPException(status_code=400, detail="El paquete contiene rutas de archivo no permitidas.")

    ruta_norm = ruta_raw.strip().lstrip("/")
    try:
        if es_huerfana:
            destino = ruta_de_huerfana(ruta_norm)
        else:
            destino = ruta_bajo_prefijo(BASE_IMAGENES, ruta_norm, PREFIJO_IMAGENES)
            rel = destino.relative_to(BASE_IMAGENES.resolve())
            if not rel.parts or rel.parts[0].casefold() in _CARPETAS_RESERVADAS_FACTURA:
                raise HTTPException(
                    status_code=400,
                    detail="El paquete contiene rutas de archivo en carpetas reservadas.",
                )
    except RutaNoPermitida as exc:
        raise HTTPException(
            status_code=400,
            detail="El paquete contiene rutas de archivo no permitidas.",
        ) from exc

    _exigir_nombre_generado(ruta_norm, prefijos)
    if destino.suffix.lower() not in EXTENSIONES_IMAGEN_PERMITIDAS:
        raise HTTPException(
            status_code=400,
            detail="El paquete contiene archivos con extensión no permitida.",
        )
    if ruta_norm not in miembros_zip:
        raise HTTPException(
            status_code=400,
            detail="El manifiesto referencia una imagen que no existe dentro del archivo ZIP.",
        )
    return ruta_norm


def _validar_rutas_manifest(manifest, miembros_zip: Optional[set[str]] = None) -> set[str]:
    """Rechaza rutas del manifiesto fuera de raíces permitidas, con extensión peligrosa
    o inexistentes en el ZIP subido (evita path traversal, XSS y secuestro de rutas)."""
    if not isinstance(manifest, dict):
        raise HTTPException(status_code=400, detail="El manifiesto no es un objeto JSON válido.")

    facturas = manifest.get("facturas")
    if facturas is None:
        facturas = []
    huerfanas = manifest.get("huerfanas")
    if huerfanas is None:
        huerfanas = []
    if not isinstance(facturas, list) or not isinstance(huerfanas, list):
        raise HTTPException(status_code=400, detail="El manifiesto tiene una estructura no válida.")

    conjunto_zip = miembros_zip if miembros_zip is not None else set()
    rutas_declaradas: set[str] = set()

    for fac in facturas:
        if not isinstance(fac, dict):
            raise HTTPException(status_code=400, detail="El manifiesto tiene una factura no válida.")

        foto_factura = fac.get("foto_factura_url")
        if foto_factura:
            rutas_declaradas.add(
                _validar_ruta_imagen_manifest(
                    foto_factura, _PREFIJOS_FOTO_FACTURA, conjunto_zip, es_huerfana=False
                )
            )

        items = fac.get("items")
        if items is None:
            items = []
        if not isinstance(items, list):
            raise HTTPException(status_code=400, detail="El manifiesto tiene una lista de ítems no válida.")
        for item in items:
            if not isinstance(item, dict):
                raise HTTPException(status_code=400, detail="El manifiesto tiene un ítem no válido.")
            foto_item = item.get("foto_articulo_url")
            if foto_item:
                rutas_declaradas.add(
                    _validar_ruta_imagen_manifest(
                        foto_item, _PREFIJOS_FOTO_ITEM, conjunto_zip, es_huerfana=False
                    )
                )

    for huerfana in huerfanas:
        if not isinstance(huerfana, dict):
            raise HTTPException(status_code=400, detail="El manifiesto tiene una huérfana no válida.")
        ruta = huerfana.get("ruta_foto")
        if not isinstance(ruta, str) or not ruta.strip():
            raise HTTPException(
                status_code=400,
                detail="Cada foto huérfana del manifiesto debe indicar una 'ruta_foto' válida.",
            )
        rutas_declaradas.add(
            _validar_ruta_imagen_manifest(
                ruta, _PREFIJOS_HUERFANA, conjunto_zip, es_huerfana=True
            )
        )

    return rutas_declaradas


def _recalcular_estado_pago_grupo(db: Session, cliente_id: int, numero_factura: str) -> None:
    """Si la factura comercial ya tiene pagos registrados, sincroniza estado_pago en todas sus partes."""
    from app.routes.pagos import _a_decimal, _estado as _estado_pago

    pagado_raw = db.query(func.coalesce(func.sum(PagoFactura.monto), 0)).filter(
        PagoFactura.cliente_id == cliente_id,
        PagoFactura.numero_factura == numero_factura,
    ).scalar()
    pagado_val = _a_decimal(pagado_raw)
    if pagado_val <= Decimal("0.00"):
        return

    filas = db.query(FacturaInventario).filter(
        FacturaInventario.cliente_id == cliente_id,
        FacturaInventario.numero_factura == numero_factura,
    ).all()
    total = sum((_a_decimal(f.monto_mercancia) for f in filas), Decimal("0.00")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    estado = _estado_pago(total, pagado_val)
    for f in filas:
        f.estado_pago = estado


def safe_float(val) -> float:
    if val is None or isinstance(val, bool):
        return 0.0
    try:
        s = str(val).strip()
        if not s:
            return 0.0
        num = float(s)
        if not math.isfinite(num) or num < 0:
            return 0.0
        return num
    except (ValueError, TypeError, OverflowError):
        return 0.0


def safe_int(val) -> int:
    if val is None or isinstance(val, bool):
        return 0
    try:
        s = str(val).strip()
        if not s:
            return 0
        num = float(s)
        if not math.isfinite(num) or num < 0:
            return 0
        return int(num)
    except (ValueError, TypeError, OverflowError):
        return 0


@router.post("/upload-paquete/")
async def upload_paquete_preprocesado(
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    if not file or not getattr(file, "filename", None) or not str(file.filename).lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="El archivo debe ser un paquete .zip generado localmente.")

    archivos_escritos_nuevos: list[Path] = []
    try:
        zip_bytes = await leer_upload_con_limite(file, MAX_ZIP_BYTES, "El paquete ZIP")
        manifest, archivos_por_extraer = await asyncio.to_thread(_parsear_y_validar_zip, zip_bytes)

        file_hash = manifest.get("import_hash")
        cont_data = manifest.get("contenedor")
        if cont_data is None:
            cont_data = {}
        if not isinstance(cont_data, dict):
            raise HTTPException(status_code=400, detail="El paquete tiene datos de contenedor inválidos.")
        numero_interno = str(cont_data.get("numero_interno") or "").strip().upper()

        if not numero_interno:
            raise HTTPException(status_code=400, detail="El paquete no especifica un número de contenedor.")

        # 1. Crear o recuperar el Contenedor
        contenedor_actual = db.query(Contenedor).filter(Contenedor.numero_interno == numero_interno).first()
        serial_cont = str(cont_data.get("serial")).strip() if cont_data.get("serial") is not None else None
        if not contenedor_actual:
            contenedor_actual = Contenedor(numero_interno=numero_interno, serial=serial_cont or None)
            db.add(contenedor_actual)
            db.flush()
        elif serial_cont and not contenedor_actual.serial:
            contenedor_actual.serial = serial_cont

        # Verificar idempotencia en la tabla de paquetes importados
        if file_hash:
            ya_importado = db.query(PaqueteImportado).filter(
                PaqueteImportado.import_hash == str(file_hash),
                PaqueteImportado.contenedor_id == contenedor_actual.id
            ).first()
            if ya_importado:
                return {
                    "mensaje": "Este paquete ya fue importado previamente en este contenedor.",
                    "n_interno_contenedor": numero_interno,
                    "numero_interno": numero_interno,
                    "facturas_procesadas": 0,
                    "articulos_procesados": 0,
                    "clientes_creados": 0,
                    "duplicados_saltados": 1
                }

        # 2. Insertar Clientes, Facturas, Ítems (con Pesos) y Fotos Huérfanas
        clientes_creados = 0
        facturas_procesadas = 0
        articulos_procesados = 0
        duplicados_saltados = 0
        estado_inicial_factura = (
            "Por Confirmar" if contenedor_actual.estado == "Recibida" else "En Tránsito"
        )

        facturas_lista = manifest.get("facturas")
        if facturas_lista is None:
            facturas_lista = []

        for fac_data in facturas_lista:
            cli_info = fac_data.get("cliente")
            if cli_info is None:
                cli_info = {}
            if not isinstance(cli_info, dict):
                raise HTTPException(status_code=400, detail="Una factura del manifiesto tiene datos de cliente inválidos.")
            cod_cli = str(cli_info.get("codigo") or "DESCONOCIDO").strip() or "DESCONOCIDO"
            nom_cli = str(cli_info.get("nombre") or f"Cliente {cod_cli}").strip() or f"Cliente {cod_cli}"
            tel_cli_raw = cli_info.get("telefono")
            tel_cli = str(tel_cli_raw).strip() if tel_cli_raw is not None and str(tel_cli_raw).strip() else None

            cliente_db = db.query(Cliente).filter(Cliente.codigo_cliente == cod_cli).first()
            if not cliente_db:
                cliente_db = Cliente(codigo_cliente=cod_cli, nombre=nom_cli, telefono=tel_cli)
                db.add(cliente_db)
                db.flush()
                clientes_creados += 1
            elif tel_cli:
                existentes = set((cliente_db.telefono or "").split(" / ")) - {""}
                nuevos = set(tel_cli.split(" / "))
                merged = " / ".join(sorted(existentes | nuevos))
                if merged and merged != (cliente_db.telefono or ""):
                    cliente_db.telefono = merged

            inv_no_raw = fac_data.get("numero_factura")
            inv_no = str(inv_no_raw).strip() if inv_no_raw is not None else ""
            if not inv_no:
                raise HTTPException(status_code=400, detail="Una factura del manifiesto no tiene número de factura.")

            from app.routes.pagos import _a_decimal

            items_data = fac_data.get("items") or []
            nota_paquete_raw = fac_data.get("notas_faltante")
            nota_paquete = str(nota_paquete_raw) if nota_paquete_raw is not None else None
            cant_fac = safe_int(fac_data.get("cantidad_esperada"))
            monto_fac = _a_decimal(safe_float(fac_data.get("monto_mercancia")))
            cbm_fac = round(safe_float(fac_data.get("cbm_total")), 4)

            # Buscar por (cliente_id, numero_factura, contenedor_id) para no fusionar clientes distintos
            factura_ex = db.query(FacturaInventario).filter(
                FacturaInventario.cliente_id == cliente_db.id,
                FacturaInventario.numero_factura == inv_no,
                FacturaInventario.contenedor_id == contenedor_actual.id,
            ).first()

            if factura_ex:
                if items_data and _huella_items(items_data) == _huella_items_db(factura_ex.items):
                    duplicados_saltados += 1
                    continue
                if (
                    not items_data
                    and not factura_ex.items
                    and int(factura_ex.cantidad_esperada or 0) == cant_fac
                    and _a_decimal(factura_ex.monto_mercancia) == monto_fac
                    and round(float(factura_ex.cbm_total or 0.0), 4) == cbm_fac
                ):
                    duplicados_saltados += 1
                    continue

                factura_ex.cantidad_esperada = (factura_ex.cantidad_esperada or 0) + cant_fac
                factura_ex.monto_mercancia = (_a_decimal(factura_ex.monto_mercancia) + monto_fac).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                factura_ex.cbm_total = round((factura_ex.cbm_total or 0.0) + cbm_fac, 4)
                if not factura_ex.foto_factura_url and fac_data.get("foto_factura_url"):
                    factura_ex.foto_factura_url = fac_data.get("foto_factura_url")
                if nota_paquete:
                    if factura_ex.notas_faltante and nota_paquete not in factura_ex.notas_faltante:
                        factura_ex.notas_faltante = f"{factura_ex.notas_faltante} | {nota_paquete}"
                    elif not factura_ex.notas_faltante:
                        factura_ex.notas_faltante = nota_paquete
                target_fac = factura_ex
            else:
                target_fac = FacturaInventario(
                    cliente_id=cliente_db.id,
                    contenedor_id=contenedor_actual.id,
                    numero_factura=inv_no,
                    monto_mercancia=monto_fac,
                    cbm_total=cbm_fac,
                    cantidad_esperada=cant_fac,
                    estado_llegada=estado_inicial_factura,
                    foto_factura_url=fac_data.get("foto_factura_url"),
                    notas_faltante=nota_paquete,
                )
                db.add(target_fac)
                db.flush()
                facturas_procesadas += 1

            for it in items_data:
                db.add(ItemFactura(
                    factura_id=target_fac.id,
                    descripcion_original=it.get("descripcion_original"),
                    descripcion_traducida=it.get("descripcion_traducida"),
                    cantidad=safe_int(it.get("cantidad")),
                    cantidad_recibida=0,
                    medidas_caja=it.get("medida"),
                    cbm_caja=safe_float(it.get("cbm")),
                    peso_unitario=safe_float(it.get("peso_unitario")),
                    peso_total=safe_float(it.get("peso_total")),
                    foto_articulo_url=it.get("foto_articulo_url"),
                ))
                articulos_procesados += 1

            db.flush()
            if factura_ex is not None:
                db.expire(factura_ex, ["items"])
                recalcular_estado_factura(factura_ex, db)
                _recalcular_estado_pago_grupo(db, cliente_db.id, inv_no)

        huerfanas_existentes = {
            ruta
            for (ruta,) in db.query(FotoComprobanteHuerfana.ruta_foto)
            .filter(FotoComprobanteHuerfana.contenedor_id == contenedor_actual.id)
            .all()
        }
        huerfanas_lista = manifest.get("huerfanas")
        if huerfanas_lista is None:
            huerfanas_lista = []
        for h_data in huerfanas_lista:
            ruta_h = h_data["ruta_foto"].strip().lstrip("/")
            if ruta_h in huerfanas_existentes:
                continue
            huerfanas_existentes.add(ruta_h)
            fila_raw = h_data.get("fila_excel")
            fila_val = safe_int(fila_raw) if fila_raw is not None else None
            db.add(FotoComprobanteHuerfana(
                contenedor_id=contenedor_actual.id,
                ruta_foto=ruta_h,
                numero_ocr=str(h_data.get("numero_ocr")) if h_data.get("numero_ocr") is not None else None,
                fila_excel=fila_val,
            ))

        # Registrar el paquete completo como importado
        if file_hash:
            db.add(PaqueteImportado(
                import_hash=str(file_hash),
                contenedor_id=contenedor_actual.id
            ))

        # Escribir las imágenes validadas justo antes del commit final
        for ruta_destino, contenido_img in archivos_por_extraer:
            existia = ruta_destino.exists()
            os.makedirs(ruta_destino.parent, exist_ok=True)
            with open(ruta_destino, "wb") as img_out:
                img_out.write(contenido_img)
            if not existia:
                archivos_escritos_nuevos.append(ruta_destino)

        db.commit()

        stats_paquete = manifest.get("stats") if isinstance(manifest.get("stats"), dict) else {}
        return {
            "mensaje": f"Paquete del contenedor {numero_interno} importado de forma instantánea.",
            "n_interno_contenedor": numero_interno,
            "numero_interno": numero_interno,
            "clientes_creados": clientes_creados,
            "facturas_procesadas": facturas_procesadas,
            "articulos_procesados": articulos_procesados,
            "filas_leidas": stats_paquete.get("filas_leidas", 0),
            "duplicados_saltados": duplicados_saltados + stats_paquete.get("duplicados_saltados", 0),
            "errores": stats_paquete.get("errores", []),
            "warnings": stats_paquete.get("warnings", []),
        }

    except HTTPException:
        db.rollback()
        for ruta_nueva in archivos_escritos_nuevos:
            try:
                ruta_nueva.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    except IntegrityError:
        db.rollback()
        for ruta_nueva in archivos_escritos_nuevos:
            try:
                ruta_nueva.unlink(missing_ok=True)
            except OSError:
                pass
        raise HTTPException(
            status_code=409,
            detail="Conflicto de duplicidad: una factura o paquete ya existe en este contenedor."
        )
    except Exception:
        db.rollback()
        for ruta_nueva in archivos_escritos_nuevos:
            try:
                ruta_nueva.unlink(missing_ok=True)
            except OSError:
                pass
        raise HTTPException(status_code=500, detail="Error interno al importar el paquete ZIP.")


@router.post("/factura-manual/")
async def crear_factura_manual(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    datos_json = form.get("datos")
    if not datos_json or not isinstance(datos_json, str):
        raise HTTPException(400, "Faltan datos de la factura")
    try:
        datos = json.loads(datos_json)
    except json.JSONDecodeError:
        raise HTTPException(400, "El formato JSON de los datos es inválido.")

    if not isinstance(datos, dict):
        raise HTTPException(400, "Los datos de la factura deben ser un objeto JSON válido.")

    num_contenedor = str(datos.get("contenedor") or "").strip().upper()
    factura_info = datos.get("factura")
    cliente_info = datos.get("cliente")
    items_lista = datos.get("items")
    if items_lista is None:
        items_lista = []

    if not num_contenedor:
        raise HTTPException(400, "El número de contenedor es obligatorio.")
    if not isinstance(factura_info, dict):
        raise HTTPException(400, "Faltan los datos de la factura.")
    if not isinstance(cliente_info, dict):
        raise HTTPException(400, "Faltan los datos del cliente.")
    if not isinstance(items_lista, list) or any(not isinstance(it, dict) for it in items_lista):
        raise HTTPException(400, "La lista de artículos es inválida.")

    num_factura = str(factura_info.get("numero") or "").strip()
    codigo_cliente = str(cliente_info.get("codigo") or "").strip()
    nombre_cliente = str(cliente_info.get("nombre") or "").strip()
    if not num_factura:
        raise HTTPException(400, "El número de factura es obligatorio.")
    if not codigo_cliente or not nombre_cliente:
        raise HTTPException(400, "El código y el nombre del cliente son obligatorios.")

    tel_raw = cliente_info.get("telefono")
    tel_limpio = str(tel_raw).strip() if tel_raw is not None and str(tel_raw).strip() else None

    archivos_subidos: list[str] = []
    try:
        contenedor_db = db.query(Contenedor).filter(Contenedor.numero_interno == num_contenedor).first()
        if not contenedor_db:
            contenedor_db = Contenedor(
                numero_interno=num_contenedor,
                estado="Recibida",
                fecha_llegada_fisica=utcnow(),
            )
            db.add(contenedor_db)
            db.flush()

        cliente_db = db.query(Cliente).filter(Cliente.codigo_cliente == codigo_cliente).first()
        if not cliente_db:
            cliente_db = Cliente(
                codigo_cliente=codigo_cliente,
                nombre=nombre_cliente,
                telefono=tel_limpio,
            )
            db.add(cliente_db)
            db.flush()
        elif tel_limpio and tel_limpio not in (cliente_db.telefono or ""):
            cliente_db.telefono = (
                f"{cliente_db.telefono} / {tel_limpio}"
                if cliente_db.telefono
                else tel_limpio
            )

        factura_existente = db.query(FacturaInventario).filter(
            FacturaInventario.cliente_id == cliente_db.id,
            FacturaInventario.numero_factura == num_factura,
            FacturaInventario.contenedor_id == contenedor_db.id,
        ).first()
        if factura_existente:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="La factura ya existe para este cliente en este contenedor",
            )

        from app.routes.pagos import _a_decimal

        total_esperadas = sum(safe_int(it.get("cantidad")) for it in items_lista)
        factura_db = FacturaInventario(
            cliente_id=cliente_db.id,
            contenedor_id=contenedor_db.id,
            numero_factura=num_factura,
            monto_mercancia=_a_decimal(safe_float(factura_info.get("monto"))),
            cbm_total=round(safe_float(factura_info.get("cbm")), 4),
            cantidad_esperada=total_esperadas,
            cantidad_recibida=total_esperadas,
            estado_llegada="Recibida",
        )
        db.add(factura_db)
        db.flush()

        foto_factura = form.get("foto_factura")
        if foto_factura and getattr(foto_factura, "filename", None):
            ruta_foto = await guardar_uploadfile(foto_factura, f"INV_{num_factura}", codigo_cliente, num_factura)
            if ruta_foto:
                archivos_subidos.append(ruta_foto)
                factura_db.foto_factura_url = ruta_foto

        for idx, item in enumerate(items_lista):
            foto_item = form.get(f"foto_item_{idx}")
            ruta_foto_item = (
                await guardar_uploadfile(foto_item, f"ITEM_{num_factura}", codigo_cliente, num_factura)
                if foto_item and getattr(foto_item, "filename", None)
                else None
            )
            if ruta_foto_item:
                archivos_subidos.append(ruta_foto_item)

            cant_item = safe_int(item.get("cantidad"))
            pu_item = safe_float(item.get("peso_unitario"))
            pt_item = safe_float(item.get("peso_total"))
            if pu_item > 0 and pt_item == 0:
                pt_item = round(pu_item * max(1, cant_item), 2)
            elif pt_item > 0 and pu_item == 0:
                pu_item = round(pt_item / max(1, cant_item), 2)

            nuevo_item = ItemFactura(
                factura_id=factura_db.id,
                descripcion_original="Ingreso Manual",
                descripcion_traducida=str(item.get("descripcion") or ""),
                cantidad=cant_item,
                cantidad_recibida=cant_item,
                medidas_caja=str(item.get("medidas") or ""),
                cbm_caja=safe_float(item.get("cbm")),
                peso_unitario=round(pu_item, 2),
                peso_total=round(pt_item, 2),
                foto_articulo_url=ruta_foto_item
            )
            db.add(nuevo_item)

        db.commit()
    except HTTPException:
        db.rollback()
        for ruta in archivos_subidos:
            borrar_imagen_segura(ruta)
        raise
    except IntegrityError:
        db.rollback()
        for ruta in archivos_subidos:
            borrar_imagen_segura(ruta)
        raise HTTPException(status_code=409, detail="La factura ya existe para este cliente en este contenedor")
    except Exception:
        db.rollback()
        for ruta in archivos_subidos:
            borrar_imagen_segura(ruta)
        raise HTTPException(status_code=500, detail="Error interno al registrar la factura manual.")

    return {"mensaje": f"Factura {num_factura} registrada exitosamente."}