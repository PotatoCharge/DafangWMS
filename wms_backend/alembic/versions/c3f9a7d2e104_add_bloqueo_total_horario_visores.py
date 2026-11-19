"""add bloqueo_total to configuracion_horario_visores

Revision ID: c3f9a7d2e104
Revises: 8b4e2f1a9c03
Create Date: 2026-11-19 11:58:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3f9a7d2e104'
down_revision: Union[str, Sequence[str], None] = '8b4e2f1a9c03'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columnas_horario() -> set[str]:
    return {
        columna["name"]
        for columna in sa.inspect(op.get_bind()).get_columns("configuracion_horario_visores")
    }


def upgrade() -> None:
    """Agrega bloqueo_total para cerrar el acceso a visores independientemente del horario."""
    if "bloqueo_total" not in _columnas_horario():
        op.add_column(
            "configuracion_horario_visores",
            sa.Column(
                "bloqueo_total",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )


def downgrade() -> None:
    """Quita bloqueo_total de configuracion_horario_visores."""
    if "bloqueo_total" in _columnas_horario():
        with op.batch_alter_table("configuracion_horario_visores") as batch_op:
            batch_op.drop_column("bloqueo_total")
