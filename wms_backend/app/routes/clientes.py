from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload, selectinload
from pydantic import BaseModel
from typing import Optional
from app.database import get_db
from app.models import Cliente, FacturaInventario, PagoFactura, Usuario
from app.pagination import coincide_sin_acentos, normalizar_limit, patron_like_sin_acentos
from app.rutas_seguras import reubicar_archivos_factura, revertir_archivos_movidos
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

@router.post("/cliente/", dependencies=[Depends(requerir_permiso("crear")), Depends(requerir_no_tenant)])
def crear_cliente_manual(datos: ClienteCreateUpdate, db: Session = Depends(get_db)):
    if db.query(Cliente).filter(Cliente.codigo_cliente == datos.codigo_cliente).first():
        raise HTTPException(400, "El código de cliente ya está en uso.")
    nuevo_cliente = Cliente(
        codigo_cliente=datos.codigo_cliente,
        nombre=datos.nombre,
        telefono=datos.telefono,
        direccion=_normalizar_direccion(datos.direccion),
    )
    db.add(nuevo_cliente)
    db.commit()
    return {"mensaje": "Cliente creado exitosamente"}

@router.put("/cliente/{cliente_id}", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
def actualizar_cliente(cliente_id: int, datos: ClienteCreateUpdate, db: Session = Depends(get_db)):
    cliente = db.query(Cliente).filter(Cliente.id == cliente_id).first()
    if not cliente:
        raise HTTPException(404, "Cliente no encontrado")
    if datos.codigo_cliente != cliente.codigo_cliente and db.query(Cliente).filter(Cliente.codigo_cliente == datos.codigo_cliente).first():
        raise HTTPException(400, "El nuevo código de cliente ya pertenece a otra persona.")
    codigo_anterior = cliente.codigo_cliente
    cliente.codigo_cliente = datos.codigo_cliente
    cliente.nombre = datos.nombre
    cliente.telefono = datos.telefono
    if "direccion" in datos.model_fields_set:
        cliente.direccion = _normalizar_direccion(datos.direccion)

    db.flush()
    movidos = []
    if datos.codigo_cliente != codigo_anterior:
        for factura in cliente.facturas:
            movidos.extend(
                reubicar_archivos_factura(
                    factura,
                    cliente.codigo_cliente,
                    factura.numero_factura,
                )
            )
    try:
        db.commit()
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
        ))
    total = query.count() if limit > 0 else 0
    limite = normalizar_limit(limit)
    skip = max(skip, 0)
    query = query.order_by(func.length(Cliente.codigo_cliente), Cliente.codigo_cliente)
    if limite > 0:
        clientes = query.offset(skip).limit(limite).all()
    else:
        clientes = query.all()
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

@router.get("/cliente/{codigo_cliente}")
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
        "estado_llegada": fac.estado_llegada,
        "cantidad_esperada": fac.cantidad_esperada,
        "cantidad_recibida": fac.cantidad_recibida or 0,
        "cantidad_despachada": getattr(fac, "cantidad_despachada", 0) or 0,
        "monto_mercancia": fac.monto_mercancia or 0.0,
        "cbm_total": fac.cbm_total or 0.0,
        "estado_pago": getattr(fac, "estado_pago", "Pendiente"),
        "foto_factura_url": fac.foto_factura_url if ver_foto_fac else None,
        "foto_guia_firmada_url": getattr(fac, "foto_guia_firmada_url", None) if ver_firmas else None,
        "firmas": [det.foto_firma_url for det in fac.detalles_despacho if det.foto_firma_url] if ver_firmas else [],
        "notas_faltante": getattr(fac, "notas_faltante", None),
        "items": [{
            "id": item.id,
            "cantidad": item.cantidad,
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