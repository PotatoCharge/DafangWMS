"""add legacy tables

Revision ID: e4a1b9c8d701
Revises: bffe5fc35d96
Create Date: 2026-10-29 20:43:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e4a1b9c8d701'
down_revision: Union[str, Sequence[str], None] = 'bffe5fc35d96'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'legacy_clientes',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('nombre', sa.String(), nullable=False),
        sa.Column('creado_en', sa.String(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('legacy_clientes', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_legacy_clientes_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_legacy_clientes_nombre'), ['nombre'], unique=True)

    op.create_table(
        'legacy_facturas',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('cliente_id', sa.Integer(), nullable=False),
        sa.Column('numero_factura', sa.String(), nullable=False),
        sa.Column('monto_total', sa.Float(), nullable=True),
        sa.Column('container', sa.Integer(), nullable=True),
        sa.Column('hora_registro', sa.String(), nullable=True),
        sa.Column('creado_en', sa.String(), nullable=True),
        sa.Column('foto_firma_url', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['cliente_id'], ['legacy_clientes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('legacy_facturas', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_legacy_facturas_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_legacy_facturas_cliente_id'), ['cliente_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_legacy_facturas_numero_factura'), ['numero_factura'], unique=False)
        batch_op.create_index(batch_op.f('ix_legacy_facturas_container'), ['container'], unique=False)

    op.create_table(
        'legacy_despachos',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('factura_id', sa.Integer(), nullable=False),
        sa.Column('fecha_despacho', sa.String(), nullable=True),
        sa.Column('cantidad', sa.Integer(), nullable=True),
        sa.Column('container', sa.Integer(), nullable=True),
        sa.Column('creado_en', sa.String(), nullable=True),
        sa.Column('foto_firma_url', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['factura_id'], ['legacy_facturas.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('legacy_despachos', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_legacy_despachos_id'), ['id'], unique=False)
        batch_op.create_index(batch_op.f('ix_legacy_despachos_factura_id'), ['factura_id'], unique=False)


def downgrade() -> None:
    op.drop_table('legacy_despachos')
    op.drop_table('legacy_facturas')
    op.drop_table('legacy_clientes')
