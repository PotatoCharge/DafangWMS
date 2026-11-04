import io
import json
import os
import zipfile
from pathlib import Path
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Request
from starlette.concurrency import run_in_threadpool
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import FacturaInventario, Contenedor, ItemFactura, Cliente, FotoComprobanteHuerfana, PaqueteImportado
from app.rutas_seguras import RutaNoPermitida, ruta_bajo, ruta_bajo_prefijo, ruta_de_huerfana
from app.services.excel_processor import procesar_excel_china, _huella_items, _huella_items_db
from app.utils import guardar_uploadfile

router = APIRouter(prefix="/api/inventario", tags=["Importación y Excel"])

BASE_IMAGENES = Path("static", "images")
PREFIJO_IMAGENES = "static/images"

_PREFIJOS_FOTO_FACTURA = ("INV_", "PDF_INV_")
_PREFIJOS_FOTO_ITEM = ("ITEM_",)
_PREFIJOS_HUERFANA = ("HUERFANA_", "PDF_HUERFANA_PAG_")


def _nombre_archivo(ruta: str) -> str:
    return str(ruta or "").replace("\\", "/").rsplit("/", 1)[-1].upper()


def _exigir_nombre_generado(ruta: str, prefijos) -> None:
    if not _nombre_archivo(ruta).startswith(tuple(prefijos)):
        raise HTTPException(
            status_code=400,
            detail="El paquete contiene nombres de archivo no generados por el servidor.",
        )


def _validar_rutas_manifest(manifest) -> None:
    """Rechaza rutas del manifiesto que no estén bajo las raíces permitidas.

    El manifiesto es contenido no confiable: no debe poder apuntar a ``.env``,
    ``/etc/passwd`` ni a ninguna ruta fuera de ``static/images``. Se valida
    antes de extraer o insertar nada.
    """
    if not isinstance(manifest, dict):
        raise HTTPException(status_code=400, detail="El manifiesto no es un objeto JSON válido.")

    facturas = manifest.get("facturas") or []
    huerfanas = manifest.get("huerfanas") or []
    if not isinstance(facturas, list) or not isinstance(huerfanas, list):
        raise HTTPException(status_code=400, detail="El manifiesto tiene una estructura no válida.")

    for fac in facturas:
        if not isinstance(fac, dict):
            raise HTTPException(status_code=400, detail="El manifiesto tiene una factura no válida.")

        foto_factura = fac.get("foto_factura_url")
        if foto_factura:
            if not isinstance(foto_factura, str):
                raise HTTPException(status_code=400, detail="El paquete contiene rutas de archivo no permitidas.")
            try:
                ruta_bajo_prefijo(BASE_IMAGENES, foto_factura, PREFIJO_IMAGENES)
            except RutaNoPermitida as exc:
                raise HTTPException(
                    status_code=400,
                    detail="El paquete contiene rutas de archivo no permitidas.",
                ) from exc
            _exigir_nombre_generado(foto_factura, _PREFIJOS_FOTO_FACTURA)

        items = fac.get("items") or []
        if not isinstance(items, list):
            raise HTTPException(status_code=400, detail="El manifiesto tiene una lista de ítems no válida.")
        for item in items:
            if not isinstance(item, dict):
                raise HTTPException(status_code=400, detail="El manifiesto tiene un ítem no válido.")
            foto_item = item.get("foto_articulo_url")
            if foto_item:
                if not isinstance(foto_item, str):
                    raise HTTPException(
                        status_code=400,
                        detail="El paquete contiene rutas de archivo no permitidas.",
                    )
                try:
                    ruta_bajo_prefijo(BASE_IMAGENES, foto_item, PREFIJO_IMAGENES)
                except RutaNoPermitida as exc:
                    raise HTTPException(
                        status_code=400,
                        detail="El paquete contiene rutas de archivo no permitidas.",
                    ) from exc
                _exigir_nombre_generado(foto_item, _PREFIJOS_FOTO_ITEM)

    for huerfana in huerfanas:
        if not isinstance(huerfana, dict):
            raise HTTPException(status_code=400, detail="El manifiesto tiene una huérfana no válida.")
        ruta = huerfana.get("ruta_foto")
        if not isinstance(ruta, str) or not ruta.strip():
            raise HTTPException(
                status_code=400,
                detail="Cada foto huérfana del manifiesto debe indicar una 'ruta_foto' válida.",
            )
        try:
            ruta_de_huerfana(ruta)
        except RutaNoPermitida as exc:
            raise HTTPException(
                status_code=400,
                detail="El paquete contiene rutas de archivo no permitidas.",
            ) from exc
        _exigir_nombre_generado(ruta, _PREFIJOS_HUERFANA)


@router.post("/upload-paquete/")
async def upload_paquete_preprocesado(
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    if not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="El archivo debe ser un paquete .zip generado localmente.")

    try:
        zip_bytes = await file.read()
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as z:
            if "manifest.json" not in z.namelist():
                raise HTTPException(status_code=400, detail="El archivo ZIP no contiene un 'manifest.json' válido.")

            manifest = json.loads(z.read("manifest.json").decode("utf-8"))
            _validar_rutas_manifest(manifest)
            file_hash = manifest.get("import_hash")
            cont_data = manifest.get("contenedor", {})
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

            # 2. Extraer físicamente todas las imágenes a static/images/...
            for member in z.namelist():
                if member.startswith("static/images/") and not member.endswith("/"):
                    relativo = member[len("static/images/"):]
                    try:
                        ruta_destino = ruta_bajo(BASE_IMAGENES, relativo)
                    except RutaNoPermitida:
                        raise HTTPException(
                            status_code=400,
                            detail="Path traversal detectado en el archivo ZIP.",
                        )

                    os.makedirs(ruta_destino.parent, exist_ok=True)
                    with open(ruta_destino, "wb") as img_out:
                        img_out.write(z.read(member))

            # 3. Insertar Clientes, Facturas, Ítems (con Pesos) y Fotos Huérfanas
            clientes_creados = 0
            facturas_procesadas = 0
            articulos_procesados = 0
            duplicados_saltados = 0

            for fac_data in manifest.get("facturas", []):
                cli_info = fac_data.get("cliente", {})
                cod_cli = str(cli_info.get("codigo") or "DESCONOCIDO").strip()
                nom_cli = str(cli_info.get("nombre") or f"Cliente {cod_cli}").strip()
                tel_cli = cli_info.get("telefono")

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

                inv_no = fac_data["numero_factura"]
                items_data = fac_data.get("items", [])
                nota_paquete = fac_data.get("notas_faltante")

                factura_ex = db.query(FacturaInventario).filter(
                    FacturaInventario.numero_factura == inv_no,
                    FacturaInventario.contenedor_id == contenedor_actual.id
                ).first()

                if factura_ex:
                    if items_data and _huella_items(items_data) == _huella_items_db(factura_ex.items):
                        duplicados_saltados += 1
                        continue
                    factura_ex.cantidad_esperada = (factura_ex.cantidad_esperada or 0) + fac_data.get("cantidad_esperada", 0)
                    factura_ex.monto_mercancia = round((factura_ex.monto_mercancia or 0.0) + fac_data.get("monto_mercancia", 0.0), 2)
                    factura_ex.cbm_total = round((factura_ex.cbm_total or 0.0) + fac_data.get("cbm_total", 0.0), 4)
                    if not factura_ex.foto_factura_url and fac_data.get("foto_factura_url"):
                        factura_ex.foto_factura_url = fac_data.get("foto_factura_url")
                    if nota_paquete:
                        if factura_ex.notas_faltante and nota_paquete not in factura_ex.notas_faltante:
                            factura_ex.notas_faltante = f"{factura_ex.notas_faltante} | {nota_paquete}"
                        elif not factura_ex.notas_faltante:
                            factura_ex.notas_faltante = nota_paquete
                    target_fac_id = factura_ex.id
                else:
                    nueva_fac = FacturaInventario(
                        cliente_id=cliente_db.id,
                        contenedor_id=contenedor_actual.id,
                        numero_factura=inv_no,
                        monto_mercancia=fac_data.get("monto_mercancia", 0.0),
                        cbm_total=fac_data.get("cbm_total", 0.0),
                        cantidad_esperada=fac_data.get("cantidad_esperada", 0),
                        foto_factura_url=fac_data.get("foto_factura_url"),
                        notas_faltante=nota_paquete,
                    )
                    db.add(nueva_fac)
                    db.flush()
                    target_fac_id = nueva_fac.id
                    facturas_procesadas += 1

                items_nuevos = [{
                    "factura_id": target_fac_id,
                    "descripcion_original": it.get("descripcion_original"),
                    "descripcion_traducida": it.get("descripcion_traducida"),
                    "cantidad": it.get("cantidad", 0),
                    "cantidad_recibida": 0,
                    "medidas_caja": it.get("medida"),
                    "cbm_caja": it.get("cbm", 0.0),
                    "peso_unitario": it.get("peso_unitario", 0.0),
                    "peso_total": it.get("peso_total", 0.0),
                    "foto_articulo_url": it.get("foto_articulo_url"),
                } for it in items_data]

                if items_nuevos:
                    db.bulk_insert_mappings(ItemFactura, items_nuevos)
                    articulos_procesados += len(items_nuevos)

                if facturas_procesadas and facturas_procesadas % 200 == 0:
                    db.flush()

            for h_data in manifest.get("huerfanas", []):
                db.add(FotoComprobanteHuerfana(
                    contenedor_id=contenedor_actual.id,
                    ruta_foto=h_data["ruta_foto"],
                    numero_ocr=h_data.get("numero_ocr"),
                    fila_excel=h_data.get("fila_excel"),
                ))
                
            # Registrar el paquete completo como importado
            if file_hash:
                db.add(PaqueteImportado(
                    import_hash=file_hash, 
                    contenedor_id=contenedor_actual.id
                ))
                
            db.commit()

            stats_paquete = manifest.get("stats", {})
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
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Conflicto de duplicidad: una factura o paquete ya existe en este contenedor."
        )
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Error al importar paquete: {str(e)}")


@router.post("/upload-excel/")
async def upload_china_excel(
    file: UploadFile = File(...),
    contenedor_manual: str = Form(...),
    col_desc: int = Form(5),
    col_qty: int = Form(6),
    procesar_fotos_comprobantes: str = Form("true"),
    pdf_file: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db)
):
    if not file.filename.endswith(('.xlsx', '.xls', '.xlsm')):
        raise HTTPException(status_code=400, detail="El archivo debe ser un formato Excel (.xlsx, .xls, .xlsm)")
    try:
        contents = await file.read()
        pdf_content = None
        if pdf_file and pdf_file.filename.lower().endswith('.pdf'):
            pdf_content = await pdf_file.read()
        procesar_fotos_ocr = procesar_fotos_comprobantes.lower() == 'true'
        resultado = await run_in_threadpool(
            procesar_excel_china,
            file_content=contents,
            filename=file.filename,
            db=db,
            col_desc=col_desc,
            col_qty=col_qty,
            contenedor_manual=contenedor_manual,
            procesar_fotos_comprobantes=procesar_fotos_ocr,
            pdf_content=pdf_content
        )
        # Alias de compatibilidad: el resto del sistema ya usa numero_interno.
        if isinstance(resultado, dict) and resultado.get("n_interno_contenedor") is not None:
            resultado.setdefault("numero_interno", resultado["n_interno_contenedor"])
        return resultado
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Conflicto de duplicidad: una factura ya existe en este contenedor."
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al procesar el archivo: {str(e)}")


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
    datos = json.loads(datos_json)

    num_contenedor = str(datos["contenedor"]).strip().upper()
    contenedor_db = db.query(Contenedor).filter(Contenedor.numero_interno == num_contenedor).first()
    if not contenedor_db:
        contenedor_db = Contenedor(numero_interno=num_contenedor)
        db.add(contenedor_db)
        db.commit()
        db.refresh(contenedor_db)

    factura_info = datos["factura"]
    num_factura = str(factura_info["numero"]).strip()
    factura_existente = db.query(FacturaInventario).filter(
        FacturaInventario.numero_factura == num_factura,
        FacturaInventario.contenedor_id == contenedor_db.id
    ).first()

    if factura_existente:
        raise HTTPException(status_code=409, detail="La factura ya existe en este contenedor")

    cliente_info = datos["cliente"]
    codigo_cliente = str(cliente_info["codigo"]).strip()
    cliente_db = db.query(Cliente).filter(Cliente.codigo_cliente == codigo_cliente).first()
    if not cliente_db:
        cliente_db = Cliente(codigo_cliente=codigo_cliente, nombre=cliente_info["nombre"], telefono=cliente_info.get("telefono"))
        db.add(cliente_db)
        db.commit()
        db.refresh(cliente_db)
    else:
        if cliente_info.get("telefono") and cliente_info["telefono"] not in (cliente_db.telefono or ""):
            cliente_db.telefono = f"{cliente_db.telefono} / {cliente_info['telefono']}" if cliente_db.telefono else cliente_info["telefono"]
            db.commit()

    try:
        factura_db = FacturaInventario(
            cliente_id=cliente_db.id,
            contenedor_id=contenedor_db.id,
            numero_factura=num_factura,
            monto_mercancia=safe_float(factura_info.get("monto")),
            cbm_total=safe_float(factura_info.get("cbm")),
            cantidad_esperada=sum(safe_int(it.get("cantidad")) for it in datos.get("items", []))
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
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="La factura ya existe en este contenedor")

    return {"mensaje": f"Factura {num_factura} registrada exitosamente."}