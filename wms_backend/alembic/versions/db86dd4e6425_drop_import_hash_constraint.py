"""drop import hash constraint

Revision ID: db86dd4e6425
Revises: 0e41d3d24f96
Create Date: 2026-10-21 22:07:11.113637

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'db86dd4e6425'
down_revision: Union[str, Sequence[str], None] = '0e41d3d24f96'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Elimina la constraint incorrecta de import_hash (solo PostgreSQL)."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE facturas_inventario DROP CONSTRAINT IF EXISTS uq_import_hash_contenedor")


def downgrade() -> None:
    # No se recrea una constraint que era incorrecta.
    pass
