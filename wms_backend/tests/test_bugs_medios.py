"""Pruebas de regresión para los 13 bugs medios (#28 a #40)."""

import io
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import openpyxl
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import auth_cookies
from app.database import Base, get_db
from app.main import app
from app.models import (
    Chofer,
    Cliente,
    ConfiguracionRespaldos,
    Contenedor,
    DespachoCamion,
    DetalleDespacho,
    FacturaInventario,
    HistorialRespaldo,
    ItemFactura,
    LegacyCliente,
    LegacyDespacho,
    LegacyFactura,
    PagoFactura,
    Usuario,
)
from app.routes.auth import limiter
from app.routes.clientes import ClienteCreateUpdate, actualizar_cliente, crear_cliente_manual
from app.routes.despachos import DespachoUpdate, actualizar_despacho
from app.routes.respaldos import _url_retorno_frontend
from app.security import get_password_hash
from app.services import gdrive_client, respaldo_crypto, respaldo_manager
from app.services.legacy_db import guardar_firma_legacy, listar_facturas_legacy, migrar_sqlite_a_bd_principal
from app.services.respaldo_db import (
    _obtener_tablas_ordenadas,
    formatear_literal_sql,
    generar_respaldo_bd_sql_gz,
    restaurar_respaldo_sql_gz,
)
from tests.helpers import cerrar_sesion, nueva_sesion


JPG_VALIDO = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


class TestBugsMedios(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password_hash = get_password_hash("clave12345")

    def setUp(self):
        limiter.reset()
        respaldo_crypto.limpiar_oauth_states()
        respaldo_manager.invalidar_cache_almacenamiento()
        respaldo_manager._guardar_cuota_gdrive_cache(None)

        self._samesite_original = auth_cookies.COOKIE_SAMESITE
        auth_cookies.COOKIE_SAMESITE = "lax"

        self.tmpdir = Path(tempfile.mkdtemp(prefix="dafang_test_medios_"))
        self.backup_dir = self.tmpdir / "backups"
        self.images_dir = self.tmpdir / "images"
        self.legacy_dir = self.tmpdir / "Facturas_Firmadas"
        self.legacy_db = self.tmpdir / "gestor_despachos.db"
        self.backup_dir.mkdir(parents=True)
        self.images_dir.mkdir(parents=True)
        self.legacy_dir.mkdir(parents=True)

        self._env_backup = {
            k: os.environ.get(k)
            for k in (
                "BACKUP_DIR",
                "WMS_IMAGES_DIR",
                "LEGACY_FIRMAS_DIR",
                "LEGACY_DB_PATH",
                "PUBLIC_BASE_URL",
                "CORS_ORIGINS",
                "BACKUP_ENCRYPTION_KEY",
            )
        }
        os.environ["BACKUP_DIR"] = str(self.backup_dir)
        os.environ["WMS_IMAGES_DIR"] = str(self.images_dir)
        os.environ["LEGACY_FIRMAS_DIR"] = str(self.legacy_dir)
        os.environ["LEGACY_DB_PATH"] = str(self.legacy_db)
        os.environ["CORS_ORIGINS"] = "https://dafang.felgve.com"
        os.environ.pop("PUBLIC_BASE_URL", None)
        os.environ.pop("BACKUP_ENCRYPTION_KEY", None)

        self.db = nueva_sesion()
        self.admin = Usuario(
            username="admin_medios",
            password_hash=self.password_hash,
            rol="admin",
            activo=True,
            permisos="{}",
        )
        self.visor_elim = Usuario(
            username="visor_eliminador",
            password_hash=self.password_hash,
            rol="visor",
            activo=True,
            permisos=json.dumps({
                "mod_facturas": True,
                "mod_legacy": True,
                "eliminar": True,
                "editar": False,
                "ver_firmas": False,
            }),
        )
        self.cliente = Usuario(
            username="cliente_medios",
            password_hash=self.password_hash,
            rol="cliente",
            codigo_cliente_asignado="CLI-CASE",
            activo=True,
            permisos=json.dumps({
                "mod_facturas": True,
                "mod_legacy": True,
                "ver_firmas": True,
            }),
        )
        self.db.add_all([self.admin, self.visor_elim, self.cliente])
        self.db.commit()

        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def tearDown(self):
        respaldo_manager.esperar_respaldo_actual(timeout=10)
        app.dependency_overrides.clear()
        self.client.close()
        limiter.reset()
        respaldo_crypto.limpiar_oauth_states()
        auth_cookies.COOKIE_SAMESITE = self._samesite_original
        cerrar_sesion(self.db)
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        for k, v in self._env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _login(self, username: str) -> str:
        limiter.reset()
        self.client.cookies.clear()
        res = self.client.post(
            "/api/auth/login",
            data={"username": username, "password": "clave12345"},
        )
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["csrf_token"]

    # ------------------------------------------------------------------
    # #28: Open Redirect en OAuth Google Drive vía X-Forwarded-Host
    # ------------------------------------------------------------------
    def test_28_oauth_bloquea_open_redirect_forwarded_host(self):
        csrf = self._login("admin_medios")

        res_resumen = self.client.get(
            "/api/respaldos/resumen",
            headers={"X-Forwarded-Host": "evil.attacker.com", "X-Forwarded-Proto": "https"},
        )
        self.assertEqual(res_resumen.status_code, 200)
        self.assertEqual(
            res_resumen.json()["redirect_uri_sugerido"],
            "https://dafang.felgve.com/api/respaldos/gdrive/oauth/callback",
        )

        res_cb = self.client.get(
            "/api/respaldos/gdrive/oauth/callback",
            params={"error": "access_denied"},
            headers={"X-Forwarded-Host": "evil.attacker.com", "X-Forwarded-Proto": "https"},
            follow_redirects=False,
        )
        self.assertEqual(res_cb.status_code, 302)
        self.assertNotIn("evil.attacker.com", res_cb.headers["location"])
        self.assertTrue(res_cb.headers["location"].startswith("https://dafang.felgve.com/respaldos?"))

        res_iniciar = self.client.post(
            "/api/respaldos/gdrive/oauth/iniciar",
            json={"origin": "https://evil.attacker.com"},
            headers={
                "X-CSRF-Token": csrf,
                "X-Forwarded-Host": "evil.attacker.com",
            },
        )
        # Puede ser 400 por falta de credenciales, pero nunca aceptar origin no listado;
        # probamos con credenciales reales:
        self.client.put(
            "/api/respaldos/gdrive/credenciales",
            json={"client_id": "cid-28", "client_secret": "sec-28"},
            headers={"X-CSRF-Token": csrf},
        )
        res_iniciar = self.client.post(
            "/api/respaldos/gdrive/oauth/iniciar",
            json={"origin": "https://evil.attacker.com"},
            headers={
                "X-CSRF-Token": csrf,
                "X-Forwarded-Host": "evil.attacker.com",
            },
        )
        self.assertEqual(res_iniciar.status_code, 200)
        self.assertEqual(
            res_iniciar.json()["redirect_uri"],
            "https://dafang.felgve.com/api/respaldos/gdrive/oauth/callback",
        )

        # _url_retorno_frontend rechaza orígenes externos y cae en ruta relativa
        self.assertTrue(
            _url_retorno_frontend("https://evil.attacker.com/cb", {"gdrive": "error"}).startswith("/respaldos?")
        )

    # ------------------------------------------------------------------
    # #29: Excluir configuracion_respaldos del dump y BACKUP_ENCRYPTION_KEY
    # ------------------------------------------------------------------
    def test_29_dump_excluye_config_respaldos_y_soporta_backup_encryption_key(self):
        os.environ.pop("BACKUP_ENCRYPTION_KEY", None)
        secreto_legacy = respaldo_crypto.cifrar_secreto("secreto-anterior")

        os.environ["BACKUP_ENCRYPTION_KEY"] = "llave-independiente-respaldos-1234567890"
        secreto_nuevo = respaldo_crypto.cifrar_secreto("secreto-nuevo")

        # Secreto nuevo se descifra incluso si SECRET_KEY cambia
        with patch.object(respaldo_crypto, "SECRET_KEY", "jwt-secret-rotado-completamente-distinto"):
            self.assertEqual(respaldo_crypto.descifrar_secreto(secreto_nuevo), "secreto-nuevo")

        # Secreto antiguo cifrado con SECRET_KEY sigue descifrándose como fallback
        self.assertEqual(respaldo_crypto.descifrar_secreto(secreto_legacy), "secreto-anterior")

        # Guardar fila en ConfiguracionRespaldos y generar volcado
        cfg = ConfiguracionRespaldos(
            id=1,
            gdrive_client_id="cid-no-filtrar",
            gdrive_client_secret_enc=secreto_nuevo,
            gdrive_refresh_token_enc=secreto_nuevo,
        )
        self.db.add(cfg)
        self.db.commit()

        destino = self.backup_dir / "dafang_db_sin_secretos.sql.gz"
        meta = generar_respaldo_bd_sql_gz(destino, self.db.get_bind())
        self.assertNotIn("configuracion_respaldos", meta["detalle_tablas"])
        import gzip
        contenido_sql = gzip.decompress(destino.read_bytes()).decode("utf-8")
        self.assertNotIn("cid-no-filtrar", contenido_sql)
        self.assertNotIn(secreto_nuevo, contenido_sql)

    # ------------------------------------------------------------------
    # #30: Preservación de \r\n, bytea sin doble escape y orden FK
    # ------------------------------------------------------------------
    def test_30_crlf_bytea_y_orden_fk(self):
        self.assertEqual(formatear_literal_sql(b"\xde\xad", dialect="postgresql"), "'\\xdead'::bytea")

        cli = Cliente(
            codigo_cliente="CLI-CRLF",
            nombre="Cliente CRLF",
            direccion="Linea 1\r\nLinea 2\rLinea 3\nFin",
        )
        cont = Contenedor(numero_interno="C-CRLF", estado="Recibida")
        self.db.add_all([cli, cont])
        self.db.flush()
        fac = FacturaInventario(
            cliente_id=cli.id,
            contenedor_id=cont.id,
            numero_factura="F-CRLF",
            cantidad_esperada=5,
            cantidad_recibida=5,
            notas_faltante="Nota\r\ncon CRLF",
        )
        lcli = LegacyCliente(nombre="L-CRLF")
        self.db.add_all([fac, lcli])
        self.db.flush()
        lfac = LegacyFactura(cliente_id=lcli.id, numero_factura="NO.55", monto_total=10.0)
        self.db.add(lfac)
        self.db.flush()
        self.db.add(LegacyDespacho(factura_id=lfac.id, cantidad=5))
        self.db.commit()

        # Orden FK incluso si Base.metadata.sorted_tables estuviera vacío
        dummy_base = SimpleNamespace(metadata=SimpleNamespace(sorted_tables=[]))
        with patch("app.services.respaldo_db.Base", dummy_base):
            with self.db.get_bind().connect() as conn:
                orden = _obtener_tablas_ordenadas(conn)
        self.assertLess(orden.index("legacy_clientes"), orden.index("legacy_facturas"))
        self.assertLess(orden.index("legacy_facturas"), orden.index("legacy_despachos"))
        self.assertLess(orden.index("clientes"), orden.index("facturas_inventario"))

        destino = self.backup_dir / "dafang_db_crlf.sql.gz"
        generar_respaldo_bd_sql_gz(destino, self.db.get_bind())
        self.db.query(FacturaInventario).delete()
        self.db.query(Cliente).delete()
        self.db.commit()

        restaurar_respaldo_sql_gz(destino, self.db.get_bind())
        self.db.expire_all()
        cli_rest = self.db.query(Cliente).filter_by(codigo_cliente="CLI-CRLF").one()
        self.assertEqual(cli_rest.direccion, "Linea 1\r\nLinea 2\rLinea 3\nFin")
        fac_rest = self.db.query(FacturaInventario).filter_by(numero_factura="F-CRLF").one()
        self.assertEqual(fac_rest.notas_faltante, "Nota\r\ncon CRLF")

    # ------------------------------------------------------------------
    # #31: Scheduler, cancelación, retención Drive aislada y lock config
    # ------------------------------------------------------------------
    def test_31_programacion_cancelacion_retencion_y_bloqueo_409(self):
        tz_ve = timezone(timedelta(hours=-4))
        dia = datetime(2026, 11, 22, 10, 0, 0, tzinfo=tz_ve)
        respaldo_manager.guardar_config_respaldos(
            self.db,
            programacion_habilitada=True,
            dias_semana=[0, 1, 2, 3, 4, 5, 6],
            hora_programada="10:00",
            subir_a_gdrive=False,
            sincronizar_imagenes=False,
            sincronizar_firmas_legacy=False,
            retencion_local=5,
            retencion_gdrive=5,
            ahora=dia - timedelta(minutes=5),
        )
        # Simular hilo activo bloqueando la ejecución programada
        evento = threading.Event()
        hilo = threading.Thread(target=evento.wait, args=(5.0,))
        hilo.start()
        try:
            with patch.object(respaldo_manager, "_active_thread", hilo):
                self.assertIsNone(
                    respaldo_manager.evaluar_y_disparar_programacion(
                        self.db, ahora=dia, ejecutar_en_hilo=False
                    )
                )
                # Config Drive/índice debe devolver 409 mientras haya hilo activo
                with self.assertRaises(HTTPException) as ctx409:
                    respaldo_manager.reiniciar_indice_sincronizacion(self.db)
                self.assertEqual(ctx409.exception.status_code, 409)
        finally:
            evento.set()
            hilo.join()

        # Al liberarse el hilo, la programación del día NO se perdió
        ejec = respaldo_manager.evaluar_y_disparar_programacion(
            self.db, ahora=dia + timedelta(minutes=1), ejecutar_en_hilo=False
        )
        self.assertIsNotNone(ejec)
        self.assertEqual(ejec["estado"], "completado")

        # Reprogramar a una hora posterior del mismo día limpia ultima_fecha_programada
        respaldo_manager.guardar_config_respaldos(
            self.db,
            programacion_habilitada=True,
            dias_semana=[0, 1, 2, 3, 4, 5, 6],
            hora_programada="18:00",
            subir_a_gdrive=False,
            sincronizar_imagenes=False,
            sincronizar_firmas_legacy=False,
            retencion_local=5,
            retencion_gdrive=5,
            ahora=dia + timedelta(minutes=2),
        )
        cfg_db = self.db.query(ConfiguracionRespaldos).first()
        self.assertIsNone(cfg_db.ultima_fecha_programada)

        # Error en retención Drive no impide sincronizar imágenes, y cancelar deja "cancelado"
        (self.images_dir / "CLI-31" / "F1").mkdir(parents=True)
        (self.images_dir / "CLI-31" / "F1" / "ITEM_1.jpg").write_bytes(JPG_VALIDO)

        respaldo_manager.guardar_credenciales_gdrive(
            self.db, client_id="cid-31", client_secret="sec-31", folder_name="DafangWMS_Backups"
        )
        from tests.test_respaldos import FakeGoogleDriveServer

        fake = FakeGoogleDriveServer()
        transport = fake.transport()
        respaldo_manager.completar_conexion_gdrive(
            self.db, refresh_token="ref-31", access_token="acc-31", transport=transport
        )
        with patch.object(
            respaldo_manager,
            "aplicar_retencion_gdrive",
            side_effect=gdrive_client.ErrorGoogleDrive("Timeout listando snapshots"),
        ):
            r_ret = respaldo_manager.iniciar_respaldo(
                self.db,
                subir_a_gdrive=True,
                sincronizar_imagenes=True,
                sincronizar_firmas_legacy=False,
                gdrive_transport=transport,
                ejecutar_en_hilo=False,
            )
        self.assertEqual(r_ret["estado"], "parcial")
        self.assertEqual(r_ret["archivos_subidos"], 1)

        # Cancelación durante subida BD a Drive -> estado "cancelado" (no "parcial")
        def _cancel_en_subida(*_a, **_kw):
            respaldo_manager._cancel_event.set()
            raise gdrive_client.ErrorGoogleDrive("Subida cancelada por el administrador.")

        with patch.object(gdrive_client.GoogleDriveClient, "subir_archivo_streaming", side_effect=_cancel_en_subida):
            r_cancel = respaldo_manager.iniciar_respaldo(
                self.db,
                subir_a_gdrive=True,
                sincronizar_imagenes=False,
                sincronizar_firmas_legacy=False,
                gdrive_transport=transport,
                ejecutar_en_hilo=False,
            )
        self.assertEqual(r_cancel["estado"], "cancelado")

    # ------------------------------------------------------------------
    # #32: PDF con Unicode no latin-1, Balance Diario SQLite y colisión códigos
    # ------------------------------------------------------------------
    def test_32_despachos_pdf_unicode_balance_y_colisiones(self):
        csrf = self._login("admin_medios")
        chofer = Chofer(nombre="🚚 Pedro — 北", cedula_placa="AB-123 🚀")
        cli = Cliente(codigo_cliente="CLI-32", nombre="Cliente 32")
        cont = Contenedor(numero_interno="CONT-32", estado="Recibida")
        self.db.add_all([chofer, cli, cont])
        self.db.flush()
        fac = FacturaInventario(
            cliente_id=cli.id,
            contenedor_id=cont.id,
            numero_factura="F-32",
            cantidad_esperada=5,
            cantidad_recibida=5,
        )
        self.db.add(fac)
        self.db.commit()

        # chofer_id inexistente -> 404
        res_404 = self.client.post(
            "/api/despachos/crear",
            json={"chofer_id": 999999, "retiro_cliente": False, "fecha": "2026-12-03"},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(res_404.status_code, 404)

        # Dos despachos en el mismo segundo generan códigos distintos
        with patch("app.routes.despachos._ahora_local_naive", return_value=datetime(2026, 12, 3, 22, 15, 30)):
            r1 = self.client.post(
                "/api/despachos/crear",
                json={"chofer_id": chofer.id, "retiro_cliente": False, "fecha": "2026-12-03", "ruta": "Ruta — Norte 📍"},
                headers={"X-CSRF-Token": csrf},
            )
            r2 = self.client.post(
                "/api/despachos/crear",
                json={"chofer_id": chofer.id, "retiro_cliente": False, "fecha": "2026-12-03"},
                headers={"X-CSRF-Token": csrf},
            )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        cod1 = r1.json()["codigo_despacho"]
        self.assertNotEqual(cod1, r2.json()["codigo_despacho"])

        # Actualizar fecha conserva hora (22:15:30) y actualiza chofer_id sin enviar retiro_cliente
        chofer2 = Chofer(nombre="Chofer Dos", cedula_placa="XY-9")
        self.db.add(chofer2)
        self.db.commit()
        actualizar_despacho(
            cod1,
            DespachoUpdate(fecha="2026-12-04", chofer_id=chofer2.id),
            self.db,
        )
        desp1 = self.db.query(DespachoCamion).filter_by(codigo_despacho=cod1).one()
        self.assertEqual(desp1.fecha, datetime(2026, 12, 4, 22, 15, 30))
        self.assertEqual(desp1.chofer_id, chofer2.id)

        # Regresar a chofer con unicode, cargar factura y confirmar para probar PDF y Balance
        actualizar_despacho(cod1, DespachoUpdate(chofer_id=chofer.id), self.db)
        self.client.post(
            f"/api/despachos/{cod1}/cargar",
            json={"detalles": [{"factura_id": fac.id, "numero_factura": "F-32", "contenedor_interno": "CONT-32", "cajas_a_enviar": 3}]},
            headers={"X-CSRF-Token": csrf},
        )
        self.client.put(
            f"/api/despachos/{cod1}/estado",
            json={"estado": "Confirmado"},
            headers={"X-CSRF-Token": csrf},
        )

        res_pdf = self.client.get(f"/api/despachos/{cod1}/pdf")
        self.assertEqual(res_pdf.status_code, 200)
        self.assertTrue(res_pdf.content.startswith(b"%PDF"))

        res_bal = self.client.get("/api/despachos/balance/2026-12-04/excel")
        self.assertEqual(res_bal.status_code, 200)
        wb = openpyxl.load_workbook(io.BytesIO(res_bal.content))
        ws = wb["Balance Diario"]
        self.assertEqual(ws.cell(row=4, column=2).value, "F-32")
        self.assertEqual(ws.cell(row=4, column=4).value, 3)

    # ------------------------------------------------------------------
    # #33: Módulo Legacy (aislamiento /, case-insensitive, int32, ver_firmas, colisión SQLite)
    # ------------------------------------------------------------------
    def test_33_legacy_aislamiento_ver_firmas_int32_y_migracion(self):
        # Migración SQLite con colisión case-insensitive y datos sucios en container/cantidad
        conn = sqlite3.connect(self.legacy_db)
        conn.executescript(
            """
            CREATE TABLE clientes (id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, creado_en TEXT);
            CREATE TABLE facturas (id INTEGER PRIMARY KEY, cliente_id INTEGER, numero_factura TEXT, monto_total REAL, container TEXT, hora_registro TEXT, creado_en TEXT);
            CREATE TABLE despachos (id INTEGER PRIMARY KEY, factura_id INTEGER, fecha_despacho TEXT, cantidad TEXT, container TEXT, creado_en TEXT);
            INSERT INTO clientes (id, nombre) VALUES (1, 'CLI-CASE'), (2, 'cli-case'), (3, 'MAL/CLI');
            INSERT INTO facturas (id, cliente_id, numero_factura, monto_total, container, hora_registro)
            VALUES (10, 1, 'NO.100', 50.0, '240', '10:00 AM'),
                   (11, 2, 'NO.101', 25.0, 'N/A', '11:00 AM'),
                   (12, 3, 'NO.102', 10.0, '241', '12:00 PM');
            INSERT INTO despachos (id, factura_id, fecha_despacho, cantidad, container)
            VALUES (100, 10, '2026-10-01', '4', '240'),
                   (101, 10, '2026-10-02', '6', '240'),
                   (102, 11, '2026-10-03', 'abc', '99999999999999999999');
            """
        )
        conn.commit()
        conn.close()

        res_mig = migrar_sqlite_a_bd_principal(self.db, forzar=True)
        self.assertTrue(res_mig["migrado"])
        self.assertEqual(self.db.query(LegacyFactura).count(), 3)

        # Cliente con '/' rechazado al guardar firma
        with self.assertRaises(ValueError):
            guardar_firma_legacy(self.db, factura_id=12, file_bytes=JPG_VALIDO)

        # Subir firma en primer despacho actualiza LegacyFactura.foto_firma_url
        guardar_firma_legacy(self.db, factura_id=10, file_bytes=JPG_VALIDO, despacho_id=100)
        # Reemplazar firma del primer despacho actualiza LegacyFactura.foto_firma_url
        guardar_firma_legacy(self.db, factura_id=10, file_bytes=JPG_VALIDO + b"\x00", despacho_id=100)
        fac10 = self.db.query(LegacyFactura).filter_by(id=10).one()
        self.assertIn("NO.100__D100.jpg", fac10.foto_firma_url)

        # Container overflow en filtro devuelve vacío sin error
        over = listar_facturas_legacy(self.db, container="99999999999999999999")
        self.assertEqual(over["items"], [])

        # ver_firmas=False oculta rutas pero conserva tiene_firma=True
        self._login("visor_eliminador")
        res_panel = self.client.get("/api/legacy/panel")
        self.assertEqual(res_panel.status_code, 200)
        item_10 = next(it for it in res_panel.json()["facturas"]["items"] if it["id"] == 10)
        self.assertTrue(item_10["tiene_firma"])
        self.assertIsNone(item_10["foto_firma_principal"])
        self.assertEqual(item_10["fotos_firma"], [])
        self.assertIsNone(item_10["despachos"][0]["foto_firma_url"])

        # Carpeta en minúsculas accessible por cliente CLI-CASE (case-insensitive)
        carpeta_min = self.legacy_dir / "cli-case"
        carpeta_min.mkdir(parents=True, exist_ok=True)
        (carpeta_min / "NO.100.jpg").write_bytes(JPG_VALIDO)
        self._login("cliente_medios")
        res_img = self.client.get("/archivos/static/Facturas_Firmadas/cli-case/NO.100.jpg")
        self.assertEqual(res_img.status_code, 200)

    # ------------------------------------------------------------------
    # #34 y #35: Deduplicación firmas, validaciones clientes, GET sin mutación y pagos
    # ------------------------------------------------------------------
    def test_34_y_35_dedup_firmas_clientes_get_sin_commit_y_permiso_eliminar_pago(self):
        cli = Cliente(codigo_cliente="CLI-34", nombre="Cliente 34")
        cont = Contenedor(numero_interno="C-34", estado="Recibida")
        self.db.add_all([cli, cont])
        self.db.flush()

        fac = FacturaInventario(
            cliente_id=cli.id,
            contenedor_id=cont.id,
            numero_factura="F-34",
            monto_mercancia=100.0,
            cantidad_esperada=5,
            cantidad_recibida=5,
            estado_pago="Pendiente",
        )
        # Fila sin cliente con mismo numero_factura no debe contaminar _grupo_factura
        fac_sin_cli = FacturaInventario(
            cliente_id=None,
            contenedor_id=cont.id,
            numero_factura="F-34",
            monto_mercancia=500.0,
        )
        desp1 = DespachoCamion(codigo_despacho="D-34-1", estado="Confirmado")
        desp2 = DespachoCamion(codigo_despacho="D-34-2", estado="Confirmado")
        self.db.add_all([fac, fac_sin_cli, desp1, desp2])
        self.db.flush()

        # Dos detalles apuntando a la misma ruta de firma -> debe deduplicarse
        self.db.add_all([
            DetalleDespacho(despacho_id=desp1.id, factura_id=fac.id, cajas_enviadas=2, foto_firma_url="static/images/CLI-34/F-34/FIRMA_1.jpg"),
            DetalleDespacho(despacho_id=desp2.id, factura_id=fac.id, cajas_enviadas=3, foto_firma_url="static/images/CLI-34/F-34/FIRMA_1.jpg"),
            # Detalle huérfano que GET /historial NO debe borrar
            DetalleDespacho(despacho_id=None, factura_id=fac.id, cajas_enviadas=1),
        ])
        pago = PagoFactura(
            cliente_id=cli.id,
            numero_factura="F-34",
            monto=100.0,
            metodo_pago="Efectivo",
        )
        self.db.add(pago)
        self.db.commit()

        self._login("admin_medios")
        res_firmas = self.client.get("/api/auth/firmas-factura", params={"factura": "F-34", "cliente": "CLI-34"})
        self.assertEqual(res_firmas.status_code, 200)
        self.assertEqual(len(res_firmas.json()["firmas"]), 1)

        # GET /api/pagos/factura/F-34 devuelve Pagada pero NO muta estado_pago en BD
        res_pago = self.client.get("/api/pagos/factura/F-34", params={"codigo_cliente": "CLI-34"})
        self.assertEqual(res_pago.status_code, 200)
        self.assertEqual(res_pago.json()["monto_total"], 100.0)
        self.assertEqual(res_pago.json()["estado"], "Pagada")
        self.db.expire_all()
        self.assertEqual(self.db.query(FacturaInventario).filter_by(id=fac.id).one().estado_pago, "Pendiente")

        # GET /api/despachos/historial no borra huérfanos
        res_hist = self.client.get("/api/despachos/historial")
        self.assertEqual(res_hist.status_code, 200)
        self.assertEqual(
            self.db.query(DetalleDespacho).filter(DetalleDespacho.despacho_id.is_(None)).count(),
            1,
        )

        # Usuario con eliminar=True, editar=False puede eliminar pago (200) pero no registrar (403)
        csrf_elim = self._login("visor_eliminador")
        res_reg = self.client.post(
            "/api/pagos/registrar/F-34",
            data={"monto": "10", "metodo_pago": "Efectivo"},
            headers={"X-CSRF-Token": csrf_elim},
        )
        self.assertEqual(res_reg.status_code, 403)
        res_del = self.client.delete(
            f"/api/pagos/{pago.id}",
            headers={"X-CSRF-Token": csrf_elim},
        )
        self.assertEqual(res_del.status_code, 200)

        # clientes.py rechaza _huerfanas y barras
        for cod_malo in ("_huerfanas", "_HUERFANAS", "CLI/1", "   "):
            with self.assertRaises(HTTPException) as ctx_cli:
                crear_cliente_manual(ClienteCreateUpdate(codigo_cliente=cod_malo, nombre="Test"), db=self.db)
            self.assertEqual(ctx_cli.exception.status_code, 400)

        with self.assertRaises(HTTPException) as ctx_upd:
            actualizar_cliente(cli.id, ClienteCreateUpdate(codigo_cliente="_huerfanas", nombre="Test"), db=self.db)
        self.assertEqual(ctx_upd.exception.status_code, 400)

    # ------------------------------------------------------------------
    # #38 y #40: Limpiar serial, validación ítem/factura y renombre propio admin
    # ------------------------------------------------------------------
    def test_38_y_40_serial_contenedor_item_descripcion_y_renombre_propio_admin(self):
        csrf = self._login("admin_medios")
        cont = Contenedor(numero_interno="C-38", serial="SER-123", estado="En Tránsito")
        cli = Cliente(codigo_cliente="CLI-38", nombre="Cliente 38")
        self.db.add_all([cont, cli])
        self.db.flush()
        fac = FacturaInventario(
            cliente_id=cli.id,
            contenedor_id=cont.id,
            numero_factura="F-38",
            cantidad_esperada=2,
        )
        self.db.add(fac)
        self.db.flush()
        item = ItemFactura(factura_id=fac.id, descripcion_traducida="Item 38", cantidad=2)
        self.db.add(item)
        self.db.commit()

        # Omitir serial lo conserva; enviar "" lo limpia a None
        r_keep = self.client.put(
            f"/api/inventario/contenedor/{cont.id}",
            json={"numero_interno": "C-38"},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(r_keep.status_code, 200)
        self.db.refresh(cont)
        self.assertEqual(cont.serial, "SER-123")

        r_clear = self.client.put(
            f"/api/inventario/contenedor/{cont.id}",
            json={"numero_interno": "C-38", "serial": ""},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(r_clear.status_code, 200)
        self.db.refresh(cont)
        self.assertIsNone(cont.serial)

        # Descripción vacía en item -> 400
        r_item = self.client.put(
            f"/api/inventario/item/{item.id}",
            data={"descripcion": "   ", "cantidad": "2"},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(r_item.status_code, 400)

        # Placeholders S/N / N/A rechazados en factura
        r_fac = self.client.put(
            f"/api/inventario/factura/{fac.id}",
            data={"contenedor_numero": "S/N"},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(r_fac.status_code, 400)

        # Admin renombra su propio username -> rota cookies y conserva sesión activa
        r_rename = self.client.put(
            f"/api/auth/usuarios/{self.admin.id}",
            json={"username": "admin_renombrado", "rol": "admin", "activo": True},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(r_rename.status_code, 200, r_rename.text)
        self.assertTrue(r_rename.json()["sesion_actualizada"])
        self.assertEqual(r_rename.json()["username"], "admin_renombrado")

        r_list = self.client.get("/api/auth/usuarios")
        self.assertEqual(r_list.status_code, 200, r_list.text)


if __name__ == "__main__":
    unittest.main()
