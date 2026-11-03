import unittest

from app.models import Cliente, Contenedor, FacturaInventario, Usuario
from app.routes.facturas import obtener_todas_las_facturas
from tests.helpers import cerrar_sesion, nueva_sesion


class TestBusquedaFacturaConRuidoDeCliente(unittest.TestCase):
    """Caso real: buscar '487' también coincide con el cliente '48793'.

    Antes del fix, el modal pedía 8 resultados ordenados por id descendente y la
    factura 487 (id más bajo) quedaba fuera de la lista.
    """

    def setUp(self):
        self.db = nueva_sesion()
        self.admin = Usuario(
            username="admin",
            password_hash="x",
            rol="admin",
            activo=True,
            permisos="{}",
        )
        self.cliente_objetivo = Cliente(codigo_cliente="28379", nombre="吴威扬")
        self.contenedor_objetivo = Contenedor(numero_interno="261", estado="Recibida")
        self.cliente_ruido = Cliente(codigo_cliente="48793", nombre="吴威雄")
        self.contenedor_ruido = Contenedor(numero_interno="262", estado="Recibida")
        self.db.add_all([
            self.admin,
            self.cliente_objetivo,
            self.contenedor_objetivo,
            self.cliente_ruido,
            self.contenedor_ruido,
        ])
        self.db.flush()

        # Se inserta primero, así su id es menor que el de las facturas de ruido.
        self.objetivo = FacturaInventario(
            cliente_id=self.cliente_objetivo.id,
            contenedor_id=self.contenedor_objetivo.id,
            numero_factura="487",
            cantidad_esperada=21,
            cantidad_recibida=21,
            cantidad_despachada=0,
            estado_llegada="Recibida",
        )
        self.db.add(self.objetivo)
        self.db.flush()
        self.objetivo_id = self.objetivo.id

        # 12 facturas más nuevas del cliente 48793: su código contiene "487".
        for numero in range(9637, 9625, -1):
            self.db.add(FacturaInventario(
                cliente_id=self.cliente_ruido.id,
                contenedor_id=self.contenedor_ruido.id,
                numero_factura=str(numero),
                cantidad_esperada=1,
                cantidad_recibida=1,
                cantidad_despachada=0,
                estado_llegada="Recibida",
            ))
        self.db.commit()

    def tearDown(self):
        cerrar_sesion(self.db)

    def _buscar(self, q, **kwargs):
        kwargs.setdefault("db", self.db)
        kwargs.setdefault("current_user", self.admin)
        kwargs.setdefault("limit", 8)
        kwargs.setdefault("solo_disponibles", True)
        return obtener_todas_las_facturas(q=q, **kwargs)

    def test_numero_exacto_gana_al_codigo_de_cliente(self):
        resultado = self._buscar("487")

        self.assertGreaterEqual(resultado["total"], 13)
        self.assertEqual(len(resultado["items"]), 8)
        self.assertEqual(resultado["items"][0]["id"], self.objetivo_id)
        self.assertEqual(resultado["items"][0]["numero_factura"], "487")
        self.assertEqual(resultado["items"][0]["codigo_cliente"], "28379")

    def test_cero_inicial_y_prefijo(self):
        for q in ("0487", "NO.487", "N° 487", "N° 0487"):
            with self.subTest(q=q):
                resultado = self._buscar(q)
                self.assertEqual(resultado["total"], 1)
                self.assertEqual(resultado["items"][0]["numero_factura"], "487")

    def test_busqueda_por_codigo_de_cliente_sigue_funcionando(self):
        resultado = self._buscar("28379")

        self.assertEqual(resultado["total"], 1)
        self.assertEqual(resultado["items"][0]["numero_factura"], "487")

    def test_busqueda_por_numero_de_ruido(self):
        resultado = self._buscar("9637")

        self.assertEqual(resultado["total"], 1)
        self.assertEqual(resultado["items"][0]["numero_factura"], "9637")

    def test_tenant_no_ve_la_factura(self):
        tenant = Usuario(
            username="otro",
            password_hash="x",
            rol="cliente",
            codigo_cliente_asignado="99999",
            activo=True,
            permisos="{}",
        )
        self.db.add(tenant)
        self.db.commit()

        resultado = self._buscar("487", current_user=tenant)
        self.assertEqual(resultado["total"], 0)
        self.assertEqual(resultado["items"], [])

    def test_sin_busqueda_mantiene_orden_por_id(self):
        resultado = obtener_todas_las_facturas(
            db=self.db,
            current_user=self.admin,
            limit=5,
        )

        ids = [fila["id"] for fila in resultado["items"]]
        self.assertEqual(ids, sorted(ids, reverse=True))


if __name__ == "__main__":
    unittest.main()
