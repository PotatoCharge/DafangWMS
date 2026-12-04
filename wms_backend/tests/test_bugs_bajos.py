"""Pruebas de regresión para los 5 bugs bajos (#41 a #45)."""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

import httpx
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app import auth_cookies
from app.database import Base, get_db
from app.main import app
from app.models import (
    Cliente,
    ConfiguracionRespaldos,
    Contenedor,
    DespachoCamion,
    DetalleDespacho,
    FacturaInventario,
    ItemFactura,
    PagoFactura,
    Usuario,
)
from app.routes.auth import limiter
from app.routes.clientes import obtener_perfil_cliente, obtener_todos_los_clientes
from app.routes.importacion import upload_paquete_preprocesado
from app.security import get_password_hash
from app.services import gdrive_client, respaldo_crypto, respaldo_db, respaldo_manager
from scripts import restaurar_respaldo
from tests.helpers import cerrar_sesion, nueva_sesion
from tests.test_respaldos import FakeGoogleDriveServer

JPG_VALIDO = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


class _FakeZipUpload:
    def __init__(self, data: bytes, filename: str = "paquete.zip"):
        self._buf = io.BytesIO(data)
        self.filename = filename

    async def read(self, size: int = -1):
        return self._buf.read(size)


def _construir_zip(manifest: dict, archivos: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest))
        for nombre, contenido in (archivos or {}).items():
            z.writestr(nombre, contenido)
    return buf.getvalue()


class TestBugsBajos(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password_hash = get_password_hash("clave12345")

    def setUp(self):
        limiter.reset()
        respaldo_crypto.limpiar_oauth_states()
        respaldo_manager.invalidar_cache_almacenamiento()
        respaldo_manager._guardar_cuota_gdrive_cache(None)

        self._samesite_original = auth_cookies.COOKIE_SAMESITE
        self._secure_original = auth_cookies.COOKIE_SECURE
        auth_cookies.COOKIE_SAMESITE = "lax"
        auth_cookies.COOKIE_SECURE = False

        self.tmpdir = Path(tempfile.mkdtemp(prefix="dafang_test_bajos_"))
        self.backup_dir = self.tmpdir / "backups"
        self.images_dir = self.tmpdir / "images"
        self.backup_dir.mkdir(parents=True)
        self.images_dir.mkdir(parents=True)

        self._env_backup = {
            k: os.environ.get(k)
            for k in (
                "BACKUP_DIR",
                "WMS_IMAGES_DIR",
                "TEST_RESTAURAR_DB_URL",
            )
        }
        os.environ["BACKUP_DIR"] = str(self.backup_dir)
        os.environ["WMS_IMAGES_DIR"] = str(self.images_dir)

        self.db = nueva_sesion()
        self.admin = Usuario(
            username="admin_bajos",
            password_hash=self.password_hash,
            rol="admin",
            activo=True,
            permisos="{}",
        )
        self.db.add(self.admin)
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
        auth_cookies.COOKIE_SECURE = self._secure_original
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
    # #41: Búsqueda de clientes también filtra por teléfono
    # ------------------------------------------------------------------
    def test_41_busqueda_clientes_por_telefono(self):
        self.db.add_all([
            Cliente(codigo_cliente="CLI-TEL-1", nombre="Importadora Norte", telefono="0414-5559988"),
            Cliente(codigo_cliente="CLI-TEL-2", nombre="Comercial Sur", telefono="0424-1112233"),
            Cliente(codigo_cliente="CLI-TEL-3", nombre="Cliente Sin Tel", telefono=None),
        ])
        self.db.commit()

        res = obtener_todos_los_clientes(db=self.db, current_user=self.admin, limit=20, q="0414")
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["items"][0]["codigo"], "CLI-TEL-1")

        res_sub = obtener_todos_los_clientes(db=self.db, current_user=self.admin, limit=20, q="11122")
        self.assertEqual(res_sub["total"], 1)
        self.assertEqual(res_sub["items"][0]["codigo"], "CLI-TEL-2")

        res_vacio = obtener_todos_los_clientes(db=self.db, current_user=self.admin, limit=20, q="999999")
        self.assertEqual(res_vacio["total"], 0)

    # ------------------------------------------------------------------
    # #42: Boundary aleatorio, verificación en 1 pasada, PRAGMA finally y revisión Alembic
    # ------------------------------------------------------------------
    def test_42_multipart_boundary_aleatorio_y_restauracion_segura(self):
        boundaries = []
        base_server = FakeGoogleDriveServer(email="b42@dafang.test")

        def handler(request: httpx.Request) -> httpx.Response:
            ct = request.headers.get("content-type", "")
            if "multipart/related; boundary=" in ct:
                boundaries.append(ct.split("boundary=", 1)[1])
            return base_server.handle(request)

        transport = httpx.MockTransport(handler)
        archivo_local = self.tmpdir / "foto.jpg"
        archivo_local.write_bytes(JPG_VALIDO)

        with gdrive_client.GoogleDriveClient(
            "cid", "sec", "ref", access_token="acc", transport=transport
        ) as drive:
            drive.subir_archivo_streaming(archivo_local, "a.jpg", "root")
            drive.subir_archivo_streaming(archivo_local, "b.jpg", "root")

        self.assertEqual(len(boundaries), 2)
        self.assertNotEqual(boundaries[0], boundaries[1])
        self.assertNotIn("dafang_wms_drive_boundary_7f3a", boundaries)

        # Generar respaldo con alembic_version simulado
        self.db.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        self.db.execute(text("INSERT INTO alembic_version (version_num) VALUES ('a7d4e9c6f508')"))
        self.db.add(Cliente(codigo_cliente="CLI-R42", nombre="Cliente 42"))
        self.db.commit()

        ruta_gz = self.backup_dir / "dafang_db_test42.sql.gz"
        respaldo_db.generar_respaldo_bd_sql_gz(ruta_gz, self.db.get_bind())
        sha_real = hashlib.sha256(ruta_gz.read_bytes()).hexdigest()

        # Verificar calcula sha256_archivo en la misma pasada (sin invocar calcular_sha256_archivo)
        with patch.object(
            respaldo_db,
            "calcular_sha256_archivo",
            side_effect=AssertionError("No debe leer el .gz por segunda vez"),
        ):
            verif = respaldo_db.verificar_respaldo_sql_gz(ruta_gz)
        self.assertEqual(verif["sha256_archivo"], sha_real)

        # Restaurar en BD destino que SÍ tiene la misma revisión reutiliza info_verificada
        engine_ok = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine_ok)
        with engine_ok.begin() as conn:
            conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES ('a7d4e9c6f508')"))
        try:
            with patch.object(
                respaldo_db,
                "verificar_respaldo_sql_gz",
                side_effect=AssertionError("No debe re-verificar cuando info_verificada es válida"),
            ):
                res_ok = respaldo_db.restaurar_respaldo_sql_gz(
                    ruta_gz, engine_ok, info_verificada=verif
                )
            self.assertTrue(res_ok["restaurado"])
        finally:
            engine_ok.dispose()

        # BD destino SIN alembic_version (rev_destino=None) debe rechazarse salvo ignorar_revision=True
        engine_sin_rev = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine_sin_rev)
        try:
            with self.assertRaises(respaldo_db.ErrorRespaldoBD):
                respaldo_db.restaurar_respaldo_sql_gz(ruta_gz, engine_sin_rev)

            res_ign = respaldo_db.restaurar_respaldo_sql_gz(
                ruta_gz, engine_sin_rev, ignorar_revision=True
            )
            self.assertTrue(res_ign["restaurado"])
        finally:
            engine_sin_rev.dispose()

        # En SQLite, un fallo durante restauración debe restaurar PRAGMA foreign_keys = ON
        sql_invalido = "INSERT INTO tabla_que_no_existe (x) VALUES (1);\n"
        sha_invalido = hashlib.sha256(sql_invalido.encode("utf-8")).hexdigest()
        ruta_fail = self.backup_dir / "dafang_db_fail42.sql.gz"
        with gzip.open(ruta_fail, "wt", encoding="utf-8", newline="") as gz:
            gz.write(sql_invalido)
            gz.write(f"\n-- DAFANG_WMS_MANIFEST: {json.dumps({'version': 1, 'dialect': 'sqlite', 'sha256_sql': sha_invalido})}\n")

        engine_fk = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        with engine_fk.begin() as conn:
            conn.execute(text("PRAGMA foreign_keys = ON"))
        try:
            with self.assertRaises(respaldo_db.ErrorRespaldoBD):
                respaldo_db.restaurar_respaldo_sql_gz(ruta_fail, engine_fk)
            with engine_fk.connect() as conn:
                fk_activo = conn.execute(text("PRAGMA foreign_keys")).scalar()
            self.assertEqual(fk_activo, 1)
        finally:
            engine_fk.dispose()

        # CLI soporta --database-url-env sin aviso y avisa cuando se usa --database-url
        db_cli = self.tmpdir / "cli_restore.db"
        eng_cli = create_engine(f"sqlite:///{db_cli}")
        Base.metadata.create_all(eng_cli)
        with eng_cli.begin() as conn:
            conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES ('a7d4e9c6f508')"))
        eng_cli.dispose()

        os.environ["TEST_RESTAURAR_DB_URL"] = f"sqlite:///{db_cli}"
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with (
            patch.object(restaurar_respaldo, "load_dotenv"),
            patch("sys.argv", [
                "restaurar_respaldo.py",
                str(ruta_gz),
                "--confirmar-restauracion",
                "--database-url-env",
                "TEST_RESTAURAR_DB_URL",
            ]),
            redirect_stdout(out_buf),
            redirect_stderr(err_buf),
        ):
            rc = restaurar_respaldo.main()
        self.assertEqual(rc, 0, err_buf.getvalue())
        self.assertEqual(err_buf.getvalue(), "")

        out_buf2 = io.StringIO()
        err_buf2 = io.StringIO()
        with (
            patch.object(restaurar_respaldo, "load_dotenv"),
            patch("sys.argv", [
                "restaurar_respaldo.py",
                str(ruta_gz),
                "--confirmar-restauracion",
                "--database-url",
                f"sqlite:///{db_cli}",
            ]),
            redirect_stdout(out_buf2),
            redirect_stderr(err_buf2),
        ):
            rc2 = restaurar_respaldo.main()
        self.assertEqual(rc2, 0, err_buf2.getvalue())
        self.assertIn("--database-url", err_buf2.getvalue())

    # ------------------------------------------------------------------
    # #43: DST con ZoneInfo y cambio de cuenta Google sin nuevo refresh_token
    # ------------------------------------------------------------------
    def test_43_dst_programacion_y_cambio_cuenta_gdrive(self):
        ny = ZoneInfo("America/New_York")
        # Primavera DST 2026-03-08 (pasa de EST -05:00 a EDT -04:00 a las 02:00)
        antes_spring = datetime(2026, 3, 7, 10, 0, tzinfo=ny)
        prox_spring = respaldo_manager.calcular_proxima_ejecucion_utc([6], "03:00", ahora=antes_spring)
        self.assertEqual(prox_spring, datetime(2026, 3, 8, 7, 0))

        # Otoño DST 2026-11-01 (vuelve de EDT -04:00 a EST -05:00 a las 02:00)
        antes_fall = datetime(2026, 10, 31, 10, 0, tzinfo=ny)
        prox_fall = respaldo_manager.calcular_proxima_ejecucion_utc([6], "03:00", ahora=antes_fall)
        self.assertEqual(prox_fall, datetime(2026, 11, 1, 8, 0))

        # Conexión inicial con Cuenta A
        respaldo_manager.guardar_credenciales_gdrive(
            self.db, client_id="cid-43", client_secret="sec-43", folder_name="DafangWMS_Backups"
        )
        srv_a = FakeGoogleDriveServer(email="cuenta_a@dafang.com")
        respaldo_manager.completar_conexion_gdrive(
            self.db,
            refresh_token="ref_cuenta_a",
            access_token="acc_a",
            transport=srv_a.transport(),
        )
        cfg = self.db.query(ConfiguracionRespaldos).first()
        folder_a = cfg.gdrive_folder_id
        self.assertEqual(cfg.gdrive_email, "cuenta_a@dafang.com")

        # Intentar conectar Cuenta B SIN refresh_token nuevo debe fallar y conservar Cuenta A
        srv_b = FakeGoogleDriveServer(email="cuenta_b@dafang.com")
        with self.assertRaises(gdrive_client.ErrorGoogleDrive):
            respaldo_manager.completar_conexion_gdrive(
                self.db,
                refresh_token=None,
                access_token="acc_b",
                transport=srv_b.transport(),
            )
        self.db.expire_all()
        cfg = self.db.query(ConfiguracionRespaldos).first()
        self.assertEqual(cfg.gdrive_email, "cuenta_a@dafang.com")
        self.assertEqual(cfg.gdrive_folder_id, folder_a)
        _, _, ref_guardado, _ = respaldo_manager.obtener_credenciales_oauth_descifradas(self.db)
        self.assertEqual(ref_guardado, "ref_cuenta_a")

        # Reconectar misma Cuenta A sin nuevo refresh_token sí conserva el existente
        res_misma = respaldo_manager.completar_conexion_gdrive(
            self.db,
            refresh_token=None,
            access_token="acc_a2",
            transport=srv_a.transport(),
        )
        self.assertTrue(res_misma["conectado"])

        # Cambiar a Cuenta B CON nuevo refresh_token sí actualiza y reinicia carpeta
        res_cambio = respaldo_manager.completar_conexion_gdrive(
            self.db,
            refresh_token="ref_cuenta_b",
            access_token="acc_b2",
            transport=srv_b.transport(),
        )
        self.assertTrue(res_cambio["conectado"])
        self.db.expire_all()
        cfg = self.db.query(ConfiguracionRespaldos).first()
        self.assertEqual(cfg.gdrive_email, "cuenta_b@dafang.com")
        _, _, ref_nuevo, _ = respaldo_manager.obtener_credenciales_oauth_descifradas(self.db)
        self.assertEqual(ref_nuevo, "ref_cuenta_b")

    # ------------------------------------------------------------------
    # #44: Perfil cliente completo y montos exactos en Numeric(12, 2) / Decimal
    # ------------------------------------------------------------------
    def test_44_perfil_cliente_y_montos_numeric_decimal(self):
        cli = Cliente(codigo_cliente="CLI-44", nombre="Cliente Numeric")
        cont = Contenedor(numero_interno="C-44", estado="Recibida")
        self.db.add_all([cli, cont])
        self.db.flush()

        fac1 = FacturaInventario(
            cliente_id=cli.id,
            contenedor_id=cont.id,
            numero_factura="F-44-A",
            monto_mercancia=Decimal("100.00"),
            cantidad_esperada=5,
            cantidad_recibida=3,
            estado_pago=None,
        )
        fac2 = FacturaInventario(
            cliente_id=cli.id,
            contenedor_id=cont.id,
            numero_factura="F-44-B",
            monto_mercancia=Decimal("100.00"),
            cantidad_esperada=2,
            cantidad_recibida=2,
            estado_pago="Pendiente",
        )
        self.db.add_all([fac1, fac2])
        self.db.flush()
        self.db.add(ItemFactura(
            factura_id=fac1.id,
            descripcion_original="Test",
            descripcion_traducida="Prueba",
            cantidad=5,
            cantidad_recibida=3,
        ))
        self.db.commit()

        perfil = obtener_perfil_cliente("CLI-44", db=self.db, current_user=self.admin)
        facs_por_num = {f["numero_factura"]: f for f in perfil["facturas"]}
        self.assertEqual(facs_por_num["F-44-A"]["estado_contenedor"], "Recibida")
        self.assertEqual(facs_por_num["F-44-A"]["estado_pago"], "Pendiente")
        self.assertEqual(facs_por_num["F-44-A"]["items"][0]["cantidad_recibida"], 3)
        self.assertEqual(facs_por_num["F-44-A"]["monto_mercancia"], 100.0)

        csrf = self._login("admin_bajos")
        headers = {"X-CSRF-Token": csrf}

        # Pagos fraccionados exactos: 33.33 + 33.33 + 33.34 = 100.00
        for abono, esp_estado in (("33.33", "Parcial"), ("33.33", "Parcial"), ("33.34", "Pagada")):
            r = self.client.post(
                "/api/pagos/registrar/F-44-A",
                data={"monto": abono, "metodo_pago": "Zelle"},
                headers=headers,
            )
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["estado_actual"], esp_estado)
        self.assertEqual(r.json()["deuda_restante"], 0.0)

        # Sin tolerancia falsa: 99.99 sobre 100.00 queda Parcial, 0.02 excede deuda, 0.001 se rechaza
        r_99 = self.client.post(
            "/api/pagos/registrar/F-44-B",
            data={"monto": "99.99", "metodo_pago": "Efectivo"},
            headers=headers,
        )
        self.assertEqual(r_99.status_code, 200, r_99.text)
        self.assertEqual(r_99.json()["estado_actual"], "Parcial")
        self.assertEqual(r_99.json()["deuda_restante"], 0.01)

        r_subcent = self.client.post(
            "/api/pagos/registrar/F-44-B",
            data={"monto": "0.001", "metodo_pago": "Efectivo"},
            headers=headers,
        )
        self.assertEqual(r_subcent.status_code, 400)

        r_exceso = self.client.post(
            "/api/pagos/registrar/F-44-B",
            data={"monto": "0.02", "metodo_pago": "Efectivo"},
            headers=headers,
        )
        self.assertEqual(r_exceso.status_code, 400)

        r_cent = self.client.post(
            "/api/pagos/registrar/F-44-B",
            data={"monto": "0.01", "metodo_pago": "Efectivo"},
            headers=headers,
        )
        self.assertEqual(r_cent.status_code, 200, r_cent.text)
        self.assertEqual(r_cent.json()["estado_actual"], "Pagada")

        # Actualizar factura e importar paquete ZIP operan limpiamente sobre Decimal
        r_upd = self.client.put(
            f"/api/inventario/factura/{fac2.id}",
            data={"monto_mercancia": "150.25"},
            headers=headers,
        )
        self.assertEqual(r_upd.status_code, 200, r_upd.text)
        self.db.expire_all()
        fac2_db = self.db.query(FacturaInventario).filter_by(id=fac2.id).one()
        self.assertEqual(fac2_db.estado_pago, "Parcial")
        self.assertEqual(Decimal(str(fac2_db.monto_mercancia)), Decimal("150.25"))

        z_bytes = _construir_zip(
            {
                "contenedor": {"numero_interno": "C-44"},
                "facturas": [{
                    "codigo_cliente": "CLI-44",
                    "nombre_cliente": "Cliente Numeric",
                    "numero_factura": "F-44-B",
                    "monto_mercancia": 10.25,
                    "cbm_total": 0.5,
                    "cantidad_esperada": 1,
                    "items": [],
                }],
                "huerfanas": [],
                "stats": {},
            },
            {},
        )
        res_zip = asyncio.run(upload_paquete_preprocesado(_FakeZipUpload(z_bytes), self.db))
        self.assertEqual(res_zip["numero_interno"], "C-44")
        self.db.expire_all()
        fac2_zip = self.db.query(FacturaInventario).filter_by(id=fac2.id).one()
        self.assertEqual(Decimal(str(fac2_zip.monto_mercancia)), Decimal("160.50"))

        # Excel global despachos serializa montos Decimal sin TypeError
        desp = DespachoCamion(codigo_despacho="D-44", estado="En Carga")
        self.db.add(desp)
        self.db.flush()
        self.db.add(DetalleDespacho(despacho_id=desp.id, factura_id=fac2.id, cajas_enviadas=1))
        self.db.commit()
        res_excel = self.client.get(
            "/api/despachos/excel-firmas-global/todos",
            params={"incluir_vivos": "true", "incluir_legacy": "false"},
        )
        self.assertEqual(res_excel.status_code, 200, res_excel.text)
        wb = load_workbook(io.BytesIO(res_excel.content), data_only=True)
        self.assertIn("CLI-44", wb.sheetnames)
        ws = wb["CLI-44"]
        valores_hoja = [c for fila in ws.iter_rows(values_only=True) for c in fila]
        self.assertIn(160.5, valores_hoja)


if __name__ == "__main__":
    unittest.main()
