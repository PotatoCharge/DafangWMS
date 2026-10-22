import unittest

from app.models import Usuario
from app.routes.facturas import obtener_todas_las_facturas
from tests.helpers import cerrar_sesion, crear_factura, nueva_sesion


class TestTenantFacturas(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        self.factura_a, _, _ = crear_factura(self.db, "A1", esperada=1)
        self.factura_b, _, _ = crear_factura(self.db, "B1", esperada=1)
        self.usuario_a = Usuario(
            username="uA",
            password_hash="x",
            rol="cliente",
            codigo_cliente_asignado="CLI-A1",
            activo=True,
            permisos="{}",
        )

    def tearDown(self):
        cerrar_sesion(self.db)

    def test_cliente_no_ve_facturas_ajenas(self):
        facturas = obtener_todas_las_facturas(db=self.db, current_user=self.usuario_a)
        self.assertEqual(len(facturas), 1)
        self.assertEqual(facturas[0]["codigo_cliente"], "CLI-A1")
        self.assertEqual(facturas[0]["numero_factura"], "A1")


if __name__ == "__main__":
    unittest.main()
