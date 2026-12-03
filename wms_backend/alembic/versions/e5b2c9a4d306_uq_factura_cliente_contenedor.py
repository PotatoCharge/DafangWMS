"""actualizar restriccion unica facturas_inventario con cliente_id

Revision ID: e5b2c9a4d306
Revises: d4a8e1f3b205
Create Date: 2026-12-03 14:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e5b2c9a4d306"
down_revision: Union[str, Sequence[str], None] = "d4a8e1f3b205"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _unique_constraints(tabla: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    if tabla not in set(insp.get_table_names()):
        return set()
    return {uq["name"] for uq in insp.get_unique_constraints(tabla) if uq.get("name")}


def upgrade() -> None:
    """Reemplaza uq_factura_contenedor por uq_factura_cliente_contenedor."""
    uqs = _unique_constraints("facturas_inventario")
    with op.batch_alter_table("facturas_inventario") as batch_op:
        if "uq_factura_contenedor" in uqs:
            batch_op.drop_constraint("uq_factura_contenedor", type_="unique")
        if "uq_factura_cliente_contenedor" not in uqs:
            batch_op.create_unique_constraint(
                "uq_factura_cliente_contenedor",
                ["cliente_id", "numero_factura", "contenedor_id"],
            )


def downgrade() -> None:
    """Restaura uq_factura_contenedor sobre (numero_factura, contenedor_id)."""
    uqs = _unique_constraints("facturas_inventario")
    with op.batch_alter_table("facturas_inventario") as batch_op:
        if "uq_factura_cliente_contenedor" in uqs:
            batch_op.drop_constraint("uq_factura_cliente_contenedor", type_="unique")
        if "uq_factura_contenedor" not in uqs:
            batch_op.create_unique_constraint(
                "uq_factura_contenedor",
                ["numero_factura", "contenedor_id"],
            )
