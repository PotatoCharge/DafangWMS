import unittest
from datetime import datetime

from fastapi import HTTPException

from app.models import Cliente, DetalleDespacho, FacturaInventario, Usuario
from app.routes.clientes import obtener_todos_los_clientes
from app.routes.contenedores import (
    obtener_contenedores,
    obtener_detalle_contenedor,
    opciones_contenedores,
)
from app.routes.despachos import historial_despachos
from app.routes.facturas import (
    obtener_factura_por_id,
    obtener_todas_las_facturas,
    opciones_facturas,
)
from tests.helpers import cerrar_sesion, crear_despacho, crear_factura, nueva_sesion


class TestPaginacionBusqueda(unittest.TestCase):
    """PERF-01: filtros y paginación en SQL, sin romper tenant ni detalles."""

    def setUp(self):
        self.db = nueva_sesion()
        self.admin = Usuario(username="admin", password_hash="x", rol="admin", activo=True, permisos="{}")
        self.tenant_a = Usuario(
            username="tenant",
            password_hash="x",
            rol="cliente",
            codigo_cliente_asignado="CLI-A1",
            activo=True,
            permisos="{}",
        )

        self.f_a1, self.c_a1, self.cli_a1 = crear_factura(self.db, "A1", esperada=10, recibida=5)
        self.f_b1, self.c_b1, self.cli_b1 = crear_factura(self.db, "B1", esperada=8, recibida=0)
        self.f_a2, self.c_a2, self.cli_a2 = crear_factura(self.db, "A2", esperada=6, recibida=4)
        self.c_a1.serial = "MSKU1111111"
        self.c_b1.serial = "MSKU2222222"
        self.c_a2.serial = "TGHU3333333"

        self.f_a1.estado_llegada = "Recibida"
        self.f_a1.cantidad_despachada = 2
        self.f_a1.monto_mercancia = 100.0
        self.f_b1.estado_llegada = "En Tránsito"
        self.f_a2.estado_llegada = "En Carga"
        self.f_a2.cantidad_despachada = 4

        self.d_a1 = crear_despacho(self.db, self.f_a1, cajas=2, estado="En Carga")
        self.d_a1.codigo_despacho = "D-A1"
        self.d_a1.fecha = datetime(2026, 1, 15, 10, 30)
        self.d_a1.ruta = "Ruta Norte"

        self.d_b1 = crear_despacho(self.db, self.f_b1, cajas=1, estado="En Carga")
        self.d_b1.codigo_despacho = "D-B1"
        self.d_b1.fecha = datetime(2026, 2, 20, 9, 0)
        self.d_b1.ruta = "Ruta Sur"

        self.d_shared = crear_despacho(self.db, self.f_a1, cajas=1, estado="En Carga")
        self.d_shared.codigo_despacho = "D-SHAR"
        self.d_shared.fecha = datetime(2026, 3, 10, 8, 0)
        self.d_shared.ruta = "Ruta Compartida"
        self.db.add(DetalleDespacho(
            despacho_id=self.d_shared.id,
            factura_id=self.f_b1.id,
            cajas_enviadas=1,
        ))
        self.db.commit()

    def tearDown(self):
        cerrar_sesion(self.db)

    def _facturas(self, **kwargs):
        kwargs.setdefault("db", self.db)
        kwargs.setdefault("current_user", self.admin)
        return obtener_todas_las_facturas(**kwargs)

    def test_facturas_pagina_y_orden(self):
        resultado = self._facturas(limit=2)
        self.assertEqual(resultado["total"], 3)
        self.assertEqual(resultado["skip"], 0)
        self.assertEqual(resultado["limit"], 2)
        self.assertEqual([f["numero_factura"] for f in resultado["items"]], ["A2", "B1"])

    def test_facturas_busqueda_por_campos(self):
        self.assertEqual(self._facturas(limit=20, q="A1")["total"], 1)
        self.assertEqual(self._facturas(limit=20, q="Cliente A2")["total"], 1)
        self.assertEqual(self._facturas(limit=20, q="CLI-B1")["total"], 1)
        self.assertEqual(self._facturas(limit=20, q="C-")["total"], 3)

    def test_facturas_filtros_estado_y_contenedor(self):
        self.assertEqual(self._facturas(limit=20, estado="Recibida")["total"], 1)
        self.assertEqual(self._facturas(limit=20, contenedor="C-A2")["total"], 1)
        self.assertEqual(self._facturas(limit=20, q="A", estado="Recibida")["total"], 1)
        self.assertEqual(self._facturas(limit=20, q="NO-EXISTE")["total"], 0)

    def test_facturas_filtro_cliente(self):
        resultado = self._facturas(limit=20, cliente="CLI-A1")
        self.assertEqual(resultado["total"], 1)
        self.assertEqual(resultado["items"][0]["numero_factura"], "A1")
        self.assertEqual(
            self._facturas(limit=20, cliente="CLI-A1", estado="Recibida")["total"],
            1,
        )
        self.assertEqual(
            self._facturas(limit=20, cliente="CLI-A1", q="A2")["total"],
            0,
        )
        self.assertEqual(
            self._facturas(limit=20, current_user=self.tenant_a, cliente="CLI-B1")["total"],
            0,
        )
        self.assertEqual(
            self._facturas(limit=20, current_user=self.tenant_a, cliente="CLI-A1")["total"],
            1,
        )

    def test_facturas_solo_disponibles(self):
        resultado = self._facturas(limit=20, solo_disponibles=True)
        self.assertEqual(resultado["total"], 1)
        self.assertEqual(resultado["items"][0]["numero_factura"], "A1")

    def test_facturas_para_despacho_incluye_por_confirmar_y_excluye_entregadas(self):
        self.c_a1.estado = "Recibida"
        self.c_b1.estado = "En Tránsito"
        self.c_a2.estado = "Recibida"

        f_por_confirmar = FacturaInventario(
            cliente_id=self.cli_a1.id,
            contenedor_id=self.c_a1.id,
            numero_factura="PC-1",
            cantidad_esperada=5,
            cantidad_recibida=0,
            cantidad_despachada=0,
            estado_llegada="Por Confirmar",
        )
        f_entregada = FacturaInventario(
            cliente_id=self.cli_a1.id,
            contenedor_id=self.c_a1.id,
            numero_factura="ENT-1",
            cantidad_esperada=4,
            cantidad_recibida=4,
            cantidad_despachada=4,
            estado_llegada="Entregado",
        )
        f_no_recibida = FacturaInventario(
            cliente_id=self.cli_a1.id,
            contenedor_id=self.c_a1.id,
            numero_factura="NR-1",
            cantidad_esperada=3,
            cantidad_recibida=0,
            cantidad_despachada=0,
            estado_llegada="No Recibido",
        )
        f_cont_transito = FacturaInventario(
            cliente_id=self.cli_a1.id,
            contenedor_id=self.c_b1.id,
            numero_factura="CT-1",
            cantidad_esperada=7,
            cantidad_recibida=0,
            cantidad_despachada=0,
            estado_llegada="Por Confirmar",
        )
        self.db.add_all([f_por_confirmar, f_entregada, f_no_recibida, f_cont_transito])
        self.db.commit()

        resultado = self._facturas(limit=20, para_despacho=True)
        numeros = {item["numero_factura"] for item in resultado["items"]}

        self.assertIn("A1", numeros)          # Recibida con saldo disponible
        self.assertIn("A2", numeros)          # En Carga pero recibida=4 < esperada=6
        self.assertIn("PC-1", numeros)        # Por Confirmar en contenedor recibido
        self.assertIn("NR-1", numeros)        # No Recibido en contenedor recibido
        self.assertNotIn("B1", numeros)       # En Tránsito
        self.assertNotIn("CT-1", numeros)     # Contenedor En Tránsito
        self.assertNotIn("ENT-1", numeros)    # 100% recibida y 100% entregada

        mapa = {item["numero_factura"]: item for item in resultado["items"]}
        self.assertEqual(mapa["PC-1"]["estado_contenedor"], "Recibida")

    def test_facturas_limite_se_acota(self):
        resultado = self._facturas(limit=1000)
        self.assertEqual(resultado["limit"], 100)
        self.assertEqual(resultado["total"], 3)

    def test_facturas_tenant_no_ve_ajenas(self):
        resultado = self._facturas(limit=20, current_user=self.tenant_a)
        self.assertEqual(resultado["total"], 1)
        self.assertEqual(resultado["items"][0]["numero_factura"], "A1")
        self.assertEqual(self._facturas(limit=20, current_user=self.tenant_a, q="B1")["total"], 0)

    def test_facturas_opciones_respetan_tenant(self):
        opciones_admin = opciones_facturas(db=self.db, current_user=self.admin)
        self.assertEqual(
            opciones_admin["contenedores"],
            ["C-A1", "C-A2", "C-B1"],
        )
        self.assertEqual(
            opciones_admin["clientes"],
            [
                {"codigo": "CLI-A1", "nombre": "Cliente A1"},
                {"codigo": "CLI-A2", "nombre": "Cliente A2"},
                {"codigo": "CLI-B1", "nombre": "Cliente B1"},
            ],
        )

        opciones_tenant = opciones_facturas(db=self.db, current_user=self.tenant_a)
        self.assertEqual(opciones_tenant["contenedores"], ["C-A1"])
        self.assertEqual(
            opciones_tenant["clientes"],
            [{"codigo": "CLI-A1", "nombre": "Cliente A1"}],
        )

    def test_facturas_opciones_clientes_sin_duplicados(self):
        self.db.add(FacturaInventario(
            cliente_id=self.cli_a1.id,
            contenedor_id=self.c_a1.id,
            numero_factura="A1-BIS",
            cantidad_esperada=1,
        ))
        self.db.add(Cliente(
            codigo_cliente="CLI-SIN-FACTURA",
            nombre="Cliente sin factura",
        ))
        self.db.commit()

        clientes = opciones_facturas(
            db=self.db, current_user=self.admin
        )["clientes"]
        codigos = [c["codigo"] for c in clientes]
        self.assertEqual(codigos.count("CLI-A1"), 1)
        self.assertNotIn("CLI-SIN-FACTURA", codigos)

    def test_factura_unica_respeta_tenant(self):
        propia = obtener_factura_por_id(self.f_a1.id, db=self.db, current_user=self.tenant_a)
        self.assertEqual(propia["numero_factura"], "A1")
        with self.assertRaises(HTTPException) as ctx:
            obtener_factura_por_id(self.f_b1.id, db=self.db, current_user=self.tenant_a)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_clientes_busqueda_y_paginacion(self):
        resultado = obtener_todos_los_clientes(db=self.db, current_user=self.admin, limit=2)
        self.assertEqual(resultado["total"], 3)
        self.assertEqual([c["codigo"] for c in resultado["items"]], ["CLI-A1", "CLI-A2"])
        self.assertEqual(
            obtener_todos_los_clientes(db=self.db, current_user=self.admin, limit=20, q="B1")["total"],
            1,
        )
        self.assertEqual(
            obtener_todos_los_clientes(db=self.db, current_user=self.tenant_a, limit=20)["total"],
            1,
        )

    def test_contenedores_busqueda_y_opciones(self):
        resultado = obtener_contenedores(db=self.db, current_user=self.admin, limit=2)
        self.assertEqual(resultado["total"], 3)
        self.assertEqual([c["numero_interno"] for c in resultado["items"]], ["C-B1", "C-A2"])
        self.assertEqual(
            obtener_contenedores(db=self.db, current_user=self.admin, limit=20, q="MSKU")["total"],
            2,
        )
        self.assertEqual(
            obtener_contenedores(db=self.db, current_user=self.tenant_a, limit=20)["total"],
            1,
        )
        self.assertEqual(len(opciones_contenedores(db=self.db, current_user=self.admin)), 3)
        self.assertEqual(
            [c["numero_interno"] for c in opciones_contenedores(db=self.db, current_user=self.tenant_a)],
            ["C-A1"],
        )

    def test_contenedor_detalle_respeta_tenant(self):
        admin = obtener_detalle_contenedor("C-A1", db=self.db, current_user=self.admin)
        self.assertEqual(len(admin["facturas"]), 1)

        tenant = obtener_detalle_contenedor("C-A1", db=self.db, current_user=self.tenant_a)
        self.assertEqual(len(tenant["facturas"]), 1)

        with self.assertRaises(HTTPException) as ctx:
            obtener_detalle_contenedor("C-B1", db=self.db, current_user=self.tenant_a)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_despachos_busqueda_y_paginacion(self):
        resultado = historial_despachos(db=self.db, current_user=self.admin, limit=2)
        self.assertEqual(resultado["total"], 3)
        self.assertEqual([d["codigo_despacho"] for d in resultado["items"]], ["D-SHAR", "D-B1"])

        self.assertEqual(historial_despachos(db=self.db, current_user=self.admin, limit=20, q="D-A1")["total"], 1)
        self.assertEqual(historial_despachos(db=self.db, current_user=self.admin, limit=20, q="Ruta Norte")["total"], 1)
        self.assertEqual(historial_despachos(db=self.db, current_user=self.admin, limit=20, q="2026-01")["total"], 1)
        self.assertEqual(historial_despachos(db=self.db, current_user=self.admin, limit=20, q="B1")["total"], 2)

        # Filtro exacto por día (selector de calendario del frontend).
        self.assertEqual(
            historial_despachos(db=self.db, current_user=self.admin, limit=20, fecha="2026-01-15")["total"],
            1,
        )
        self.assertEqual(
            historial_despachos(db=self.db, current_user=self.admin, limit=20, fecha="2026-01-16")["total"],
            0,
        )
        self.assertEqual(
            historial_despachos(
                db=self.db, current_user=self.admin, limit=20, fecha="2026-01-15", q="D-A1"
            )["total"],
            1,
        )
        with self.assertRaises(HTTPException) as ctx:
            historial_despachos(db=self.db, current_user=self.admin, fecha="15/01/2026")
        self.assertEqual(ctx.exception.status_code, 400)

    def test_despachos_busqueda_no_filtra_facturas_ajenas_al_tenant(self):
        resultado = historial_despachos(db=self.db, current_user=self.tenant_a, limit=20)
        self.assertEqual(resultado["total"], 2)
        self.assertEqual(
            {d["codigo_despacho"] for d in resultado["items"]},
            {"D-A1", "D-SHAR"},
        )
        # D-SHAR contiene una factura de B1, pero el tenant no puede encontrarla por ella.
        self.assertEqual(
            historial_despachos(db=self.db, current_user=self.tenant_a, limit=20, q="B1")["total"],
            0,
        )
        self.assertEqual(
            historial_despachos(db=self.db, current_user=self.tenant_a, limit=20, q="D-B1")["total"],
            0,
        )
        # El filtro por fecha no debe saltarse el aislamiento multi-tenant.
        self.assertEqual(
            historial_despachos(db=self.db, current_user=self.tenant_a, limit=20, fecha="2026-01-15")["total"],
            1,
        )
        self.assertEqual(
            historial_despachos(db=self.db, current_user=self.tenant_a, limit=20, fecha="2026-02-20")["total"],
            0,
        )


if __name__ == "__main__":
    unittest.main()
