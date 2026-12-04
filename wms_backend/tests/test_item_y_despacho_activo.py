import asyncio
import json
import unittest

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.database import get_db
from app.main import app
from app.models import Contenedor, DespachoCamion, DetalleDespacho, FacturaInventario, ItemFactura, Usuario
from app.routes.despachos import historial_despachos
from app.routes.facturas import crear_item_factura
from app.security import create_access_token
from tests.helpers import cerrar_sesion, crear_despacho, crear_factura, nueva_sesion


class TestItemYDespachoActivo(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        self.admin = Usuario(
            username="admin_test_items",
            password_hash="x",
            rol="admin",
            activo=True,
            permisos="{}",
        )
        self.db.add(self.admin)
        self.db.commit()

    def tearDown(self):
        app.dependency_overrides.clear()
        cerrar_sesion(self.db)

    def test_crear_item_incrementa_esperada_y_calcula_peso(self):
        factura, contenedor, _ = crear_factura(self.db, "IT-100", esperada=5, recibida=5)
        contenedor.estado = "Recibida"
        factura.estado_llegada = "Recibida"
        self.db.commit()

        res = asyncio.run(
            crear_item_factura(
                factura_id=factura.id,
                descripcion="  Lámpara LED  ",
                cantidad=3,
                medidas="40*30*20",
                cbm=0.24,
                peso_unitario=2.5,
                peso_total=0.0,
                foto=None,
                db=self.db,
            )
        )

        self.assertEqual(res["mensaje"], "Artículo agregado correctamente")
        self.assertEqual(res["item"]["descripcion_traducida"], "Lámpara LED")
        self.assertEqual(res["item"]["cantidad"], 3)
        self.assertEqual(res["item"]["cantidad_recibida"], 0)
        self.assertEqual(res["item"]["peso_unitario"], 2.5)
        self.assertEqual(res["item"]["peso_total"], 7.5)
        self.assertEqual(res["item"]["cbm_caja"], 0.24)

        self.db.refresh(factura)
        self.assertEqual(factura.cantidad_esperada, 8)
        self.assertEqual(factura.estado_llegada, "Llegada Parcial")
        self.assertEqual(
            self.db.query(ItemFactura).filter(ItemFactura.factura_id == factura.id).count(),
            1,
        )

        res2 = asyncio.run(
            crear_item_factura(
                factura_id=factura.id,
                descripcion="Soporte",
                cantidad=4,
                medidas="",
                cbm=0.1,
                peso_unitario=0.0,
                peso_total=10.0,
                foto=None,
                db=self.db,
            )
        )
        self.assertEqual(res2["item"]["peso_unitario"], 2.5)
        self.assertEqual(res2["item"]["peso_total"], 10.0)

    def test_crear_item_validaciones(self):
        factura, _, _ = crear_factura(self.db, "IT-200", esperada=2, recibida=0)
        self.db.commit()

        with self.assertRaises(HTTPException) as ctx_nf:
            asyncio.run(
                crear_item_factura(
                    factura_id=999999,
                    descripcion="Item",
                    cantidad=1,
                    db=self.db,
                )
            )
        self.assertEqual(ctx_nf.exception.status_code, 404)

        with self.assertRaises(HTTPException) as ctx_desc:
            asyncio.run(
                crear_item_factura(
                    factura_id=factura.id,
                    descripcion="   ",
                    cantidad=1,
                    db=self.db,
                )
            )
        self.assertEqual(ctx_desc.exception.status_code, 400)

        for cant_mala in (0, -2):
            with self.assertRaises(HTTPException) as ctx_cant:
                asyncio.run(
                    crear_item_factura(
                        factura_id=factura.id,
                        descripcion="Caja",
                        cantidad=cant_mala,
                        db=self.db,
                    )
                )
            self.assertEqual(ctx_cant.exception.status_code, 400)

        with self.assertRaises(HTTPException) as ctx_cbm:
            asyncio.run(
                crear_item_factura(
                    factura_id=factura.id,
                    descripcion="Caja",
                    cantidad=1,
                    cbm=-0.5,
                    db=self.db,
                )
            )
        self.assertEqual(ctx_cbm.exception.status_code, 400)

    def test_historial_despachos_filtra_estado_en_carga_y_cajas_por_factura(self):
        f1, _, _ = crear_factura(self.db, "D-101", esperada=10, recibida=10)
        f2, _, _ = crear_factura(self.db, "D-102", esperada=6, recibida=6)

        d_carga = crear_despacho(self.db, f1, cajas=3, estado="En Carga")
        self.db.add(DetalleDespacho(despacho_id=d_carga.id, factura_id=f2.id, cajas_enviadas=2))

        d_conf = crear_despacho(self.db, f1, cajas=4, estado="Confirmado")

        d_none = DespachoCamion(codigo_despacho="D-LEGACY-NONE", estado=None)
        self.db.add(d_none)
        self.db.flush()
        self.db.add(DetalleDespacho(despacho_id=d_none.id, factura_id=f1.id, cajas_enviadas=1))
        self.db.commit()

        en_carga = historial_despachos(estado="En Carga", db=self.db, current_user=self.admin)
        codigos_carga = {d["codigo_despacho"] for d in en_carga}
        self.assertEqual(codigos_carga, {d_carga.codigo_despacho, "D-LEGACY-NONE"})

        entry_carga = next(d for d in en_carga if d["codigo_despacho"] == d_carga.codigo_despacho)
        self.assertEqual(entry_carga["total_cajas"], 5)
        self.assertEqual(entry_carga["cajas_por_factura"], {f1.id: 3, f2.id: 2})

        confirmados = historial_despachos(estado="Confirmado", db=self.db, current_user=self.admin)
        self.assertEqual([d["codigo_despacho"] for d in confirmados], [d_conf.codigo_despacho])

    def test_crear_factura_manual_marca_contenedor_y_factura_recibida(self):
        app.dependency_overrides[get_db] = lambda: self.db
        client = TestClient(app)
        token = create_access_token({"sub": self.admin.username, "rol": "admin", "tv": 0})
        headers = {"Authorization": f"Bearer {token}"}

        # Caso A: Contenedor nuevo se crea directamente como Recibida y la factura también
        payload_nuevo = {
            "contenedor": "MAN-NEW-1",
            "cliente": {"codigo": "CLI-M1", "nombre": "Cliente Manual 1"},
            "factura": {"numero": "MAN-100", "monto": 250.0, "cbm": 1.2},
            "items": [
                {"descripcion": "Caja A", "cantidad": 4, "medidas": "30*30*30", "cbm": 0.6, "peso_unitario": 5.0},
                {"descripcion": "Caja B", "cantidad": 3, "medidas": "40*30*20", "cbm": 0.6, "peso_total": 15.0},
            ],
        }
        r1 = client.post("/api/inventario/factura-manual/", data={"datos": json.dumps(payload_nuevo)}, headers=headers)
        self.assertEqual(r1.status_code, 200, r1.text)

        cont_nuevo = self.db.query(Contenedor).filter_by(numero_interno="MAN-NEW-1").one()
        self.assertEqual(cont_nuevo.estado, "Recibida")
        self.assertIsNotNone(cont_nuevo.fecha_llegada_fisica)

        fac_nueva = self.db.query(FacturaInventario).filter_by(numero_factura="MAN-100").one()
        self.assertEqual(fac_nueva.estado_llegada, "Recibida")
        self.assertEqual(fac_nueva.cantidad_esperada, 7)
        self.assertEqual(fac_nueva.cantidad_recibida, 7)
        items = sorted(fac_nueva.items, key=lambda i: i.id)
        self.assertEqual([i.cantidad_recibida for i in items], [4, 3])

        # Caso B: Contenedor existente En Tránsito conserva su estado, factura manual queda Recibida
        cont_trans = Contenedor(numero_interno="MAN-TRANS-1", estado="En Tránsito")
        self.db.add(cont_trans)
        self.db.commit()

        payload_exist = {
            "contenedor": "MAN-TRANS-1",
            "cliente": {"codigo": "CLI-M1", "nombre": "Cliente Manual 1"},
            "factura": {"numero": "MAN-200", "monto": 100.0, "cbm": 0.5},
            "items": [{"descripcion": "Caja C", "cantidad": 2}],
        }
        r2 = client.post("/api/inventario/factura-manual/", data={"datos": json.dumps(payload_exist)}, headers=headers)
        self.assertEqual(r2.status_code, 200, r2.text)

        self.db.refresh(cont_trans)
        self.assertEqual(cont_trans.estado, "En Tránsito")
        fac_exist = self.db.query(FacturaInventario).filter_by(numero_factura="MAN-200").one()
        self.assertEqual(fac_exist.estado_llegada, "Recibida")
        self.assertEqual(fac_exist.cantidad_esperada, 2)
        self.assertEqual(fac_exist.cantidad_recibida, 2)
        self.assertEqual(fac_exist.items[0].cantidad_recibida, 2)


if __name__ == "__main__":
    unittest.main()
