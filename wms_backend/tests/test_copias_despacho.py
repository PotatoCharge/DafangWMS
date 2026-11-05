"""Copia del despacho para el chofer y los caleteros (sin firmas)."""

import asyncio
import io
import unittest

import openpyxl

from app.models import (
    Chofer,
    Cliente,
    Contenedor,
    DespachoCamion,
    DetalleDespacho,
    FacturaInventario,
    Usuario,
)
from app.routes.despachos import ETIQUETA_COPIA_DESPACHO, exportar_excel, exportar_pdf
from tests.helpers import cerrar_sesion, nueva_sesion

FACTURAS = [("CLI-1", "1002", 3), ("CLI-1", "1001", 4), ("CLI-2", "1003", 5)]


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


class TestCopiasDespacho(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        contenedor = Contenedor(numero_interno="CONT-1", estado="Recibida")
        chofer = Chofer(nombre="José Pérez", cedula_placa="AB123CD")
        self.db.add_all([contenedor, chofer])
        self.db.flush()

        despacho = DespachoCamion(
            codigo_despacho="D-COPIA",
            estado="Confirmado",
            hora="14:00",
            ruta="Caracas - Valencia",
            chofer_id=chofer.id,
        )
        self.db.add(despacho)
        self.db.flush()

        clientes = {}
        for codigo, numero, cajas in FACTURAS:
            if codigo not in clientes:
                cliente = Cliente(codigo_cliente=codigo, nombre=f"Cliente {codigo}")
                self.db.add(cliente)
                self.db.flush()
                clientes[codigo] = cliente

            factura = FacturaInventario(
                cliente_id=clientes[codigo].id,
                contenedor_id=contenedor.id,
                numero_factura=numero,
                cantidad_esperada=10,
                cantidad_recibida=10,
            )
            self.db.add(factura)
            self.db.flush()
            self.db.add(DetalleDespacho(
                despacho_id=despacho.id,
                factura_id=factura.id,
                cajas_enviadas=cajas,
            ))
            self.db.flush()
        self.db.commit()

    def tearDown(self):
        cerrar_sesion(self.db)

    def test_pdf_agrega_la_copia_sin_firmas(self):
        import pymupdf

        datos = asyncio.run(_respuesta_a_bytes(
            exportar_pdf("D-COPIA", db=self.db, current_user=_usuario_admin())
        ))
        documento = pymupdf.open(stream=datos, filetype="pdf")
        self.assertEqual(documento.page_count, 3)

        firmada = documento[0].get_text()
        copia = documento[1].get_text()

        self.assertIn("Firma", firmada)
        self.assertNotIn("Firma", copia)
        self.assertIn(ETIQUETA_COPIA_DESPACHO, copia)
        self.assertIn("DIRECCIONES DE LOS CLIENTES EN EL CAMIÓN", documento[2].get_text())

        for texto in (firmada, copia):
            for numero in ("1001", "1002", "1003"):
                self.assertIn(numero, texto)
            self.assertIn("TOTAL CAJAS", texto)
            self.assertIn("12", texto)  # 3 + 4 + 5 cajas

    def test_excel_agrega_la_hoja_de_copia_sin_firmas(self):
        datos = asyncio.run(_respuesta_a_bytes(
            exportar_excel("D-COPIA", db=self.db, current_user=_usuario_admin())
        ))
        libro = openpyxl.load_workbook(io.BytesIO(datos))
        self.assertEqual(
            libro.sheetnames,
            ["Hoja de Control", "Copia Chofer", "Direcciones"],
        )

        def valores(hoja):
            return [
                celda.value
                for fila in hoja.iter_rows()
                for celda in fila
                if celda.value is not None
            ]

        control = valores(libro["Hoja de Control"])
        copia = valores(libro["Copia Chofer"])

        self.assertIn("Firma", control)
        self.assertIn("EQUIPO DE CALETEROS", control)

        self.assertNotIn("Firma", copia)
        self.assertNotIn("EQUIPO DE CALETEROS", copia)
        self.assertIn(ETIQUETA_COPIA_DESPACHO, copia)

        for numero in ("1001", "1002", "1003"):
            self.assertIn(numero, copia)
        self.assertIn("TOTAL CAJAS:", copia)
        self.assertIn(12, copia)


if __name__ == "__main__":
    unittest.main()
