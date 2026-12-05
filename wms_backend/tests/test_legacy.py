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

from app.models import (
    Cliente,
    Contenedor,
    DespachoCamion,
    DetalleDespacho,
    FacturaInventario,
    LegacyCliente,
    LegacyDespacho,
    LegacyFactura,
    Usuario,
)
from app.routes.auth import obtener_firmas_factura, visor_firmas_html
from app.routes.despachos import exportar_firmas_jefe_global
from app.routes.legacy import (
    filtros_legacy,
    obtener_facturas_legacy,
    resumen_legacy,
    sincronizar_sqlite_legacy,
    subir_firma_factura_legacy,
)
from app.services.legacy_db import (
    limpiar_prefijo_factura,
    listar_facturas_legacy,
    normalizar_numero_factura_excel,
    obtener_filtros_legacy,
    obtener_firmas_visor_legacy,
    obtener_panel_legacy,
    obtener_resumen_legacy,
    variantes_numero_factura,
)
from tests.helpers import cerrar_sesion, nueva_sesion

JPEG_MINIMO = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


def _excel_de_respuesta(respuesta) -> openpyxl.Workbook:
    """Lee el StreamingResponse del Excel global y devuelve el libro en memoria."""

    async def _leer_stream(resp):
        chunks = []
        async for chunk in resp.body_iterator:
            chunks.append(chunk if isinstance(chunk, bytes) else chunk.encode())
        return b"".join(chunks)

    return openpyxl.load_workbook(io.BytesIO(asyncio.run(_leer_stream(respuesta))))


def _filas_por_factura(ws) -> dict:
    """Indexa las filas de la hoja por el valor de la columna Nº Factura."""
    return {fila[1]: fila for fila in ws.iter_rows(min_row=2, values_only=True)}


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
        wb = _excel_de_respuesta(streaming_res)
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

    # ------------------------------------------------------------------
    # Prefijo "NO." obligatorio y fusión de firmas vivas + legacy
    # ------------------------------------------------------------------
    def _crear_despacho_vivo(self, numeros_y_montos):
        cliente = Cliente(codigo_cliente="13598", nombre="Cliente 13598")
        contenedor = Contenedor(numero_interno="C-LIVE-13598")
        self.db.add_all([cliente, contenedor])
        self.db.flush()

        facturas = []
        for numero, monto in numeros_y_montos:
            fac = FacturaInventario(
                cliente_id=cliente.id,
                contenedor_id=contenedor.id,
                numero_factura=numero,
                monto_mercancia=monto,
                cantidad_esperada=10,
                cantidad_recibida=10,
            )
            self.db.add(fac)
            facturas.append(fac)
        self.db.flush()

        despacho = DespachoCamion(codigo_despacho="D-LIVE-13598", estado="Confirmado")
        self.db.add(despacho)
        self.db.flush()
        for fac in facturas:
            self.db.add(DetalleDespacho(
                despacho_id=despacho.id,
                factura_id=fac.id,
                cajas_enviadas=1,
            ))
        self.db.commit()
        return facturas

    def _exportar_excel_global(self, current_user):
        fake_req = MagicMock()
        fake_req.base_url = "https://dafang.felgve.com/"
        return _excel_de_respuesta(
            exportar_firmas_jefe_global(
                request=fake_req,
                db=self.db,
                current_user=current_user,
            )
        )

    def test_normalizacion_prefijo_no(self):
        casos = {
            "8270": "NO.8270",
            "no.8270": "NO.8270",
            "NO. 8270": "NO.8270",
            "N° 8270": "NO.8270",
            "Nº 8270": "NO.8270",
            "0008270": "NO.8270",
        }
        for entrada, esperado in casos.items():
            with self.subTest(entrada=entrada):
                self.assertEqual(normalizar_numero_factura_excel(entrada), esperado)
                self.assertEqual(
                    normalizar_numero_factura_excel(entrada, con_prefijo=False),
                    esperado[3:],
                )
                variantes = variantes_numero_factura(entrada)
                self.assertIn("8270", variantes)
                self.assertIn("NO.8270", {v.upper() for v in variantes})

        self.assertEqual(limpiar_prefijo_factura("  NO.  8270  "), "8270")

    def test_excel_global_normaliza_prefijo_no_y_fusiona_vivo_con_legacy(self):
        self._crear_despacho_vivo([("1002", 10.0), ("8270", 20.0)])

        wb = self._exportar_excel_global(self.admin)
        self.assertIn("13598", wb.sheetnames)
        ws = wb["13598"]
        filas = _filas_por_factura(ws)

        self.assertIn("NO.1002", filas)
        self.assertIn("NO.8270", filas)
        self.assertNotIn("1002", filas)
        self.assertNotIn("8270", filas)

        # La factura viva 8270 y la legacy NO.8270 deben quedar en una sola fila.
        numeros_8270 = [
            fila[1] for fila in ws.iter_rows(min_row=2, values_only=True)
            if fila[1] == "NO.8270"
        ]
        self.assertEqual(len(numeros_8270), 1)
        self.assertIn("Ver Firma", filas["NO.8270"][0])
        self.assertNotIn("Sin Firma", filas["NO.8270"][0])
        self.assertIn("Sin Firma", filas["NO.1002"][0])

        # El visor encuentra tanto la factura viva sin prefijo como la fusionada.
        datos_1002 = obtener_firmas_factura(
            factura="NO.1002", cliente="13598", db=self.db, current_user=self.admin
        )
        self.assertEqual(datos_1002["numero_factura"], "NO.1002")

        datos_8270 = obtener_firmas_factura(
            factura="NO.8270", cliente="13598", db=self.db, current_user=self.admin
        )
        self.assertEqual(datos_8270["numero_factura"], "NO.8270")
        self.assertTrue(datos_8270["firmas"])
        self.assertTrue(any(
            "13598/NO.8270.jpg" in firma["url_firma"]
            for firma in datos_8270["firmas"]
        ))

    def test_foto_solo_en_factura_legacy_llega_al_excel_y_al_visor(self):
        sincronizar_sqlite_legacy(forzar=True, db=self.db, current_user=self.admin)

        fac = self.db.query(LegacyFactura).filter_by(id=11).one()
        desp = self.db.query(LegacyDespacho).filter_by(factura_id=11).one()
        self.assertIsNone(desp.foto_firma_url)

        ruta_foto = self.firmas_dir / "82715" / "FOTO_GENERAL_1266.jpg"
        ruta_foto.parent.mkdir(parents=True, exist_ok=True)
        ruta_foto.write_bytes(JPEG_MINIMO)
        fac.foto_firma_url = "static/Facturas_Firmadas/82715/FOTO_GENERAL_1266.jpg"
        self.db.commit()

        wb = self._exportar_excel_global(self.admin)
        fila = _filas_por_factura(wb["82715"])["NO.1266"]
        self.assertIn("Ver Firma", fila[0])
        self.assertNotIn("Sin Firma", fila[0])

        datos = obtener_firmas_visor_legacy(
            db=self.db, factura="NO.1266", cliente="82715"
        )
        self.assertIsNotNone(datos)
        urls = [firma["url_firma"] for firma in datos["firmas"]]
        self.assertIn(
            "/archivos/static/Facturas_Firmadas/82715/FOTO_GENERAL_1266.jpg",
            urls,
        )

    def test_exportacion_incluye_legacy_sin_permiso_mod_legacy(self):
        usuario_ver_firmas = Usuario(
            username="visor_solo_firmas",
            password_hash="x",
            rol="visor",
            activo=True,
            permisos=json.dumps({"ver_firmas": True, "mod_legacy": False}),
        )
        self.db.add(usuario_ver_firmas)
        self.db.commit()

        wb = self._exportar_excel_global(usuario_ver_firmas)
        self.assertIn("13598", wb.sheetnames)
        fila = _filas_por_factura(wb["13598"])["NO.8270"]
        self.assertIn("Ver Firma", fila[0])
        self.assertNotIn("Sin Firma", fila[0])

    def test_visor_html_incluye_modal_zoom_rotacion_y_reset(self):
        respuesta = visor_firmas_html(factura="NO.8270", cliente="13598")
        html = respuesta.body.decode("utf-8")

        for marcador in (
            'id="visorImagenModal"',
            'role="dialog"',
            'aria-modal="true"',
            'aria-label="Cerrar visor"',
            'id="visorZoomIn"',
            'id="visorZoomOut"',
            'id="visorPorcentaje"',
            'id="visorRotar"',
            'id="visorReset"',
            "Doble clic para ajustar",
            "Cargando imagen...",
            "No se pudo cargar la imagen",
        ):
            with self.subTest(marcador=marcador):
                self.assertIn(marcador, html)

        self.assertNotIn('target="_blank"', html)
        self.assertIn("5 * 60 * 1000", html)


if __name__ == "__main__":
    unittest.main()
