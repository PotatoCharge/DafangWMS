import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.models import Usuario
from app.routes.auth import crear_usuarios_iniciales
from tests.helpers import cerrar_sesion, nueva_sesion


class TestSetupInicialToken(unittest.TestCase):
    """SEC-07: el setup token se compara en tiempo constante y sigue devolviendo 404."""

    def setUp(self):
        self.db = nueva_sesion()

    def tearDown(self):
        cerrar_sesion(self.db)

    def _llamar(self, setup_token):
        return crear_usuarios_iniciales(db=self.db, setup_token=setup_token)

    def test_token_correcto_crea_admin(self):
        with patch.dict(os.environ, {"SETUP_TOKEN": "token-de-prueba"}):
            respuesta = self._llamar("token-de-prueba")
        self.assertIn("admin", respuesta["mensaje"])
        self.assertEqual(self.db.query(Usuario).filter(Usuario.username == "admin").count(), 1)

    def test_token_incorrecto_devuelve_404(self):
        with patch.dict(os.environ, {"SETUP_TOKEN": "token-de-prueba"}):
            with self.assertRaises(HTTPException) as ctx:
                self._llamar("token-equivocado")
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(self.db.query(Usuario).count(), 0)

    def test_header_ausente_devuelve_404(self):
        with patch.dict(os.environ, {"SETUP_TOKEN": "token-de-prueba"}):
            with self.assertRaises(HTTPException) as ctx:
                self._llamar(None)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_token_no_configurado_devuelve_404(self):
        with patch.dict(os.environ, {"SETUP_TOKEN": ""}):
            with self.assertRaises(HTTPException) as ctx:
                self._llamar("")
        self.assertEqual(ctx.exception.status_code, 404)

    def test_token_no_ascii_devuelve_404_sin_typeerror(self):
        # compare_digest sobre str lanzaría TypeError con no ASCII; sobre bytes no.
        with patch.dict(os.environ, {"SETUP_TOKEN": "token-de-prueba"}):
            with self.assertRaises(HTTPException) as ctx:
                self._llamar("token-con-ñ")
        self.assertEqual(ctx.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
