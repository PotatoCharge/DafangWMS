"""Orden de las facturas de un despacho: de menor a mayor y agrupadas por cliente."""

import unittest

from app.models import (
    Cliente,
    Contenedor,
    DespachoCamion,
    DetalleDespacho,
    FacturaInventario,
    Usuario,
)
from app.routes.despachos import (
    _clave_orden_natural,
    _detalles_agrupados_por_cliente,
    obtener_detalle_despacho,
)
from tests.helpers import cerrar_sesion, nueva_sesion


def _usuario_visor():
    return Usuario(
        username="visor",
        password_hash="x",
        rol="visor",
        activo=True,
        permisos="{}",
    )


class TestClaveOrdenNatural(unittest.TestCase):
    def test_numeros_de_menor_a_mayor(self):
        numeros = ["10010", "1002", "999", "1001"]
        self.assertEqual(
            sorted(numeros, key=_clave_orden_natural),
            ["999", "1001", "1002", "10010"],
        )

    def test_ignora_prefijos_de_texto(self):
        numeros = ["NO.1002", "NO.999", "1001"]
        self.assertEqual(
            sorted(numeros, key=_clave_orden_natural),
            ["NO.999", "1001", "NO.1002"],
        )

    def test_lo_que_no_tiene_numeros_va_al_final(self):
        valores = ["ZZZ", "100", "ABC"]
        self.assertEqual(sorted(valores, key=_clave_orden_natural), ["100", "ABC", "ZZZ"])


class TestOrdenDetalleDespacho(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        self.cliente = Cliente(codigo_cliente="CLI-001", nombre="Cliente Uno")
        self.contenedor = Contenedor(numero_interno="CONT-1", estado="Recibida")
        self.db.add_all([self.cliente, self.contenedor])
        self.db.flush()

        self.despacho = DespachoCamion(codigo_despacho="D-ORDEN", estado="En Carga")
        self.db.add(self.despacho)
        self.db.flush()

        # Se insertan desordenadas a propósito.
        for numero in ["1003", "1001", "1002"]:
            self._agregar_detalle(numero)
        self.db.commit()

    def tearDown(self):
        cerrar_sesion(self.db)

    def _agregar_detalle(self, numero, cajas=5):
        factura = FacturaInventario(
            cliente_id=self.cliente.id,
            contenedor_id=self.contenedor.id,
            numero_factura=numero,
            cantidad_esperada=10,
            cantidad_recibida=10,
        )
        self.db.add(factura)
        self.db.flush()
        self.db.add(DetalleDespacho(
            despacho_id=self.despacho.id,
            factura_id=factura.id,
            cajas_enviadas=cajas,
        ))
        self.db.flush()

    def test_detalle_devuelve_las_facturas_ascendentes(self):
        datos = obtener_detalle_despacho(
            self.despacho.codigo_despacho, db=self.db, current_user=_usuario_visor()
        )
        numeros = [det["numero_factura"] for det in datos["detalles"]]
        self.assertEqual(numeros, ["1001", "1002", "1003"])


class TestAgrupacionPorCliente(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        self.contenedor = Contenedor(numero_interno="CONT-9", estado="Recibida")
        self.cliente_a = Cliente(codigo_cliente="CLI-A", nombre="Alfa")
        self.cliente_b = Cliente(codigo_cliente="CLI-B", nombre="Beta")
        self.db.add_all([self.contenedor, self.cliente_a, self.cliente_b])
        self.db.flush()

        self.despacho = DespachoCamion(codigo_despacho="D-GRUPO", estado="Confirmado")
        self.db.add(self.despacho)
        self.db.flush()

    def tearDown(self):
        cerrar_sesion(self.db)

    def _agregar(self, cliente, numero):
        factura = FacturaInventario(
            cliente_id=cliente.id,
            contenedor_id=self.contenedor.id,
            numero_factura=numero,
            cantidad_esperada=10,
            cantidad_recibida=10,
        )
        self.db.add(factura)
        self.db.flush()
        self.db.add(DetalleDespacho(
            despacho_id=self.despacho.id,
            factura_id=factura.id,
            cajas_enviadas=1,
        ))
        self.db.flush()

    def test_agrupa_por_cliente_y_ordena_sus_facturas(self):
        # Intercaladas a propósito: B, A, B, A.
        self._agregar(self.cliente_b, "1002")
        self._agregar(self.cliente_a, "1003")
        self._agregar(self.cliente_b, "1001")
        self._agregar(self.cliente_a, "1004")
        self.db.commit()

        detalles = (
            self.db.query(DetalleDespacho)
            .filter(DetalleDespacho.despacho_id == self.despacho.id)
            .all()
        )
        ordenados = _detalles_agrupados_por_cliente(detalles)
        salida = [(d.factura.cliente.codigo_cliente, d.factura.numero_factura) for d in ordenados]
        self.assertEqual(salida, [
            ("CLI-A", "1003"),
            ("CLI-A", "1004"),
            ("CLI-B", "1001"),
            ("CLI-B", "1002"),
        ])


if __name__ == "__main__":
    unittest.main()
