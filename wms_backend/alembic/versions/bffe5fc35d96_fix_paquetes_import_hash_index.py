"""fix paquetes import hash index

Revision ID: bffe5fc35d96
Revises: db86dd4e6425
Create Date: 2026-10-21 22:08:34.895356

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'bffe5fc35d96'
down_revision: Union[str, Sequence[str], None] = 'db86dd4e6425'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """El hash puede repetirse en otro contenedor: el índice no debe ser único."""
    op.execute("DROP INDEX IF EXISTS ix_paquetes_importados_import_hash")
    op.create_index(
        "ix_paquetes_importados_import_hash",
        "paquetes_importados",
        ["import_hash"],
        unique=False,
    )


def downgrade() -> None:
    # No se restaura el índice único: era más restrictivo que el modelo.
    pass
