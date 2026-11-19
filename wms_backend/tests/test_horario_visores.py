import json
import shutil
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import auth_cookies
from app.database import get_db
from app.main import app
from app.models import Usuario
from app.routes.auth import limiter
from app.security import get_password_hash
from tests.helpers import cerrar_sesion, nueva_sesion

ARCHIVO_HORARIO_PRUEBA = Path("static/images/_test_horario/CLI-H1/F1/INV_test.jpg")


class TestHorarioVisores(unittest.TestCase):
    """Restricción de horario para usuarios visores, excepciones y corte de sesión activa."""

    @classmethod
    def setUpClass(cls):
        ARCHIVO_HORARIO_PRUEBA.parent.mkdir(parents=True, exist_ok=True)
        ARCHIVO_HORARIO_PRUEBA.write_bytes(b"img-test")
        cls.password_hash = get_password_hash("clave12345")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(Path("static/images/_test_horario"), ignore_errors=True)

    def setUp(self):
        limiter.reset()
        self._samesite_original = auth_cookies.COOKIE_SAMESITE
        auth_cookies.COOKIE_SAMESITE = "lax"
        self.db = nueva_sesion()

        self.admin = Usuario(
            username="admin",
            password_hash=self.password_hash,
            rol="admin",
            activo=True,
            permisos="{}",
        )
        self.visor = Usuario(
            username="visor_normal",
            password_hash=self.password_hash,
            rol="visor",
            activo=True,
            puede_ver_firmas=True,
            permisos=json.dumps({"mod_facturas": True, "ver_firmas": True, "ver_foto_factura": True}),
            exceptuar_horario=False,
        )
        self.visor_exceptuado = Usuario(
            username="visor_vip",
            password_hash=self.password_hash,
            rol="visor",
            activo=True,
            puede_ver_firmas=True,
            permisos=json.dumps({"mod_facturas": True, "ver_firmas": True}),
            exceptuar_horario=True,
        )
        self.cliente = Usuario(
            username="cliente_uno",
            password_hash=self.password_hash,
            rol="cliente",
            codigo_cliente_asignado="CLI-H1",
            activo=True,
            permisos=json.dumps({"mod_facturas": True}),
        )
        self.db.add_all([self.admin, self.visor, self.visor_exceptuado, self.cliente])
        self.db.commit()

        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.client.close()
        limiter.reset()
        auth_cookies.COOKIE_SAMESITE = self._samesite_original
        cerrar_sesion(self.db)

    def _login(self, username: str, password: str = "clave12345"):
        limiter.reset()
        return self.client.post(
            "/api/auth/login",
            data={"username": username, "password": password},
        )

    def _configurar_horario_como_admin(
        self,
        habilitado: bool = True,
        hora_inicio: str = "08:00",
        hora_fin: str = "18:00",
        dias_semana=None,
    ):
        if dias_semana is None:
            dias_semana = [0, 1, 2, 3, 4]
        res_login = self._login("admin")
        self.assertEqual(res_login.status_code, 200)
        csrf = res_login.json()["csrf_token"]
        res = self.client.put(
            "/api/auth/horario-visores",
            json={
                "habilitado": habilitado,
                "hora_inicio": hora_inicio,
                "hora_fin": hora_fin,
                "dias_semana": dias_semana,
            },
            headers={"X-CSRF-Token": csrf},
        )
        self.client.cookies.clear()
        return res

    def test_configuracion_por_defecto_permite_acceso_visores(self):
        res_admin = self._login("admin")
        self.assertEqual(res_admin.status_code, 200)
        res_cfg = self.client.get("/api/auth/horario-visores")
        self.assertEqual(res_cfg.status_code, 200)
        datos = res_cfg.json()
        self.assertFalse(datos["habilitado"])
        self.assertEqual(datos["hora_inicio"], "08:00")
        self.assertEqual(datos["hora_fin"], "18:00")
        self.assertEqual(datos["dias_semana"], [0, 1, 2, 3, 4])
        self.assertIn("hora_servidor_actual", datos)
        self.assertIn("zona_horaria_servidor", datos)
        self.client.cookies.clear()

        # Domingo 23:00 con horario deshabilitado -> visor ingresa normal
        domingo_noche = datetime(2026, 11, 22, 23, 0, 0).astimezone()
        with patch("app.services.horario_acceso.obtener_hora_servidor", return_value=domingo_noche):
            res_login = self._login("visor_normal")
            self.assertEqual(res_login.status_code, 200)
            self.assertFalse(res_login.json()["horario_acceso"]["restringido"])

    def test_validaciones_actualizar_horario(self):
        # Visor sin mod_usuarios no puede ver ni modificar horario
        res_visor = self._login("visor_normal")
        self.assertEqual(res_visor.status_code, 200)
        csrf_visor = res_visor.json()["csrf_token"]
        self.assertEqual(self.client.get("/api/auth/horario-visores").status_code, 403)
        self.assertEqual(
            self.client.put(
                "/api/auth/horario-visores",
                json={"habilitado": True, "hora_inicio": "08:00", "hora_fin": "18:00", "dias_semana": [0]},
                headers={"X-CSRF-Token": csrf_visor},
            ).status_code,
            403,
        )
        self.client.cookies.clear()

        res_admin = self._login("admin")
        csrf_admin = res_admin.json()["csrf_token"]
        headers = {"X-CSRF-Token": csrf_admin}

        # hora_inicio >= hora_fin
        self.assertEqual(
            self.client.put(
                "/api/auth/horario-visores",
                json={"habilitado": True, "hora_inicio": "18:00", "hora_fin": "18:00", "dias_semana": [0]},
                headers=headers,
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.put(
                "/api/auth/horario-visores",
                json={"habilitado": True, "hora_inicio": "19:00", "hora_fin": "08:00", "dias_semana": [0]},
                headers=headers,
            ).status_code,
            400,
        )
        # Días vacíos cuando está habilitado
        self.assertEqual(
            self.client.put(
                "/api/auth/horario-visores",
                json={"habilitado": True, "hora_inicio": "08:00", "hora_fin": "18:00", "dias_semana": []},
                headers=headers,
            ).status_code,
            400,
        )
        # Día inválido
        self.assertEqual(
            self.client.put(
                "/api/auth/horario-visores",
                json={"habilitado": True, "hora_inicio": "08:00", "hora_fin": "18:00", "dias_semana": [7]},
                headers=headers,
            ).status_code,
            400,
        )
        # Formato de hora inválido
        self.assertEqual(
            self.client.put(
                "/api/auth/horario-visores",
                json={"habilitado": True, "hora_inicio": "25:00", "hora_fin": "18:00", "dias_semana": [0]},
                headers=headers,
            ).status_code,
            400,
        )

    def test_visor_bloqueado_fuera_de_horario_y_fronteras_exactas(self):
        res_cfg = self._configurar_horario_como_admin(
            habilitado=True, hora_inicio="08:00", hora_fin="18:00", dias_semana=[0, 1, 2, 3, 4]
        )
        self.assertEqual(res_cfg.status_code, 200)

        # Jueves 07:59:59 -> bloqueado
        jueves_antes = datetime(2026, 11, 19, 7, 59, 59).astimezone()
        with patch("app.services.horario_acceso.obtener_hora_servidor", return_value=jueves_antes):
            res = self._login("visor_normal")
            self.assertEqual(res.status_code, 403)
            self.assertEqual(res.headers.get("x-token-error"), "fuera_de_horario")
            self.assertIn("fuera de horario", res.json()["detail"].lower())

            # Contraseña incorrecta fuera de horario sigue dando 401
            bad = self._login("visor_normal", "incorrecta")
            self.assertEqual(bad.status_code, 401)

        # Jueves 08:00:00 -> permitido (frontera inferior inclusiva)
        jueves_inicio = datetime(2026, 11, 19, 8, 0, 0).astimezone()
        with patch("app.services.horario_acceso.obtener_hora_servidor", return_value=jueves_inicio):
            res = self._login("visor_normal")
            self.assertEqual(res.status_code, 200)
            horario = res.json()["horario_acceso"]
            self.assertTrue(horario["restringido"])
            self.assertEqual(horario["segundos_restantes"], 10 * 3600)
            self.client.cookies.clear()

        # Jueves 17:59:59 -> permitido (1 segundo restante)
        jueves_ultimo_seg = datetime(2026, 11, 19, 17, 59, 59).astimezone()
        with patch("app.services.horario_acceso.obtener_hora_servidor", return_value=jueves_ultimo_seg):
            res = self._login("visor_normal")
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["horario_acceso"]["segundos_restantes"], 1)
            self.client.cookies.clear()

        # Jueves 18:00:00 -> bloqueado (frontera superior exclusiva)
        jueves_cierre = datetime(2026, 11, 19, 18, 0, 0).astimezone()
        with patch("app.services.horario_acceso.obtener_hora_servidor", return_value=jueves_cierre):
            res = self._login("visor_normal")
            self.assertEqual(res.status_code, 403)
            self.assertEqual(res.headers.get("x-token-error"), "fuera_de_horario")

        # Sábado 10:00:00 -> día no permitido
        sabado_manana = datetime(2026, 11, 21, 10, 0, 0).astimezone()
        with patch("app.services.horario_acceso.obtener_hora_servidor", return_value=sabado_manana):
            res = self._login("visor_normal")
            self.assertEqual(res.status_code, 403)
            self.assertEqual(res.headers.get("x-token-error"), "fuera_de_horario")

    def test_corte_sesion_activa_al_terminar_horario(self):
        self._configurar_horario_como_admin(
            habilitado=True, hora_inicio="08:00", hora_fin="18:00", dias_semana=[0, 1, 2, 3, 4]
        )

        jueves_1755 = datetime(2026, 11, 19, 17, 55, 0).astimezone()
        with patch("app.services.horario_acceso.obtener_hora_servidor", return_value=jueves_1755):
            res_login = self._login("visor_normal")
            self.assertEqual(res_login.status_code, 200)
            datos_login = res_login.json()
            access_token = datos_login["access_token"]
            visor_token = datos_login["visor_token"]

            self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
            self.assertEqual(self.client.get("/api/inventario/facturas").status_code, 200)
            self.assertEqual(
                self.client.get("/archivos/static/images/_test_horario/CLI-H1/F1/INV_test.jpg").status_code,
                200,
            )
            self.assertEqual(
                self.client.post(
                    "/api/auth/renovar-token-visor",
                    headers={"Authorization": f"Bearer {visor_token}"},
                ).status_code,
                200,
            )

        # El reloj avanza a las 18:00:00 con la sesión todavía abierta
        jueves_1800 = datetime(2026, 11, 19, 18, 0, 0).astimezone()
        with patch("app.services.horario_acceso.obtener_hora_servidor", return_value=jueves_1800):
            # Refresh con cookie queda bloqueado y borra cookies
            res_refresh = self.client.post("/api/auth/refresh")
            self.assertEqual(res_refresh.status_code, 403)
            self.assertEqual(res_refresh.headers.get("x-token-error"), "fuera_de_horario")
            set_cookies = " ".join(c.lower() for c in res_refresh.headers.get_list("set-cookie"))
            self.assertIn("wms_access=", set_cookies)
            self.assertIn("max-age=0", set_cookies)

            # Peticiones Bearer también quedan bloqueadas de inmediato
            self.client.cookies.clear()
            res_bearer = self.client.get(
                "/api/inventario/facturas",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            self.assertEqual(res_bearer.status_code, 403)
            self.assertEqual(res_bearer.headers.get("x-token-error"), "fuera_de_horario")

            res_arch = self.client.get(
                "/archivos/static/images/_test_horario/CLI-H1/F1/INV_test.jpg",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            self.assertEqual(res_arch.status_code, 403)

            res_visor = self.client.post(
                "/api/auth/renovar-token-visor",
                headers={"Authorization": f"Bearer {visor_token}"},
            )
            self.assertEqual(res_visor.status_code, 403)
            self.assertEqual(res_visor.headers.get("x-token-error"), "fuera_de_horario")

        # Volver a obtener cookie dentro de horario y comprobar que /me también limpia cookies al salir de horario
        with patch("app.services.horario_acceso.obtener_hora_servidor", return_value=jueves_1755):
            self.assertEqual(self._login("visor_normal").status_code, 200)
        with patch("app.services.horario_acceso.obtener_hora_servidor", return_value=jueves_1800):
            res_me = self.client.get("/api/auth/me")
            self.assertEqual(res_me.status_code, 403)
            self.assertEqual(res_me.headers.get("x-token-error"), "fuera_de_horario")
            set_cookies = " ".join(c.lower() for c in res_me.headers.get_list("set-cookie"))
            self.assertIn("wms_access=", set_cookies)
            self.assertIn("max-age=0", set_cookies)

    def test_visor_exceptuado_y_revocacion_inmediata_de_excepcion(self):
        self._configurar_horario_como_admin(
            habilitado=True, hora_inicio="08:00", hora_fin="18:00", dias_semana=[0, 1, 2, 3, 4]
        )

        # Admin crea un visor nuevo exceptuado desde el endpoint de usuarios
        res_admin = self._login("admin")
        csrf_admin = res_admin.json()["csrf_token"]
        res_create = self.client.post(
            "/api/auth/usuarios",
            json={
                "username": "visor_creado_vip",
                "password": "password123",
                "rol": "visor",
                "permisos": {"mod_facturas": True},
                "activo": True,
                "exceptuar_horario": True,
            },
            headers={"X-CSRF-Token": csrf_admin},
        )
        self.assertEqual(res_create.status_code, 200)

        lista = self.client.get("/api/auth/usuarios").json()
        mapa = {u["username"]: u for u in lista}
        self.assertTrue(mapa["visor_creado_vip"]["exceptuar_horario"])
        self.assertFalse(mapa["visor_normal"]["exceptuar_horario"])
        creado_id = mapa["visor_creado_vip"]["id"]
        self.client.cookies.clear()

        # Sábado 23:30:00 -> visor exceptuado entra y refresca normalmente
        sabado_noche = datetime(2026, 11, 21, 23, 30, 0).astimezone()
        with patch("app.services.horario_acceso.obtener_hora_servidor", return_value=sabado_noche):
            res_vip = self._login("visor_creado_vip", "password123")
            self.assertEqual(res_vip.status_code, 200)
            self.assertTrue(res_vip.json()["horario_acceso"]["exceptuado"])
            self.assertFalse(res_vip.json()["horario_acceso"]["restringido"])
            token_vip = res_vip.json()["access_token"]

            self.assertEqual(
                self.client.get("/api/auth/me", headers={"Authorization": f"Bearer {token_vip}"}).status_code,
                200,
            )
            self.assertEqual(self.client.post("/api/auth/refresh").status_code, 200)
            self.client.cookies.clear()

            # Admin quita la excepción al usuario
            res_admin2 = self._login("admin")
            csrf2 = res_admin2.json()["csrf_token"]
            res_upd = self.client.put(
                f"/api/auth/usuarios/{creado_id}",
                json={
                    "username": "visor_creado_vip",
                    "rol": "visor",
                    "permisos": {"mod_facturas": True},
                    "activo": True,
                    "exceptuar_horario": False,
                },
                headers={"X-CSRF-Token": csrf2},
            )
            self.assertEqual(res_upd.status_code, 200)
            self.client.cookies.clear()

            # El token que ya tenía activo se corta inmediatamente
            res_cortado = self.client.get(
                "/api/auth/me",
                headers={"Authorization": f"Bearer {token_vip}"},
            )
            self.assertEqual(res_cortado.status_code, 403)
            self.assertEqual(res_cortado.headers.get("x-token-error"), "fuera_de_horario")

    def test_admin_y_cliente_no_restringidos_por_horario_visores(self):
        self._configurar_horario_como_admin(
            habilitado=True, hora_inicio="08:00", hora_fin="18:00", dias_semana=[0, 1, 2, 3, 4]
        )

        domingo_noche = datetime(2026, 11, 22, 23, 30, 0).astimezone()
        with patch("app.services.horario_acceso.obtener_hora_servidor", return_value=domingo_noche):
            for usr in ("admin", "cliente_uno"):
                res = self._login(usr)
                self.assertEqual(res.status_code, 200)
                self.assertFalse(res.json()["horario_acceso"]["restringido"])
                self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
                self.assertEqual(self.client.post("/api/auth/refresh").status_code, 200)
                self.client.cookies.clear()

    def test_operador_con_mod_usuarios_no_puede_autoexceptuarse(self):
        self._configurar_horario_como_admin(
            habilitado=True, hora_inicio="08:00", hora_fin="18:00", dias_semana=[0, 1, 2, 3, 4]
        )
        operador = Usuario(
            username="visor_gestor",
            password_hash=self.password_hash,
            rol="visor",
            activo=True,
            permisos=json.dumps({"mod_usuarios": True, "mod_facturas": True}),
            exceptuar_horario=False,
        )
        self.db.add(operador)
        self.db.commit()

        jueves_mediodia = datetime(2026, 11, 19, 12, 0, 0).astimezone()
        with patch("app.services.horario_acceso.obtener_hora_servidor", return_value=jueves_mediodia):
            res_login = self._login("visor_gestor")
            self.assertEqual(res_login.status_code, 200)
            csrf = res_login.json()["csrf_token"]
            res_upd = self.client.put(
                f"/api/auth/usuarios/{operador.id}",
                json={
                    "username": "visor_gestor",
                    "rol": "visor",
                    "permisos": {"mod_usuarios": True, "mod_facturas": True},
                    "activo": True,
                    "exceptuar_horario": True,
                },
                headers={"X-CSRF-Token": csrf},
            )
            self.assertEqual(res_upd.status_code, 403)

    def test_bloqueo_total_restringe_independiente_del_horario_y_respeta_excepcion(self):
        # Incluso con horario deshabilitado y dentro de jornada laboral (jueves 10:00 AM)
        jueves_1000 = datetime(2026, 11, 19, 10, 0, 0).astimezone()
        with patch("app.services.horario_acceso.obtener_hora_servidor", return_value=jueves_1000):
            # Visor normal sin mod_usuarios no puede activar bloqueo_total
            res_visor = self._login("visor_normal")
            self.assertEqual(res_visor.status_code, 200)
            token_visor = res_visor.json()["access_token"]
            csrf_visor = res_visor.json()["csrf_token"]
            self.assertEqual(
                self.client.patch(
                    "/api/auth/horario-visores/bloqueo-total",
                    json={"bloqueo_total": True},
                    headers={"X-CSRF-Token": csrf_visor},
                ).status_code,
                403,
            )
            self.client.cookies.clear()

            # Admin activa bloqueo total (con horario general aún deshabilitado)
            res_admin = self._login("admin")
            csrf_admin = res_admin.json()["csrf_token"]
            res_lock = self.client.patch(
                "/api/auth/horario-visores/bloqueo-total",
                json={"bloqueo_total": True},
                headers={"X-CSRF-Token": csrf_admin},
            )
            self.assertEqual(res_lock.status_code, 200)
            self.assertTrue(res_lock.json()["bloqueo_total"])
            self.assertFalse(res_lock.json()["habilitado"])
            self.client.cookies.clear()

            # El token previamente activo del visor normal se corta de inmediato
            res_me = self.client.get(
                "/api/auth/me",
                headers={"Authorization": f"Bearer {token_visor}"},
            )
            self.assertEqual(res_me.status_code, 403)
            self.assertEqual(res_me.headers.get("x-token-error"), "fuera_de_horario")
            self.assertIn("almacén cerrado", res_me.json()["detail"].lower())

            # Nuevo login de visor normal también queda bloqueado aunque esté en horario laboral
            res_login_bloqueado = self._login("visor_normal")
            self.assertEqual(res_login_bloqueado.status_code, 403)
            self.assertEqual(res_login_bloqueado.headers.get("x-token-error"), "fuera_de_horario")

            # Visor exceptuado, admin y cliente siguen entrando sin problema
            for usr in ("visor_vip", "admin", "cliente_uno"):
                res_ok = self._login(usr)
                self.assertEqual(res_ok.status_code, 200)
                self.client.cookies.clear()

            # Guardar horario sin enviar bloqueo_total conserva bloqueo_total=True
            res_put = self._configurar_horario_como_admin(
                habilitado=True, hora_inicio="08:00", hora_fin="18:00", dias_semana=[0, 1, 2, 3, 4]
            )
            self.assertEqual(res_put.status_code, 200)
            self.assertTrue(res_put.json()["bloqueo_total"])
            self.assertTrue(res_put.json()["habilitado"])

            # Aún dentro del horario 08:00-18:00 sigue bloqueado hasta reabrir
            self.assertEqual(self._login("visor_normal").status_code, 403)

            # Admin desactiva el cierre total
            res_admin2 = self._login("admin")
            csrf_admin2 = res_admin2.json()["csrf_token"]
            res_unlock = self.client.patch(
                "/api/auth/horario-visores/bloqueo-total",
                json={"bloqueo_total": False},
                headers={"X-CSRF-Token": csrf_admin2},
            )
            self.assertEqual(res_unlock.status_code, 200)
            self.assertFalse(res_unlock.json()["bloqueo_total"])
            self.client.cookies.clear()

            # Ahora dentro de horario vuelve a ingresar normal
            self.assertEqual(self._login("visor_normal").status_code, 200)


if __name__ == "__main__":
    unittest.main()
