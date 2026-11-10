"""Totales de CBM y peso del camión, en pantalla y en las hojas de salida."""

import asyncio
import io
import unittest

import openpyxl
from fastapi import HTTPException

from app.models import (
    Cliente,
    Contenedor,
    DespachoCamion,
    DetalleDespacho,
    FacturaInventario,
    ItemFactura,
    Usuario,
)
from app.routes.despachos import (
    DespachoUpdate,
    actualizar_despacho,
    exportar_excel,
    exportar_pdf,
    obtener_detalle_despacho,
)
from tests.helpers import cerrar_sesion, nueva_sesion


def _usuario_admin():
    return Usuario(
        username="admin",
        password_hash="x",
        rol="admin",
        activo=True,
        permisos="{}",
    )


async def _respuesta_a_bytes(respuesta):
    partes = []
    async for trozo in respuesta.body_iterator:
        partes.append(trozo)
    return b"".join(partes)


class TestTotalesCamion(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        cliente = Cliente(codigo_cliente="CLI-1", nombre="Cliente Demo")
        contenedor = Contenedor(numero_interno="CONT-1", estado="Recibida")
        self.db.add_all([cliente, contenedor])
        self.db.flush()

        self.factura = FacturaInventario(
            cliente_id=cliente.id,
            contenedor_id=contenedor.id,
            numero_factura="1",
            cantidad_esperada=10,
            cantidad_recibida=10,
            cbm_total=5.0,
        )
        self.db.add(self.factura)
        self.db.flush()

        # 4 cajas de 2 kg y 6 cajas de 3 kg: 10 cajas, 26 kg, 5 m³.
        self.db.add_all([
            ItemFactura(factura_id=self.factura.id, cantidad=4, cbm_caja=0.5,
                        peso_unitario=2.0, peso_total=8.0),
            ItemFactura(factura_id=self.factura.id, cantidad=6, cbm_caja=0.5,
                        peso_unitario=3.0, peso_total=18.0),
        ])
        self.db.commit()

    def tearDown(self):
        cerrar_sesion(self.db)

    def _crear_despacho(self, cajas, estado="En Carga"):
        despacho = DespachoCamion(
            codigo_despacho=f"D-{estado[:2]}-{cajas}",
            estado=estado,
            hora="08:30",
        )
        self.db.add(despacho)
        self.db.flush()
        self.db.add(DetalleDespacho(
            despacho_id=despacho.id,
            factura_id=self.factura.id,
            cajas_enviadas=cajas,
        ))
        self.db.commit()
        return despacho.codigo_despacho

    def test_camion_con_la_factura_completa(self):
        datos = obtener_detalle_despacho(
            self._crear_despacho(10), db=self.db, current_user=_usuario_admin()
        )
        self.assertEqual(datos["total_cbm"], 5.0)
        self.assertEqual(datos["total_peso"], 26.0)

    def test_camion_con_carga_parcial_prorratea(self):
        datos = obtener_detalle_despacho(
            self._crear_despacho(4), db=self.db, current_user=_usuario_admin()
        )
        self.assertEqual(datos["total_cbm"], 2.0)
        self.assertEqual(datos["total_peso"], 10.4)

    def test_sin_articulos_usa_el_cbm_de_la_factura(self):
        self.db.query(ItemFactura).delete()
        self.db.commit()
        datos = obtener_detalle_despacho(
            self._crear_despacho(10), db=self.db, current_user=_usuario_admin()
        )
        self.assertEqual(datos["total_cbm"], 5.0)
        self.assertEqual(datos["total_peso"], 0.0)

    def test_pdf_de_salida_incluye_cbm_y_peso(self):
        import pymupdf

        codigo = self._crear_despacho(10, estado="Confirmado")
        datos = asyncio.run(_respuesta_a_bytes(
            exportar_pdf(codigo, db=self.db, current_user=_usuario_admin())
        ))
        texto = pymupdf.open(stream=datos, filetype="pdf")[0].get_text()
        self.assertIn("CBM Total: 5.00 m³", texto)
        self.assertIn("Peso Total: 26.00 kg", texto)
        # Van en la cabecera, antes de la tabla y del total de cajas.
        self.assertLess(texto.index("CBM Total"), texto.index("TOTAL CAJAS"))
        self.assertLess(texto.index("Peso Total"), texto.index("TOTAL CAJAS"))

    def test_excel_de_salida_incluye_cbm_y_peso(self):
        codigo = self._crear_despacho(10, estado="Confirmado")
        datos = asyncio.run(_respuesta_a_bytes(
            exportar_excel(codigo, db=self.db, current_user=_usuario_admin())
        ))
        hoja = openpyxl.load_workbook(io.BytesIO(datos))["Hoja de Control"]
        self.assertEqual(hoja["A7"].value, "CBM Total: 5.00 m³")
        self.assertEqual(hoja["C7"].value, "Peso Total: 26.00 kg")

        filas = [[celda.value for celda in fila] for fila in hoja.iter_rows()]
        totales = {(fila[2], fila[3]) for fila in filas if len(fila) >= 4}
        self.assertIn(("TOTAL CAJAS:", 10), totales)
        self.assertNotIn(("CBM TOTAL (m³):", 5.0), totales)
        self.assertNotIn(("PESO TOTAL (kg):", 26.0), totales)

    def test_editar_hora_de_salida(self):
        codigo = self._crear_despacho(10)
        actualizar_despacho(codigo, DespachoUpdate(hora="07:45"), self.db)
        datos = obtener_detalle_despacho(codigo, db=self.db, current_user=_usuario_admin())
        self.assertEqual(datos["hora"], "07:45 AM")

    def test_editar_hora_de_salida_siempre_lleva_am_pm(self):
        codigo = self._crear_despacho(10)
        casos = {
            "14:30": "02:30 PM",
            "00:15": "12:15 AM",
            "12:00": "12:00 PM",
            "07:45 PM": "07:45 PM",
            "12:05 AM": "12:05 AM",
        }
        for entrada, esperado in casos.items():
            with self.subTest(entrada=entrada):
                actualizar_despacho(codigo, DespachoUpdate(hora=entrada), self.db)
                datos = obtener_detalle_despacho(
                    codigo, db=self.db, current_user=_usuario_admin()
                )
                self.assertEqual(datos["hora"], esperado)

    def test_horas_antiguas_en_24h_se_muestran_con_am_pm(self):
        codigo = self._crear_despacho(10)
        despacho = self.db.query(DespachoCamion).filter(
            DespachoCamion.codigo_despacho == codigo
        ).first()
        despacho.hora = "14:00"
        self.db.commit()

        datos = obtener_detalle_despacho(codigo, db=self.db, current_user=_usuario_admin())
        self.assertEqual(datos["hora"], "02:00 PM")

    def test_hora_invalida(self):
        codigo = self._crear_despacho(10)
        with self.assertRaises(HTTPException) as contexto:
            actualizar_despacho(codigo, DespachoUpdate(hora="25:99"), self.db)
        self.assertEqual(contexto.exception.status_code, 400)

    def test_exportaciones_sin_hora_no_imprimen_none(self):
        import pymupdf

        codigo = self._crear_despacho(10, estado="Confirmado")
        despacho = self.db.query(DespachoCamion).filter(
            DespachoCamion.codigo_despacho == codigo
        ).first()
        despacho.hora = None
        self.db.commit()

        pdf = asyncio.run(_respuesta_a_bytes(
            exportar_pdf(codigo, db=self.db, current_user=_usuario_admin())
        ))
        texto = pymupdf.open(stream=pdf, filetype="pdf")[0].get_text()
        self.assertIn("Fecha y Hora de Salida", texto)
        self.assertNotIn("None", texto)

        excel = asyncio.run(_respuesta_a_bytes(
            exportar_excel(codigo, db=self.db, current_user=_usuario_admin())
        ))
        hoja = openpyxl.load_workbook(io.BytesIO(excel))["Hoja de Control"]
        valores = [str(c.value) for fila in hoja.iter_rows() for c in fila if c.value is not None]
        self.assertFalse(any("None" in valor for valor in valores))

    def test_despacho_sin_facturas_no_falla(self):
        despacho = DespachoCamion(
            codigo_despacho="D-VACIO", estado="Confirmado", hora="08:30"
        )
        self.db.add(despacho)
        self.db.commit()

        datos = obtener_detalle_despacho("D-VACIO", db=self.db, current_user=_usuario_admin())
        self.assertEqual(datos["total_cbm"], 0.0)
        self.assertEqual(datos["total_peso"], 0.0)

        pdf = asyncio.run(_respuesta_a_bytes(
            exportar_pdf("D-VACIO", db=self.db, current_user=_usuario_admin())
        ))
        import pymupdf
        texto = pymupdf.open(stream=pdf, filetype="pdf")[0].get_text()
        self.assertIn("TOTAL CAJAS", texto)
        self.assertIn("0.00 m³", texto)


if __name__ == "__main__":
    unittest.main()
