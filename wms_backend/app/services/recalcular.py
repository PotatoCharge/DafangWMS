from sqlalchemy.orm import Session

from app.models import DespachoCamion, DetalleDespacho, FacturaInventario


def recalcular_estado_factura(fac: FacturaInventario, db: Session):
    """
    Recalcula cajas despachadas y estado_llegada de una factura considerando
    únicamente los DetalleDespacho vinculados a un DespachoCamion existente.
    """
    if not fac:
        return

    detalles_activos = (
        db.query(DetalleDespacho)
        .join(DespachoCamion, DetalleDespacho.despacho_id == DespachoCamion.id)
        .filter(DetalleDespacho.factura_id == fac.id)
        .all()
    )

    fac.cantidad_despachada = sum((d.cajas_enviadas or 0) for d in detalles_activos)

    tiene_camion_en_carga = any(
        (getattr(d.despacho, "estado", "En Carga") or "En Carga") == "En Carga"
        for d in detalles_activos
        if d.despacho
    )

    if tiene_camion_en_carga:
        fac.estado_llegada = "En Carga"
    elif fac.cantidad_despachada <= 0:
        fac.cantidad_despachada = 0
        if (fac.cantidad_recibida or 0) > 0:
            if (fac.cantidad_recibida or 0) >= (fac.cantidad_esperada or 0):
                fac.estado_llegada = "Recibida"
            else:
                fac.estado_llegada = "Llegada Parcial"
        else:
            if fac.contenedor and fac.contenedor.estado == "Recibida":
                fac.estado_llegada = "Por Confirmar"
            else:
                fac.estado_llegada = "En Tránsito"
    else:
        if fac.cantidad_despachada >= (fac.cantidad_recibida or 0):
            fac.estado_llegada = "Entregado"
        else:
            fac.estado_llegada = "Despacho Parcial"


def recalcular_estado_factura_por_items(fac: FacturaInventario, db: Session):
    """Sincroniza cantidad_recibida desde los ítems y recalcula el estado."""
    if not fac:
        return
    fac.cantidad_recibida = sum((it.cantidad_recibida or 0) for it in fac.items)
    recalcular_estado_factura(fac, db)
