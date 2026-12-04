#!/usr/bin/env python3
"""Herramienta CLI segura para verificar y restaurar respaldos de BD de Dafang WMS.

No requiere tener instalado ``psql`` ni ``pg_restore`` en el servidor.

Ejemplos:
  # 1. Verificar integridad y manifiesto sin tocar la base de datos:
  .venv/bin/python scripts/restaurar_respaldo.py /opt/wms/backups/dafang_db_20261122_030000.sql.gz --verificar

  # 2. Restaurar en la base configurada en DATABASE_URL (.env):
  .venv/bin/python scripts/restaurar_respaldo.py /opt/wms/backups/dafang_db_20261122_030000.sql.gz --confirmar-restauracion
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.respaldo_db import (  # noqa: E402
    ErrorRespaldoBD,
    restaurar_respaldo_sql_gz,
    verificar_respaldo_sql_gz,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verifica o restaura un respaldo .sql.gz generado por Dafang WMS.",
    )
    parser.add_argument("archivo", help="Ruta al archivo .sql.gz de respaldo")
    parser.add_argument(
        "--verificar",
        action="store_true",
        help="Solo verifica integridad gzip, SHA-256 interno y muestra el manifiesto (solo lectura).",
    )
    parser.add_argument(
        "--confirmar-restauracion",
        action="store_true",
        help="Confirma explícitamente que deseas sobrescribir los datos actuales de DATABASE_URL.",
    )
    parser.add_argument(
        "--ignorar-revision",
        action="store_true",
        help="Permite restaurar aunque la revisión de Alembic no coincida exactamente.",
    )
    parser.add_argument(
        "--database-url-env",
        default="DATABASE_URL",
        help="Nombre de la variable de entorno con la URL de conexión (evita exponer credenciales en ps).",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="Obsoleto/inseguro (expone credenciales en procesos): sobrescribe la URL de BD directamente.",
    )
    args = parser.parse_args()

    ruta = Path(args.archivo)

    try:
        resumen = verificar_respaldo_sql_gz(ruta)
    except ErrorRespaldoBD as exc:
        print(f"ERROR DE VERIFICACIÓN: {exc}", file=sys.stderr)
        return 1

    print("Verificación exitosa:")
    print(json.dumps(resumen, indent=2, ensure_ascii=False))

    if args.verificar:
        return 0

    if not args.confirmar_restauracion:
        print(
            "\nModo seguro: no se realizaron cambios en la base de datos.\n"
            "Para ejecutar la restauración real, vuelve a correr este comando con --confirmar-restauracion.",
            file=sys.stderr,
        )
        return 2

    load_dotenv(BACKEND_DIR / ".env")
    env_var = (args.database_url_env or "DATABASE_URL").strip() or "DATABASE_URL"
    if args.database_url:
        print(
            "AVISO: --database-url expone credenciales en la lista de procesos; "
            "prefiere DATABASE_URL en .env o --database-url-env.",
            file=sys.stderr,
        )
        db_url = args.database_url
    else:
        db_url = os.getenv(env_var)
    if not db_url:
        print(f"ERROR: {env_var} no está configurada.", file=sys.stderr)
        return 1

    engine = create_engine(db_url, pool_pre_ping=True)
    try:
        resultado = restaurar_respaldo_sql_gz(
            ruta=ruta,
            engine=engine,
            ignorar_revision=args.ignorar_revision,
            info_verificada=resumen,
        )
        print(
            f"\nRestauración completada con éxito "
            f"({resultado['sentencias_ejecutadas']} sentencias ejecutadas en transacción)."
        )
        return 0
    except ErrorRespaldoBD as exc:
        print(f"ERROR AL RESTAURAR: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
