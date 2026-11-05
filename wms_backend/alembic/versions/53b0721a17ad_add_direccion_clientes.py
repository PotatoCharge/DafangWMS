"""add direccion clientes

Revision ID: 53b0721a17ad
Revises: 5d2af1271821
Create Date: 2026-11-05 09:24:12.075957

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '53b0721a17ad'
down_revision: Union[str, Sequence[str], None] = '5d2af1271821'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columnas_clientes() -> set[str]:
    return {columna["name"] for columna in sa.inspect(op.get_bind()).get_columns("clientes")}


def upgrade() -> None:
    """Agrega la dirección del negocio a los clientes."""
    if "direccion" not in _columnas_clientes():
        op.add_column("clientes", sa.Column("direccion", sa.Text(), nullable=True))


def downgrade() -> None:
    """Quita la dirección de los clientes."""
    if "direccion" in _columnas_clientes():
        with op.batch_alter_table("clientes") as batch_op:
            batch_op.drop_column("direccion")
