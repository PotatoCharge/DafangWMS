"""Contenedores agrupados por prefijo (1, 2, otros) y ordenados de mayor a menor."""

import unittest

from fastapi import HTTPException

from app.models import Contenedor, Usuario
from app.routes.contenedores import obtener_contenedores
from tests.helpers import cerrar_sesion, nueva_sesion


def _usuario_admin():
    return Usuario(
        username="admin",
        password_hash="x",
        rol="admin",
        activo=True,
        permisos="{}",
    )


class TestGruposContenedores(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        for numero in ["101", "199", "201", "299", "999", "CONT-1"]:
            self.db.add(Contenedor(numero_interno=numero, estado="Recibida"))
        self.db.commit()
        self.admin = _usuario_admin()

    def tearDown(self):
        cerrar_sesion(self.db)

    def _numeros(self, **kwargs):
        resultado = obtener_contenedores(
            db=self.db, current_user=self.admin, limit=20, **kwargs
        )
        return [c["numero_interno"] for c in resultado["items"]]

    def test_grupo_1_de_mayor_a_menor(self):
        self.assertEqual(self._numeros(grupo="1"), ["199", "101"])

    def test_grupo_2_de_mayor_a_menor(self):
        self.assertEqual(self._numeros(grupo="2"), ["299", "201"])

    def test_grupo_otros(self):
        self.assertEqual(self._numeros(grupo="otros"), ["CONT-1", "999"])

    def test_sin_grupo_devuelve_todos_en_orden_descendente(self):
        self.assertEqual(
            self._numeros(),
            ["CONT-1", "999", "299", "201", "199", "101"],
        )

    def test_busqueda_dentro_de_un_grupo(self):
        self.assertEqual(self._numeros(grupo="1", q="19"), ["199"])

    def test_totales_por_grupo(self):
        self.assertEqual(
            obtener_contenedores(db=self.db, current_user=self.admin, limit=20, grupo="1")["total"],
            2,
        )
        self.assertEqual(
            obtener_contenedores(db=self.db, current_user=self.admin, limit=20, grupo="otros")["total"],
            2,
        )

    def test_grupo_invalido(self):
        with self.assertRaises(HTTPException) as contexto:
            obtener_contenedores(
                db=self.db, current_user=self.admin, limit=20, grupo="3"
            )
        self.assertEqual(contexto.exception.status_code, 400)

    def test_grupo_tolera_mayusculas_y_espacios(self):
        self.assertEqual(self._numeros(grupo=" OTROS "), ["CONT-1", "999"])


if __name__ == "__main__":
    unittest.main()
