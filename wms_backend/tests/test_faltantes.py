import json
import unittest

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.database import get_db
from app.main import app
from app.models import Cliente, Contenedor, FacturaInventario, ItemFactura, Usuario
from app.routes.facturas import (
    FacturaRecepcionRequest,
    obtener_todas_las_facturas,
    recibir_factura_cantidad,
    resumen_faltantes,
)
from app.security import create_access_token, obtener_permisos_usuario, sanear_permisos_por_rol
from tests.helpers import cerrar_sesion, nueva_sesion


class TestFaltantes(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        self.admin = Usuario(
            username="admin_faltantes",
            password_hash="x",
            rol="admin",
            activo=True,
            permisos="{}",
        )
        self.visor_sin_faltantes = Usuario(
            username="visor_sin_falt",
            password_hash="x",
            rol="visor",
            activo=True,
            permisos=json.dumps({"mod_facturas": True, "mod_faltantes": False}),
        )
        self.visor_con_faltantes = Usuario(
            username="visor_con_falt",
            password_hash="x",
            rol="visor",
            activo=True,
            permisos=json.dumps({"mod_facturas": False, "mod_faltantes": True}),
        )
        self.tenant_a = Usuario(
            username="tenant_fa",
            password_hash="x",
            rol="cliente",
            codigo_cliente_asignado="CLI-FA",
            activo=True,
            permisos=json.dumps({"mod_facturas": True, "mod_faltantes": True}),
        )
        self.cli_a = Cliente(codigo_cliente="CLI-FA", nombre="Cliente FA")
        self.cli_b = Cliente(codigo_cliente="CLI-FB", nombre="Cliente FB")
        self.cont_10 = Contenedor(numero_interno="C-10", estado="Recibida")
        self.cont_20 = Contenedor(numero_interno="C-20", estado="Recibida")
        self.cont_30 = Contenedor(numero_interno="C-30", estado="En Tránsito")
        self.db.add_all([
            self.admin,
            self.visor_sin_faltantes,
            self.visor_con_faltantes,
            self.tenant_a,
            self.cli_a,
            self.cli_b,
            self.cont_10,
            self.cont_20,
            self.cont_30,
        ])
        self.db.flush()

        self.db.add_all([
            FacturaInventario(
                cliente_id=self.cli_a.id,
                contenedor_id=self.cont_10.id,
                numero_factura="FA-NOREC",
                cantidad_esperada=10,
                cantidad_recibida=0,
                estado_llegada="No Recibido",
            ),
            FacturaInventario(
                cliente_id=self.cli_a.id,
                contenedor_id=self.cont_10.id,
                numero_factura="FA-PARC",
                cantidad_esperada=8,
                cantidad_recibida=5,
                estado_llegada="Llegada Parcial",
            ),
            FacturaInventario(
                cliente_id=self.cli_b.id,
                contenedor_id=self.cont_20.id,
                numero_factura="FB-INC-MAN",
                cantidad_esperada=6,
                cantidad_recibida=6,
                estado_llegada="Incompleta",
            ),
            FacturaInventario(
                cliente_id=self.cli_a.id,
                contenedor_id=self.cont_10.id,
                numero_factura="FA-ENT-INC",
                cantidad_esperada=10,
                cantidad_recibida=6,
                cantidad_despachada=6,
                estado_llegada="Entregado",
            ),
            FacturaInventario(
                cliente_id=self.cli_b.id,
                contenedor_id=self.cont_20.id,
                numero_factura="FB-CONF",
                cantidad_esperada=7,
                cantidad_recibida=0,
                estado_llegada="Por Confirmar",
            ),
            FacturaInventario(
                cliente_id=self.cli_a.id,
                contenedor_id=self.cont_10.id,
                numero_factura="FA-COMP",
                cantidad_esperada=5,
                cantidad_recibida=5,
                estado_llegada="Recibida",
            ),
            FacturaInventario(
                cliente_id=self.cli_a.id,
                contenedor_id=self.cont_10.id,
                numero_factura="FA-SOBRE",
                cantidad_esperada=4,
                cantidad_recibida=6,
                estado_llegada="Recibida",
            ),
            FacturaInventario(
                cliente_id=self.cli_b.id,
                contenedor_id=self.cont_30.id,
                numero_factura="FB-TRANS",
                cantidad_esperada=9,
                cantidad_recibida=0,
                estado_llegada="En Tránsito",
            ),
        ])
        self.db.commit()

        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        cerrar_sesion(self.db)

    def _headers(self, user: Usuario) -> dict[str, str]:
        token = create_access_token({"sub": user.username, "rol": user.rol, "tv": int(user.token_version or 0)})
        return {"Authorization": f"Bearer {token}"}

    def _numeros(self, faltantes, user=None, **extra):
        res = obtener_todas_las_facturas(
            faltantes=faltantes,
            db=self.db,
            current_user=user or self.admin,
            **extra,
        )
        items = res["items"] if isinstance(res, dict) else res
        return {f["numero_factura"] for f in items}

    def test_filtros_faltantes(self):
        self.assertEqual(
            self._numeros("todos"),
            {"FA-NOREC", "FA-PARC", "FB-INC-MAN", "FA-ENT-INC"},
        )
        self.assertEqual(self._numeros("no_recibido"), {"FA-NOREC"})
        self.assertEqual(
            self._numeros("incompleta"),
            {"FA-PARC", "FB-INC-MAN", "FA-ENT-INC"},
        )
        self.assertEqual(self._numeros("por_confirmar"), {"FB-CONF"})

        res_agrupado = obtener_todas_las_facturas(
            faltantes="todos",
            agrupar=True,
            limit=20,
            db=self.db,
            current_user=self.admin,
        )
        self.assertEqual(res_agrupado["total"], 4)

        with self.assertRaises(HTTPException) as ctx:
            obtener_todas_las_facturas(faltantes="invalido", db=self.db, current_user=self.admin)
        self.assertEqual(ctx.exception.status_code, 400)

    def test_resumen_faltantes_y_aislamiento_tenant(self):
        res = resumen_faltantes(db=self.db, current_user=self.admin)
        self.assertEqual(res["total_incidencias"], 4)
        self.assertEqual(res["no_recibidas"], 1)
        self.assertEqual(res["incompletas"], 3)
        self.assertEqual(res["por_confirmar"], 1)
        self.assertEqual(res["cajas_faltantes_no_recibidas"], 10)
        self.assertEqual(res["cajas_faltantes_incompletas"], 7)
        self.assertEqual(res["cajas_faltantes_total"], 17)
        self.assertEqual(res["cajas_faltantes_por_confirmar"], 7)

        res_c10 = resumen_faltantes(contenedor="C-10", db=self.db, current_user=self.admin)
        self.assertEqual(res_c10["total_incidencias"], 3)
        self.assertEqual(res_c10["no_recibidas"], 1)
        self.assertEqual(res_c10["incompletas"], 2)
        self.assertEqual(res_c10["por_confirmar"], 0)
        self.assertEqual(res_c10["cajas_faltantes_total"], 17)

        res_tenant = resumen_faltantes(db=self.db, current_user=self.tenant_a)
        self.assertEqual(res_tenant["total_incidencias"], 3)
        self.assertEqual(res_tenant["no_recibidas"], 1)
        self.assertEqual(res_tenant["incompletas"], 2)
        self.assertEqual(res_tenant["por_confirmar"], 0)
        self.assertEqual(self._numeros("por_confirmar", user=self.tenant_a), set())
        self.assertEqual(
            self._numeros("todos", user=self.tenant_a),
            {"FA-NOREC", "FA-PARC", "FA-ENT-INC"},
        )

    def test_permiso_mod_faltantes(self):
        # Visor sin mod_faltantes recibe 403 en listado faltantes y resumen
        with self.assertRaises(HTTPException) as ctx_list:
            obtener_todas_las_facturas(
                faltantes="todos",
                db=self.db,
                current_user=self.visor_sin_faltantes,
            )
        self.assertEqual(ctx_list.exception.status_code, 403)

        r_sin = self.client.get(
            "/api/inventario/facturas/faltantes/resumen",
            headers=self._headers(self.visor_sin_faltantes),
        )
        self.assertEqual(r_sin.status_code, 403)

        r_con = self.client.get(
            "/api/inventario/facturas/faltantes/resumen",
            headers=self._headers(self.visor_con_faltantes),
        )
        self.assertEqual(r_con.status_code, 200)
        self.assertEqual(r_con.json()["total_incidencias"], 4)

        self.assertTrue(obtener_permisos_usuario(self.admin)["mod_faltantes"])
        perms_cli, _ = sanear_permisos_por_rol("cliente", {"mod_faltantes": True})
        self.assertTrue(perms_cli["mod_faltantes"])
        perms_cli_def, _ = sanear_permisos_por_rol("cliente", {})
        self.assertFalse(perms_cli_def["mod_faltantes"])

    def test_recibir_factura_cantidad_parcial_completa_y_sobrante(self):
        fac = FacturaInventario(
            cliente_id=self.cli_a.id,
            contenedor_id=self.cont_10.id,
            numero_factura="REC-CANT-1",
            cantidad_esperada=5,
            cantidad_recibida=0,
            estado_llegada="Por Confirmar",
        )
        self.db.add(fac)
        self.db.flush()
        it1 = ItemFactura(factura_id=fac.id, descripcion_original="A", cantidad=3, cantidad_recibida=0)
        it2 = ItemFactura(factura_id=fac.id, descripcion_original="B", cantidad=2, cantidad_recibida=0)
        self.db.add_all([it1, it2])
        self.db.commit()

        # 1) Recepción parcial: 2 cajas -> Llegada Parcial
        r1 = recibir_factura_cantidad(fac.id, FacturaRecepcionRequest(cantidad_a_recibir=2), self.db)
        self.assertEqual(r1["cantidad_recibida"], 2)
        self.assertEqual(r1["estado_llegada"], "Llegada Parcial")
        self.db.refresh(it1)
        self.db.refresh(it2)
        self.assertEqual(it1.cantidad_recibida, 2)
        self.assertEqual(it2.cantidad_recibida, 0)

        # 2) Completar con sobrante: +4 cajas (total 6/5) -> Recibida y excedente al último ítem
        r2 = recibir_factura_cantidad(fac.id, FacturaRecepcionRequest(cantidad_a_recibir=4), self.db)
        self.assertEqual(r2["cantidad_recibida"], 6)
        self.assertEqual(r2["estado_llegada"], "Recibida")
        self.db.refresh(it1)
        self.db.refresh(it2)
        self.assertEqual(it1.cantidad_recibida, 3)
        self.assertEqual(it2.cantidad_recibida, 3)

        # 3) Factura sin ítems
        fac_sin_items = FacturaInventario(
            cliente_id=self.cli_a.id,
            contenedor_id=self.cont_10.id,
            numero_factura="REC-CANT-0IT",
            cantidad_esperada=4,
            cantidad_recibida=0,
            estado_llegada="Por Confirmar",
        )
        self.db.add(fac_sin_items)
        self.db.commit()
        r3 = recibir_factura_cantidad(fac_sin_items.id, FacturaRecepcionRequest(cantidad_a_recibir=4), self.db)
        self.assertEqual(r3["estado_llegada"], "Recibida")
        self.assertEqual(r3["cantidad_recibida"], 4)

        # 4) Validaciones y errores
        with self.assertRaises(HTTPException) as ctx_zero:
            recibir_factura_cantidad(fac.id, FacturaRecepcionRequest(cantidad_a_recibir=0), self.db)
        self.assertEqual(ctx_zero.exception.status_code, 400)

        with self.assertRaises(HTTPException) as ctx_nf:
            recibir_factura_cantidad(999999, FacturaRecepcionRequest(cantidad_a_recibir=1), self.db)
        self.assertEqual(ctx_nf.exception.status_code, 404)

        fac_trans = self.db.query(FacturaInventario).filter_by(numero_factura="FB-TRANS").one()
        with self.assertRaises(HTTPException) as ctx_tr:
            recibir_factura_cantidad(fac_trans.id, FacturaRecepcionRequest(cantidad_a_recibir=2), self.db)
        self.assertEqual(ctx_tr.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
