"""agregar token_version en usuarios, indices en FKs y uq en detalles_despacho

Revision ID: f6c3d8b5e407
Revises: e5b2c9a4d306
Create Date: 2026-12-03 17:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f6c3d8b5e407"
down_revision: Union[str, Sequence[str], None] = "e5b2c9a4d306"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INDICES_FK = (
    ("facturas_inventario", "ix_facturas_inventario_cliente_id", ["cliente_id"]),
    ("facturas_inventario", "ix_facturas_inventario_contenedor_id", ["contenedor_id"]),
    ("items_factura", "ix_items_factura_factura_id", ["factura_id"]),
    ("detalles_despacho", "ix_detalles_despacho_despacho_id", ["despacho_id"]),
    ("detalles_despacho", "ix_detalles_despacho_factura_id", ["factura_id"]),
    ("pagos", "ix_pagos_fk_factura_id", ["factura_id"]),
    ("paquetes_importados", "ix_paquetes_importados_contenedor_id", ["contenedor_id"]),
    ("despachos_camion", "ix_despachos_camion_chofer_id", ["chofer_id"]),
)


def _tablas() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columnas(tabla: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    if tabla not in set(insp.get_table_names()):
        return set()
    return {c["name"] for c in insp.get_columns(tabla)}


def _indices(tabla: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    if tabla not in set(insp.get_table_names()):
        return set()
    return {idx["name"] for idx in insp.get_indexes(tabla) if idx.get("name")}


def _unique_constraints(tabla: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    if tabla not in set(insp.get_table_names()):
        return set()
    return {uq["name"] for uq in insp.get_unique_constraints(tabla) if uq.get("name")}


def upgrade() -> None:
    """Agrega token_version, los 8 índices en FKs y la unicidad (despacho_id, factura_id)."""
    tablas = _tablas()

    if "usuarios" in tablas and "token_version" not in _columnas("usuarios"):
        op.add_column(
            "usuarios",
            sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"),
        )

    if "detalles_despacho" in tablas:
        uqs = _unique_constraints("detalles_despacho")
        if "uq_detalle_despacho_factura" not in uqs:
            with op.batch_alter_table("detalles_despacho") as batch_op:
                batch_op.create_unique_constraint(
                    "uq_detalle_despacho_factura",
                    ["despacho_id", "factura_id"],
                )

    for tabla, nombre_idx, columnas in _INDICES_FK:
        if tabla in tablas and nombre_idx not in _indices(tabla):
            op.create_index(nombre_idx, tabla, columnas, unique=False)


def downgrade() -> None:
    """Revierte índices en FKs, unicidad en detalles_despacho y token_version."""
    tablas = _tablas()

    for tabla, nombre_idx, _ in reversed(_INDICES_FK):
        if tabla in tablas and nombre_idx in _indices(tabla):
            op.drop_index(nombre_idx, table_name=tabla)

    if "detalles_despacho" in tablas:
        uqs = _unique_constraints("detalles_despacho")
        if "uq_detalle_despacho_factura" in uqs:
            with op.batch_alter_table("detalles_despacho") as batch_op:
                batch_op.drop_constraint("uq_detalle_despacho_factura", type_="unique")

    if "usuarios" in tablas and "token_version" in _columnas("usuarios"):
        with op.batch_alter_table("usuarios") as batch_op:
            batch_op.drop_column("token_version")
