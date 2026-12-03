"""Pruebas de regresión para los 9 hallazgos críticos corregidos."""

import asyncio
import io
import json
import shutil
import unittest
import zipfile
from pathlib import Path

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func

from app.database import get_db
from app.main import app
from app.models import (
    Cliente,
    Contenedor,
    DespachoCamion,
    DetalleDespacho,
    FacturaInventario,
    FotoComprobanteHuerfana,
    Usuario,
)
from app.routes.auth import limiter
from app.routes.importacion import upload_paquete_preprocesado
from app.security import create_access_token, get_password_hash
from app.security_tenant import aplicar_filtro_tenant
from tests.helpers import cerrar_sesion, crear_despacho, crear_factura, nueva_sesion


JPG_VALIDO = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"


class _FakeZipUpload:
    def __init__(self, data: bytes, filename: str = "paquete.zip"):
        self._data = data
        self.filename = filename

    async def read(self):
        return self._data


def _construir_zip(manifest: dict, archivos: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", json.dumps(manifest))
        for nombre, contenido in (archivos or {}).items():
            z.writestr(nombre, contenido)
    return buf.getvalue()


class TestSeguridadCriticos(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password_hash = get_password_hash("clave1234")

    def setUp(self):
        limiter.reset()
        self.db = nueva_sesion()

        self.admin = Usuario(
            username="admin_sec",
            password_hash=self.password_hash,
            rol="admin",
            activo=True,
            permisos="{}",
        )
        self.visor_mod_usuarios = Usuario(
            username="gestor_sec",
            password_hash=self.password_hash,
            rol="visor",
            activo=True,
            permisos=json.dumps({
                "mod_usuarios": True,
                "mod_facturas": True,
                "ver_firmas": True,
                "ver_foto_factura": False,
            }),
        )
        self.visor_despachos_ro = Usuario(
            username="visor_desp_ro",
            password_hash=self.password_hash,
            rol="visor",
            activo=True,
            permisos=json.dumps({
                "mod_despachos": True,
                "editar": False,
                "ver_firmas": True,
            }),
        )
        # Cliente que en BD incluso tendría flags de escritura (deben quedar bloqueados)
        self.cliente_hostil = Usuario(
            username="cliente_sec",
            password_hash=self.password_hash,
            rol="cliente",
            codigo_cliente_asignado="CLI-SEC-A",
            activo=True,
            permisos=json.dumps({
                "mod_facturas": True,
                "mod_contenedores": True,
                "mod_despachos": True,
                "crear": True,
                "editar": True,
                "eliminar": True,
                "ver_firmas": True,
                "ver_foto_factura": True,
            }),
        )
        self.db.add_all([
            self.admin,
            self.visor_mod_usuarios,
            self.visor_despachos_ro,
            self.cliente_hostil,
        ])
        self.db.commit()

        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.client.close()
        limiter.reset()
        cerrar_sesion(self.db)

    def _bearer(self, username: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {create_access_token({'sub': username})}"}

    # ── #1 Escalada vía mod_usuarios ──
    def test_mod_usuarios_no_puede_escalar_a_admin_ni_tocar_horarios(self):
        headers = self._bearer("gestor_sec")

        # No puede crear admin
        res_crear_admin = self.client.post(
            "/api/auth/usuarios",
            json={
                "username": "nuevo_admin",
                "password": "password123",
                "rol": "admin",
                "activo": True,
            },
            headers=headers,
        )
        self.assertEqual(res_crear_admin.status_code, 403)

        # No puede auto-promoverse a admin
        res_promo = self.client.put(
            f"/api/auth/usuarios/{self.visor_mod_usuarios.id}",
            json={
                "username": "gestor_sec",
                "rol": "admin",
                "permisos": {"mod_usuarios": True},
                "activo": True,
            },
            headers=headers,
        )
        self.assertEqual(res_promo.status_code, 403)

        # Sí puede editarse manteniendo su propio rol 'visor'
        res_self = self.client.put(
            f"/api/auth/usuarios/{self.visor_mod_usuarios.id}",
            json={
                "username": "gestor_sec",
                "rol": "visor",
                "permisos": {"mod_usuarios": True, "mod_facturas": True},
                "activo": True,
                "exceptuar_horario": False,
            },
            headers=headers,
        )
        self.assertEqual(res_self.status_code, 200)

        # No puede editar ni eliminar a un admin real
        res_edit_admin = self.client.put(
            f"/api/auth/usuarios/{self.admin.id}",
            json={"username": "admin_sec", "rol": "visor", "activo": True},
            headers=headers,
        )
        self.assertEqual(res_edit_admin.status_code, 403)
        res_del_admin = self.client.delete(
            f"/api/auth/usuarios/{self.admin.id}", headers=headers
        )
        self.assertEqual(res_del_admin.status_code, 403)

        # No puede modificar horario ni bloqueo total ni otorgar exceptuar_horario
        self.assertEqual(
            self.client.get("/api/auth/horario-visores", headers=headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.put(
                "/api/auth/horario-visores",
                json={"habilitado": False, "hora_inicio": "08:00", "hora_fin": "18:00", "dias_semana": [0]},
                headers=headers,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(
                "/api/auth/horario-visores/bloqueo-total",
                json={"bloqueo_total": False},
                headers=headers,
            ).status_code,
            403,
        )
        res_exc = self.client.post(
            "/api/auth/usuarios",
            json={
                "username": "visor_vip_ilegal",
                "password": "password123",
                "rol": "visor",
                "exceptuar_horario": True,
                "activo": True,
            },
            headers=headers,
        )
        self.assertEqual(res_exc.status_code, 403)

        # Rol arbitrario rechazado
        res_rol_inv = self.client.post(
            "/api/auth/usuarios",
            json={
                "username": "rol_raro",
                "password": "password123",
                "rol": "superadmin",
                "activo": True,
            },
            headers=self._bearer("admin_sec"),
        )
        self.assertEqual(res_rol_inv.status_code, 422)

        # Crear cliente sanea permisos prohibidos automáticamente
        res_cli = self.client.post(
            "/api/auth/usuarios",
            json={
                "username": "cliente_saneado",
                "password": "password123",
                "rol": "cliente",
                "codigo_cliente_asignado": "CLI-10",
                "permisos": {
                    "mod_facturas": True,
                    "crear": True,
                    "editar": True,
                    "eliminar": True,
                    "mod_usuarios": True,
                    "mod_inventario": True,
                },
                "activo": True,
            },
            headers=self._bearer("admin_sec"),
        )
        self.assertEqual(res_cli.status_code, 200)
        cli_db = self.db.query(Usuario).filter(Usuario.username == "cliente_saneado").one()
        perms_cli = json.loads(cli_db.permisos)
        self.assertTrue(perms_cli["mod_facturas"])
        for clave in ("crear", "editar", "eliminar", "mod_usuarios", "mod_inventario"):
            self.assertFalse(perms_cli[clave])

    # ── #2 Stored XSS / subida sin restricciones / /archivos ──
    def test_zip_rechaza_html_svg_bytes_falsos_y_rutas_inexistentes_en_zip(self):
        base_manifest = {
            "import_hash": "hash-xss-1",
            "contenedor": {"numero_interno": "C-XSS"},
            "facturas": [{
                "numero_factura": "F-XSS",
                "cliente": {"codigo": "CLI-XSS", "nombre": "Cliente XSS"},
                "cantidad_esperada": 1,
                "items": [],
            }],
            "huerfanas": [],
        }

        # HTML suelto en static/images/ dentro del ZIP
        z_html = _construir_zip(base_manifest, {"static/images/CLI-XSS/F-XSS/evil.html": b"<script>alert(1)</script>"})
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(upload_paquete_preprocesado(_FakeZipUpload(z_html), self.db))
        self.assertEqual(ctx.exception.status_code, 400)

        # Imagen con bytes HTML disfrazada de .jpg
        m_fake = json.loads(json.dumps(base_manifest))
        ruta_fake = "static/images/CLI-XSS/F-XSS/INV_F-XSS_1.jpg"
        m_fake["facturas"][0]["foto_factura_url"] = ruta_fake
        z_fake = _construir_zip(m_fake, {ruta_fake: b"<html><script>alert(1)</script></html>"})
        with self.assertRaises(HTTPException) as ctx2:
            asyncio.run(upload_paquete_preprocesado(_FakeZipUpload(z_fake), self.db))
        self.assertEqual(ctx2.exception.status_code, 400)

        # Secuestro de ruta: manifiesta un archivo que NO viene en el ZIP
        z_missing = _construir_zip(m_fake, {})
        with self.assertRaises(HTTPException) as ctx3:
            asyncio.run(upload_paquete_preprocesado(_FakeZipUpload(z_missing), self.db))
        self.assertEqual(ctx3.exception.status_code, 400)

    def test_pagos_rechaza_html_y_archivos_bloquea_html_y_pdf_inv_sin_permiso(self):
        fac, _, _ = crear_factura(self.db, "F-PAGO-1", esperada=5, recibida=5)
        fac.monto_mercancia = 100.0
        self.db.commit()

        # Subida de .html como comprobante de pago -> 415
        res_html = self.client.post(
            "/api/pagos/registrar/F-PAGO-1",
            data={"monto": "50", "metodo_pago": "Zelle"},
            files={"comprobante": ("xss.html", b"<script>alert(1)</script>", "text/html")},
            headers=self._bearer("admin_sec"),
        )
        self.assertEqual(res_html.status_code, 415)

        # /archivos rechaza .html y protege PDF_INV_ con ver_foto_factura + CSP sandbox
        carpeta = Path("static/images/CLI-SEC-TEST/F1")
        carpeta.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, Path("static/images/CLI-SEC-TEST"), True)
        (carpeta / "evil.html").write_bytes(b"<script>alert(1)</script>")
        (carpeta / "PDF_INV_F1_1234.jpg").write_bytes(JPG_VALIDO)

        self.assertEqual(
            self.client.get(
                "/archivos/static/images/CLI-SEC-TEST/F1/evil.html",
                headers=self._bearer("admin_sec"),
            ).status_code,
            403,
        )
        # gestor_sec tiene ver_foto_factura=False -> PDF_INV_ debe dar 403
        self.assertEqual(
            self.client.get(
                "/archivos/static/images/CLI-SEC-TEST/F1/PDF_INV_F1_1234.jpg",
                headers=self._bearer("gestor_sec"),
            ).status_code,
            403,
        )
        res_ok = self.client.get(
            "/archivos/static/images/CLI-SEC-TEST/F1/PDF_INV_F1_1234.jpg",
            headers=self._bearer("admin_sec"),
        )
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(res_ok.headers.get("content-type"), "image/jpeg")
        self.assertIn("sandbox", res_ok.headers.get("content-security-policy", ""))

    # ── #3 Visor XSS + token de visor acotado ──
    def test_visor_token_restringido_y_cabeceras_visor_html(self):
        res_html = self.client.get("/api/auth/visor-firmas?factura=1&cliente=A")
        self.assertEqual(res_html.status_code, 200)
        self.assertIn("frame-ancestors 'none'", res_html.headers.get("content-security-policy", ""))
        self.assertEqual(res_html.headers.get("x-frame-options"), "DENY")
        self.assertNotIn("card.innerHTML =", res_html.text)

        res_login = self.client.post(
            "/api/auth/login",
            data={"username": "admin_sec", "password": "clave1234"},
        )
        self.assertEqual(res_login.status_code, 200)
        visor_token = res_login.json()["visor_token"]
        self.client.cookies.clear()
        visor_headers = {"Authorization": f"Bearer {visor_token}"}

        # El token del visor NO puede consumir endpoints generales de la API
        self.assertEqual(self.client.get("/api/auth/me", headers=visor_headers).status_code, 401)
        self.assertEqual(self.client.get("/api/auth/usuarios", headers=visor_headers).status_code, 401)
        self.assertEqual(self.client.get("/api/inventario/facturas", headers=visor_headers).status_code, 401)

        # Sí puede renovar token visor
        self.assertEqual(
            self.client.post("/api/auth/renovar-token-visor", headers=visor_headers).status_code,
            200,
        )

        # En /archivos: el visor_token solo puede ver firmas, NO fotos INV_
        carpeta = Path("static/images/CLI-VISOR-TEST/F1")
        (carpeta / "firmas").mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, Path("static/images/CLI-VISOR-TEST"), True)
        (carpeta / "INV_F1_abc.jpg").write_bytes(JPG_VALIDO)
        (carpeta / "firmas" / "FIRMA_1_abc.jpg").write_bytes(JPG_VALIDO)

        self.assertEqual(
            self.client.get(
                f"/archivos/static/images/CLI-VISOR-TEST/F1/INV_F1_abc.jpg?token={visor_token}"
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                f"/archivos/static/images/CLI-VISOR-TEST/F1/firmas/FIRMA_1_abc.jpg?token={visor_token}"
            ).status_code,
            200,
        )

    # ── #4 Endpoints de fotos huérfanas autenticados y bloqueados para tenants ──
    def test_fotos_huerfanas_requieren_auth_y_bloquean_tenants(self):
        fac, cont, _ = crear_factura(self.db, "FH-1", esperada=5)
        self.db.add(FotoComprobanteHuerfana(
            contenedor_id=cont.id,
            ruta_foto="static/images/_huerfanas/C-FH-1/HUERFANA_1.jpg",
        ))
        self.db.commit()

        rutas = [
            f"/api/inventario/contenedor/{cont.numero_interno}/fotos-huerfanas",
            f"/api/inventario/contenedor-id/{cont.id}/fotos-huerfanas",
            f"/api/inventario/factura/{fac.id}/fotos-huerfanas",
        ]
        for ruta in rutas:
            self.assertEqual(self.client.get(ruta).status_code, 401)
            self.assertEqual(self.client.get(ruta, headers=self._bearer("cliente_sec")).status_code, 403)
            self.assertEqual(self.client.get(ruta, headers=self._bearer("admin_sec")).status_code, 200)

    # ── #5 y #6 IDOR multitenant y subir-firma legacy sin permiso editar ──
    def test_tenants_bloqueados_en_escrituras_y_subir_firma_legacy_exige_editar(self):
        fac, cont, cli = crear_factura(self.db, "F-IDOR-1", esperada=5, recibida=5)
        desp = crear_despacho(self.db, fac, cajas=2)
        self.db.commit()

        h_cli = self._bearer("cliente_sec")
        self.assertEqual(
            self.client.put(f"/api/inventario/factura/{fac.id}/nota", json={"nota": "hack"}, headers=h_cli).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(f"/api/inventario/factura/{fac.id}", headers=h_cli).status_code,
            403,
        )
        self.assertEqual(
            self.client.put(
                f"/api/inventario/contenedor/{cont.id}",
                json={"numero_interno": cont.numero_interno, "estado": "En Tránsito"},
                headers=h_cli,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.put(
                f"/api/inventario/cliente/{cli.id}",
                json={"codigo_cliente": cli.codigo_cliente, "nombre": "Hackeado"},
                headers=h_cli,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete(f"/api/despachos/{desp.codigo_despacho}", headers=h_cli).status_code,
            403,
        )

        # Visor con mod_despachos pero sin editar NO puede subir firma vía /subir-firma/{numero}
        res_firma_ro = self.client.post(
            f"/api/despachos/subir-firma/{fac.numero_factura}",
            files={"file": ("firma.jpg", JPG_VALIDO, "image/jpeg")},
            headers=self._bearer("visor_desp_ro"),
        )
        self.assertEqual(res_firma_ro.status_code, 403)

    # ── #7 Contenedores tenant sin SELECT DISTINCT (PostgreSQL ORDER BY length) ──
    def test_filtro_tenant_contenedor_usa_exists_sin_distinct(self):
        query = aplicar_filtro_tenant(
            self.db.query(Contenedor), self.cliente_hostil, join_model=Contenedor
        ).order_by(func.length(Contenedor.numero_interno).desc(), Contenedor.numero_interno.desc())
        sql_text = str(query.statement.compile()).upper()
        self.assertNotIn("SELECT DISTINCT", sql_text)
        self.assertIn("EXISTS", sql_text)

    # ── #8 Opción B: Misma factura para dos clientes en el mismo contenedor + factura_id en despachos ──
    def test_opcion_b_misma_factura_dos_clientes_en_mismo_contenedor_y_despacho_desambiguado(self):
        manifest = {
            "import_hash": "hash-optb-1",
            "contenedor": {"numero_interno": "C-OPTB"},
            "facturas": [
                {
                    "numero_factura": "9001",
                    "cliente": {"codigo": "CLI-OPTB-A", "nombre": "Cliente A"},
                    "monto_mercancia": 100.0,
                    "cbm_total": 1.5,
                    "cantidad_esperada": 4,
                    "items": [],
                },
                {
                    "numero_factura": "9001",
                    "cliente": {"codigo": "CLI-OPTB-B", "nombre": "Cliente B"},
                    "monto_mercancia": 250.0,
                    "cbm_total": 3.0,
                    "cantidad_esperada": 6,
                    "items": [],
                },
            ],
            "huerfanas": [],
        }
        res = asyncio.run(upload_paquete_preprocesado(_FakeZipUpload(_construir_zip(manifest)), self.db))
        self.assertEqual(res["facturas_procesadas"], 2)

        filas = (
            self.db.query(FacturaInventario)
            .join(Contenedor)
            .filter(Contenedor.numero_interno == "C-OPTB", FacturaInventario.numero_factura == "9001")
            .order_by(FacturaInventario.id.asc())
            .all()
        )
        self.assertEqual(len(filas), 2)
        self.assertNotEqual(filas[0].cliente_id, filas[1].cliente_id)
        self.assertEqual(filas[0].cantidad_esperada, 4)
        self.assertEqual(filas[1].cantidad_esperada, 6)

        # Reimportar sin hash con items vacíos debe omitirse como duplicado (no doblar totales)
        manifest_sin_hash = dict(manifest)
        manifest_sin_hash.pop("import_hash")
        res_dup = asyncio.run(upload_paquete_preprocesado(_FakeZipUpload(_construir_zip(manifest_sin_hash)), self.db))
        self.assertEqual(res_dup["duplicados_saltados"], 2)
        self.db.refresh(filas[0])
        self.db.refresh(filas[1])
        self.assertEqual(filas[0].cantidad_esperada, 4)
        self.assertEqual(filas[1].cantidad_esperada, 6)

        # Preparar recepción física y crear despacho para probar desambiguación
        for f in filas:
            f.cantidad_recibida = f.cantidad_esperada
            f.estado_llegada = "Recibida"
        desp = DespachoCamion(codigo_despacho="DESP-OPTB-1", estado="En Carga", retiro_cliente=True)
        self.db.add(desp)
        self.db.commit()

        # Sin factura_id debe devolver 409 por ambigüedad entre los dos clientes
        res_amb = self.client.post(
            "/api/despachos/DESP-OPTB-1/cargar",
            json={"detalles": [{"numero_factura": "9001", "contenedor_interno": "C-OPTB", "cajas_a_enviar": 2}]},
            headers=self._bearer("admin_sec"),
        )
        self.assertEqual(res_amb.status_code, 409)

        # Con factura_id exacto despacha solo al cliente B
        res_ok = self.client.post(
            "/api/despachos/DESP-OPTB-1/cargar",
            json={"detalles": [{
                "factura_id": filas[1].id,
                "numero_factura": "9001",
                "contenedor_interno": "C-OPTB",
                "cajas_a_enviar": 3,
            }]},
            headers=self._bearer("admin_sec"),
        )
        self.assertEqual(res_ok.status_code, 200)
        self.db.refresh(filas[0])
        self.db.refresh(filas[1])
        self.assertEqual(filas[0].cantidad_despachada, 0)
        self.assertEqual(filas[1].cantidad_despachada, 3)


if __name__ == "__main__":
    unittest.main()
