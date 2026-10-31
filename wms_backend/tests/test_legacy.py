import asyncio
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import openpyxl
from fastapi import UploadFile

from app.models import LegacyCliente, LegacyDespacho, LegacyFactura, Usuario
from app.routes.despachos import exportar_firmas_jefe_global
from app.routes.legacy import (
    filtros_legacy,
    obtener_facturas_legacy,
    resumen_legacy,
    sincronizar_sqlite_legacy,
    subir_firma_factura_legacy,
)
from app.services.legacy_db import (
    listar_facturas_legacy,
    obtener_filtros_legacy,
    obtener_firmas_visor_legacy,
    obtener_panel_legacy,
    obtener_resumen_legacy,
)
from tests.helpers import cerrar_sesion, nueva_sesion

JPEG_MINIMO = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


class TestLegacyModulo(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmpdir.name)
        self.legacy_db_path = self.tmp_path / "gestor_despachos.db"
        self.firmas_dir = self.tmp_path / "Facturas_Firmadas"
        self.firmas_dir.mkdir(parents=True, exist_ok=True)

        self._crear_bd_legacy_prueba()

        self.prev_db_env = os.environ.get("LEGACY_DB_PATH")
        self.prev_dir_env = os.environ.get("LEGACY_FIRMAS_DIR")
        os.environ["LEGACY_DB_PATH"] = str(self.legacy_db_path)
        os.environ["LEGACY_FIRMAS_DIR"] = str(self.firmas_dir)

        self.db = nueva_sesion()
        self.admin = Usuario(
            username="admin",
            password_hash="x",
            rol="admin",
            activo=True,
            permisos="{}",
        )
        self.cliente13598 = Usuario(
            username="cliente13598",
            password_hash="x",
            rol="cliente",
            codigo_cliente_asignado="13598",
            activo=True,
            permisos=json.dumps({
                "mod_legacy": True,
                "ver_firmas": True,
            }),
        )

    def tearDown(self):
        cerrar_sesion(self.db)

        if self.prev_db_env is None:
            os.environ.pop("LEGACY_DB_PATH", None)
        else:
            os.environ["LEGACY_DB_PATH"] = self.prev_db_env

        if self.prev_dir_env is None:
            os.environ.pop("LEGACY_FIRMAS_DIR", None)
        else:
            os.environ["LEGACY_FIRMAS_DIR"] = self.prev_dir_env

        self.tmpdir.cleanup()

    def _crear_bd_legacy_prueba(self):
        conn = sqlite3.connect(self.legacy_db_path)
        conn.executescript(
            """
            CREATE TABLE clientes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL UNIQUE COLLATE NOCASE,
                creado_en TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE facturas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cliente_id INTEGER NOT NULL,
                numero_factura TEXT NOT NULL COLLATE NOCASE,
                monto_total REAL,
                container INTEGER,
                hora_registro TEXT DEFAULT '',
                creado_en TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE despachos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                factura_id INTEGER NOT NULL,
                fecha_despacho TEXT,
                cantidad INTEGER,
                container INTEGER,
                creado_en TEXT DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO clientes (id, nombre) VALUES (1, '13598'), (2, '82715');
            INSERT INTO facturas (id, cliente_id, numero_factura, monto_total, container, hora_registro)
            VALUES
                (10, 1, 'NO.8270', 350.50, 243, '01:26 PM'),
                (11, 2, 'NO.1266', 212.05, 239, '10:00 AM');
            INSERT INTO despachos (id, factura_id, fecha_despacho, cantidad, container)
            VALUES
                (100, 10, '2026-09-26', 5, 243),
                (101, 11, '2026-08-15', 19, 239);
            """
        )
        conn.commit()
        conn.close()

        carpeta_13598 = self.firmas_dir / "13598"
        carpeta_13598.mkdir(parents=True, exist_ok=True)
        (carpeta_13598 / "NO.8270.jpg").write_bytes(JPEG_MINIMO)

    def test_migracion_a_bd_principal_y_lectura_sin_sqlite(self):
        # 1. Sincronizar SQLite hacia las tablas legacy_* en la BD principal
        res_sync = sincronizar_sqlite_legacy(forzar=True, db=self.db, current_user=self.admin)
        self.assertTrue(res_sync["migrado"])
        self.assertEqual(self.db.query(LegacyCliente).count(), 2)
        self.assertEqual(self.db.query(LegacyFactura).count(), 2)
        self.assertEqual(self.db.query(LegacyDespacho).count(), 2)

        # 2. Eliminar el archivo SQLite para comprobar que todo se lee desde la BD principal
        self.legacy_db_path.unlink()
        self.assertFalse(self.legacy_db_path.exists())

        datos_res = resumen_legacy(db=self.db, current_user=self.admin)
        self.assertEqual(datos_res["total_clientes"], 2)
        self.assertEqual(datos_res["total_facturas"], 2)
        self.assertEqual(datos_res["facturas_con_firma"], 1)
        self.assertEqual(datos_res["facturas_sin_firma"], 1)

        filtros = filtros_legacy(db=self.db, current_user=self.admin)
        self.assertEqual(filtros["clientes"], ["13598", "82715"])
        self.assertEqual(filtros["contenedores"], ["239", "243"])

        sin_firma = obtener_facturas_legacy(
            q=None,
            cliente=None,
            container=None,
            fecha_despacho=None,
            estado_firma="sin_firma",
            offset=0,
            limit=50,
            db=self.db,
            current_user=self.admin,
        )
        items = sin_firma["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["numero_factura"], "NO.1266")
        self.assertFalse(items[0]["tiene_firma"])

    def test_subir_y_reemplazar_firma_persiste_en_bd_principal(self):
        upload1 = UploadFile(filename="firma.jpg", file=io.BytesIO(JPEG_MINIMO))
        res_subida = asyncio.run(
            subir_firma_factura_legacy(
                factura_id=11,
                foto=upload1,
                despacho_id=None,
                db=self.db,
                current_user=self.admin,
            )
        )
        fac_act = res_subida["factura"]
        self.assertTrue(fac_act["tiene_firma"])
        self.assertTrue((self.firmas_dir / "82715" / "NO.1266.jpg").is_file())

        # Verificar que se actualizó foto_firma_url en la tabla LegacyFactura y LegacyDespacho
        fac_orm = self.db.query(LegacyFactura).filter_by(id=11).first()
        self.assertIsNotNone(fac_orm.foto_firma_url)
        self.assertIn("82715/NO.1266.jpg", fac_orm.foto_firma_url)

        # Reemplazar la firma y verificar que la anterior se archiva en _Eliminadas
        nuevo_jpg = JPEG_MINIMO + b"\x00"
        upload2 = UploadFile(filename="firma2.jpg", file=io.BytesIO(nuevo_jpg))
        asyncio.run(
            subir_firma_factura_legacy(
                factura_id=11,
                foto=upload2,
                despacho_id=None,
                db=self.db,
                current_user=self.admin,
            )
        )
        eliminadas = list((self.firmas_dir / "_Eliminadas" / "82715").glob("NO.1266_*.jpg"))
        self.assertEqual(len(eliminadas), 1)

    def test_excel_firmas_global_y_visor_leen_de_bd_principal(self):
        fake_req = MagicMock()
        fake_req.base_url = "https://dafang.felgve.com/"

        streaming_res = exportar_firmas_jefe_global(
            request=fake_req,
            db=self.db,
            current_user=self.admin,
        )

        async def _leer_stream(resp):
            chunks = []
            async for chunk in resp.body_iterator:
                chunks.append(chunk if isinstance(chunk, bytes) else chunk.encode())
            return b"".join(chunks)

        excel_bytes = asyncio.run(_leer_stream(streaming_res))
        wb = openpyxl.load_workbook(io.BytesIO(excel_bytes))
        self.assertIn("13598", wb.sheetnames)
        self.assertIn("82715", wb.sheetnames)
        ws = wb["13598"]
        self.assertEqual(ws.cell(row=2, column=2).value, "NO.8270")
        self.assertIn("Ver Firma", ws.cell(row=2, column=1).value)

        # El visor seguro encuentra la factura legacy en la BD principal
        datos_visor = obtener_firmas_visor_legacy(db=self.db, factura="8270", cliente="13598")
        self.assertIsNotNone(datos_visor)
        self.assertEqual(datos_visor["cliente_codigo"], "13598")
        self.assertEqual(len(datos_visor["firmas"]), 1)

    def test_panel_paginacion_y_filtros_en_sql(self):
        sincronizar_sqlite_legacy(forzar=True, db=self.db, current_user=self.admin)

        panel = obtener_panel_legacy(db=self.db, offset=0, limit=1, codigos_tenant=None)
        self.assertEqual(panel["resumen"]["total_facturas"], 2)
        self.assertEqual(panel["resumen"]["total_despachos"], 2)
        self.assertEqual(panel["resumen"]["total_contenedores"], 2)
        self.assertEqual(panel["filtros"], {"clientes": ["13598", "82715"], "contenedores": ["239", "243"]})
        self.assertEqual(panel["facturas"]["total"], 2)
        self.assertEqual(len(panel["facturas"]["items"]), 1)
        self.assertEqual(panel["facturas"]["items"][0]["numero_factura"], "NO.1266")

        segunda_pagina = listar_facturas_legacy(
            db=self.db, offset=1, limit=1, codigos_tenant=None
        )
        self.assertEqual(segunda_pagina["total"], 2)
        self.assertEqual(len(segunda_pagina["items"]), 1)
        self.assertEqual(segunda_pagina["items"][0]["numero_factura"], "NO.8270")

        por_factura = listar_facturas_legacy(
            db=self.db, q="8270", offset=0, limit=50, codigos_tenant=None
        )
        self.assertEqual(por_factura["total"], 1)
        self.assertEqual(por_factura["items"][0]["cliente_codigo"], "13598")

        por_cliente = listar_facturas_legacy(
            db=self.db, cliente="82715", offset=0, limit=50, codigos_tenant=None
        )
        self.assertEqual(por_cliente["total"], 1)
        self.assertEqual(por_cliente["items"][0]["numero_factura"], "NO.1266")

        por_contenedor = listar_facturas_legacy(
            db=self.db, container="243", offset=0, limit=50, codigos_tenant=None
        )
        self.assertEqual(por_contenedor["total"], 1)
        self.assertEqual(por_contenedor["items"][0]["numero_factura"], "NO.8270")

        por_fecha = listar_facturas_legacy(
            db=self.db, fecha_despacho="2026-09-26", offset=0, limit=50, codigos_tenant=None
        )
        self.assertEqual(por_fecha["total"], 1)
        self.assertEqual(por_fecha["items"][0]["numero_factura"], "NO.8270")

        con_firma = listar_facturas_legacy(
            db=self.db, estado_firma="con_firma", offset=0, limit=50, codigos_tenant=None
        )
        self.assertEqual(con_firma["total"], 1)
        self.assertTrue(con_firma["items"][0]["tiene_firma"])

        sin_firma = listar_facturas_legacy(
            db=self.db, estado_firma="sin_firma", offset=0, limit=50, codigos_tenant=None
        )
        self.assertEqual(sin_firma["total"], 1)
        self.assertFalse(sin_firma["items"][0]["tiene_firma"])

    def test_resumen_filtros_y_panel_no_cargan_todo_el_historico(self):
        sincronizar_sqlite_legacy(forzar=True, db=self.db, current_user=self.admin)

        with patch(
            "app.services.legacy_db._cargar_todas_facturas_enriquecidas_bd",
            side_effect=AssertionError("La pestaña no debe cargar todo el histórico"),
        ):
            resumen = obtener_resumen_legacy(db=self.db)
            filtros = obtener_filtros_legacy(db=self.db)
            listado = listar_facturas_legacy(db=self.db, offset=0, limit=50)
            panel = obtener_panel_legacy(db=self.db, offset=0, limit=50)

        self.assertEqual(resumen["total_facturas"], 2)
        self.assertEqual(filtros["clientes"], ["13598", "82715"])
        self.assertEqual(listado["total"], 2)
        self.assertEqual(panel["facturas"]["total"], 2)

    def test_aislamiento_tenant_en_legacy(self):
        res_fac = obtener_facturas_legacy(
            q=None,
            cliente=None,
            container=None,
            fecha_despacho=None,
            estado_firma=None,
            offset=0,
            limit=50,
            db=self.db,
            current_user=self.cliente13598,
        )
        items = res_fac["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["cliente_codigo"], "13598")

        ajena = obtener_firmas_visor_legacy(
            db=self.db,
            factura="NO.1266",
            cliente="82715",
            codigos_tenant=["13598"],
        )
        self.assertIsNone(ajena)


if __name__ == "__main__":
    unittest.main()
