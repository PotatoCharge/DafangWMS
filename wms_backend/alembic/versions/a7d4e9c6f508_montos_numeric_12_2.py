"""migrar columnas monetarias de Float a Numeric(12, 2)

Revision ID: a7d4e9c6f508
Revises: f6c3d8b5e407
Create Date: 2026-12-03 20:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a7d4e9c6f508"
down_revision: Union[str, Sequence[str], None] = "f6c3d8b5e407"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNAS_MONETARIAS = (
    ("facturas_inventario", "monto_mercancia", True),
    ("pagos", "monto", False),
    ("pagos_factura", "monto", False),
)


def _info_columna(tabla: str, columna: str):
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if tabla not in set(insp.get_table_names()):
        return None
    for col in insp.get_columns(tabla):
        if col.get("name") == columna:
            return col
    return None


def upgrade() -> None:
    """Convierte montos de Float/DOUBLE PRECISION a NUMERIC(12, 2)."""
    bind = op.get_bind()
    dialect = bind.dialect.name

    for tabla, columna, nullable in _COLUMNAS_MONETARIAS:
        info = _info_columna(tabla, columna)
        if info is None or isinstance(info.get("type"), sa.Numeric):
            continue

        if dialect == "postgresql":
            fallback = "NULL" if nullable else "0.00"
            op.execute(
                sa.text(
                    f'ALTER TABLE "{tabla}" '
                    f'ALTER COLUMN "{columna}" TYPE NUMERIC(12, 2) '
                    f'USING CASE '
                    f'WHEN "{columna}" IS NULL '
                    f'OR "{columna}"::text IN (\'NaN\', \'Infinity\', \'-Infinity\') '
                    f'THEN {fallback} '
                    f'ELSE ROUND(CAST("{columna}" AS numeric), 2) '
                    f'END'
                )
            )
        else:
            with op.batch_alter_table(tabla) as batch_op:
                batch_op.alter_column(
                    columna,
                    existing_type=sa.Float(),
                    type_=sa.Numeric(12, 2),
                    existing_nullable=nullable,
                )


def downgrade() -> None:
    """Revierte columnas monetarias de NUMERIC(12, 2) a Float/DOUBLE PRECISION."""
    bind = op.get_bind()
    dialect = bind.dialect.name

    for tabla, columna, nullable in reversed(_COLUMNAS_MONETARIAS):
        info = _info_columna(tabla, columna)
        if info is None or not isinstance(info.get("type"), sa.Numeric):
            continue

        if dialect == "postgresql":
            op.execute(
                sa.text(
                    f'ALTER TABLE "{tabla}" '
                    f'ALTER COLUMN "{columna}" TYPE DOUBLE PRECISION '
                    f'USING CAST("{columna}" AS double precision)'
                )
            )
        else:
            with op.batch_alter_table(tabla) as batch_op:
                batch_op.alter_column(
                    columna,
                    existing_type=sa.Numeric(12, 2),
                    type_=sa.Float(),
                    existing_nullable=nullable,
                )
