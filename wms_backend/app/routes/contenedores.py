import io
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from fastapi.responses import StreamingResponse
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, not_, or_
from sqlalchemy.orm import Session, joinedload, selectinload
from pydantic import BaseModel
from typing import Optional
from app.database import get_db
from app.models import Contenedor, DetalleDespacho, FacturaInventario, FotoComprobanteHuerfana, Usuario
from app.pagination import (
    LIMITE_SIN_PAGINACION,
    coincide_sin_acentos,
    normalizar_limit,
    patron_like_sin_acentos,
)
from app.rutas_seguras import borrar_foto_segura, borrar_huerfana_segura, borrar_imagen_segura
from app.security import get_current_user, obtener_permisos_usuario, requerir_permiso
from app.security_tenant import (
    aplicar_filtro_tenant,
    es_usuario_tenant,
    factura_pertenece_a_tenant,
    requerir_no_tenant,
)
from app.utils import (
    header_content_disposition,
    sanitizar_celda_excel,
    sanitizar_nombre_hoja_excel,
)

router = APIRouter(prefix="/api/inventario", tags=["Contenedores y Viajes"])

# Grupos del resumen, según el primer carácter del número interno del contenedor.
GRUPOS_CONTENEDORES = ("1", "2", "otros")
ESTADOS_CONTENEDOR_VALIDOS = frozenset({"En Tránsito", "Recibida"})

class ContenedorUpdate(BaseModel):
    numero_interno: Optional[str] = None
    serial: Optional[str] = None
    estado: Optional[str] = None

@router.get("/contenedores")
def obtener_contenedores(
    skip: int = 0,
    limit: int = 0,
    q: Optional[str] = None,
    grupo: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    query = aplicar_filtro_tenant(db.query(Contenedor), current_user, join_model=Contenedor)
    patron = patron_like_sin_acentos(q)
    if patron:
        query = query.filter(or_(
            coincide_sin_acentos(Contenedor.numero_interno, patron),
            coincide_sin_acentos(Contenedor.serial, patron),
        ))

    if grupo:
        grupo = grupo.strip().lower()
        if grupo not in GRUPOS_CONTENEDORES:
            raise HTTPException(400, "Grupo de contenedores inválido.")
        if grupo == "otros":
            query = query.filter(not_(or_(
                Contenedor.numero_interno.startswith("1"),
                Contenedor.numero_interno.startswith("2"),
            )))
        else:
            query = query.filter(Contenedor.numero_interno.startswith(grupo))

    total = query.count() if limit > 0 else 0
    limite = normalizar_limit(limit)
    skip = max(skip, 0)
    # De mayor a menor: la longitud primero hace que el orden sea numérico
    # aunque los números tengan distinta cantidad de dígitos.
    query = (
        query.options(selectinload(Contenedor.facturas).joinedload(FacturaInventario.cliente))
        .order_by(
            func.length(Contenedor.numero_interno).desc(),
            Contenedor.numero_interno.desc(),
        )
    )
    if limite > 0:
        contenedores = query.offset(skip).limit(limite).all()
    else:
        contenedores = query.offset(skip).limit(LIMITE_SIN_PAGINACION).all()
    huerfanas_por_contenedor = {}
    if contenedores and not es_usuario_tenant(current_user):
        cont_ids = [c.id for c in contenedores]
        filas_h = (
            db.query(
                FotoComprobanteHuerfana.contenedor_id,
                func.count(FotoComprobanteHuerfana.id),
            )
            .filter(
                FotoComprobanteHuerfana.contenedor_id.in_(cont_ids),
                FotoComprobanteHuerfana.factura_asignada_id.is_(None),
            )
            .group_by(FotoComprobanteHuerfana.contenedor_id)
            .all()
        )
        huerfanas_por_contenedor = {cid: total_h for cid, total_h in filas_h}

    resultado = []
    for c in contenedores:
        facturas_visibles = [f for f in c.facturas if factura_pertenece_a_tenant(f, current_user)]
        resultado.append({
            "id": c.id,
            "numero_interno": c.numero_interno,
            "serial": c.serial,
            "estado": c.estado,
            "total_facturas": len(facturas_visibles),
            "total_bultos": sum((f.cantidad_esperada or 0) for f in facturas_visibles),
            "total_recibidas": sum((f.cantidad_recibida or 0) for f in facturas_visibles),
            "total_cbm": round(sum((f.cbm_total or 0) for f in facturas_visibles), 3),
            "huerfanas_count": huerfanas_por_contenedor.get(c.id, 0),
        })
    if limite > 0:
        return {"items": resultado, "total": total, "skip": skip, "limit": limite}
    return resultado


@router.get("/contenedores/opciones")
def opciones_contenedores(
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    """Lista liviana para selectores (Inventario) sin cálculos por contenedor."""
    query = aplicar_filtro_tenant(
        db.query(Contenedor.id, Contenedor.numero_interno, Contenedor.estado),
        current_user,
        join_model=Contenedor
    )
    filas = query.order_by(Contenedor.numero_interno).all()
    return [
        {"id": fila[0], "numero_interno": fila[1], "estado": fila[2]}
        for fila in filas
    ]

@router.post("/contenedor/", dependencies=[Depends(requerir_permiso("crear")), Depends(requerir_no_tenant)])
def crear_contenedor_manual(datos: ContenedorUpdate, db: Session = Depends(get_db)):
    if not datos.numero_interno or not datos.numero_interno.strip():
        raise HTTPException(400, "El número de contenedor es obligatorio")
    num_interno = datos.numero_interno.strip().upper()
    estado_final = (datos.estado or "En Tránsito").strip()
    if estado_final not in ESTADOS_CONTENEDOR_VALIDOS:
        raise HTTPException(400, f"Estado de contenedor inválido: '{estado_final}'.")
    if db.query(Contenedor).filter(Contenedor.numero_interno == num_interno).first():
        raise HTTPException(400, "Este número de viaje/contenedor ya existe")
    db.add(Contenedor(numero_interno=num_interno, serial=datos.serial, estado=estado_final))
    db.commit()
    return {"mensaje": "Contenedor creado exitosamente", "numero_interno": num_interno}

@router.get("/contenedor/{numero}")
def obtener_detalle_contenedor(
    numero: str,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    query = aplicar_filtro_tenant(db.query(Contenedor), current_user, join_model=Contenedor)
    query = query.options(
        selectinload(Contenedor.facturas).joinedload(FacturaInventario.cliente),
        selectinload(Contenedor.facturas).selectinload(FacturaInventario.items),
        selectinload(Contenedor.facturas).selectinload(FacturaInventario.detalles_despacho),
    )
    num_limpio = (numero or "").strip()
    num_upper = num_limpio.upper()
    c = query.filter(
        or_(Contenedor.numero_interno == num_limpio, Contenedor.numero_interno == num_upper)
    ).first()
    if not c:
        if es_usuario_tenant(current_user):
            raise HTTPException(403, "No tienes permiso para acceder a este contenedor.")
        raise HTTPException(404, "Contenedor no encontrado")
    
    permisos = obtener_permisos_usuario(current_user)
    ver_foto_fac = permisos.get("ver_foto_factura", False)
    ver_foto_it = permisos.get("ver_foto_item", False)
    ver_firmas = permisos.get("ver_firmas", False)

    huerfanas_count = 0
    if not es_usuario_tenant(current_user):
        huerfanas_count = (
            db.query(func.count(FotoComprobanteHuerfana.id))
            .filter(
                FotoComprobanteHuerfana.contenedor_id == c.id,
                FotoComprobanteHuerfana.factura_asignada_id.is_(None),
            )
            .scalar()
            or 0
        )

    facturas_visibles = [f for f in c.facturas if factura_pertenece_a_tenant(f, current_user)]

    facturas = [{
        "id": f.id,
        "numero_factura": f.numero_factura,
        "contenedor": c.numero_interno,
        "cliente": f.cliente.nombre if f.cliente else "N/A",
        "codigo_cliente": f.cliente.codigo_cliente if f.cliente else "N/A",
        "monto_mercancia": float(f.monto_mercancia or 0),
        "cantidad_esperada": f.cantidad_esperada,
        "cantidad_recibida": f.cantidad_recibida,
        "cantidad_despachada": getattr(f, "cantidad_despachada", 0) or 0,
        "cbm_total": f.cbm_total or 0,
        "estado_llegada": f.estado_llegada,
        "estado_pago": f.estado_pago or "Pendiente",
        "foto_factura_url": f.foto_factura_url if ver_foto_fac else None,
        "foto_guia_firmada_url": getattr(f, "foto_guia_firmada_url", None) if ver_firmas else None,
        "firmas": [det.foto_firma_url for det in f.detalles_despacho if det.foto_firma_url] if ver_firmas else [],
        "notas_faltante": getattr(f, "notas_faltante", None),
        "items": [{
            "id": item.id,
            "cantidad": item.cantidad,
            "cantidad_recibida": getattr(item, "cantidad_recibida", 0) or 0,
            "descripcion_traducida": item.descripcion_traducida,
            "descripcion_original": item.descripcion_original,
            "medidas_caja": item.medidas_caja,
            "cbm_caja": item.cbm_caja,
            "peso_unitario": getattr(item, "peso_unitario", 0.0) or 0.0,
            "peso_total": getattr(item, "peso_total", 0.0) or 0.0,
            "foto_articulo_url": item.foto_articulo_url if ver_foto_it else None
        } for item in f.items]
    } for f in facturas_visibles]
        
    return {
        "contenedor": {
            "id": c.id,
            "numero_interno": c.numero_interno,
            "serial": c.serial,
            "estado": c.estado,
            "total_facturas": len(facturas),
            "total_bultos": sum((f["cantidad_esperada"] or 0) for f in facturas),
            "total_recibidas": sum((f["cantidad_recibida"] or 0) for f in facturas),
            "total_cbm": round(sum((f["cbm_total"] or 0) for f in facturas), 3),
            "huerfanas_count": huerfanas_count,
        },
        "facturas": facturas
    }

@router.put("/contenedor/{contenedor_id}", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
def actualizar_contenedor(contenedor_id: int, datos: ContenedorUpdate, db: Session = Depends(get_db)):
    c = db.query(Contenedor).filter(Contenedor.id == contenedor_id).first()
    if not c:
        raise HTTPException(404, "Contenedor no encontrado")
    
    if datos.numero_interno is not None:
        num_nuevo = datos.numero_interno.strip().upper()
        if not num_nuevo:
            raise HTTPException(400, "El número de contenedor no puede estar vacío.")
        if num_nuevo != c.numero_interno:
            if db.query(Contenedor).filter(Contenedor.numero_interno == num_nuevo).first():
                raise HTTPException(400, "Ese número ya existe")
            c.numero_interno = num_nuevo
        
    if "serial" in datos.model_fields_set:
        c.serial = (datos.serial or "").strip() or None
        
    if datos.estado is not None:
        estado_nuevo = datos.estado.strip()
        if estado_nuevo not in ESTADOS_CONTENEDOR_VALIDOS:
            raise HTTPException(400, f"Estado de contenedor inválido: '{estado_nuevo}'.")
        if estado_nuevo != c.estado:
            facturas = (
                db.query(FacturaInventario)
                .options(selectinload(FacturaInventario.items), selectinload(FacturaInventario.detalles_despacho))
                .filter(FacturaInventario.contenedor_id == c.id)
                .all()
            )
            if estado_nuevo == "En Tránsito":
                con_despachos = [
                    fac.numero_factura
                    for fac in facturas
                    if (fac.cantidad_despachada or 0) > 0 or bool(fac.detalles_despacho)
                ]
                if con_despachos:
                    raise HTTPException(
                        400,
                        "No se puede devolver a 'En Tránsito' un contenedor que ya tiene facturas despachadas.",
                    )
            c.estado = estado_nuevo
            for fac in facturas:
                if estado_nuevo == "Recibida" and fac.estado_llegada == "En Tránsito":
                    fac.estado_llegada = "Por Confirmar"
                elif estado_nuevo == "En Tránsito":
                    fac.cantidad_recibida = 0
                    for item in fac.items:
                        item.cantidad_recibida = 0
                    fac.estado_llegada = "En Tránsito"
                
    db.commit()
    return {"mensaje": "Contenedor actualizado y estado de facturas ajustado"}

@router.delete("/contenedor/{contenedor_id}", dependencies=[Depends(requerir_permiso("eliminar")), Depends(requerir_no_tenant)])
def eliminar_contenedor(contenedor_id: int, db: Session = Depends(get_db)):
    c = db.query(Contenedor).filter(Contenedor.id == contenedor_id).first()
    if not c:
        raise HTTPException(404, "Contenedor no encontrado")

    facturas_a_borrar = list(c.facturas)
    factura_ids = [f.id for f in facturas_a_borrar]
    if factura_ids:
        tiene_despachos = (
            db.query(DetalleDespacho.id)
            .filter(DetalleDespacho.factura_id.in_(factura_ids))
            .first()
        )
        if tiene_despachos:
            raise HTTPException(
                409,
                "No se puede eliminar un contenedor con facturas asociadas a despachos. Retíralas primero de los despachos.",
            )

    huerfanas_a_borrar: list[str] = []
    imagenes_a_borrar: list[str] = []
    fotos_a_borrar: list[str] = []

    # 1. Recolectar y eliminar registros de BD antes de tocar archivos físicos
    huerfanas = db.query(FotoComprobanteHuerfana).filter(FotoComprobanteHuerfana.contenedor_id == c.id).all()
    for h in huerfanas:
        if h.ruta_foto:
            huerfanas_a_borrar.append(h.ruta_foto)
        db.delete(h)
    db.flush()

    grupos_pago_afectados: set[tuple[int, str]] = set()
    for factura in facturas_a_borrar:
        if factura.cliente_id:
            grupos_pago_afectados.add((factura.cliente_id, factura.numero_factura))
        if factura.foto_factura_url:
            imagenes_a_borrar.append(factura.foto_factura_url)
        if getattr(factura, "foto_guia_firmada_url", None):
            fotos_a_borrar.append(factura.foto_guia_firmada_url)
        for item in factura.items:
            if item.foto_articulo_url:
                imagenes_a_borrar.append(item.foto_articulo_url)
        db.delete(factura)
    db.flush()

    db.delete(c)
    if grupos_pago_afectados:
        from app.routes.pagos import _recalcular_estado_grupo

        for cid, num_fac in grupos_pago_afectados:
            _recalcular_estado_grupo(db, cid, num_fac)

    db.commit()

    # 2. Borrar archivos físicos únicamente tras confirmar el commit en BD
    for ruta in huerfanas_a_borrar:
        borrar_huerfana_segura(ruta)
    for ruta in imagenes_a_borrar:
        borrar_imagen_segura(ruta)
    for ruta in fotos_a_borrar:
        borrar_foto_segura(ruta)

    return {"mensaje": "Contenedor eliminado limpiando todos sus rastros e imágenes asociadas."}

@router.get("/contenedor/{numero}/exportar-excel")
def exportar_contenedor_excel(
    numero: str,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    from collections import defaultdict

    query = aplicar_filtro_tenant(db.query(Contenedor), current_user, join_model=Contenedor)
    query = query.options(
        selectinload(Contenedor.facturas).joinedload(FacturaInventario.cliente),
        selectinload(Contenedor.facturas).selectinload(FacturaInventario.items),
    )
    num_limpio = (numero or "").strip()
    c = query.filter(
        or_(Contenedor.numero_interno == num_limpio, Contenedor.numero_interno == num_limpio.upper())
    ).first()
    if not c:
        if es_usuario_tenant(current_user):
            raise HTTPException(403, "No tienes permiso para exportar este contenedor.")
        raise HTTPException(404, "Contenedor no encontrado")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sanitizar_nombre_hoja_excel(f"Contenedor {c.numero_interno}", set(), "Contenedor")

    # Estilos profesionales
    fuente_titulo = Font(name='Arial', size=14, bold=True)
    fuente_cabecera = Font(name='Arial', bold=True, color="FFFFFF")
    fondo_cabecera = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    fondo_subtotal = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    fondo_total_cliente = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    centrado = Alignment(horizontal="center", vertical="center")
    borde = Border(left=Side(style='thin'), right=Side(style='thin'), top=Side(style='thin'), bottom=Side(style='thin'))

    # Títulos (Columnas A hasta J)
    ws.merge_cells('A1:J1')
    ws["A1"] = sanitizar_celda_excel(f"MANIFIESTO DETALLADO - CONTENEDOR INTERNO {c.numero_interno}")
    ws["A1"].font = fuente_titulo
    ws["A1"].alignment = centrado

    ws.merge_cells('A2:J2')
    ws["A2"] = sanitizar_celda_excel(f"Serial Contenedor (China): {c.serial or 'S/N'} | Estado: {c.estado}")
    ws["A2"].alignment = Alignment(horizontal="center")

    # Cabeceras de la tabla (Incluyendo Pesos y Notas)
    cabeceras = [
        "N° FACTURA",
        "CLIENTE",
        "CANT. ESPERADA",
        "CANT. RECIBIDA",
        "MEDIDAS",
        "PESO/CAJA (KG)",
        "PESO TOTAL (KG)",
        "DESCRIPCIÓN (TRAD / ORIG)",
        "CBM",
        "NOTAS / OBSERVACIÓN"
    ]
    ws.append([])  # Fila 3 vacía
    ws.append(cabeceras)  # Fila 4

    for col_idx, cell in enumerate(ws[4], start=1):
        cell.font = fuente_cabecera
        cell.fill = fondo_cabecera
        cell.alignment = centrado
        cell.border = borde

    # Ajustar el ancho de las columnas
    ws.column_dimensions['A'].width = 15
    ws.column_dimensions['B'].width = 35
    ws.column_dimensions['C'].width = 16
    ws.column_dimensions['D'].width = 16
    ws.column_dimensions['E'].width = 18
    ws.column_dimensions['F'].width = 16
    ws.column_dimensions['G'].width = 18
    ws.column_dimensions['H'].width = 48
    ws.column_dimensions['I'].width = 15
    ws.column_dimensions['J'].width = 40

    # 1. Agrupar facturas por cliente (respetando aislamiento multi-tenant)
    facturas_por_cliente = defaultdict(list)
    for fac in c.facturas:
        if not factura_pertenece_a_tenant(fac, current_user):
            continue
        codigo_cliente = fac.cliente.codigo_cliente if fac.cliente else "N/A"
        cliente_info = f"{fac.cliente.nombre} (Cod: {codigo_cliente})" if fac.cliente else "Desconocido"
        facturas_por_cliente[(cliente_info, codigo_cliente)].append(fac)

    # 2. Rellenar datos
    fila = 5
    for (cliente_info, codigo_cliente), facturas in facturas_por_cliente.items():
        total_esperada_cliente = 0
        total_recibida_cliente = 0
        total_cbm_cliente = 0.0
        total_peso_cliente = 0.0
        
        for fac in facturas:
            peso_factura = 0.0
            nota_fac = getattr(fac, "notas_faltante", None) or ""

            for idx_item, item in enumerate(fac.items):
                desc = f"{item.descripcion_traducida or ''} ({item.descripcion_original or ''})".strip()
                if desc == "()":
                    desc = "Sin descripción"
                
                cant_rec = getattr(item, "cantidad_recibida", 0) or 0
                pu = getattr(item, "peso_unitario", 0.0) or 0.0
                pt = getattr(item, "peso_total", 0.0) or 0.0
                peso_factura += pt
                
                datos = [
                    sanitizar_celda_excel(fac.numero_factura),
                    sanitizar_celda_excel(cliente_info),
                    item.cantidad or 0,
                    cant_rec if cant_rec > 0 else "",
                    sanitizar_celda_excel(item.medidas_caja or "N/A"),
                    round(pu, 2) if pu > 0 else "",
                    round(pt, 2) if pt > 0 else "",
                    sanitizar_celda_excel(desc),
                    item.cbm_caja or 0.0,
                    sanitizar_celda_excel(nota_fac) if idx_item == 0 else ""
                ]
                for col_idx, valor in enumerate(datos, start=1):
                    celda = ws.cell(row=fila, column=col_idx, value=valor)
                    celda.border = borde
                    if col_idx in [1, 3, 4, 5, 6, 7, 9]:
                        celda.alignment = centrado
                fila += 1
                
            # Imprimir fila de TOTAL por Factura
            fac_recibida = getattr(fac, "cantidad_recibida", 0) or 0
            datos_total = [
                "",
                "TOTAL FACTURA:",
                fac.cantidad_esperada or 0,
                fac_recibida if fac_recibida > 0 else "",
                "",
                "",
                f"{round(peso_factura, 2)} kg" if peso_factura > 0 else "",
                "",
                f"Total CBM: {round(fac.cbm_total or 0, 3)}",
                sanitizar_celda_excel(nota_fac) if (not fac.items and nota_fac) else ""
            ]
            
            for col_idx, valor in enumerate(datos_total, start=1):
                celda = ws.cell(row=fila, column=col_idx, value=valor)
                celda.border = borde
                celda.font = Font(name='Arial', bold=True)
                celda.fill = fondo_subtotal
                if col_idx in [3, 4, 7, 9]:
                    celda.alignment = centrado
                elif col_idx == 2:
                    celda.alignment = Alignment(horizontal="right", vertical="center")
                    
            fila += 1
            
            total_esperada_cliente += (fac.cantidad_esperada or 0)
            total_recibida_cliente += fac_recibida
            total_cbm_cliente += (fac.cbm_total or 0)
            total_peso_cliente += peso_factura

        # 3. Imprimir fila de TOTAL por Cliente
        datos_total_cliente = [
            "",
            sanitizar_celda_excel(f"TOTAL CLIENTE {codigo_cliente}:"),
            total_esperada_cliente,
            total_recibida_cliente if total_recibida_cliente > 0 else "",
            "",
            "",
            f"Peso Cliente: {round(total_peso_cliente, 2)} kg" if total_peso_cliente > 0 else "",
            "",
            f"CBM Cliente: {round(total_cbm_cliente, 3)}",
            ""
        ]
        
        for col_idx, valor in enumerate(datos_total_cliente, start=1):
            celda = ws.cell(row=fila, column=col_idx, value=valor)
            celda.border = borde
            celda.font = Font(name='Arial', bold=True, color="000000")
            celda.fill = fondo_total_cliente
            if col_idx in [3, 4, 7, 9]:
                celda.alignment = centrado
            elif col_idx == 2:
                celda.alignment = Alignment(horizontal="right", vertical="center")
                
        fila += 1

    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": header_content_disposition(f"Manifiesto_Contenedor_{c.numero_interno}.xlsx")}
    )