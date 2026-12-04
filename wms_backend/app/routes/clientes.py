from collections import defaultdict
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload
from pydantic import BaseModel
from typing import Optional
from app.database import get_db
from app.models import Cliente, FacturaInventario, PagoFactura, Usuario
from app.pagination import (
    LIMITE_SIN_PAGINACION,
    coincide_sin_acentos,
    normalizar_limit,
    patron_like_sin_acentos,
)
from app.rutas_seguras import (
    RutaNoPermitida,
    mover_archivo_bajo_imagenes,
    reubicar_archivos_factura,
    revertir_archivos_movidos,
    ruta_de_imagen,
    ruta_en_uso_en_bd,
    sanitizar_carpeta_ruta,
)
from app.security import get_current_user, obtener_permisos_usuario, requerir_permiso
from app.security_tenant import aplicar_filtro_tenant, es_usuario_tenant, requerir_no_tenant

router = APIRouter(prefix="/api/inventario", tags=["Directorio Clientes"])

class ClienteCreateUpdate(BaseModel):
    codigo_cliente: str
    nombre: str
    telefono: Optional[str] = None
    direccion: Optional[str] = None


def _normalizar_direccion(valor: Optional[str]) -> Optional[str]:
    texto = (valor or "").strip()
    return texto or None


def _validar_codigo_y_nombre_cliente(codigo: str, nombre: str) -> tuple[str, str]:
    codigo_limpio = (codigo or "").strip()
    nombre_limpio = (nombre or "").strip()
    if not codigo_limpio or not nombre_limpio:
        raise HTTPException(400, "El código y el nombre del cliente son obligatorios.")
    if (
        codigo_limpio in {".", ".."}
        or "/" in codigo_limpio
        or "\\" in codigo_limpio
        or "\x00" in codigo_limpio
        or codigo_limpio.casefold() == "_huerfanas"
        or sanitizar_carpeta_ruta(codigo_limpio, "").casefold() == "_huerfanas"
    ):
        raise HTTPException(
            400,
            "El código de cliente contiene un valor reservado o caracteres no permitidos.",
        )
    return codigo_limpio, nombre_limpio


def _actualizar_codigos_usuarios(db: Session, codigo_anterior: str, codigo_nuevo: str) -> None:
    """Actualiza referencias en Usuario.codigo_cliente_asignado (único o separado por coma)."""
    usuarios = db.query(Usuario).filter(Usuario.codigo_cliente_asignado.isnot(None)).all()
    for u in usuarios:
        raw = (u.codigo_cliente_asignado or "").strip()
        if not raw:
            continue
        partes = [p.strip() for p in raw.split(",") if p.strip()]
        cambiado = False
        nuevas_partes = []
        for p in partes:
            if p == codigo_anterior:
                nuevas_partes.append(codigo_nuevo)
                cambiado = True
            else:
                nuevas_partes.append(p)
        if cambiado:
            # Preservar orden y deduplicar si el nuevo código ya estaba presente
            vistos = set()
            dedup = []
            for p in nuevas_partes:
                if p not in vistos:
                    vistos.add(p)
                    dedup.append(p)
            u.codigo_cliente_asignado = ", ".join(dedup)


@router.post("/cliente/", dependencies=[Depends(requerir_permiso("crear")), Depends(requerir_no_tenant)])
def crear_cliente_manual(datos: ClienteCreateUpdate, db: Session = Depends(get_db)):
    codigo_limpio, nombre_limpio = _validar_codigo_y_nombre_cliente(
        datos.codigo_cliente, datos.nombre
    )
    if db.query(Cliente).filter(Cliente.codigo_cliente == codigo_limpio).first():
        raise HTTPException(400, "El código de cliente ya está en uso.")
    nuevo_cliente = Cliente(
        codigo_cliente=codigo_limpio,
        nombre=nombre_limpio,
        telefono=datos.telefono,
        direccion=_normalizar_direccion(datos.direccion),
    )
    db.add(nuevo_cliente)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(400, "El código de cliente ya está en uso.")
    return {"mensaje": "Cliente creado exitosamente"}

@router.put("/cliente/{cliente_id}", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
def actualizar_cliente(cliente_id: int, datos: ClienteCreateUpdate, db: Session = Depends(get_db)):
    cliente = db.query(Cliente).filter(Cliente.id == cliente_id).first()
    if not cliente:
        raise HTTPException(404, "Cliente no encontrado")
    codigo_nuevo, nombre_nuevo = _validar_codigo_y_nombre_cliente(
        datos.codigo_cliente, datos.nombre
    )
    if codigo_nuevo != cliente.codigo_cliente and db.query(Cliente).filter(Cliente.codigo_cliente == codigo_nuevo).first():
        raise HTTPException(400, "El nuevo código de cliente ya pertenece a otra persona.")
    codigo_anterior = cliente.codigo_cliente
    cliente.codigo_cliente = codigo_nuevo
    cliente.nombre = nombre_nuevo
    cliente.telefono = datos.telefono
    if "direccion" in datos.model_fields_set:
        cliente.direccion = _normalizar_direccion(datos.direccion)

    movidos = []
    try:
        db.flush()
        if codigo_nuevo != codigo_anterior:
            _actualizar_codigos_usuarios(db, codigo_anterior, codigo_nuevo)

            pagos_fac = (
                db.query(PagoFactura)
                .filter(PagoFactura.cliente_id == cliente.id)
                .all()
            )
            pagos_por_numero = defaultdict(list)
            for pf in pagos_fac:
                pagos_por_numero[pf.numero_factura].append(pf)

            rutas_mapeadas: dict[str, str] = {}
            numeros_reubicados: set[str] = set()
            excl_fac_ids = {f.id for f in cliente.facturas}
            excl_pf_ids = {pf.id for pf in pagos_fac}
            for factura in cliente.facturas:
                numeros_reubicados.add(factura.numero_factura)
                movidos.extend(
                    reubicar_archivos_factura(
                        factura,
                        cliente.codigo_cliente,
                        factura.numero_factura,
                        pagos_factura=pagos_por_numero.get(factura.numero_factura),
                        rutas_mapeadas=rutas_mapeadas,
                        db=db,
                        excluir_factura_ids=excl_fac_ids,
                        excluir_pago_factura_ids=excl_pf_ids,
                    )
                )

            # Reubicar comprobantes de PagoFactura que ya no tengan fila activa en FacturaInventario
            cli_seg = sanitizar_carpeta_ruta(cliente.codigo_cliente, "N_A")
            for num_fac, lista_pf in pagos_por_numero.items():
                if num_fac in numeros_reubicados:
                    continue
                fac_seg = sanitizar_carpeta_ruta(num_fac, "factura")
                for pf in lista_pf:
                    if not pf.comprobante_url:
                        continue
                    ruta_norm = str(pf.comprobante_url).strip().lstrip("/")
                    if ruta_norm in rutas_mapeadas:
                        pf.comprobante_url = rutas_mapeadas[ruta_norm]
                        continue
                    try:
                        origen = ruta_de_imagen(pf.comprobante_url, debe_existir=True)
                    except RutaNoPermitida:
                        continue
                    compartida = ruta_en_uso_en_bd(
                        db,
                        pf.comprobante_url,
                        excluir_factura_ids=excl_fac_ids,
                        excluir_pago_factura_ids=excl_pf_ids,
                    )
                    resultado = mover_archivo_bajo_imagenes(
                        origen,
                        Path("static", "images", cli_seg, fac_seg),
                        copiar=compartida,
                    )
                    if resultado is not None:
                        destino_resuelto, nueva_ruta = resultado
                        rutas_mapeadas[ruta_norm] = nueva_ruta
                        movidos.append((origen, destino_resuelto))
                        pf.comprobante_url = nueva_ruta
        db.commit()
    except IntegrityError:
        revertir_archivos_movidos(movidos)
        db.rollback()
        raise HTTPException(400, "El nuevo código de cliente ya pertenece a otra persona.")
    except Exception:
        revertir_archivos_movidos(movidos)
        db.rollback()
        raise
    return {"mensaje": "Cliente actualizado exitosamente"}

@router.delete("/cliente/{cliente_id}", dependencies=[Depends(requerir_permiso("eliminar")), Depends(requerir_no_tenant)])
def eliminar_cliente(
    cliente_id: int,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    """Elimina un cliente solo si no tiene facturas ni pagos asociados."""
    query = aplicar_filtro_tenant(
        db.query(Cliente).filter(Cliente.id == cliente_id),
        current_user,
        join_model=Cliente
    )
    cliente = query.first()
    if not cliente:
        if es_usuario_tenant(current_user):
            raise HTTPException(403, "No tienes permiso sobre este cliente.")
        raise HTTPException(404, "Cliente no encontrado.")

    facturas = db.query(FacturaInventario).filter(FacturaInventario.cliente_id == cliente.id).count()
    pagos = db.query(PagoFactura).filter(PagoFactura.cliente_id == cliente.id).count()
    if facturas or pagos:
        raise HTTPException(
            status_code=409,
            detail=(
                f"El cliente {cliente.codigo_cliente} tiene {facturas} factura(s) "
                f"y {pagos} pago(s) asociados. Elimínalos primero."
            )
        )

    codigo = cliente.codigo_cliente
    db.delete(cliente)
    db.commit()
    return {"mensaje": f"Cliente {codigo} eliminado correctamente."}

@router.get("/clientes")
def obtener_todos_los_clientes(
    skip: int = 0,
    limit: int = 0,
    q: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    query = aplicar_filtro_tenant(db.query(Cliente), current_user, join_model=Cliente)
    patron = patron_like_sin_acentos(q)
    if patron:
        query = query.filter(or_(
            coincide_sin_acentos(Cliente.codigo_cliente, patron),
            coincide_sin_acentos(Cliente.nombre, patron),
            coincide_sin_acentos(Cliente.telefono, patron),
        ))
    total = query.count() if limit > 0 else 0
    limite = normalizar_limit(limit)
    skip = max(skip, 0)
    query = query.order_by(func.length(Cliente.codigo_cliente), Cliente.codigo_cliente)
    if limite > 0:
        clientes = query.offset(skip).limit(limite).all()
    else:
        clientes = query.offset(skip).limit(LIMITE_SIN_PAGINACION).all()
    data = [{
        "id": c.id,
        "codigo": c.codigo_cliente,
        "nombre": c.nombre,
        "telefono": c.telefono,
        "direccion": c.direccion,
    } for c in clientes]
    if limite > 0:
        return {"items": data, "total": total, "skip": skip, "limit": limite}
    return data

@router.get("/cliente/{codigo_cliente}", dependencies=[Depends(requerir_permiso("mod_clientes"))])
def obtener_perfil_cliente(
    codigo_cliente: str,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    query = aplicar_filtro_tenant(db.query(Cliente), current_user, join_model=Cliente)
    cliente = query.filter(Cliente.codigo_cliente == codigo_cliente).first()
    if not cliente:
        if es_usuario_tenant(current_user):
            raise HTTPException(status_code=403, detail="No tienes permiso para consultar este cliente.")
        raise HTTPException(status_code=404, detail="Cliente no encontrado.")
    
    permisos = obtener_permisos_usuario(current_user)
    ver_foto_fac = permisos.get("ver_foto_factura", False)
    ver_foto_it = permisos.get("ver_foto_item", False)
    ver_firmas = permisos.get("ver_firmas", False)

    facturas = (
        db.query(FacturaInventario)
        .filter(FacturaInventario.cliente_id == cliente.id)
        .options(
            joinedload(FacturaInventario.contenedor),
            selectinload(FacturaInventario.items),
            selectinload(FacturaInventario.detalles_despacho),
        )
        .order_by(FacturaInventario.id.desc())
        .all()
    )
    datos_facturas = [{
        "id": fac.id,
        "numero_factura": fac.numero_factura,
        "cliente": cliente.nombre,
        "codigo_cliente": cliente.codigo_cliente,
        "contenedor": fac.contenedor.numero_interno if fac.contenedor else "S/N",
        "estado_contenedor": fac.contenedor.estado if fac.contenedor else None,
        "estado_llegada": fac.estado_llegada,
        "cantidad_esperada": fac.cantidad_esperada,
        "cantidad_recibida": fac.cantidad_recibida or 0,
        "cantidad_despachada": getattr(fac, "cantidad_despachada", 0) or 0,
        "monto_mercancia": float(fac.monto_mercancia or 0),
        "cbm_total": fac.cbm_total or 0.0,
        "estado_pago": getattr(fac, "estado_pago", None) or "Pendiente",
        "foto_factura_url": fac.foto_factura_url if ver_foto_fac else None,
        "foto_guia_firmada_url": getattr(fac, "foto_guia_firmada_url", None) if ver_firmas else None,
        "firmas": [det.foto_firma_url for det in fac.detalles_despacho if det.foto_firma_url] if ver_firmas else [],
        "notas_faltante": getattr(fac, "notas_faltante", None),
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
        } for item in fac.items]
    } for fac in facturas]
    # 👇 ESTE ES EL BLOQUE QUE DEBES AGREGAR AL FINAL DE LA FUNCIÓN
    return {
        "cliente": {
            "id": cliente.id,
            "codigo": cliente.codigo_cliente,
            "nombre": cliente.nombre,
            "telefono": cliente.telefono,
            "direccion": cliente.direccion
        },
        "facturas": datos_facturas
    }