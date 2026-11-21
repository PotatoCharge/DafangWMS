"""add modulo respaldos y google drive

Revision ID: d4a8e1f3b205
Revises: c3f9a7d2e104
Create Date: 2026-11-21 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d4a8e1f3b205"
down_revision: Union[str, Sequence[str], None] = "c3f9a7d2e104"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tablas() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _indices(tabla: str) -> set[str]:
    if tabla not in _tablas():
        return set()
    return {idx["name"] for idx in sa.inspect(op.get_bind()).get_indexes(tabla)}


def upgrade() -> None:
    """Crea tablas de configuración, historial e índice incremental del módulo de respaldos."""
    tablas = _tablas()

    if "configuracion_respaldos" not in tablas:
        op.create_table(
            "configuracion_respaldos",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("programacion_habilitada", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("dias_semana", sa.String(), nullable=False, server_default="[0, 1, 2, 3, 4, 5, 6]"),
            sa.Column("hora_programada", sa.String(length=5), nullable=False, server_default="03:00"),
            sa.Column("ultima_fecha_programada", sa.String(length=10), nullable=True),
            sa.Column("proxima_ejecucion_utc", sa.DateTime(), nullable=True),
            sa.Column("subir_a_gdrive", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("sincronizar_imagenes", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("sincronizar_firmas_legacy", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("retencion_local", sa.Integer(), nullable=False, server_default="14"),
            sa.Column("retencion_gdrive", sa.Integer(), nullable=False, server_default="30"),
            sa.Column("gdrive_client_id", sa.String(), nullable=True),
            sa.Column("gdrive_client_secret_enc", sa.Text(), nullable=True),
            sa.Column("gdrive_refresh_token_enc", sa.Text(), nullable=True),
            sa.Column("gdrive_conectado", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("gdrive_email", sa.String(), nullable=True),
            sa.Column("gdrive_folder_name", sa.String(), nullable=False, server_default="DafangWMS_Backups"),
            sa.Column("gdrive_folder_id", sa.String(), nullable=True),
            sa.Column("gdrive_db_folder_id", sa.String(), nullable=True),
            sa.Column("gdrive_archivos_folder_id", sa.String(), nullable=True),
            sa.Column("gdrive_conectado_en", sa.DateTime(), nullable=True),
            sa.Column("actualizado_en", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )

    if "historial_respaldos" not in tablas:
        op.create_table(
            "historial_respaldos",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("tipo", sa.String(length=20), nullable=False),
            sa.Column("iniciado_por", sa.String(), nullable=False),
            sa.Column("estado", sa.String(length=20), nullable=False),
            sa.Column("fase_actual", sa.String(), nullable=True),
            sa.Column("iniciado_en", sa.DateTime(), nullable=False),
            sa.Column("finalizado_en", sa.DateTime(), nullable=True),
            sa.Column("duracion_segundos", sa.Float(), nullable=True),
            sa.Column("incluye_bd", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("archivo_local", sa.String(), nullable=True),
            sa.Column("tamano_bd_bytes", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("sha256_bd", sa.String(length=64), nullable=True),
            sa.Column("alembic_revision", sa.String(length=64), nullable=True),
            sa.Column("tablas_respaldadas", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("filas_respaldadas", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("subido_gdrive_bd", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("gdrive_bd_file_id", sa.String(), nullable=True),
            sa.Column("incluye_imagenes", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("incluye_firmas_legacy", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("archivos_totales", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("archivos_subidos", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("archivos_omitidos", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("archivos_error", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("bytes_subidos", sa.BigInteger(), nullable=False, server_default="0"),
            sa.Column("detalle", sa.Text(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
    idx_hist = _indices("historial_respaldos")
    if "ix_historial_respaldos_id" not in idx_hist:
        op.create_index("ix_historial_respaldos_id", "historial_respaldos", ["id"], unique=False)
    if "ix_historial_respaldos_estado" not in idx_hist:
        op.create_index("ix_historial_respaldos_estado", "historial_respaldos", ["estado"], unique=False)
    if "ix_historial_respaldos_iniciado_en" not in idx_hist:
        op.create_index("ix_historial_respaldos_iniciado_en", "historial_respaldos", ["iniciado_en"], unique=False)

    if "respaldos_archivos_sync" not in tablas:
        op.create_table(
            "respaldos_archivos_sync",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("ambito", sa.String(length=32), nullable=False),
            sa.Column("ruta_relativa", sa.String(), nullable=False),
            sa.Column("tamano_bytes", sa.BigInteger(), nullable=False),
            sa.Column("mtime_ns", sa.BigInteger(), nullable=False),
            sa.Column("drive_file_id", sa.String(), nullable=False),
            sa.Column("drive_folder_id", sa.String(), nullable=True),
            sa.Column("sincronizado_en", sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("ambito", "ruta_relativa", name="uq_respaldo_archivo_ambito_ruta"),
        )
    idx_sync = _indices("respaldos_archivos_sync")
    if "ix_respaldos_archivos_sync_id" not in idx_sync:
        op.create_index("ix_respaldos_archivos_sync_id", "respaldos_archivos_sync", ["id"], unique=False)
    if "ix_respaldos_archivos_sync_ambito" not in idx_sync:
        op.create_index("ix_respaldos_archivos_sync_ambito", "respaldos_archivos_sync", ["ambito"], unique=False)
    if "ix_respaldos_archivos_sync_drive_file_id" not in idx_sync:
        op.create_index("ix_respaldos_archivos_sync_drive_file_id", "respaldos_archivos_sync", ["drive_file_id"], unique=False)

    if "respaldos_drive_carpetas" not in tablas:
        op.create_table(
            "respaldos_drive_carpetas",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("clave_ruta", sa.String(), nullable=False),
            sa.Column("drive_folder_id", sa.String(), nullable=False),
            sa.Column("actualizado_en", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
    idx_carp = _indices("respaldos_drive_carpetas")
    if "ix_respaldos_drive_carpetas_id" not in idx_carp:
        op.create_index("ix_respaldos_drive_carpetas_id", "respaldos_drive_carpetas", ["id"], unique=False)
    if "ix_respaldos_drive_carpetas_clave_ruta" not in idx_carp:
        op.create_index("ix_respaldos_drive_carpetas_clave_ruta", "respaldos_drive_carpetas", ["clave_ruta"], unique=True)


def downgrade() -> None:
    """Elimina tablas del módulo de respaldos."""
    tablas = _tablas()
    for nombre in (
        "respaldos_drive_carpetas",
        "respaldos_archivos_sync",
        "historial_respaldos",
        "configuracion_respaldos",
    ):
        if nombre in tablas:
            op.drop_table(nombre)
