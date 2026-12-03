"""Pruebas de regresión para los 16 bugs altos de backend (#10 a #25)."""

import asyncio
import gzip
import io
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool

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
    FotoComprobanteHuerfana,
    ItemFactura,
    PagoFactura,
    RespaldoArchivoSync,
    RespaldoDriveCarpeta,
    Usuario,
)
from app.routes import clientes as clientes_route
from app.routes.auth import limiter
from app.routes.importacion import upload_paquete_preprocesado
from app.security import create_access_token, get_password_hash
from app.services.gdrive_client import (
    ErrorGoogleDrive,
    _parse_range_fin,
    refrescar_access_token,
)
from app.services.respaldo_crypto import (
    consumir_oauth_state,
    generar_oauth_state,
    limpiar_oauth_states,
)
from app.services.respaldo_db import (
    ErrorRespaldoBD,
    generar_respaldo_bd_sql_gz,
    restaurar_respaldo_sql_gz,
    verificar_respaldo_sql_gz,
)
from app.services.respaldo_manager import asegurar_estructura_carpetas_drive
from app.utils import (
    guardar_uploadfile,
    header_content_disposition,
    leer_upload_con_limite,
    sanitizar_celda_excel,
    sanitizar_nombre_hoja_excel,
)
from tests.helpers import cerrar_sesion, nueva_sesion


JPG_VALIDO = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"


class _FakeUpload:
    def __init__(self, data: bytes, filename: str = "foto.jpg"):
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


class TestBugsAltos(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password_hash = get_password_hash("clave1234")

    def setUp(self):
        limiter.reset()
        self.db = nueva_sesion()
        self._rutas_cleanup: list[Path] = []

        self.admin = Usuario(
            username="admin_altos",
            password_hash=self.password_hash,
            rol="admin",
            activo=True,
            permisos="{}",
        )
        self.visor_solo_facturas = Usuario(
            username="visor_facturas",
            password_hash=self.password_hash,
            rol="visor",
            activo=True,
            permisos=json.dumps({"mod_facturas": True}),
        )
        self.visor_solo_editar = Usuario(
            username="visor_editar",
            password_hash=self.password_hash,
            rol="visor",
            activo=True,
            permisos=json.dumps({
                "mod_facturas": True,
                "editar": True,
                "crear": False,
                "mod_despachos": False,
                "mod_contenedores": False,
                "mod_clientes": False,
            }),
        )
        self.db.add_all([self.admin, self.visor_solo_facturas, self.visor_solo_editar])
        self.db.commit()

        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        cerrar_sesion(self.db)
        for ruta in self._rutas_cleanup:
            if ruta.is_dir():
                shutil.rmtree(ruta, ignore_errors=True)
            elif ruta.exists():
                try:
                    ruta.unlink()
                except OSError:
                    pass

    def _headers_user(self, usuario: Usuario) -> dict[str, str]:
        token = create_access_token(
            {"sub": usuario.username, "rol": usuario.rol, "tv": int(usuario.token_version or 0)}
        )
        return {"Authorization": f"Bearer {token}"}

    def _crear_factura(
        self,
        *,
        numero_factura: str,
        codigo_cliente: str,
        contenedor_num: str,
        cantidad_esperada: int = 10,
        cantidad_recibida: int | None = 10,
        cantidad_despachada: int = 0,
        monto_mercancia: float = 100.0,
        notas_faltante: str | None = None,
        foto_factura_url: str | None = None,
        estado_contenedor: str = "Recibida",
    ) -> FacturaInventario:
        cli = self.db.query(Cliente).filter_by(codigo_cliente=codigo_cliente).first()
        if not cli:
            cli = Cliente(codigo_cliente=codigo_cliente, nombre=f"Cliente {codigo_cliente}")
            self.db.add(cli)
            self.db.flush()
        cont = self.db.query(Contenedor).filter_by(numero_interno=contenedor_num).first()
        if not cont:
            cont = Contenedor(numero_interno=contenedor_num, estado=estado_contenedor)
            self.db.add(cont)
            self.db.flush()
        fac = FacturaInventario(
            numero_factura=numero_factura,
            cliente_id=cli.id,
            contenedor_id=cont.id,
            cantidad_esperada=cantidad_esperada,
            cantidad_recibida=cantidad_recibida,
            cantidad_despachada=cantidad_despachada,
            monto_mercancia=monto_mercancia,
            notas_faltante=notas_faltante,
            foto_factura_url=foto_factura_url,
        )
        self.db.add(fac)
        self.db.flush()
        return fac

    # ------------------------------------------------------------------
    # #10 & #11: Dump/Restore SQL seguro + verificación de manifiesto
    # ------------------------------------------------------------------
    def test_10_11_respaldo_escapa_newlines_manifiesto_falso_y_detecta_tampering(self):
        nota_maliciosa = (
            'Linea 1\r\n-- DAFANG_WMS_MANIFEST: {"version":1,"sha256_sql":"'
            + ("0" * 64)
            + '"}\nDROP TABLE clientes;--\r\nFin'
        )
        self._crear_factura(
            numero_factura="FAC-DUMP-1",
            codigo_cliente="CLI-DUMP",
            contenedor_num="CONT-DUMP",
            notas_faltante=nota_maliciosa,
        )
        self.db.commit()

        with tempfile.TemporaryDirectory() as tmpdir:
            ruta_gz = Path(tmpdir) / "backup.sql.gz"
            info = generar_respaldo_bd_sql_gz(ruta_gz, self.db.get_bind())
            self.assertEqual(len(info["sha256"]), 64)

            verif = verificar_respaldo_sql_gz(ruta_gz)
            self.assertTrue(verif["valido"])
            self.assertTrue(verif["sha_interno_verificado"])
            self.assertEqual(len(verif["manifest"]["sha256_sql"]), 64)

            # Restaurar en BD limpia y comprobar round-trip exacto de \r\n y texto
            engine_dest = create_engine(
                "sqlite:///:memory:",
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
            )
            Base.metadata.create_all(bind=engine_dest)
            try:
                restaurar_respaldo_sql_gz(ruta_gz, engine_dest, ignorar_revision=True)
                with engine_dest.connect() as conn:
                    nota_restaurada = conn.execute(
                        text("SELECT notas_faltante FROM facturas_inventario WHERE numero_factura = 'FAC-DUMP-1'")
                    ).scalar()
                self.assertEqual(nota_restaurada, nota_maliciosa)
            finally:
                engine_dest.dispose()

            # Tampering: inyectar SQL después del manifiesto debe fallar
            with gzip.open(ruta_gz, "rt", encoding="utf-8", newline="") as f:
                contenido = f.read()
            ruta_tampered = Path(tmpdir) / "tampered.sql.gz"
            with gzip.open(ruta_tampered, "wt", encoding="utf-8", newline="") as f:
                f.write(contenido + "DELETE FROM usuarios;\n")
            with self.assertRaises(ErrorRespaldoBD):
                verificar_respaldo_sql_gz(ruta_tampered)

            # Manifiesto sin sha256_sql válido debe fallar (fail-closed)
            ruta_sin_hash = Path(tmpdir) / "sin_hash.sql.gz"
            lineas = contenido.splitlines(keepends=True)
            lineas[-1] = '-- DAFANG_WMS_MANIFEST: {"version": 1, "motor": "sqlite"}\n'
            with gzip.open(ruta_sin_hash, "wt", encoding="utf-8", newline="") as f:
                f.writelines(lineas)
            with self.assertRaises(ErrorRespaldoBD):
                verificar_respaldo_sql_gz(ruta_sin_hash)

    # ------------------------------------------------------------------
    # #12: Validación de pagos (NaN/Inf/<=0/método vacío/factura $0)
    # ------------------------------------------------------------------
    def test_12_pagos_rechaza_nan_inf_cero_metodo_vacio_y_factura_sin_deuda(self):
        self._crear_factura(
            numero_factura="FAC-PAGO-1",
            codigo_cliente="CLI-PAGO",
            contenedor_num="CONT-P1",
            monto_mercancia=100.0,
        )
        self._crear_factura(
            numero_factura="FAC-PAGO-0",
            codigo_cliente="CLI-PAGO",
            contenedor_num="CONT-P1",
            monto_mercancia=0.0,
        )
        self.db.commit()
        headers = self._headers_user(self.admin)

        for monto_invalido in ("nan", "inf", "-inf", "-5", "0"):
            resp = self.client.post(
                "/api/pagos/registrar/FAC-PAGO-1",
                data={"monto": monto_invalido, "metodo_pago": "Efectivo"},
                headers=headers,
            )
            self.assertEqual(resp.status_code, 400, f"Falló para monto={monto_invalido}: {resp.text}")

        # Método vacío
        resp_met = self.client.post(
            "/api/pagos/registrar/FAC-PAGO-1",
            data={"monto": "10", "metodo_pago": "   "},
            headers=headers,
        )
        self.assertEqual(resp_met.status_code, 400)

        # Factura con monto_mercancia=0
        resp_cero = self.client.post(
            "/api/pagos/registrar/FAC-PAGO-0",
            data={"monto": "10", "metodo_pago": "Efectivo"},
            headers=headers,
        )
        self.assertEqual(resp_cero.status_code, 400)

        # Pago válido + rechazo por exceso
        resp_ok = self.client.post(
            "/api/pagos/registrar/FAC-PAGO-1",
            data={"monto": "60", "metodo_pago": "Efectivo"},
            headers=headers,
        )
        self.assertEqual(resp_ok.status_code, 200, resp_ok.text)

        resp_exceso = self.client.post(
            "/api/pagos/registrar/FAC-PAGO-1",
            data={"monto": "50", "metodo_pago": "Efectivo"},
            headers=headers,
        )
        self.assertEqual(resp_exceso.status_code, 400)

    # ------------------------------------------------------------------
    # #13: Límites de upload y anti-ZIP bomb
    # ------------------------------------------------------------------
    def test_13_upload_limite_y_zip_bomb(self):
        fake_grande = _FakeUpload(b"A" * (2 * 1024 * 1024 + 10), "grande.jpg")
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(leer_upload_con_limite(fake_grande, max_bytes=1 * 1024 * 1024))
        self.assertEqual(ctx.exception.status_code, 413)

        # ZIP bomb por ratio de compresión extremo (2 MB de ceros comprimidos en ~2 KB)
        manifest = {
            "import_hash": "hash-bomb",
            "contenedor": {"numero_interno": "C-BOMB", "serial": "S1"},
            "facturas": [],
            "huerfanas": [],
            "stats": {},
        }
        zip_bomb = _construir_zip(manifest, {"static/images/C-BOMB/bomba.jpg": b"\x00" * (2 * 1024 * 1024)})
        with self.assertRaises(HTTPException) as ctx_zip:
            asyncio.run(upload_paquete_preprocesado(_FakeUpload(zip_bomb, "bomb.zip"), self.db))
        self.assertEqual(ctx_zip.exception.status_code, 400)

    # ------------------------------------------------------------------
    # #14 & #15: Integridad en borrados y borrado físico post-commit
    # ------------------------------------------------------------------
    def test_14_15_borrado_chofer_factura_contenedor_con_despachos_y_post_commit(self):
        chofer = Chofer(nombre="Pedro Chofer", cedula_placa="V-12345 / ABC-123")
        self.db.add(chofer)
        self.db.flush()

        fac = self._crear_factura(
            numero_factura="FAC-DEL-1",
            codigo_cliente="CLI-DEL",
            contenedor_num="CONT-DEL",
            cantidad_esperada=5,
            cantidad_recibida=5,
            cantidad_despachada=2,
        )
        desp = DespachoCamion(codigo_despacho="DESP-DEL-1", estado="En Carga", chofer_id=chofer.id)
        self.db.add(desp)
        self.db.flush()
        self.db.add(DetalleDespacho(despacho_id=desp.id, factura_id=fac.id, cajas_enviadas=2))
        self.db.commit()

        headers = self._headers_user(self.admin)

        # #15: eliminar chofer con despachos devuelve 400 en vez de borrar chofer_id silenciosamente
        resp_ch = self.client.delete(f"/api/despachos/choferes/{chofer.id}", headers=headers)
        self.assertEqual(resp_ch.status_code, 400)
        self.db.refresh(desp)
        self.assertEqual(desp.chofer_id, chofer.id)

        # #14/#19: eliminar factura con despachos devuelve 409
        resp_fac = self.client.delete(f"/api/inventario/factura/{fac.id}", headers=headers)
        self.assertEqual(resp_fac.status_code, 409)

        # #14/#19: eliminar contenedor con despachos devuelve 409
        resp_cont = self.client.delete(f"/api/inventario/contenedor/{fac.contenedor_id}", headers=headers)
        self.assertEqual(resp_cont.status_code, 409)

        # #14: si db.commit() falla al eliminar foto de factura, el archivo físico debe sobrevivir
        carpeta = Path("static/images/CLI-DEL")
        carpeta.mkdir(parents=True, exist_ok=True)
        self._rutas_cleanup.append(carpeta)
        foto_path = carpeta / "factura_test_postcommit.jpg"
        foto_path.write_bytes(JPG_VALIDO)
        fac.foto_factura_url = foto_path.as_posix()
        self.db.commit()

        with patch.object(self.db, "commit", side_effect=RuntimeError("fallo commit simulado")):
            with self.assertRaises(RuntimeError):
                self.client.delete(f"/api/inventario/factura/{fac.id}/foto", headers=headers)
        self.assertTrue(foto_path.exists(), "La foto física fue borrada antes de confirmar db.commit()")

    # ------------------------------------------------------------------
    # #16: CSRF sin bypass Basic, Origin en /refresh y token_version
    # ------------------------------------------------------------------
    def test_16_csrf_sin_bypass_basic_origin_refresh_y_revocacion_token_version(self):
        # Login real para obtener cookies y CSRF
        resp_login = self.client.post(
            "/api/auth/login",
            data={"username": self.admin.username, "password": "clave1234"},
        )
        self.assertEqual(resp_login.status_code, 200)
        csrf_token = resp_login.json()["csrf_token"]

        # Cookie + Authorization: Basic (sin X-CSRF-Token) DEBE fallar con 403 CSRF
        resp_csrf = self.client.post(
            "/api/inventario/cliente/",
            json={"codigo_cliente": "CLI-CSRF", "nombre": "Test CSRF"},
            headers={"Authorization": "Basic Zm9vOmJhcg=="},
        )
        self.assertEqual(resp_csrf.status_code, 403)
        self.assertIn("csrf", resp_csrf.json()["detail"].lower())

        # /api/auth/refresh con Origin no autorizado DEBE fallar con 403
        resp_origin = self.client.post(
            "/api/auth/refresh",
            headers={"Origin": "https://atacante.ejemplo"},
        )
        self.assertEqual(resp_origin.status_code, 403)

        # Token Bearer previo al logout debe quedar revocado tras /logout
        headers_antes = self._headers_user(self.admin)
        self.assertEqual(self.client.get("/api/auth/me", headers=headers_antes).status_code, 200)

        resp_logout = self.client.post(
            "/api/auth/logout",
            headers={"X-CSRF-Token": csrf_token},
        )
        self.assertEqual(resp_logout.status_code, 200)
        self.db.refresh(self.admin)
        self.assertGreaterEqual(self.admin.token_version, 1)

        # Access token previo queda inválido de inmediato (401)
        self.assertEqual(self.client.get("/api/auth/me", headers=headers_antes).status_code, 401)

        # Cambio de contraseña por admin revoca tokens previos del usuario objetivo
        headers_visor_antes = self._headers_user(self.visor_solo_facturas)
        self.assertEqual(self.client.get("/api/auth/me", headers=headers_visor_antes).status_code, 200)

        headers_admin_nuevo = self._headers_user(self.admin)
        resp_upd = self.client.put(
            f"/api/auth/usuarios/{self.visor_solo_facturas.id}",
            json={
                "username": self.visor_solo_facturas.username,
                "rol": self.visor_solo_facturas.rol,
                "password": "nuevaClave1234",
            },
            headers=headers_admin_nuevo,
        )
        self.assertEqual(resp_upd.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me", headers=headers_visor_antes).status_code, 401)

    # ------------------------------------------------------------------
    # #17: Cumplimiento real de mod_* y eliminación de bypass `editar`
    # ------------------------------------------------------------------
    def test_17_permisos_modulos_y_sin_bypass_editar(self):
        h_solo_fac = self._headers_user(self.visor_solo_facturas)
        self.assertEqual(self.client.get("/api/inventario/contenedores", headers=h_solo_fac).status_code, 403)
        self.assertEqual(self.client.get("/api/inventario/clientes", headers=h_solo_fac).status_code, 403)
        self.assertEqual(self.client.get("/api/despachos/historial", headers=h_solo_fac).status_code, 403)
        self.assertEqual(self.client.get("/api/inventario/facturas", headers=h_solo_fac).status_code, 200)

        # Visor con editar=True pero crear=False y mod_despachos=False
        h_editar = self._headers_user(self.visor_solo_editar)
        self.assertEqual(self.client.get("/api/despachos/historial", headers=h_editar).status_code, 403)
        resp_manual = self.client.post(
            "/api/inventario/factura-manual/",
            data={
                "numero_factura": "F-NO-CREAR",
                "contenedor_numero": "C1",
                "codigo_cliente": "CLI1",
            },
            headers=h_editar,
        )
        self.assertEqual(resp_manual.status_code, 403)

    # ------------------------------------------------------------------
    # #18 & #20: Sanitización unificada CJK/espacios, huérfanas y prefijos con '/'
    # ------------------------------------------------------------------
    def test_18_20_clientes_cjk_huerfana_y_prefijo_con_barra(self):
        codigo_cjk = "正叔 01"
        fac = self._crear_factura(
            numero_factura="FAC/2026/01",
            codigo_cliente=codigo_cjk,
            contenedor_num="CONT-CJK",
        )
        tenant_cjk = Usuario(
            username="cli_cjk",
            password_hash=self.password_hash,
            rol="cliente",
            codigo_cliente_asignado=codigo_cjk,
            activo=True,
            permisos=json.dumps({"mod_facturas": True, "ver_foto_factura": True}),
        )
        self.db.add(tenant_cjk)
        self.db.flush()

        carpeta_huerf = Path("static/images/_huerfanas/CONT-CJK")
        carpeta_huerf.mkdir(parents=True, exist_ok=True)
        self._rutas_cleanup.append(carpeta_huerf)
        self._rutas_cleanup.append(Path(f"static/images/{codigo_cjk}"))

        archivo_huerf = carpeta_huerf / "HUERFANA_CONT-CJK_1_abc.jpg"
        archivo_huerf.write_bytes(JPG_VALIDO)

        huerf = FotoComprobanteHuerfana(
            contenedor_id=fac.contenedor_id,
            ruta_foto=archivo_huerf.as_posix(),
        )
        self.db.add(huerf)
        self.db.commit()

        # Asignar huérfana y verificar acceso del tenant a /archivos/...
        resp_asig = self.client.put(
            f"/api/inventario/factura/{fac.id}/asignar-huerfana/{huerf.id}",
            headers=self._headers_user(self.admin),
        )
        self.assertEqual(resp_asig.status_code, 200, resp_asig.text)
        nueva_url = resp_asig.json()["url"]
        self.assertTrue(nueva_url.startswith(f"static/images/{codigo_cjk}/"))
        self.assertNotIn("FAC/2026", Path(nueva_url).name)

        resp_img = self.client.get(
            f"/archivos/{nueva_url}",
            headers=self._headers_user(tenant_cjk),
        )
        self.assertEqual(resp_img.status_code, 200)

        # Huérfana cuyo archivo físico falta devuelve 404 sin corromper la factura
        huerf_rota = FotoComprobanteHuerfana(
            contenedor_id=fac.contenedor_id,
            ruta_foto="static/images/_huerfanas/CONT-CJK/HUERFANA_CONT-CJK_2_missing.jpg",
        )
        self.db.add(huerf_rota)
        self.db.commit()
        resp_404 = self.client.put(
            f"/api/inventario/factura/{fac.id}/asignar-huerfana/{huerf_rota.id}",
            headers=self._headers_user(self.admin),
        )
        self.assertEqual(resp_404.status_code, 404)

        # guardar_uploadfile con '/' en prefijo/carpeta_factura no falla ni crea subcarpetas rotas
        guardada = asyncio.run(
            guardar_uploadfile(
                _FakeUpload(JPG_VALIDO, "img.jpg"),
                "factura_FAC/2026/01",
                codigo_cjk,
                "FAC/2026/01",
            )
        )
        self.assertIsNotNone(guardada)
        self.assertTrue(Path(guardada).exists())
        self.assertTrue(str(guardada).startswith(f"static/images/{codigo_cjk}/"))

    # ------------------------------------------------------------------
    # #19: Máquinas de estado, despacho Confirmado inmutable y uq_detalle_despacho_factura
    # ------------------------------------------------------------------
    def test_19_maquina_estados_confirmado_inmutable_y_unicidad_detalle(self):
        fac = self._crear_factura(
            numero_factura="FAC-EST-1",
            codigo_cliente="CLI-EST",
            contenedor_num="CONT-EST",
            cantidad_esperada=10,
            cantidad_recibida=10,
            cantidad_despachada=0,
        )
        item = ItemFactura(
            factura_id=fac.id,
            descripcion_traducida="Cajas test",
            cantidad=10,
            cantidad_recibida=10,
        )
        desp = DespachoCamion(codigo_despacho="DESP-EST-1", estado="En Carga")
        self.db.add_all([item, desp])
        self.db.commit()

        headers = self._headers_user(self.admin)

        # Estado inválido en contenedor y despacho -> 400
        self.assertEqual(
            self.client.put(
                f"/api/inventario/contenedor/{fac.contenedor_id}",
                json={"estado": "Inventado"},
                headers=headers,
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.put(
                f"/api/despachos/{desp.codigo_despacho}/estado",
                json={"estado": "OtroEstado"},
                headers=headers,
            ).status_code,
            400,
        )

        # Cargar mercancía en borrador y verificar detalle creado
        resp_cargar = self.client.post(
            f"/api/despachos/{desp.codigo_despacho}/cargar",
            json={
                "detalles": [{
                    "factura_id": fac.id,
                    "numero_factura": fac.numero_factura,
                    "contenedor_interno": "CONT-EST",
                    "cajas_a_enviar": 4,
                }]
            },
            headers=headers,
        )
        self.assertEqual(resp_cargar.status_code, 200, resp_cargar.text)
        det = self.db.query(DetalleDespacho).filter_by(despacho_id=desp.id, factura_id=fac.id).first()
        self.assertIsNotNone(det)

        # No permitir recibir_item negativo ni reducir debajo de despachadas (4)
        self.assertEqual(
            self.client.put(
                f"/api/inventario/item/{item.id}/recibir",
                json={"cantidad_recibida": -1},
                headers=headers,
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.put(
                f"/api/inventario/item/{item.id}/recibir",
                json={"cantidad_recibida": 2},
                headers=headers,
            ).status_code,
            400,
        )

        # No permitir revertir contenedor a En Tránsito si ya tiene despachos
        self.assertEqual(
            self.client.put(
                f"/api/inventario/contenedor/{fac.contenedor_id}",
                json={"estado": "En Tránsito"},
                headers=headers,
            ).status_code,
            400,
        )

        # Confirmar despacho y verificar inmutabilidad de detalles
        self.assertEqual(
            self.client.put(
                f"/api/despachos/{desp.codigo_despacho}/estado",
                json={"estado": "Confirmado"},
                headers=headers,
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.put(
                f"/api/despachos/detalle/{det.id}/cantidad",
                json={"nueva_cantidad": 3},
                headers=headers,
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.delete(
                f"/api/despachos/detalle/{det.id}",
                headers=headers,
            ).status_code,
            400,
        )

        # Unicidad en BD para (despacho_id, factura_id)
        self.db.add(DetalleDespacho(despacho_id=desp.id, factura_id=fac.id, cajas_enviadas=1))
        with self.assertRaises(IntegrityError):
            self.db.flush()
        self.db.rollback()

    # ------------------------------------------------------------------
    # #21: Excel formula injection, nombres de hoja, headers y NULL guard
    # ------------------------------------------------------------------
    def test_21_excel_sanitizacion_hojas_headers_y_export_con_null(self):
        self.assertEqual(sanitizar_celda_excel("=CMD|' /C calc'!A0"), "'=CMD|' /C calc'!A0")
        self.assertEqual(sanitizar_celda_excel("+1+1"), "'+1+1")
        self.assertEqual(sanitizar_celda_excel("-2+3"), "'-2+3")
        self.assertEqual(sanitizar_celda_excel("@SUM(A1:A2)"), "'@SUM(A1:A2)")
        self.assertEqual(sanitizar_celda_excel("Texto normal"), "Texto normal")
        self.assertEqual(sanitizar_celda_excel(123.45), 123.45)

        usados: set[str] = set()
        h1 = sanitizar_nombre_hoja_excel("Ruta: A/B*C?[1] " + ("X" * 40), usados)
        h2 = sanitizar_nombre_hoja_excel("Ruta: A/B*C?[1] " + ("X" * 40), usados)
        self.assertLessEqual(len(h1), 31)
        self.assertLessEqual(len(h2), 31)
        self.assertNotEqual(h1.casefold(), h2.casefold())

        cd = header_content_disposition('Reporte "正叔"\r\nX.xlsx')
        self.assertNotIn("\r", cd)
        self.assertNotIn("\n", cd)
        self.assertIn("filename*=UTF-8''", cd)

        cli = Cliente(codigo_cliente="=CLI-X", nombre='=HYPERLINK("http://evil","Click")')
        cont = Contenedor(numero_interno="CONT-XLS", estado="Recibida")
        self.db.add_all([cli, cont])
        self.db.flush()
        fac = FacturaInventario(
            numero_factura="=FAC-1",
            cliente_id=cli.id,
            contenedor_id=cont.id,
            cantidad_esperada=5,
            cantidad_recibida=None,
            cantidad_despachada=0,
            monto_mercancia=50.0,
            cbm_total=1.2,
            estado_llegada="En Tránsito",
        )
        self.db.add(fac)
        self.db.flush()
        self.db.add(
            ItemFactura(
                factura_id=fac.id,
                descripcion_traducida="=SUM(A1:A5)",
                cantidad=5,
                cantidad_recibida=None,
            )
        )
        self.db.commit()

        resp = self.client.get(
            "/api/inventario/contenedor/cont-xls/exportar-excel",
            headers=self._headers_user(self.admin),
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        wb = load_workbook(io.BytesIO(resp.content))
        ws = wb.active
        valores = [cell.value for row in ws.iter_rows() for cell in row if isinstance(cell.value, str)]
        self.assertTrue(any(v.startswith("'=HYPERLINK") for v in valores))
        self.assertTrue(any(v.startswith("'=FAC-1") for v in valores))
        self.assertTrue(any(v.startswith("'=SUM") for v in valores))

    # ------------------------------------------------------------------
    # #22: Google Drive OAuth, Range en HTTP 308 y limpieza de sync index
    # ------------------------------------------------------------------
    def test_22_gdrive_errores_oauth_range_308_y_limpieza_sync_index(self):
        self.assertEqual(_parse_range_fin("bytes=0-1048575"), 1048575)
        self.assertIsNone(_parse_range_fin(None))
        self.assertIsNone(_parse_range_fin("invalido"))

        # invalid_client NO debe marcar revocado=True; invalid_grant SÍ
        transport_inv_client = httpx.MockTransport(
            lambda _req: httpx.Response(400, json={"error": "invalid_client"})
        )
        with self.assertRaises(ErrorGoogleDrive) as ctx_ic:
            refrescar_access_token("cid", "csec", "rtok", transport=transport_inv_client)
        self.assertFalse(ctx_ic.exception.revocado)

        transport_inv_grant = httpx.MockTransport(
            lambda _req: httpx.Response(400, json={"error": "invalid_grant"})
        )
        with self.assertRaises(ErrorGoogleDrive) as ctx_ig:
            refrescar_access_token("cid", "csec", "rtok", transport=transport_inv_grant)
        self.assertTrue(ctx_ig.exception.revocado)

        # OAuth state autocontenido funciona aunque lo consuma otro worker (RAM vacía)
        limpiar_oauth_states()
        st = generar_oauth_state(self.admin.id, "https://dafang.felgve.com/api/respaldos/gdrive/oauth/callback")
        limpiar_oauth_states()  # Simula cambio de worker
        uri = consumir_oauth_state(st, self.admin.id)
        self.assertEqual(uri, "https://dafang.felgve.com/api/respaldos/gdrive/oauth/callback")
        # Replay bloqueado en el mismo worker
        with self.assertRaises(ValueError):
            consumir_oauth_state(st, self.admin.id)

        # Si se recrea `archivos/`, deben limpiarse RespaldoArchivoSync y RespaldoDriveCarpeta
        cfg = ConfiguracionRespaldos(
            id=1,
            gdrive_folder_id="root_ok",
            gdrive_folder_name="WMS",
        )
        self.db.add(cfg)
        self.db.add(RespaldoDriveCarpeta(clave_ruta="imagenes/CLI1", drive_folder_id="sub_vieja"))
        self.db.add(
            RespaldoArchivoSync(
                ambito="imagenes",
                ruta_relativa="CLI1/foto.jpg",
                tamano_bytes=10,
                mtime_ns=1,
                drive_file_id="file_viejo",
            )
        )
        self.db.commit()

        class _FakeDrive:
            def verificar_carpeta_existe(self, folder_id):
                return folder_id == "root_ok"

            def asegurar_carpeta(self, nombre, parent_id=None):
                return f"new_{nombre}"

        asegurar_estructura_carpetas_drive(self.db, cfg, _FakeDrive())
        self.assertEqual(self.db.query(RespaldoArchivoSync).count(), 0)
        self.assertEqual(self.db.query(RespaldoDriveCarpeta).count(), 0)

    # ------------------------------------------------------------------
    # #23: Importación robusta ante JSON inválido / nulls y limpieza de archivos
    # ------------------------------------------------------------------
    def test_23_importacion_json_invalido_nulls_y_limpieza_fotos(self):
        headers = self._headers_user(self.admin)

        # JSON malformado en crear_factura_manual -> 400 (no 500) y limpia foto subida
        carpeta_cli = Path("static/images/CLI-MAN-ERR")
        self._rutas_cleanup.append(carpeta_cli)
        resp_bad_json = self.client.post(
            "/api/inventario/factura-manual/",
            data={
                "numero_factura": "F-MAN-1",
                "contenedor_numero": "C-MAN",
                "codigo_cliente": "CLI-MAN-ERR",
                "items_json": "{no-es-json",
            },
            files={"foto_factura": ("fac.jpg", JPG_VALIDO, "image/jpeg")},
            headers=headers,
        )
        self.assertEqual(resp_bad_json.status_code, 400)
        fotos_restantes = list(carpeta_cli.glob("*.jpg")) if carpeta_cli.exists() else []
        self.assertEqual(fotos_restantes, [], "Quedó foto huérfana tras error 400 en crear_factura_manual")

        # monto_mercancia='inf' rechazado limpiamente
        resp_inf = self.client.post(
            "/api/inventario/factura-manual/",
            data={
                "numero_factura": "F-MAN-2",
                "contenedor_numero": "C-MAN",
                "codigo_cliente": "CLI-MAN-ERR",
                "monto_mercancia": "inf",
            },
            headers=headers,
        )
        self.assertEqual(resp_inf.status_code, 400)

        # upload_paquete_preprocesado con facturas: null y huerfanas: null no produce TypeError 500
        zip_nulls = _construir_zip({
            "import_hash": "hash-nulls",
            "contenedor": {"numero_interno": "C-NULLS", "serial": "S1"},
            "facturas": None,
            "huerfanas": None,
            "stats": {},
        })
        res = asyncio.run(upload_paquete_preprocesado(_FakeUpload(zip_nulls, "nulls.zip"), self.db))
        self.assertEqual(res["facturas_procesadas"], 0)

    # ------------------------------------------------------------------
    # #24: Renombre de codigo_cliente propaga usuarios, pagos y fotos compartidas
    # ------------------------------------------------------------------
    def test_24_renombre_cliente_propaga_usuarios_pagos_y_fotos_compartidas(self):
        carpeta_vieja = Path("static/images/OLD-CLI")
        carpeta_nueva = Path("static/images/NEW-CLI")
        carpeta_vieja.mkdir(parents=True, exist_ok=True)
        self._rutas_cleanup.extend([carpeta_vieja, carpeta_nueva])

        foto_compartida = carpeta_vieja / "INV_compartida.jpg"
        foto_pago = carpeta_vieja / "PAGO_comp.jpg"
        foto_compartida.write_bytes(JPG_VALIDO)
        foto_pago.write_bytes(JPG_VALIDO)

        f1 = self._crear_factura(
            numero_factura="FAC-REN-1",
            codigo_cliente="OLD-CLI",
            contenedor_num="C-REN-1",
            foto_factura_url=foto_compartida.as_posix(),
        )
        f2 = self._crear_factura(
            numero_factura="FAC-REN-2",
            codigo_cliente="OLD-CLI",
            contenedor_num="C-REN-2",
            foto_factura_url=foto_compartida.as_posix(),
        )
        pago_fac = PagoFactura(
            numero_factura="FAC-REN-1",
            cliente_id=f1.cliente_id,
            monto=25.0,
            metodo_pago="Efectivo",
            comprobante_url=foto_pago.as_posix(),
        )
        u_exacto = Usuario(
            username="tenant_exacto",
            password_hash=self.password_hash,
            rol="cliente",
            codigo_cliente_asignado="OLD-CLI",
            activo=True,
            permisos="{}",
        )
        u_lista = Usuario(
            username="tenant_lista",
            password_hash=self.password_hash,
            rol="cliente",
            codigo_cliente_asignado="OTRO-1, OLD-CLI, OTRO-2",
            activo=True,
            permisos="{}",
        )
        self.db.add_all([pago_fac, u_exacto, u_lista])
        self.db.commit()

        resp = self.client.put(
            f"/api/inventario/cliente/{f1.cliente_id}",
            json={"codigo_cliente": "NEW-CLI", "nombre": "Cliente Renombrado"},
            headers=self._headers_user(self.admin),
        )
        self.assertEqual(resp.status_code, 200, resp.text)

        self.db.refresh(u_exacto)
        self.db.refresh(u_lista)
        self.db.refresh(f1)
        self.db.refresh(f2)
        self.db.refresh(pago_fac)

        self.assertEqual(u_exacto.codigo_cliente_asignado, "NEW-CLI")
        self.assertEqual(u_lista.codigo_cliente_asignado, "OTRO-1, NEW-CLI, OTRO-2")
        self.assertEqual(f1.foto_factura_url, f2.foto_factura_url)
        self.assertTrue(f1.foto_factura_url.startswith("static/images/NEW-CLI/"))
        self.assertTrue(Path(f1.foto_factura_url).exists())
        self.assertTrue(pago_fac.comprobante_url.startswith("static/images/NEW-CLI/"))
        self.assertTrue(Path(pago_fac.comprobante_url).exists())

    # ------------------------------------------------------------------
    # #25: Tope seguro para limit=0
    # ------------------------------------------------------------------
    def test_25_limit_cero_acotado(self):
        for i in range(3):
            self.db.add(Cliente(codigo_cliente=f"LIM-{i}", nombre=f"Cliente {i}"))
        self.db.commit()

        with patch.object(clientes_route, "LIMITE_SIN_PAGINACION", 2):
            resp = self.client.get("/api/inventario/clientes?limit=0", headers=self._headers_user(self.admin))
        self.assertEqual(resp.status_code, 200)
        self.assertIsInstance(resp.json(), list)
        self.assertEqual(len(resp.json()), 2)


if __name__ == "__main__":
    unittest.main()
