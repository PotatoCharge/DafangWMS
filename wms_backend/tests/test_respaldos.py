import gzip
import json
import os
import shutil
import tempfile
import unittest
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app import auth_cookies
from app.database import get_db
from app.main import app
from app.models import (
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
    RespaldoArchivoSync,
    RespaldoDriveCarpeta,
    Usuario,
    utcnow,
)
from app.routes.auth import limiter
from app.security import get_password_hash
from app.services import gdrive_client, respaldo_crypto, respaldo_manager
from app.services.respaldo_db import (
    ErrorRespaldoBD,
    generar_respaldo_bd_sql_gz,
    restaurar_respaldo_sql_gz,
    verificar_respaldo_sql_gz,
)
from tests.helpers import cerrar_sesion, nueva_sesion


class FakeGoogleDriveServer:
    """Simula los endpoints OAuth2 y Drive API v3 sobre httpx.MockTransport."""

    def __init__(self, email: str = "respaldos@dafang.test"):
        self.email = email
        self.seq = 100
        self.folders = {}  # id -> {id, name, parent, trashed}
        self.files = {}    # id -> {id, name, parent, content, createdTime, trashed}
        self.resumable_sessions = {}  # session_id -> {meta, existing_id, chunks}
        self.upload_calls = 0
        self.media_upload_names = []
        self.token_exchanges = 0
        self.token_refreshes = 0

    def _next_id(self, prefix: str) -> str:
        self.seq += 1
        return f"{prefix}_{self.seq}"

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query)

        # 1. OAuth2 token endpoint
        if parsed.netloc == "oauth2.googleapis.com" and parsed.path == "/token":
            body = urllib.parse.parse_qs(request.content.decode("utf-8"))
            grant = (body.get("grant_type") or [""])[0]
            if grant == "authorization_code":
                self.token_exchanges += 1
                return httpx.Response(
                    200,
                    json={
                        "access_token": "acc_initial_token",
                        "refresh_token": "ref_valid_token_xyz",
                        "expires_in": 3600,
                        "token_type": "Bearer",
                    },
                )
            if grant == "refresh_token":
                self.token_refreshes += 1
                return httpx.Response(
                    200,
                    json={
                        "access_token": f"acc_refreshed_{self.token_refreshes}",
                        "expires_in": 3600,
                        "token_type": "Bearer",
                    },
                )
            return httpx.Response(400, json={"error": "unsupported_grant_type"})

        # 2. Drive about
        if parsed.path == "/drive/v3/about":
            return httpx.Response(
                200,
                json={
                    "user": {"emailAddress": self.email, "displayName": "Dafang Admin"},
                    "storageQuota": {
                        "limit": str(15 * 1024 ** 3),
                        "usage": str(2 * 1024 ** 3),
                        "usageInDrive": str(2 * 1024 ** 3),
                    },
                },
            )

        # 3. Resumable upload chunk PUT
        if parsed.path.startswith("/upload/session/"):
            sid = parsed.path.split("/")[-1]
            sess = self.resumable_sessions[sid]
            sess["chunks"].append(request.content)
            cr = request.headers.get("Content-Range", "")
            # bytes start-end/total
            partes = cr.replace("bytes ", "").split("/")
            rango, total = partes[0].split("-"), int(partes[1])
            fin = int(rango[1])
            if fin + 1 < total:
                return httpx.Response(308)
            full_bytes = b"".join(sess["chunks"])
            meta = sess["meta"]
            fid = sess["existing_id"] or self._next_id("file")
            parent = (meta.get("parents") or [self.files.get(fid, {}).get("parent")])[0]
            self._store_file(fid, meta["name"], parent, full_bytes)
            return httpx.Response(200, json={"id": fid, "name": meta["name"], "size": str(len(full_bytes))})

        # 4. Upload endpoint (multipart or resumable init)
        if parsed.path.startswith("/upload/drive/v3/files"):
            upload_type = (qs.get("uploadType") or [""])[0]
            existing_id = None
            if parsed.path != "/upload/drive/v3/files":
                existing_id = parsed.path.split("/")[-1]

            if upload_type == "resumable":
                meta = json.loads(request.content.decode("utf-8"))
                sid = self._next_id("sess")
                self.resumable_sessions[sid] = {
                    "meta": meta,
                    "existing_id": existing_id,
                    "chunks": [],
                }
                return httpx.Response(
                    200,
                    headers={"Location": f"https://www.googleapis.com/upload/session/{sid}"},
                )

            if upload_type == "multipart":
                raw = request.content
                parts = raw.split(b"\r\n\r\n")
                meta_raw = parts[1].split(b"\r\n--")[0]
                meta = json.loads(meta_raw.decode("utf-8"))
                file_bytes = parts[2].rsplit(b"\r\n--", 1)[0]
                fid = existing_id or self._next_id("file")
                parent = (meta.get("parents") or [self.files.get(fid, {}).get("parent")])[0]
                self._store_file(fid, meta["name"], parent, file_bytes)
                return httpx.Response(200, json={"id": fid, "name": meta["name"], "size": str(len(file_bytes))})

        # 5. Files metadata / folders / list / delete
        if parsed.path == "/drive/v3/files" and request.method == "GET":
            q = (qs.get("q") or [""])[0]
            if gdrive_client.FOLDER_MIME_TYPE in q and "mimeType =" in q:
                # Folder lookup
                name = q.split("name = '", 1)[1].split("'", 1)[0]
                parent = "root"
                if "' in parents" in q:
                    parent = q.split(" and '")[-1].split("' in parents")[0]
                matches = [
                    {"id": f["id"], "name": f["name"]}
                    for f in self.folders.values()
                    if not f["trashed"] and f["name"] == name and f["parent"] == parent
                ]
                return httpx.Response(200, json={"files": matches})

            # List files in folder
            parent = q.split("'", 2)[1] if "'" in q else ""
            matches = [
                {
                    "id": f["id"],
                    "name": f["name"],
                    "size": str(len(f["content"])),
                    "createdTime": f["createdTime"],
                }
                for f in self.files.values()
                if not f["trashed"] and f["parent"] == parent
            ]
            matches.sort(key=lambda x: x["createdTime"], reverse=True)
            return httpx.Response(200, json={"files": matches})

        if parsed.path == "/drive/v3/files" and request.method == "POST":
            body = json.loads(request.content.decode("utf-8"))
            fid = self._next_id("fld")
            parent = (body.get("parents") or ["root"])[0]
            self.folders[fid] = {
                "id": fid,
                "name": body["name"],
                "parent": parent,
                "trashed": False,
            }
            return httpx.Response(200, json={"id": fid, "name": body["name"]})

        if parsed.path.startswith("/drive/v3/files/"):
            fid = parsed.path.split("/")[-1]
            if request.method == "GET":
                fld = self.folders.get(fid)
                if not fld:
                    return httpx.Response(404, json={"error": {"message": "Not found"}})
                return httpx.Response(
                    200,
                    json={
                        "id": fld["id"],
                        "name": fld["name"],
                        "mimeType": gdrive_client.FOLDER_MIME_TYPE,
                        "trashed": fld["trashed"],
                    },
                )
            if request.method == "DELETE":
                if fid in self.files:
                    self.files[fid]["trashed"] = True
                    return httpx.Response(204)
                if fid in self.folders:
                    self.folders[fid]["trashed"] = True
                    return httpx.Response(204)
                return httpx.Response(404, json={"error": {"message": "Not found"}})

        return httpx.Response(404, json={"error": f"Unhandled fake route: {request.method} {url}"})

    def _store_file(self, fid: str, name: str, parent: str, content: bytes) -> None:
        self.upload_calls += 1
        if not name.startswith("dafang_db_"):
            self.media_upload_names.append(name)
        created = f"2026-11-21T12:00:{self.seq % 60:02d}.{self.seq:04d}Z"
        self.files[fid] = {
            "id": fid,
            "name": name,
            "parent": parent,
            "content": content,
            "createdTime": created,
            "trashed": False,
        }


class TestModuloRespaldos(unittest.TestCase):
    """Pruebas integrales del módulo de Respaldos, cifrado, BD round-trip, OAuth 2.0 y sync incremental."""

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

        self.tmpdir = Path(tempfile.mkdtemp(prefix="dafang_test_respaldos_"))
        self.backup_dir = self.tmpdir / "backups"
        self.images_dir = self.tmpdir / "images"
        self.legacy_dir = self.tmpdir / "Facturas_Firmadas"
        self.backup_dir.mkdir(parents=True)
        self.images_dir.mkdir(parents=True)
        self.legacy_dir.mkdir(parents=True)

        self._env_backup = {
            "BACKUP_DIR": os.environ.get("BACKUP_DIR"),
            "WMS_IMAGES_DIR": os.environ.get("WMS_IMAGES_DIR"),
            "LEGACY_FIRMAS_DIR": os.environ.get("LEGACY_FIRMAS_DIR"),
            "PUBLIC_BASE_URL": os.environ.get("PUBLIC_BASE_URL"),
        }
        os.environ["BACKUP_DIR"] = str(self.backup_dir)
        os.environ["WMS_IMAGES_DIR"] = str(self.images_dir)
        os.environ["LEGACY_FIRMAS_DIR"] = str(self.legacy_dir)
        os.environ["PUBLIC_BASE_URL"] = "https://dafang.felgve.com"

        self.db = nueva_sesion()
        self.admin = Usuario(
            username="admin",
            password_hash=self.password_hash,
            rol="admin",
            activo=True,
            permisos="{}",
        )
        self.visor_con_usuarios = Usuario(
            username="visor_gestor",
            password_hash=self.password_hash,
            rol="visor",
            activo=True,
            permisos=json.dumps({"mod_usuarios": True, "mod_facturas": True}),
        )
        self.visor_normal = Usuario(
            username="visor_normal",
            password_hash=self.password_hash,
            rol="visor",
            activo=True,
            permisos=json.dumps({"mod_facturas": True}),
        )
        self.cliente = Usuario(
            username="cliente_uno",
            password_hash=self.password_hash,
            rol="cliente",
            codigo_cliente_asignado="CLI-1",
            activo=True,
            permisos=json.dumps({"mod_facturas": True}),
        )
        self.db.add_all([self.admin, self.visor_con_usuarios, self.visor_normal, self.cliente])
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

    def _login(self, username: str, password: str = "clave12345"):
        limiter.reset()
        self.client.cookies.clear()
        res = self.client.post(
            "/api/auth/login",
            data={"username": username, "password": password},
        )
        self.assertEqual(res.status_code, 200)
        return res.json()["csrf_token"]

    # ------------------------------------------------------------------
    # 1. Seguridad y control de acceso estricto (solo rol == 'admin')
    # ------------------------------------------------------------------
    def test_acceso_estricto_solo_rol_admin(self):
        # Sin sesión -> 401
        self.assertEqual(self.client.get("/api/respaldos/resumen").status_code, 401)

        # Visor con mod_usuarios=True, visor normal y cliente -> 403 en todos los endpoints
        for usr in ("visor_gestor", "visor_normal", "cliente_uno"):
            csrf = self._login(usr)
            self.assertEqual(self.client.get("/api/respaldos/resumen").status_code, 403, f"fallo GET resumen {usr}")
            self.assertEqual(self.client.get("/api/respaldos/historial").status_code, 403)
            self.assertEqual(self.client.get("/api/respaldos/estado").status_code, 403)
            self.assertEqual(
                self.client.put(
                    "/api/respaldos/config",
                    json={"programacion_habilitada": True},
                    headers={"X-CSRF-Token": csrf},
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post("/api/respaldos/ejecutar", json={}, headers={"X-CSRF-Token": csrf}).status_code,
                403,
            )

        # Admin -> 200
        self._login("admin")
        res = self.client.get("/api/respaldos/resumen")
        self.assertEqual(res.status_code, 200)
        datos = res.json()
        self.assertEqual(
            datos["redirect_uri_sugerido"],
            "https://dafang.felgve.com/api/respaldos/gdrive/oauth/callback",
        )

    # ------------------------------------------------------------------
    # 2. Cifrado Fernet y no exposición de secretos
    # ------------------------------------------------------------------
    def test_cifrado_credenciales_y_no_exposicion(self):
        csrf = self._login("admin")
        res = self.client.put(
            "/api/respaldos/gdrive/credenciales",
            json={
                "client_id": "12345.apps.googleusercontent.com",
                "client_secret": "GOCSPX-super-secreto-999",
                "gdrive_folder_name": "DafangWMS_Backups",
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(res.status_code, 200)
        body_txt = res.text
        self.assertNotIn("GOCSPX-super-secreto-999", body_txt)
        self.assertTrue(res.json()["tiene_gdrive_client_secret"])

        # En BD el secreto está cifrado, nunca en texto plano
        cfg_db = self.db.query(ConfiguracionRespaldos).first()
        self.assertIsNotNone(cfg_db.gdrive_client_secret_enc)
        self.assertNotIn("GOCSPX-super-secreto-999", cfg_db.gdrive_client_secret_enc)
        self.assertEqual(
            respaldo_crypto.descifrar_secreto(cfg_db.gdrive_client_secret_enc),
            "GOCSPX-super-secreto-999",
        )

        # Actualizar carpeta sin reenviar client_secret conserva el secreto anterior
        res2 = self.client.put(
            "/api/respaldos/gdrive/credenciales",
            json={
                "client_id": "12345.apps.googleusercontent.com",
                "client_secret": "",
                "gdrive_folder_name": "Respaldos_Dafang_2026",
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(res2.status_code, 200)
        self.db.refresh(cfg_db)
        self.assertEqual(
            respaldo_crypto.descifrar_secreto(cfg_db.gdrive_client_secret_enc),
            "GOCSPX-super-secreto-999",
        )
        self.assertEqual(cfg_db.gdrive_folder_name, "Respaldos_Dafang_2026")

        # Si cambia SECRET_KEY, descifrar falla de forma controlada
        with patch.object(respaldo_crypto, "SECRET_KEY", "otra-clave-distinta-de-32-caracteres"):
            with self.assertRaises(respaldo_crypto.ErrorDescifradoSecreto):
                respaldo_crypto.descifrar_secreto(cfg_db.gdrive_client_secret_enc)

    # ------------------------------------------------------------------
    # 3. Round-trip completo de volcado y restauración de BD (.sql.gz)
    # ------------------------------------------------------------------
    def test_volcado_verificacion_y_restauracion_bd_round_trip(self):
        cli = Cliente(
            codigo_cliente="CLI-ZH",
            nombre="Comercial O'Reilly & Hijos",
            telefono="+58 412-5550000",
            direccion="Av. Principal;\nEdificio 'Norte' -- Piso 2",
        )
        cont = Contenedor(numero_interno="C-900", serial="MSKU1234567", estado="En Almacén")
        self.db.add_all([cli, cont])
        self.db.flush()

        fac = FacturaInventario(
            cliente_id=cli.id,
            contenedor_id=cont.id,
            numero_factura="F-900-A",
            monto_mercancia=1250.75,
            cbm_total=4.32,
            cantidad_esperada=12,
            cantidad_recibida=12,
            notas_faltante="Sin novedades; revisado 'ok'\nLínea 2",
        )
        self.db.add(fac)
        self.db.flush()

        item = ItemFactura(
            factura_id=fac.id,
            descripcion_original="保温杯 500ml '不锈钢'; -- test",
            descripcion_traducida="Termo acero inoxidable 500ml",
            cantidad=12,
            cbm_caja=0.36,
            peso_total=42.5,
        )
        desp = DespachoCamion(codigo_despacho="D-900", estado="Entregado", retiro_cliente=True)
        self.db.add_all([item, desp])
        self.db.flush()
        det = DetalleDespacho(despacho_id=desp.id, factura_id=fac.id, cajas_enviadas=5)

        lcli = LegacyCliente(nombre="LEGACY_CLI", creado_en="2024-01-01")
        self.db.add_all([det, lcli])
        self.db.flush()
        lfac = LegacyFactura(cliente_id=lcli.id, numero_factura="NO.1234", monto_total=99.5, container=12)
        self.db.add(lfac)
        self.db.flush()
        self.db.add(LegacyDespacho(factura_id=lfac.id, fecha_despacho="2024-02-01", cantidad=3, container=12))
        # Registro interno excluido del dump
        self.db.add(HistorialRespaldo(tipo="manual", iniciado_por="admin", estado="en_progreso"))
        self.db.commit()

        destino = self.backup_dir / "dafang_db_roundtrip.sql.gz"
        meta = generar_respaldo_bd_sql_gz(destino, self.db.get_bind())
        self.assertTrue(destino.is_file())
        self.assertGreater(meta["tamano_bytes"], 100)
        self.assertGreaterEqual(meta["filas_respaldadas"], 10)
        self.assertNotIn("historial_respaldos", meta["detalle_tablas"])

        # Verificación íntegra
        verif = verificar_respaldo_sql_gz(destino)
        self.assertTrue(verif["valido"])
        self.assertTrue(verif["sha_interno_verificado"])

        # Detectar corrupción en contenido SQL
        corrupto = self.backup_dir / "corrupto.sql.gz"
        with gzip.open(destino, "rb") as src, gzip.open(corrupto, "wb") as dst:
            contenido = src.read().replace(b"Comercial O''Reilly", b"ALTERADO")
            dst.write(contenido)
        with self.assertRaises(ErrorRespaldoBD):
            verificar_respaldo_sql_gz(corrupto)

        # Limpiar tablas y restaurar desde el .sql.gz
        self.db.query(DetalleDespacho).delete()
        self.db.query(DespachoCamion).delete()
        self.db.query(ItemFactura).delete()
        self.db.query(FacturaInventario).delete()
        self.db.query(Contenedor).delete()
        self.db.query(Cliente).delete()
        self.db.query(LegacyDespacho).delete()
        self.db.query(LegacyFactura).delete()
        self.db.query(LegacyCliente).delete()
        self.db.commit()
        self.assertEqual(self.db.query(Cliente).count(), 0)

        res_rest = restaurar_respaldo_sql_gz(destino, self.db.get_bind())
        self.assertTrue(res_rest["restaurado"])
        self.db.expire_all()

        cli_rest = self.db.query(Cliente).filter(Cliente.codigo_cliente == "CLI-ZH").first()
        self.assertIsNotNone(cli_rest)
        self.assertEqual(cli_rest.nombre, "Comercial O'Reilly & Hijos")
        self.assertEqual(cli_rest.direccion, "Av. Principal;\nEdificio 'Norte' -- Piso 2")

        item_rest = self.db.query(ItemFactura).first()
        self.assertEqual(item_rest.descripcion_original, "保温杯 500ml '不锈钢'; -- test")
        self.assertAlmostEqual(item_rest.peso_total, 42.5)
        self.assertEqual(self.db.query(LegacyDespacho).count(), 1)
        self.assertEqual(self.db.query(DetalleDespacho).count(), 1)

    # ------------------------------------------------------------------
    # 4. Respaldo local, descarga, retención segura y guardrail de disco
    # ------------------------------------------------------------------
    def test_respaldo_local_descarga_retencion_y_guardrail_disco(self):
        # Archivo ajeno que NUNCA debe tocar la retención
        ajeno = self.backup_dir / "static_20261105_094826.tar.gz"
        ajeno.write_bytes(b"archivo-manual-previo")

        csrf = self._login("admin")
        # Retención local = 2
        res_cfg = self.client.put(
            "/api/respaldos/config",
            json={
                "programacion_habilitada": False,
                "dias_semana": [0, 1, 2],
                "hora_programada": "03:00",
                "subir_a_gdrive": False,
                "sincronizar_imagenes": False,
                "sincronizar_firmas_legacy": False,
                "retencion_local": 2,
                "retencion_gdrive": 10,
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(res_cfg.status_code, 200)

        # Ejecutar 3 respaldos locales
        ids = []
        for _ in range(3):
            res_run = self.client.post(
                "/api/respaldos/ejecutar",
                json={"subir_a_gdrive": False, "sincronizar_imagenes": False, "sincronizar_firmas_legacy": False},
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(res_run.status_code, 200)
            ids.append(res_run.json()["id"])
            respaldo_manager.esperar_respaldo_actual(timeout=10)

        # Verificar que solo quedan 2 archivos gestionados + el archivo ajeno intacto
        gestionados = [p for p in self.backup_dir.iterdir() if p.name.startswith("dafang_db_")]
        self.assertEqual(len(gestionados), 2)
        self.assertTrue(ajeno.is_file())

        # Descargar el más reciente
        res_dl = self.client.get(f"/api/respaldos/historial/{ids[-1]}/descargar")
        self.assertEqual(res_dl.status_code, 200)
        self.assertIn("no-store", res_dl.headers.get("cache-control", ""))
        self.assertTrue(gzip.decompress(res_dl.content).startswith(b"-- =="))

        # Eliminar registro del historial borra también su archivo local
        res_del = self.client.delete(
            f"/api/respaldos/historial/{ids[-1]}",
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(res_del.status_code, 200)
        self.assertTrue(res_del.json()["archivo_local_eliminado"])
        self.assertEqual(self.client.get(f"/api/respaldos/historial/{ids[-1]}/descargar").status_code, 404)

        # Guardrail de espacio insuficiente en disco
        res_low = respaldo_manager.iniciar_respaldo(
            self.db,
            tipo="manual",
            iniciado_por="admin",
            subir_a_gdrive=False,
            sincronizar_imagenes=False,
            sincronizar_firmas_legacy=False,
            min_free_disk_bytes=10**18,
            ejecutar_en_hilo=False,
        )
        self.assertEqual(res_low["estado"], "error")
        self.assertIn("Espacio libre insuficiente", res_low["detalle"])

    # ------------------------------------------------------------------
    # 5. Flujo OAuth 2.0 completo + validación/no-reutilización de state
    # ------------------------------------------------------------------
    def test_oauth_gdrive_flujo_completo_y_proteccion_state(self):
        fake = FakeGoogleDriveServer(email="admin@dafang.com")
        csrf = self._login("admin")

        self.client.put(
            "/api/respaldos/gdrive/credenciales",
            json={
                "client_id": "cid-123.apps.googleusercontent.com",
                "client_secret": "sec-456",
                "gdrive_folder_name": "DafangWMS_Backups",
            },
            headers={"X-CSRF-Token": csrf},
        )

        res_init = self.client.post(
            "/api/respaldos/gdrive/oauth/iniciar",
            json={"origin": "https://dafang.felgve.com"},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(res_init.status_code, 200)
        auth_url = res_init.json()["auth_url"]
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(auth_url).query)
        self.assertEqual(qs["scope"][0], gdrive_client.GDRIVE_OAUTH_SCOPE)
        self.assertEqual(qs["access_type"][0], "offline")
        self.assertEqual(qs["prompt"][0], "consent")
        state = qs["state"][0]

        # State manipulado -> redirige con error
        res_bad = self.client.get(
            "/api/respaldos/gdrive/oauth/callback",
            params={"code": "fake_code", "state": state + "tampered"},
            follow_redirects=False,
        )
        self.assertEqual(res_bad.status_code, 302)
        self.assertIn("gdrive=error", res_bad.headers["location"])

        # Callback legítimo con mock transport
        transport = fake.transport()
        with patch.object(gdrive_client, "_crear_cliente", side_effect=lambda t=None: httpx.Client(transport=transport)):
            res_ok = self.client.get(
                "/api/respaldos/gdrive/oauth/callback",
                params={"code": "auth_code_ok", "state": state},
                follow_redirects=False,
            )
            self.assertEqual(res_ok.status_code, 302)
            self.assertIn("gdrive=conectado", res_ok.headers["location"])

            # Reutilizar el mismo state (replay) debe rechazarse
            res_replay = self.client.get(
                "/api/respaldos/gdrive/oauth/callback",
                params={"code": "auth_code_ok", "state": state},
                follow_redirects=False,
            )
            self.assertEqual(res_replay.status_code, 302)
            self.assertIn("gdrive=error", res_replay.headers["location"])

            # Probar conexión devuelve cuota y carpeta
            res_test = self.client.post("/api/respaldos/gdrive/probar", headers={"X-CSRF-Token": csrf})
            self.assertEqual(res_test.status_code, 200)
            self.assertEqual(res_test.json()["cuenta"]["email"], "admin@dafang.com")
            self.assertIn("drive.google.com/drive/folders/", res_test.json()["gdrive_folder_url"])

        # Desconectar limpia token y estado
        res_disc = self.client.post("/api/respaldos/gdrive/desconectar", headers={"X-CSRF-Token": csrf})
        self.assertEqual(res_disc.status_code, 200)
        self.assertFalse(res_disc.json()["config"]["gdrive_conectado"])

    # ------------------------------------------------------------------
    # 6. Sincronización incremental de fotos + retención Drive + resumable
    # ------------------------------------------------------------------
    def test_sincronizacion_incremental_gdrive_y_retencion_remota(self):
        fake = FakeGoogleDriveServer(email="sync@dafang.com")
        transport = fake.transport()

        # Preparar configuración conectada
        respaldo_manager.guardar_credenciales_gdrive(
            self.db,
            client_id="cid-sync",
            client_secret="sec-sync",
            folder_name="DafangWMS_Backups",
        )
        respaldo_manager.completar_conexion_gdrive(
            self.db,
            refresh_token="ref-sync",
            access_token="acc-sync",
            transport=transport,
        )
        respaldo_manager.guardar_config_respaldos(
            self.db,
            programacion_habilitada=False,
            dias_semana=[0, 1, 2, 3, 4, 5, 6],
            hora_programada="03:00",
            subir_a_gdrive=True,
            sincronizar_imagenes=True,
            sincronizar_firmas_legacy=True,
            retencion_local=5,
            retencion_gdrive=2,
        )

        # Crear fotos de prueba en static/images y Facturas_Firmadas
        f1 = self.images_dir / "19645" / "6162" / "ITEM_1.jpg"
        f2 = self.images_dir / "19645" / "6162" / "INV_1.jpg"
        f3 = self.images_dir / "20001" / "9001" / "FIRMA_1.jpg"
        f_leg = self.legacy_dir / "CLI_OLD" / "NO.500.jpg"
        for p, data in (
            (f1, b"jpg-item-1" * 100),
            (f2, b"jpg-inv-1" * 80),
            (f3, b"jpg-firma-big" * 500),  # probará ruta resumable al bajar el umbral
            (f_leg, b"jpg-legacy-1" * 50),
        ):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)

        # Corrida 1 (forzando resumable en archivos > 2 KB para probar chunking real)
        with patch.object(gdrive_client, "MULTIPART_MAX_BYTES", 2048), patch.object(
            gdrive_client, "RESUMABLE_CHUNK_BYTES", 2048
        ):
            r1 = respaldo_manager.iniciar_respaldo(
                self.db,
                tipo="manual",
                iniciado_por="admin",
                subir_a_gdrive=True,
                sincronizar_imagenes=True,
                sincronizar_firmas_legacy=True,
                gdrive_transport=transport,
                ejecutar_en_hilo=False,
            )
        self.assertEqual(r1["estado"], "completado")
        self.assertTrue(r1["subido_gdrive_bd"])
        self.assertEqual(r1["archivos_totales"], 4)
        self.assertEqual(r1["archivos_subidos"], 4)
        self.assertEqual(r1["archivos_omitidos"], 0)
        self.assertEqual(self.db.query(RespaldoArchivoSync).count(), 4)
        self.assertGreaterEqual(self.db.query(RespaldoDriveCarpeta).count(), 4)

        # Corrida 2 sin cambios -> 0 fotos subidas, 4 omitidas
        fake.media_upload_names.clear()
        r2 = respaldo_manager.iniciar_respaldo(
            self.db,
            tipo="manual",
            iniciado_por="admin",
            subir_a_gdrive=True,
            sincronizar_imagenes=True,
            sincronizar_firmas_legacy=True,
            gdrive_transport=transport,
            ejecutar_en_hilo=False,
        )
        self.assertEqual(r2["estado"], "completado")
        self.assertEqual(r2["archivos_subidos"], 0)
        self.assertEqual(r2["archivos_omitidos"], 4)
        self.assertEqual(fake.media_upload_names, [])

        # Corrida 3: 1 archivo nuevo + 1 archivo modificado -> solo sube esos 2
        f4 = self.images_dir / "20001" / "9001" / "ITEM_NUEVO.jpg"
        f4.write_bytes(b"nuevo-contenido")
        f1.write_bytes(b"jpg-item-1-modificado-con-otro-tamano")
        os.utime(f1, (f1.stat().st_atime + 10, f1.stat().st_mtime + 10))

        fake.media_upload_names.clear()
        r3 = respaldo_manager.iniciar_respaldo(
            self.db,
            tipo="manual",
            iniciado_por="admin",
            subir_a_gdrive=True,
            sincronizar_imagenes=True,
            sincronizar_firmas_legacy=True,
            gdrive_transport=transport,
            ejecutar_en_hilo=False,
        )
        self.assertEqual(r3["estado"], "completado")
        self.assertEqual(r3["archivos_totales"], 5)
        self.assertEqual(r3["archivos_subidos"], 2)
        self.assertEqual(r3["archivos_omitidos"], 3)
        self.assertEqual(set(fake.media_upload_names), {"ITEM_1.jpg", "ITEM_NUEVO.jpg"})

        # Retención en Drive = 2 -> solo 2 snapshots de BD activos en Drive, y las 5 fotos intactas
        db_en_drive = [
            f for f in fake.files.values() if not f["trashed"] and f["name"].startswith("dafang_db_")
        ]
        fotos_en_drive = [
            f for f in fake.files.values() if not f["trashed"] and not f["name"].startswith("dafang_db_")
        ]
        self.assertEqual(len(db_en_drive), 2)
        self.assertEqual(len(fotos_en_drive), 5)

    # ------------------------------------------------------------------
    # 7. Scheduler automático y recuperación de respaldos interrumpidos
    # ------------------------------------------------------------------
    def test_scheduler_calculo_proxima_ejecucion_y_recuperacion_interrumpidos(self):
        tz_ve = timezone(timedelta(hours=-4))
        # Sábado 21 Nov 2026 a las 14:00 -04 (weekday=5)
        ahora_sabado = datetime(2026, 11, 21, 14, 0, 0, tzinfo=tz_ve)

        # Guardar hora 03:00 (ya pasó hoy) con todos los días -> debe programar para domingo 22 a las 03:00 -04 (07:00 UTC)
        cfg = respaldo_manager.guardar_config_respaldos(
            self.db,
            programacion_habilitada=True,
            dias_semana=[0, 1, 2, 3, 4, 5, 6],
            hora_programada="03:00",
            subir_a_gdrive=False,
            sincronizar_imagenes=False,
            sincronizar_firmas_legacy=False,
            retencion_local=7,
            retencion_gdrive=14,
            ahora=ahora_sabado,
        )
        self.assertEqual(cfg["proxima_ejecucion_utc"], "2026-11-22T07:00:00Z")

        # Evaluar a las 14:05 del sábado -> NO debe disparar
        self.assertIsNone(
            respaldo_manager.evaluar_y_disparar_programacion(
                self.db,
                ahora=datetime(2026, 11, 21, 14, 5, 0, tzinfo=tz_ve),
                ejecutar_en_hilo=False,
            )
        )

        # Evaluar el domingo 22 a las 03:00:10 -04 -> SÍ dispara respaldo automático
        disparado = respaldo_manager.evaluar_y_disparar_programacion(
            self.db,
            ahora=datetime(2026, 11, 22, 3, 0, 10, tzinfo=tz_ve),
            ejecutar_en_hilo=False,
        )
        self.assertIsNotNone(disparado)
        self.assertEqual(disparado["tipo"], "automatico")
        self.assertEqual(disparado["estado"], "completado")

        # Evaluar 2 minutos después el mismo domingo -> NO dispara de nuevo y próxima ejecución es lunes 23
        self.assertIsNone(
            respaldo_manager.evaluar_y_disparar_programacion(
                self.db,
                ahora=datetime(2026, 11, 22, 3, 2, 0, tzinfo=tz_ve),
                ejecutar_en_hilo=False,
            )
        )
        cfg_post = respaldo_manager.serializar_config(
            self.db, ahora=datetime(2026, 11, 22, 3, 2, 0, tzinfo=tz_ve)
        )
        self.assertEqual(cfg_post["proxima_ejecucion_utc"], "2026-11-23T07:00:00Z")

        # Recuperación de respaldo huérfano al arranque
        huerfano = HistorialRespaldo(
            tipo="manual",
            iniciado_por="admin",
            estado="en_progreso",
            fase_actual="Sincronizando archivos (10/50)",
            iniciado_en=utcnow(),
        )
        self.db.add(huerfano)
        self.db.commit()
        marcados = respaldo_manager.recuperar_respaldos_interrumpidos(self.db)
        self.assertEqual(marcados, 1)
        self.db.refresh(huerfano)
        self.assertEqual(huerfano.estado, "interrumpido")


if __name__ == "__main__":
    unittest.main()
