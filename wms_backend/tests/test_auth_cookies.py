import shutil
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import jwt
from fastapi import Response
from fastapi.testclient import TestClient

from app import auth_cookies
from app.database import get_db
from app.main import app
from app.models import Usuario
from app.routes.auth import limiter
from app.security import ALGORITHM, SECRET_KEY, get_password_hash
from tests.helpers import cerrar_sesion, nueva_sesion

ARCHIVO_PRUEBA = Path("static/images/_test_deuda09/CLI-TEST/F1/FIRMA_test.png")


class TestAuthCookies(unittest.TestCase):
    """DEUDA-09: sesión por cookie HttpOnly, CSRF double-submit y compatibilidad bearer."""

    @classmethod
    def setUpClass(cls):
        ARCHIVO_PRUEBA.parent.mkdir(parents=True, exist_ok=True)
        ARCHIVO_PRUEBA.write_bytes(b"firma-test")
        cls.password_hash = get_password_hash("admin")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(Path("static/images/_test_deuda09"), ignore_errors=True)

    def setUp(self):
        limiter.reset()
        # El valor real depende de COOKIE_SAMESITE/.env; el test fija el esperado
        # para no depender de la configuración local del entorno.
        self._samesite_original = auth_cookies.COOKIE_SAMESITE
        auth_cookies.COOKIE_SAMESITE = "lax"
        self.db = nueva_sesion()
        self.db.add(Usuario(
            username="admin",
            password_hash=self.password_hash,
            rol="admin",
            activo=True,
            permisos="{}",
        ))
        self.db.commit()

        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)
        self.login = self.client.post("/api/auth/login", data={"username": "admin", "password": "admin"})
        self.assertEqual(self.login.status_code, 200)
        self.csrf = self.login.json()["csrf_token"]

    def tearDown(self):
        app.dependency_overrides.clear()
        self.client.close()
        limiter.reset()
        auth_cookies.COOKIE_SAMESITE = self._samesite_original
        cerrar_sesion(self.db)

    def _set_cookie(self, nombre):
        for cabecera in self.login.headers.get_list("set-cookie"):
            if cabecera.lower().startswith(f"{nombre.lower()}="):
                return cabecera.lower()
        self.fail(f"No se encontró la cookie {nombre}")

    def test_login_setea_cookies_httponly_y_csrf(self):
        acceso = self._set_cookie("wms_access")
        refresco = self._set_cookie("wms_refresh")
        csrf = self._set_cookie("wms_csrf")

        self.assertIn("httponly", acceso)
        self.assertIn("samesite=lax", acceso)
        self.assertIn("path=/", acceso)
        self.assertIn("max-age=3600", acceso)

        self.assertIn("httponly", refresco)
        self.assertIn("path=/api/auth", refresco)
        self.assertIn("max-age=3600", refresco)

        self.assertNotIn("httponly", csrf)
        self.assertIn("path=/", csrf)
        self.assertEqual(self.login.json()["csrf_token"], self.csrf)
        self.assertNotIn("refresh_token", self.login.json())

    def test_cookies_secure_con_cookie_secure_activo(self):
        original = auth_cookies.COOKIE_SECURE
        auth_cookies.COOKIE_SECURE = True
        try:
            response = Response()
            auth_cookies.set_session_cookies(response, "acceso", "refresco", "csrf")
            cabeceras = response.headers.getlist("set-cookie")
            self.assertEqual(len(cabeceras), 3)
            for cabecera in cabeceras:
                self.assertIn("secure", cabecera.lower())
        finally:
            auth_cookies.COOKIE_SECURE = original

    def test_refresh_token_expira_en_una_hora(self):
        token = self.client.cookies.get("wms_refresh")
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        restante = payload["exp"] - datetime.now(timezone.utc).timestamp()
        self.assertGreater(restante, 55 * 60)
        self.assertLessEqual(restante, 60 * 60)
        self.assertIn("iat", payload)
        self.assertIn("jti", payload)
        self.assertLessEqual(payload["exp"] - payload["iat"], 60 * 60)

    def test_me_reconstruye_sesion_con_cookie(self):
        respuesta = self.client.get("/api/auth/me")
        self.assertEqual(respuesta.status_code, 200)
        datos = respuesta.json()
        self.assertEqual(datos["username"], "admin")
        self.assertEqual(datos["rol"], "admin")
        self.assertTrue(datos["permisos"]["mod_usuarios"])
        self.assertEqual(datos["csrf_token"], self.csrf)

    def test_me_sigue_aceptando_bearer(self):
        access_token = self.login.json()["access_token"]
        self.client.cookies.clear()
        respuesta = self.client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json()["username"], "admin")

    def test_csrf_bloquea_mutacion_sin_header(self):
        respuesta = self.client.delete("/api/inventario/factura/999")
        self.assertEqual(respuesta.status_code, 403)
        self.assertIn("CSRF", respuesta.json()["detail"])

        respuesta = self.client.delete(
            "/api/inventario/factura/999",
            headers={"X-CSRF-Token": self.csrf},
        )
        self.assertEqual(respuesta.status_code, 404)

    def test_csrf_se_omite_con_bearer(self):
        access_token = self.login.json()["access_token"]
        respuesta = self.client.delete(
            "/api/inventario/factura/999",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        self.assertEqual(respuesta.status_code, 404)

    def test_refresh_rechaza_tokens_antiguos_sin_iat(self):
        # Los tokens emitidos antes de la ventana deslizante no traen iat y no
        # deben poder renovar la sesión.
        token = jwt.encode(
            {
                "sub": "admin",
                "type": "refresh",
                "exp": datetime.now(timezone.utc) + timedelta(days=7),
            },
            SECRET_KEY,
            algorithm=ALGORITHM,
        )
        self.client.cookies.clear()
        self.client.cookies.set("wms_refresh", token, path="/api/auth")

        respuesta = self.client.post("/api/auth/refresh")
        self.assertEqual(respuesta.status_code, 401)

    def test_refresh_rechaza_tokens_con_ventana_mayor(self):
        ahora = datetime.now(timezone.utc)
        token = jwt.encode(
            {
                "sub": "admin",
                "type": "refresh",
                "iat": ahora,
                "exp": ahora + timedelta(days=7),
            },
            SECRET_KEY,
            algorithm=ALGORITHM,
        )
        self.client.cookies.clear()
        self.client.cookies.set("wms_refresh", token, path="/api/auth")

        respuesta = self.client.post("/api/auth/refresh")
        self.assertEqual(respuesta.status_code, 401)

    def test_refresh_rota_el_token_y_renueva_las_cookies(self):
        anterior = self.client.cookies.get("wms_refresh")
        self.client.cookies.delete("wms_access")

        respuesta = self.client.post("/api/auth/refresh")
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("wms_access", respuesta.cookies)
        self.assertIn("wms_refresh", respuesta.cookies)
        self.assertIn("wms_csrf", respuesta.cookies)

        nuevo = self.client.cookies.get("wms_refresh")
        self.assertNotEqual(nuevo, anterior)
        payload = jwt.decode(nuevo, SECRET_KEY, algorithms=[ALGORITHM])
        self.assertLessEqual(payload["exp"] - payload["iat"], 60 * 60)

        cabeceras = [c.lower() for c in respuesta.headers.get_list("set-cookie")]
        for nombre in ("wms_access=", "wms_refresh=", "wms_csrf="):
            self.assertTrue(
                any(c.startswith(nombre) and "max-age=3600" in c for c in cabeceras),
                f"{nombre} no se renovó con max-age=3600",
            )

        sesion = self.client.get("/api/auth/me")
        self.assertEqual(sesion.status_code, 200)

    def test_refresh_desliza_la_ventana_de_inactividad(self):
        ahora = datetime.now(timezone.utc)
        antiguo = jwt.encode(
            {
                "sub": "admin",
                "type": "refresh",
                "iat": ahora - timedelta(minutes=30),
                "exp": ahora + timedelta(minutes=30),
            },
            SECRET_KEY,
            algorithm=ALGORITHM,
        )
        self.client.cookies.clear()
        self.client.cookies.set("wms_refresh", antiguo, path="/api/auth")

        respuesta = self.client.post("/api/auth/refresh")
        self.assertEqual(respuesta.status_code, 200)

        # Se lee del Set-Cookie de la respuesta para no chocar con la cookie
        # manual que se inyectó en el jar del cliente de pruebas.
        nuevo = respuesta.cookies.get("wms_refresh")
        payload = jwt.decode(nuevo, SECRET_KEY, algorithms=[ALGORITHM])
        restante = payload["exp"] - datetime.now(timezone.utc).timestamp()
        self.assertGreater(restante, 55 * 60)

    def test_refrescos_sucesivos_mantienen_la_sesion(self):
        for _ in range(3):
            respuesta = self.client.post("/api/auth/refresh")
            self.assertEqual(respuesta.status_code, 200)

        sesion = self.client.get("/api/auth/me")
        self.assertEqual(sesion.status_code, 200)

    def test_refresh_renueva_desde_cookie(self):
        self.client.cookies.delete("wms_access")
        self.assertNotIn("wms_access", self.client.cookies)

        respuesta = self.client.post("/api/auth/refresh")
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("wms_access", respuesta.cookies)

        sesion = self.client.get("/api/auth/me")
        self.assertEqual(sesion.status_code, 200)

    def test_logout_borra_cookies(self):
        sin_csrf = self.client.post("/api/auth/logout")
        self.assertEqual(sin_csrf.status_code, 403)

        respuesta = self.client.post(
            "/api/auth/logout",
            headers={"X-CSRF-Token": self.csrf},
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_visor_firmas_sigue_publico(self):
        respuesta = self.client.get("/api/auth/visor-firmas?factura=F1")
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("5 * 60 * 1000", respuesta.text)
        self.assertNotIn("__VISOR_TIMEOUT_MINUTES__", respuesta.text)

    def test_archivos_acepta_cookie_y_query_token(self):
        relative = "static/images/_test_deuda09/CLI-TEST/F1/FIRMA_test.png"

        con_cookie = self.client.get(f"/archivos/{relative}")
        self.assertEqual(con_cookie.status_code, 200)
        self.assertEqual(con_cookie.content, b"firma-test")

        access_token = self.login.json()["access_token"]
        self.client.cookies.clear()

        con_query = self.client.get(f"/archivos/{relative}?token={quote(access_token)}")
        self.assertEqual(con_query.status_code, 200)
        self.assertEqual(con_query.content, b"firma-test")

        sin_credenciales = self.client.get(f"/archivos/{relative}")
        self.assertEqual(sin_credenciales.status_code, 401)


if __name__ == "__main__":
    unittest.main()
