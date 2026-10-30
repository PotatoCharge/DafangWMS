"""
Script para migrar gestor_despachos.db (SQLite de DAFAN PROGRAMA)
hacia las tablas legacy_clientes, legacy_facturas y legacy_despachos
en la base de datos principal configurada en DATABASE_URL (.env).

Uso (desde wms_backend/):
    alembic upgrade head
    python scripts/migrar_legacy_sqlite.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import SessionLocal
from app.services.legacy_db import migrar_sqlite_a_bd_principal


def main():
    db = SessionLocal()
    try:
        resultado = migrar_sqlite_a_bd_principal(db, forzar=True)
        print(f"Estado: {resultado['detalle']}")
        print(
            f"Clientes: {resultado['clientes']} | "
            f"Facturas: {resultado['facturas']} | "
            f"Despachos: {resultado['despachos']}"
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
