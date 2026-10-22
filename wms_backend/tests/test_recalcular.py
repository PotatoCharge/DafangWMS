import unittest

from app.models import ItemFactura
from app.services.recalcular import recalcular_estado_factura, recalcular_estado_factura_por_items
from tests.helpers import cerrar_sesion, crear_despacho, crear_factura, nueva_sesion


class TestRecalcularEstado(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()

    def tearDown(self):
        cerrar_sesion(self.db)

    def test_en_transito(self):
        factura, _, _ = crear_factura(self.db, "T1")
        recalcular_estado_factura(factura, self.db)
        self.assertEqual(factura.estado_llegada, "En Tránsito")
        self.assertEqual(factura.cantidad_despachada, 0)

    def test_recibida(self):
        factura, _, _ = crear_factura(self.db, "T2", esperada=10, recibida=10)
        recalcular_estado_factura(factura, self.db)
        self.assertEqual(factura.estado_llegada, "Recibida")

    def test_llegada_parcial(self):
        factura, _, _ = crear_factura(self.db, "T3", esperada=10, recibida=4)
        recalcular_estado_factura(factura, self.db)
        self.assertEqual(factura.estado_llegada, "Llegada Parcial")

    def test_por_confirmar(self):
        factura, contenedor, _ = crear_factura(self.db, "T4")
        contenedor.estado = "Recibida"
        self.db.flush()
        recalcular_estado_factura(factura, self.db)
        self.assertEqual(factura.estado_llegada, "Por Confirmar")

    def test_en_carga(self):
        factura, _, _ = crear_factura(self.db, "T5", esperada=10, recibida=10)
        crear_despacho(self.db, factura, 4, "En Carga")
        recalcular_estado_factura(factura, self.db)
        self.assertEqual(factura.estado_llegada, "En Carga")
        self.assertEqual(factura.cantidad_despachada, 4)

    def test_despacho_parcial(self):
        factura, _, _ = crear_factura(self.db, "T6", esperada=10, recibida=10)
        crear_despacho(self.db, factura, 4, "Confirmado")
        recalcular_estado_factura(factura, self.db)
        self.assertEqual(factura.estado_llegada, "Despacho Parcial")
        self.assertEqual(factura.cantidad_despachada, 4)

    def test_entregado(self):
        factura, _, _ = crear_factura(self.db, "T7", esperada=10, recibida=10)
        crear_despacho(self.db, factura, 10, "Confirmado")
        recalcular_estado_factura(factura, self.db)
        self.assertEqual(factura.estado_llegada, "Entregado")

    def test_por_items(self):
        factura, _, _ = crear_factura(self.db, "T8", esperada=5, recibida=0)
        self.db.add_all([
            ItemFactura(factura_id=factura.id, descripcion_original="A", cantidad=2, cantidad_recibida=2),
            ItemFactura(factura_id=factura.id, descripcion_original="B", cantidad=3, cantidad_recibida=3),
        ])
        self.db.flush()
        self.db.refresh(factura)

        recalcular_estado_factura_por_items(factura, self.db)
        self.assertEqual(factura.cantidad_recibida, 5)
        self.assertEqual(factura.estado_llegada, "Recibida")


if __name__ == "__main__":
    unittest.main()
