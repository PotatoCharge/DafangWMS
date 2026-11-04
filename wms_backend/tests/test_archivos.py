import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.database import get_db
from app.main import app
from app.models import Usuario
from app.rutas_seguras import RutaNoPermitida, ruta_bajo, validar_ruta_relativa
from app.security import create_access_token
from tests.helpers import cerrar_sesion, nueva_sesion

BASE_IMAGENES = Path("static/images")


class TestArchivosProtegidos(unittest.TestCase):
    """C-03: la autorización de /archivos se decide sobre la ruta resuelta."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.firmas = Path(self.tmpdir.name) / "Facturas_Firmadas"
        self.firmas.mkdir(parents=True, exist_ok=True)

        self._env_previo = os.environ.get("LEGACY_FIRMAS_DIR")
        os.environ["LEGACY_FIRMAS_DIR"] = str(self.firmas)

        # Firmas legacy: cliente propio, cliente ajeno y carpeta archivada.
        for cliente, nombre, contenido in [
            ("13598", "propia.jpg", b"firma-13598"),
            ("82715", "ajena.jpg", b"firma-82715"),
            ("_Eliminadas", "archivada.jpg", b"firma-archivada"),
        ]:
            carpeta = self.firmas / cliente
            carpeta.mkdir(parents=True, exist_ok=True)
            (carpeta / nombre).write_bytes(contenido)

        # Imágenes del inventario: mismo esquema cliente/factura/archivo.
        self.imagenes_creadas = [
            BASE_IMAGENES / "13598" / "F1" / "INV_c03_propia.jpg",
            BASE_IMAGENES / "82715" / "F1" / "INV_c03_ajena.jpg",
            BASE_IMAGENES / "_huerfanas" / "C03" / "HUERFANA_c03.jpg",
        ]
        for ruta, contenido in zip(
            self.imagenes_creadas,
            [b"foto-13598", b"foto-82715", b"foto-huerfana"],
        ):
            ruta.parent.mkdir(parents=True, exist_ok=True)
            ruta.write_bytes(contenido)

        # Variante de mayúsculas de _Eliminadas para comprobar normcase.
        carpeta_eliminadas = self.firmas / "_ELIMINADAS"
        carpeta_eliminadas.mkdir(parents=True, exist_ok=True)
        (carpeta_eliminadas / "archivada2.jpg").write_bytes(b"firma-archivada-2")

        self.db = nueva_sesion()
        self.db.add_all([
            Usuario(
                username="tenant13598",
                password_hash="x",
                rol="cliente",
                codigo_cliente_asignado="13598",
                activo=True,
                permisos=json.dumps({
                    "ver_firmas": True,
                    "ver_foto_factura": True,
                    "ver_foto_item": True,
                }),
            ),
            Usuario(
                username="admin",
                password_hash="x",
                rol="admin",
                activo=True,
                permisos="{}",
            ),
        ])
        self.db.commit()

        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)
        self.token_tenant = create_access_token({"sub": "tenant13598"})
        self.token_admin = create_access_token({"sub": "admin"})

    def tearDown(self):
        app.dependency_overrides.clear()
        self.client.close()
        cerrar_sesion(self.db)

        if self._env_previo is None:
            os.environ.pop("LEGACY_FIRMAS_DIR", None)
        else:
            os.environ["LEGACY_FIRMAS_DIR"] = self._env_previo

        for ruta in self.imagenes_creadas:
            try:
                ruta.unlink()
            except FileNotFoundError:
                pass
        for carpeta in sorted({ruta.parent for ruta in self.imagenes_creadas},
                              key=lambda p: len(p.parts), reverse=True):
            try:
                carpeta.rmdir()
            except OSError:
                pass
        # Carpetas de cliente del test: solo se borran si quedaron vacías.
        for cliente in ("13598", "82715"):
            try:
                (BASE_IMAGENES / cliente).rmdir()
            except OSError:
                pass
        # La carpeta contenedora de huérfanas solo se borra si quedó vacía.
        try:
            (BASE_IMAGENES / "_huerfanas").rmdir()
        except OSError:
            pass
        self.tmpdir.cleanup()

    def _get(self, ruta, token=None):
        cabeceras = {"Authorization": f"Bearer {token or self.token_tenant}"}
        return self.client.get(ruta, headers=cabeceras)

    def test_tenant_lee_su_propia_firma(self):
        respuesta = self._get("/archivos/static/Facturas_Firmadas/13598/propia.jpg")
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.content, b"firma-13598")
        self.assertEqual(respuesta.headers.get("x-content-type-options"), "nosniff")
        self.assertIn("private", respuesta.headers.get("cache-control", ""))
        self.assertIn("no-store", respuesta.headers.get("cache-control", ""))

    def test_tenant_lee_su_propia_imagen(self):
        respuesta = self._get("/archivos/static/images/13598/F1/INV_c03_propia.jpg")
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.content, b"foto-13598")

    def test_tenant_no_puede_leer_firma_de_otro_cliente(self):
        respuesta = self._get(
            "/archivos/static/Facturas_Firmadas/13598/%2e%2e/82715/ajena.jpg"
        )
        self.assertIn(respuesta.status_code, (400, 403))
        self.assertNotIn(b"firma-82715", respuesta.content)

    def test_tenant_no_puede_leer_eliminadas(self):
        respuesta = self._get(
            "/archivos/static/Facturas_Firmadas/13598/%2e%2e/_Eliminadas/archivada.jpg"
        )
        self.assertIn(respuesta.status_code, (400, 403))
        self.assertNotIn(b"firma-archivada", respuesta.content)

    def test_admin_tampoco_lee_eliminadas(self):
        respuesta = self._get(
            "/archivos/static/Facturas_Firmadas/_Eliminadas/archivada.jpg",
            token=self.token_admin,
        )
        self.assertEqual(respuesta.status_code, 403)
        self.assertNotIn(b"firma-archivada", respuesta.content)

    def test_eliminadas_se_bloquea_sin_importar_mayusculas(self):
        respuesta = self._get(
            "/archivos/static/Facturas_Firmadas/_ELIMINADAS/archivada2.jpg",
            token=self.token_admin,
        )
        self.assertEqual(respuesta.status_code, 403)
        self.assertNotIn(b"firma-archivada-2", respuesta.content)

    def test_tenant_no_puede_leer_huerfanas(self):
        respuesta = self._get(
            "/archivos/static/images/_huerfanas/C03/HUERFANA_c03.jpg"
        )
        self.assertEqual(respuesta.status_code, 403)
        self.assertNotIn(b"foto-huerfana", respuesta.content)

    def test_tenant_no_puede_leer_imagen_de_otro_cliente(self):
        respuesta = self._get(
            "/archivos/static/images/13598/%2e%2e/82715/F1/INV_c03_ajena.jpg"
        )
        self.assertIn(respuesta.status_code, (400, 403))
        self.assertNotIn(b"foto-82715", respuesta.content)

    def test_rechaza_separador_codificado(self):
        respuesta = self._get(
            "/archivos/static/images/13598/F1/..%2f82715%2fF1%2fINV_c03_ajena.jpg"
        )
        self.assertEqual(respuesta.status_code, 400)
        self.assertNotIn(b"foto-82715", respuesta.content)

    def test_rechaza_barra_invertida(self):
        respuesta = self._get(
            "/archivos/static/images/13598/F1/..%5c..%5cINV_c03_ajena.jpg"
        )
        self.assertEqual(respuesta.status_code, 400)

    def test_symlink_fuera_de_la_base_se_rechaza(self):
        enlace = self.firmas / "13598" / "enlace.jpg"
        try:
            os.symlink(self.firmas / "82715" / "ajena.jpg", enlace)
        except (OSError, NotImplementedError):
            self.skipTest("El sistema no permite crear symlinks en el test.")

        respuesta = self._get("/archivos/static/Facturas_Firmadas/13598/enlace.jpg")
        self.assertIn(respuesta.status_code, (400, 403))
        self.assertNotIn(b"firma-82715", respuesta.content)

    def test_admin_lee_archivo_normal(self):
        respuesta = self._get(
            "/archivos/static/Facturas_Firmadas/13598/propia.jpg",
            token=self.token_admin,
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.content, b"firma-13598")

    def test_archivo_inexistente_devuelve_404(self):
        respuesta = self._get(
            "/archivos/static/Facturas_Firmadas/13598/no-existe.jpg"
        )
        self.assertEqual(respuesta.status_code, 404)

    def test_ruta_fuera_de_static_se_rechaza(self):
        respuesta = self._get("/archivos/static/otra-carpeta/13598/propia.jpg")
        self.assertEqual(respuesta.status_code, 403)

    def test_helper_rechaza_rutas_peligrosas(self):
        for valor in ["../82715/ajena.jpg", "/etc/passwd", "13598\\..\\82715",
                      "13598/./propia.jpg", "13598//propia.jpg", ""]:
            with self.subTest(valor=valor):
                with self.assertRaises(RutaNoPermitida):
                    ruta_bajo(self.firmas, valor)
        self.assertEqual(validar_ruta_relativa("13598/propia.jpg"), "13598/propia.jpg")


if __name__ == "__main__":
    unittest.main()
