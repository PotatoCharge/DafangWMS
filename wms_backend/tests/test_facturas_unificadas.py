import unittest

from app.models import Cliente, Contenedor, FacturaInventario, ItemFactura, Usuario
from app.routes.facturas import obtener_todas_las_facturas
from tests.helpers import cerrar_sesion, nueva_sesion


class TestFacturasUnificadas(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        self.admin = Usuario(
            username="admin",
            password_hash="x",
            rol="admin",
            activo=True,
            permisos="{}",
        )
        self.cliente_a = Cliente(codigo_cliente="38217", nombre="Cliente Alfa")
        self.cliente_b = Cliente(codigo_cliente="48793", nombre="Cliente Beta")
        self.c258 = Contenedor(numero_interno="258", estado="Recibida")
        self.c259 = Contenedor(numero_interno="259", estado="Recibida")
        self.c265 = Contenedor(numero_interno="265", estado="En Tránsito")
        self.c270 = Contenedor(numero_interno="270", estado="Recibida")
        self.db.add_all([self.admin, self.cliente_a, self.cliente_b, self.c258, self.c259, self.c265, self.c270])
        self.db.flush()

        # Factura 9353 del cliente A repartida en 3 contenedores con distintos estados
        self.f1 = FacturaInventario(
            cliente_id=self.cliente_a.id,
            contenedor_id=self.c258.id,
            numero_factura="9353",
            cantidad_esperada=50,
            cantidad_recibida=50,
            cantidad_despachada=50,
            monto_mercancia=1596.0,
            cbm_total=2.85,
            estado_llegada="Entregado",
            foto_factura_url="static/images/38217/9353/INV_258.jpg",
        )
        self.f2 = FacturaInventario(
            cliente_id=self.cliente_a.id,
            contenedor_id=self.c259.id,
            numero_factura="9353",
            cantidad_esperada=110,
            cantidad_recibida=40,
            cantidad_despachada=0,
            monto_mercancia=3511.2,
            cbm_total=6.27,
            estado_llegada="Llegada Parcial",
            notas_faltante="Faltan 70 cajas",
        )
        self.f3 = FacturaInventario(
            cliente_id=self.cliente_a.id,
            contenedor_id=self.c265.id,
            numero_factura="9353",
            cantidad_esperada=100,
            cantidad_recibida=0,
            cantidad_despachada=0,
            monto_mercancia=3192.0,
            cbm_total=5.70,
            estado_llegada="En Tránsito",
        )
        # Mismo numero 9353 en otro contenedor pero de otro cliente distinto (debe mantenerse separado)
        self.f_otro_cliente = FacturaInventario(
            cliente_id=self.cliente_b.id,
            contenedor_id=self.c270.id,
            numero_factura="9353",
            cantidad_esperada=10,
            cantidad_recibida=10,
            cantidad_despachada=0,
            monto_mercancia=400.0,
            cbm_total=1.0,
            estado_llegada="Recibida",
        )
        # Factura normal en un solo contenedor
        self.f_unica = FacturaInventario(
            cliente_id=self.cliente_a.id,
            contenedor_id=self.c259.id,
            numero_factura="8801",
            cantidad_esperada=5,
            cantidad_recibida=5,
            cantidad_despachada=0,
            monto_mercancia=200.0,
            cbm_total=0.5,
            estado_llegada="Recibida",
        )
        self.db.add_all([self.f1, self.f2, self.f3, self.f_otro_cliente, self.f_unica])
        self.db.flush()

        self.db.add_all([
            ItemFactura(factura_id=self.f1.id, cantidad=50, descripcion_traducida="Silla plegable"),
            ItemFactura(factura_id=self.f2.id, cantidad=110, descripcion_traducida="Mesa de jardín"),
            ItemFactura(factura_id=self.f3.id, cantidad=100, descripcion_traducida="Lámpara solar"),
        ])
        self.db.commit()

    def tearDown(self):
        cerrar_sesion(self.db)

    def test_agrupa_mismo_cliente_y_numero_con_totales_consolidados(self):
        res = obtener_todas_las_facturas(
            agrupar=True,
            limit=20,
            db=self.db,
            current_user=self.admin,
        )
        self.assertEqual(res["total"], 3)
        self.assertEqual(len(res["items"]), 3)

        grupo_9353_a = next(
            it for it in res["items"]
            if it["numero_factura"] == "9353" and it["codigo_cliente"] == "38217"
        )
        self.assertTrue(grupo_9353_a["es_unificada"])
        self.assertEqual(grupo_9353_a["cantidad_partes"], 3)
        self.assertEqual(grupo_9353_a["contenedores"], ["258", "259", "265"])
        self.assertEqual(grupo_9353_a["cantidad_esperada"], 260)
        self.assertEqual(grupo_9353_a["cantidad_recibida"], 90)
        self.assertEqual(grupo_9353_a["cantidad_despachada"], 50)
        self.assertAlmostEqual(grupo_9353_a["monto_mercancia"], 8299.2, places=2)
        self.assertAlmostEqual(grupo_9353_a["cbm_total"], 14.82, places=2)
        self.assertEqual(grupo_9353_a["estado_llegada"], "Mixto")
        self.assertEqual(
            grupo_9353_a["estados_resumen"],
            {"Entregado": 1, "Llegada Parcial": 1, "En Tránsito": 1},
        )
        self.assertTrue(grupo_9353_a["tiene_foto_factura"])
        self.assertTrue(grupo_9353_a["tiene_notas"])

        grupo_9353_b = next(
            it for it in res["items"]
            if it["numero_factura"] == "9353" and it["codigo_cliente"] == "48793"
        )
        self.assertFalse(grupo_9353_b["es_unificada"])
        self.assertEqual(grupo_9353_b["cantidad_partes"], 1)
        self.assertEqual(grupo_9353_b["estado_llegada"], "Recibida")

    def test_paginacion_y_busqueda_conservan_todas_las_partes_del_grupo(self):
        pag1 = obtener_todas_las_facturas(
            agrupar=True,
            skip=0,
            limit=2,
            db=self.db,
            current_user=self.admin,
        )
        pag2 = obtener_todas_las_facturas(
            agrupar=True,
            skip=2,
            limit=2,
            db=self.db,
            current_user=self.admin,
        )
        self.assertEqual(pag1["total"], 3)
        self.assertEqual(len(pag1["items"]), 2)
        self.assertEqual(len(pag2["items"]), 1)

        # Buscar por item en un solo contenedor devuelve la factura unificada completa (3 contenedores)
        por_item = obtener_todas_las_facturas(
            agrupar=True,
            q="lampara",
            limit=20,
            db=self.db,
            current_user=self.admin,
        )
        self.assertEqual(por_item["total"], 1)
        self.assertEqual(por_item["items"][0]["cantidad_partes"], 3)
        self.assertEqual(por_item["items"][0]["contenedores"], ["258", "259", "265"])

    def test_filtro_por_contenedor_muestra_parte_y_total_original(self):
        res = obtener_todas_las_facturas(
            agrupar=True,
            contenedor="259",
            q="9353",
            limit=20,
            db=self.db,
            current_user=self.admin,
        )
        self.assertEqual(res["total"], 1)
        item = res["items"][0]
        self.assertEqual(item["cantidad_partes"], 1)
        self.assertEqual(item["total_partes_factura"], 3)
        self.assertEqual(item["contenedores"], ["259"])
        self.assertEqual(item["estado_llegada"], "Llegada Parcial")

    def test_modo_plano_por_defecto_se_mantiene(self):
        res = obtener_todas_las_facturas(
            limit=20,
            db=self.db,
            current_user=self.admin,
        )
        self.assertEqual(res["total"], 5)

    def test_tenant_en_modo_agrupado(self):
        tenant = Usuario(
            username="cli_beta",
            password_hash="x",
            rol="cliente",
            codigo_cliente_asignado="48793",
            activo=True,
            permisos="{}",
        )
        self.db.add(tenant)
        self.db.commit()

        res = obtener_todas_las_facturas(
            agrupar=True,
            q="9353",
            limit=20,
            db=self.db,
            current_user=tenant,
        )
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["items"][0]["codigo_cliente"], "48793")
        self.assertEqual(res["items"][0]["cantidad_partes"], 1)


if __name__ == "__main__":
    unittest.main()
