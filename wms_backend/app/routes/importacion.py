import io
import json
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
)
from app.rutas_seguras import (
    EXTENSIONES_IMAGEN_PERMITIDAS,
    RutaNoPermitida,
    ruta_bajo,
    ruta_bajo_prefijo,
    ruta_de_huerfana,
    validar_bytes_imagen,
)
from app.services.recalcular import recalcular_estado_factura
from app.utils import guardar_uploadfile

router = APIRouter(prefix="/api/inventario", tags=["Importación"])


def _huella_items(items: list[dict]) -> tuple:
    return tuple(sorted((it.get("descripcion_original") or "", it.get("cantidad", 0), it.get("medida") or "") for it in items))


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

        items = fac.get("items") or []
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
    pagado = db.query(func.coalesce(func.sum(PagoFactura.monto), 0.0)).filter(
        PagoFactura.cliente_id == cliente_id,
        PagoFactura.numero_factura == numero_factura,
    ).scalar()
    pagado_val = round(float(pagado or 0.0), 2)
    if pagado_val <= 0:
        return

    filas = db.query(FacturaInventario).filter(
        FacturaInventario.cliente_id == cliente_id,
        FacturaInventario.numero_factura == numero_factura,
    ).all()
    total = round(sum(float(f.monto_mercancia or 0.0) for f in filas), 2)
    if total <= 0:
        estado = "Pendiente"
    elif pagado_val >= total - 0.1:
        estado = "Pagada"
    else:
        estado = "Parcial"
    for f in filas:
        f.estado_pago = estado


@router.post("/upload-paquete/")
async def upload_paquete_preprocesado(
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="El archivo debe ser un paquete .zip generado localmente.")

    archivos_escritos_nuevos: list[Path] = []
    try:
        zip_bytes = await file.read()
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as z:
            nombres_zip = z.namelist()
            if "manifest.json" not in nombres_zip:
                raise HTTPException(status_code=400, detail="El archivo ZIP no contiene un 'manifest.json' válido.")

            miembros_zip = {m.lstrip("/"): m for m in nombres_zip if not m.endswith("/")}
            manifest = json.loads(z.read("manifest.json").decode("utf-8"))
            rutas_declaradas = _validar_rutas_manifest(manifest, set(miembros_zip.keys()))

            # Validar todas las entradas bajo static/images/ antes de escribir nada en disco
            for member in nombres_zip:
                if member.startswith("static/images/") and not member.endswith("/"):
                    relativo = member[len("static/images/"):]
                    try:
                        ruta_check = ruta_bajo(BASE_IMAGENES, relativo)
                    except RutaNoPermitida:
                        raise HTTPException(
                            status_code=400,
                            detail="Path traversal detectado en el archivo ZIP.",
                        )
                    if ruta_check.suffix.lower() not in EXTENSIONES_IMAGEN_PERMITIDAS:
                        raise HTTPException(
                            status_code=400,
                            detail="El archivo ZIP contiene formatos de archivo no permitidos.",
                        )

            file_hash = manifest.get("import_hash")
            cont_data = manifest.get("contenedor") or {}
            if not isinstance(cont_data, dict):
                raise HTTPException(status_code=400, detail="El paquete tiene datos de contenedor inválidos.")
            numero_interno = str(cont_data.get("numero_interno", "")).strip().upper()

            if not numero_interno:
                raise HTTPException(status_code=400, detail="El paquete no especifica un número de contenedor.")

            # 1. Crear o recuperar el Contenedor
            contenedor_actual = db.query(Contenedor).filter(Contenedor.numero_interno == numero_interno).first()
            if not contenedor_actual:
                contenedor_actual = Contenedor(numero_interno=numero_interno, serial=cont_data.get("serial"))
                db.add(contenedor_actual)
                db.flush()
            elif cont_data.get("serial") and not contenedor_actual.serial:
                contenedor_actual.serial = cont_data.get("serial")

            # Verificar idempotencia en la NUEVA tabla
            if file_hash:
                ya_importado = db.query(PaqueteImportado).filter(
                    PaqueteImportado.import_hash == file_hash,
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

            # 2. Validar magic bytes y preparar extracción exclusiva de rutas declaradas en manifest.json
            archivos_por_extraer: list[tuple[Path, bytes]] = []
            for ruta_norm in sorted(rutas_declaradas):
                member = miembros_zip[ruta_norm]
                relativo = ruta_norm[len("static/images/"):]
                try:
                    ruta_destino = ruta_bajo(BASE_IMAGENES, relativo)
                except RutaNoPermitida:
                    raise HTTPException(
                        status_code=400,
                        detail="Path traversal detectado en el archivo ZIP.",
                    )
                contenido_img = z.read(member)
                if not validar_bytes_imagen(contenido_img, ruta_destino.suffix.lower()):
                    raise HTTPException(
                        status_code=400,
                        detail="El paquete contiene una imagen inválida o corrupta.",
                    )
                archivos_por_extraer.append((ruta_destino, contenido_img))

            # 3. Insertar Clientes, Facturas, Ítems (con Pesos) y Fotos Huérfanas
            clientes_creados = 0
            facturas_procesadas = 0
            articulos_procesados = 0
            duplicados_saltados = 0
            estado_inicial_factura = (
                "Por Confirmar" if contenedor_actual.estado == "Recibida" else "En Tránsito"
            )

            for fac_data in (manifest.get("facturas") or []):
                cli_info = fac_data.get("cliente") or {}
                cod_cli = str(cli_info.get("codigo") or "DESCONOCIDO").strip()
                nom_cli = str(cli_info.get("nombre") or f"Cliente {cod_cli}").strip()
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

                inv_no = str(fac_data["numero_factura"]).strip()
                items_data = fac_data.get("items") or []
                nota_paquete = fac_data.get("notas_faltante")
                cant_fac = int(fac_data.get("cantidad_esperada") or 0)
                monto_fac = round(float(fac_data.get("monto_mercancia") or 0.0), 2)
                cbm_fac = round(float(fac_data.get("cbm_total") or 0.0), 4)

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
                        and round(float(factura_ex.monto_mercancia or 0.0), 2) == monto_fac
                        and round(float(factura_ex.cbm_total or 0.0), 4) == cbm_fac
                    ):
                        duplicados_saltados += 1
                        continue

                    factura_ex.cantidad_esperada = (factura_ex.cantidad_esperada or 0) + cant_fac
                    factura_ex.monto_mercancia = round((factura_ex.monto_mercancia or 0.0) + monto_fac, 2)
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
                        cantidad=int(it.get("cantidad") or 0),
                        cantidad_recibida=0,
                        medidas_caja=it.get("medida"),
                        cbm_caja=float(it.get("cbm") or 0.0),
                        peso_unitario=float(it.get("peso_unitario") or 0.0),
                        peso_total=float(it.get("peso_total") or 0.0),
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
            for h_data in (manifest.get("huerfanas") or []):
                ruta_h = h_data["ruta_foto"].strip().lstrip("/")
                if ruta_h in huerfanas_existentes:
                    continue
                huerfanas_existentes.add(ruta_h)
                db.add(FotoComprobanteHuerfana(
                    contenedor_id=contenedor_actual.id,
                    ruta_foto=ruta_h,
                    numero_ocr=h_data.get("numero_ocr"),
                    fila_excel=h_data.get("fila_excel"),
                ))

            # Registrar el paquete completo como importado
            if file_hash:
                db.add(PaqueteImportado(
                    import_hash=file_hash,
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

            stats_paquete = manifest.get("stats") or {}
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


def safe_float(val):
    try:
        return float(val) if val and str(val).strip() else 0.0
    except (ValueError, TypeError):
        return 0.0


def safe_int(val):
    try:
        return int(float(val)) if val and str(val).strip() else 0
    except (ValueError, TypeError):
        return 0


@router.post("/factura-manual/")
async def crear_factura_manual(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    datos_json = form.get("datos")
    if not datos_json:
        raise HTTPException(400, "Faltan datos de la factura")
    try:
        datos = json.loads(datos_json)
    except json.JSONDecodeError:
        raise HTTPException(400, "El formato JSON de los datos es inválido.")

    num_contenedor = str(datos["contenedor"]).strip().upper()
    factura_info = datos["factura"]
    num_factura = str(factura_info["numero"]).strip()
    cliente_info = datos["cliente"]
    codigo_cliente = str(cliente_info["codigo"]).strip()

    try:
        contenedor_db = db.query(Contenedor).filter(Contenedor.numero_interno == num_contenedor).first()
        if not contenedor_db:
            contenedor_db = Contenedor(numero_interno=num_contenedor)
            db.add(contenedor_db)
            db.flush()

        cliente_db = db.query(Cliente).filter(Cliente.codigo_cliente == codigo_cliente).first()
        if not cliente_db:
            cliente_db = Cliente(
                codigo_cliente=codigo_cliente,
                nombre=cliente_info["nombre"],
                telefono=cliente_info.get("telefono"),
            )
            db.add(cliente_db)
            db.flush()
        elif cliente_info.get("telefono") and cliente_info["telefono"] not in (cliente_db.telefono or ""):
            cliente_db.telefono = (
                f"{cliente_db.telefono} / {cliente_info['telefono']}"
                if cliente_db.telefono
                else cliente_info["telefono"]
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

        estado_inicial = "Por Confirmar" if contenedor_db.estado == "Recibida" else "En Tránsito"
        factura_db = FacturaInventario(
            cliente_id=cliente_db.id,
            contenedor_id=contenedor_db.id,
            numero_factura=num_factura,
            monto_mercancia=safe_float(factura_info.get("monto")),
            cbm_total=safe_float(factura_info.get("cbm")),
            cantidad_esperada=sum(safe_int(it.get("cantidad")) for it in datos.get("items", [])),
            estado_llegada=estado_inicial,
        )
        db.add(factura_db)
        db.flush()

        foto_factura = form.get("foto_factura")
        if foto_factura and getattr(foto_factura, "filename", None):
            ruta_foto = await guardar_uploadfile(foto_factura, f"INV_{num_factura}", codigo_cliente, num_factura)
            factura_db.foto_factura_url = ruta_foto

        for idx, item in enumerate(datos.get("items", [])):
            foto_item = form.get(f"foto_item_{idx}")
            ruta_foto_item = (
                await guardar_uploadfile(foto_item, f"ITEM_{num_factura}", codigo_cliente, num_factura)
                if foto_item and getattr(foto_item, "filename", None)
                else None
            )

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
                descripcion_traducida=item.get("descripcion") or "",
                cantidad=cant_item,
                medidas_caja=item.get("medidas") or "",
                cbm_caja=safe_float(item.get("cbm")),
                peso_unitario=pu_item,
                peso_total=pt_item,
                foto_articulo_url=ruta_foto_item
            )
            db.add(nuevo_item)

        db.commit()
    except HTTPException:
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="La factura ya existe para este cliente en este contenedor")

    return {"mensaje": f"Factura {num_factura} registrada exitosamente."}