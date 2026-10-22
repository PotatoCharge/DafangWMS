import unittest

from app.models import ItemFactura
from app.routes.facturas import (
    ItemRecepcionRequest,
    RecepcionMasivaRequest,
    recibir_item,
    recepcion_masiva_facturas,
    revertir_masiva_facturas,
)
from tests.helpers import cerrar_sesion, crear_factura, nueva_sesion


class TestRecepcionFacturas(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        self.factura, self.contenedor, _ = crear_factura(self.db, "R1", esperada=5, recibida=0)
        self.contenedor.estado = "Recibida"
        self.db.add_all([
            ItemFactura(factura_id=self.factura.id, descripcion_original="A", cantidad=2, cantidad_recibida=0),
            ItemFactura(factura_id=self.factura.id, descripcion_original="B", cantidad=3, cantidad_recibida=0),
        ])
        self.db.commit()

    def tearDown(self):
        cerrar_sesion(self.db)

    def test_recibir_item_sincroniza_total(self):
        item = (
            self.db.query(ItemFactura)
            .filter(ItemFactura.factura_id == self.factura.id)
            .order_by(ItemFactura.id)
            .first()
        )
        recibir_item(item.id, ItemRecepcionRequest(cantidad_recibida=2), self.db)
        self.db.refresh(self.factura)
        self.assertEqual(self.factura.cantidad_recibida, 2)
        self.assertEqual(self.factura.estado_llegada, "Llegada Parcial")

    def test_recepcion_y_reversion_masiva(self):
        recepcion_masiva_facturas(RecepcionMasivaRequest(factura_ids=[self.factura.id]), self.db)
        self.db.refresh(self.factura)
        self.assertEqual(self.factura.cantidad_recibida, 5)
        self.assertEqual(self.factura.estado_llegada, "Recibida")

        revertir_masiva_facturas(RecepcionMasivaRequest(factura_ids=[self.factura.id]), self.db)
        self.db.refresh(self.factura)
        self.assertEqual(self.factura.cantidad_recibida, 0)
        self.assertEqual(self.factura.estado_llegada, "Por Confirmar")


if __name__ == "__main__":
    unittest.main()
