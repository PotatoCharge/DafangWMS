"""add horario visores

Revision ID: 8b4e2f1a9c03
Revises: 53b0721a17ad
Create Date: 2026-11-19 10:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8b4e2f1a9c03'
down_revision: Union[str, Sequence[str], None] = '53b0721a17ad'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tablas() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columnas_usuarios() -> set[str]:
    return {columna["name"] for columna in sa.inspect(op.get_bind()).get_columns("usuarios")}


def upgrade() -> None:
    """Agrega excepción horaria por usuario y tabla global de horario para visores."""
    if "exceptuar_horario" not in _columnas_usuarios():
        op.add_column(
            "usuarios",
            sa.Column(
                "exceptuar_horario",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )

    if "configuracion_horario_visores" not in _tablas():
        op.create_table(
            "configuracion_horario_visores",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("habilitado", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("hora_inicio", sa.String(length=5), nullable=False, server_default="08:00"),
            sa.Column("hora_fin", sa.String(length=5), nullable=False, server_default="18:00"),
            sa.Column("dias_semana", sa.String(), nullable=False, server_default="[0, 1, 2, 3, 4]"),
            sa.Column("actualizado_en", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )


def downgrade() -> None:
    """Revierte la tabla de horario global y la columna de excepción."""
    if "configuracion_horario_visores" in _tablas():
        op.drop_table("configuracion_horario_visores")

    if "exceptuar_horario" in _columnas_usuarios():
        with op.batch_alter_table("usuarios") as batch_op:
            batch_op.drop_column("exceptuar_horario")
