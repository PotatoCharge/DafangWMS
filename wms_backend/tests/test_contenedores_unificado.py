import json
import unittest

from fastapi.testclient import TestClient

from app.database import get_db
from app.main import app
from app.models import (
    Cliente,
    Contenedor,
    FacturaInventario,
    FotoComprobanteHuerfana,
    ItemFactura,
    Usuario,
)
from app.routes.auth import limiter
from app.security import get_password_hash
from tests.helpers import cerrar_sesion, nueva_sesion


class TestContenedoresUnificado(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password_hash = get_password_hash("clave123")

    def setUp(self):
        limiter.reset()
        self.db = nueva_sesion()

        self.admin = Usuario(
            username="admin_u",
            password_hash=self.password_hash,
            rol="admin",
            activo=True,
            permisos="{}",
        )
        self.visor_sin_editar = Usuario(
            username="visor_ro",
            password_hash=self.password_hash,
            rol="visor",
            activo=True,
            permisos=json.dumps({
                "mod_contenedores": True,
                "mod_inventario": True,
                "editar": False,
            }),
        )
        self.visor_con_editar = Usuario(
            username="visor_cnt",
            password_hash=self.password_hash,
            rol="visor",
            activo=True,
            permisos=json.dumps({
                "mod_contenedores": True,
                "mod_inventario": True,
                "editar": True,
            }),
        )
        self.cliente_a = Cliente(codigo_cliente="CLI-A", nombre="Cliente A")
        self.cliente_b = Cliente(codigo_cliente="CLI-B", nombre="Cliente B")
        self.db.add_all([
            self.admin,
            self.visor_sin_editar,
            self.visor_con_editar,
            self.cliente_a,
            self.cliente_b,
        ])
        self.db.flush()

        self.tenant_a = Usuario(
            username="cliente_a",
            password_hash=self.password_hash,
            rol="cliente",
            codigo_cliente_asignado="CLI-A",
            activo=True,
            permisos=json.dumps({"mod_contenedores": True}),
        )
        self.db.add(self.tenant_a)
        self.db.commit()

        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.client.close()
        limiter.reset()
        cerrar_sesion(self.db)

    def _headers_bearer(self, username):
        resp = self.client.post("/api/auth/login", data={"username": username, "password": "clave123"})
        self.assertEqual(resp.status_code, 200)
        token = resp.json()["access_token"]
        self.client.cookies.clear()
        return {"Authorization": f"Bearer {token}"}

    def test_listado_contenedores_incluye_total_recibidas_huerfanas_y_filtro_tenant(self):
        cont = Contenedor(numero_interno="111", serial="S-111", estado="Recibida")
        self.db.add(cont)
        self.db.flush()

        fac_a = FacturaInventario(
            numero_factura="FA-1",
            cliente_id=self.cliente_a.id,
            contenedor_id=cont.id,
            cantidad_esperada=10,
            cantidad_recibida=4,
            cbm_total=2.5,
            estado_llegada="Llegada Parcial",
        )
        fac_b = FacturaInventario(
            numero_factura="FB-1",
            cliente_id=self.cliente_b.id,
            contenedor_id=cont.id,
            cantidad_esperada=5,
            cantidad_recibida=5,
            cbm_total=1.0,
            estado_llegada="Recibida",
        )
        self.db.add_all([fac_a, fac_b])
        self.db.flush()

        h_libre = FotoComprobanteHuerfana(
            contenedor_id=cont.id,
            ruta_foto="static/images/_huerfanas/111/h1.jpg",
            factura_asignada_id=None,
        )
        h_asignada = FotoComprobanteHuerfana(
            contenedor_id=cont.id,
            ruta_foto="static/images/_huerfanas/111/h2.jpg",
            factura_asignada_id=fac_a.id,
        )
        self.db.add_all([h_libre, h_asignada])
        self.db.commit()

        res_admin = self.client.get(
            "/api/inventario/contenedores?grupo=1&skip=0&limit=30",
            headers=self._headers_bearer("admin_u"),
        )
        self.assertEqual(res_admin.status_code, 200)
        items_admin = res_admin.json()["items"]
        self.assertEqual(len(items_admin), 1)
        self.assertEqual(items_admin[0]["total_facturas"], 2)
        self.assertEqual(items_admin[0]["total_bultos"], 15)
        self.assertEqual(items_admin[0]["total_recibidas"], 9)
        self.assertEqual(items_admin[0]["huerfanas_count"], 1)

        res_tenant = self.client.get(
            "/api/inventario/contenedores?grupo=1&skip=0&limit=30",
            headers=self._headers_bearer("cliente_a"),
        )
        self.assertEqual(res_tenant.status_code, 200)
        items_tenant = res_tenant.json()["items"]
        self.assertEqual(len(items_tenant), 1)
        self.assertEqual(items_tenant[0]["total_facturas"], 1)
        self.assertEqual(items_tenant[0]["total_bultos"], 10)
        self.assertEqual(items_tenant[0]["total_recibidas"], 4)
        self.assertEqual(items_tenant[0]["huerfanas_count"], 0)

    def test_detalle_contenedor_incluye_cantidad_recibida_por_item_y_totales(self):
        cont = Contenedor(numero_interno="115", estado="Recibida")
        self.db.add(cont)
        self.db.flush()

        fac = FacturaInventario(
            numero_factura="F-115",
            cliente_id=self.cliente_a.id,
            contenedor_id=cont.id,
            cantidad_esperada=10,
            cantidad_recibida=5,
            cbm_total=3.0,
            estado_llegada="Llegada Parcial",
        )
        self.db.add(fac)
        self.db.flush()

        item1 = ItemFactura(
            factura_id=fac.id,
            descripcion_original="Cajas A",
            cantidad=6,
            cantidad_recibida=4,
        )
        item2 = ItemFactura(
            factura_id=fac.id,
            descripcion_original="Cajas B",
            cantidad=4,
            cantidad_recibida=1,
        )
        self.db.add_all([
            item1,
            item2,
            FotoComprobanteHuerfana(contenedor_id=cont.id, ruta_foto="static/images/_huerfanas/115/1.jpg", factura_asignada_id=None),
            FotoComprobanteHuerfana(contenedor_id=cont.id, ruta_foto="static/images/_huerfanas/115/2.jpg", factura_asignada_id=None),
            FotoComprobanteHuerfana(contenedor_id=cont.id, ruta_foto="static/images/_huerfanas/115/3.jpg", factura_asignada_id=fac.id),
        ])
        self.db.commit()

        res = self.client.get(
            "/api/inventario/contenedor/115",
            headers=self._headers_bearer("admin_u"),
        )
        self.assertEqual(res.status_code, 200)
        payload = res.json()
        self.assertEqual(payload["contenedor"]["total_recibidas"], 5)
        self.assertEqual(payload["contenedor"]["total_bultos"], 10)
        self.assertEqual(payload["contenedor"]["huerfanas_count"], 2)

        items_recibidos = {it["descripcion_original"]: it["cantidad_recibida"] for it in payload["facturas"][0]["items"]}
        self.assertEqual(items_recibidos, {"Cajas A": 4, "Cajas B": 1})

    def test_flujo_transito_a_recibida_conteo_y_rbac(self):
        cont = Contenedor(numero_interno="112", estado="En Tránsito")
        self.db.add(cont)
        self.db.flush()

        fac = FacturaInventario(
            numero_factura="F-112",
            cliente_id=self.cliente_a.id,
            contenedor_id=cont.id,
            cantidad_esperada=10,
            cantidad_recibida=0,
            cbm_total=2.0,
            estado_llegada="En Tránsito",
        )
        self.db.add(fac)
        self.db.flush()

        item = ItemFactura(
            factura_id=fac.id,
            descripcion_original="Taladros",
            cantidad=10,
            cantidad_recibida=0,
        )
        self.db.add(item)
        self.db.commit()

        headers_contador = self._headers_bearer("visor_cnt")
        headers_ro = self._headers_bearer("visor_ro")

        # 1. Usuario sin editar no puede registrar recepción
        res_403 = self.client.put(
            f"/api/inventario/item/{item.id}/recibir",
            json={"cantidad_recibida": 5},
            headers=headers_ro,
        )
        self.assertEqual(res_403.status_code, 403)

        # 2. En Tránsito bloquea el conteo incluso con permisos
        res_400 = self.client.put(
            f"/api/inventario/item/{item.id}/recibir",
            json={"cantidad_recibida": 5},
            headers=headers_contador,
        )
        self.assertEqual(res_400.status_code, 400)

        # 3. Marcar contenedor como Recibida habilita el conteo y actualiza detalle
        res_upd = self.client.put(
            f"/api/inventario/contenedor/{cont.id}",
            json={"numero_interno": "112", "serial": None, "estado": "Recibida"},
            headers=headers_contador,
        )
        self.assertEqual(res_upd.status_code, 200)

        res_recibir = self.client.put(
            f"/api/inventario/item/{item.id}/recibir",
            json={"cantidad_recibida": 7},
            headers=headers_contador,
        )
        self.assertEqual(res_recibir.status_code, 200)

        res_det = self.client.get(
            "/api/inventario/contenedor/112",
            headers=headers_contador,
        )
        self.assertEqual(res_det.status_code, 200)
        det = res_det.json()
        self.assertEqual(det["contenedor"]["estado"], "Recibida")
        self.assertEqual(det["contenedor"]["total_recibidas"], 7)
        self.assertEqual(det["facturas"][0]["estado_llegada"], "Llegada Parcial")
        self.assertEqual(det["facturas"][0]["items"][0]["cantidad_recibida"], 7)


if __name__ == "__main__":
    unittest.main()
