from typing import List
from fastapi import HTTPException
from sqlalchemy.orm import Query
from app.models import Usuario, Cliente, FacturaInventario, Contenedor, DespachoCamion, DetalleDespacho


def es_usuario_tenant(current_user: Usuario) -> bool:
    return current_user.rol == "cliente" or bool(
        current_user.codigo_cliente_asignado and current_user.codigo_cliente_asignado.strip()
    )


def obtener_codigos_tenant(current_user: Usuario) -> List[str]:
    if not es_usuario_tenant(current_user):
        return []
    raw = (current_user.codigo_cliente_asignado or "").strip()
    codigos = [c.strip() for c in raw.split(",") if c.strip()]
    if not codigos:
        raise HTTPException(
            status_code=403,
            detail="Acceso denegado: Tu usuario no tiene códigos de cliente asignados."
        )
    return codigos


def factura_pertenece_a_tenant(factura: FacturaInventario, current_user: Usuario) -> bool:
    if not es_usuario_tenant(current_user):
        return True
    codigos = obtener_codigos_tenant(current_user)
    return bool(factura and factura.cliente and factura.cliente.codigo_cliente in codigos)


def aplicar_filtro_tenant(query: Query, current_user: Usuario, join_model=Cliente) -> Query:
    """
    Filtra cualquier query de SQLAlchemy según los códigos asignados al usuario cliente/broker.
    Si el usuario es admin o visor sin restricción de cliente, devuelve el query intacto.
    """
    if not es_usuario_tenant(current_user):
        return query

    codigos = obtener_codigos_tenant(current_user)

    if join_model is Cliente:
        return query.filter(Cliente.codigo_cliente.in_(codigos))

    if join_model is FacturaInventario:
        return query.join(Cliente, FacturaInventario.cliente_id == Cliente.id).filter(
            Cliente.codigo_cliente.in_(codigos)
        )

    if join_model is Contenedor:
        return (
            query.join(FacturaInventario, FacturaInventario.contenedor_id == Contenedor.id)
            .join(Cliente, FacturaInventario.cliente_id == Cliente.id)
            .filter(Cliente.codigo_cliente.in_(codigos))
            .distinct()
        )

    if join_model is DespachoCamion:
        return (
            query.join(DetalleDespacho, DetalleDespacho.despacho_id == DespachoCamion.id)
            .join(FacturaInventario, DetalleDespacho.factura_id == FacturaInventario.id)
            .join(Cliente, FacturaInventario.cliente_id == Cliente.id)
            .filter(Cliente.codigo_cliente.in_(codigos))
            .distinct()
        )

    return query