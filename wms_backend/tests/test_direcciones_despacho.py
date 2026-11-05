"""Hoja de direcciones en la salida PDF y Excel de un despacho."""

import asyncio
import io
import unittest

import openpyxl

from app.models import (
    Cliente,
    Contenedor,
    DespachoCamion,
    DetalleDespacho,
    FacturaInventario,
    Usuario,
)
from app.routes.despachos import (
    _clientes_unicos_despacho,
    exportar_excel,
    exportar_pdf,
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


def _usuario_tenant(codigo):
    return Usuario(
        username=f"tenant-{codigo}",
        password_hash="x",
        rol="cliente",
        codigo_cliente_asignado=codigo,
        activo=True,
        permisos="{}",
    )


async def _respuesta_a_bytes(respuesta):
    partes = []
    async for trozo in respuesta.body_iterator:
        partes.append(trozo)
    return b"".join(partes)


class TestDireccionesDespacho(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        self.contenedor = Contenedor(numero_interno="CONT-DIR", estado="Recibida")
        self.db.add(self.contenedor)
        self.db.flush()

        self.cliente_a = self._crear_cliente("CLI-A", "Dirección A")
        self.cliente_b = self._crear_cliente("CLI-B", "Dirección B")

        self.factura_a1 = self._crear_factura(self.cliente_a, "1001")
        self.factura_a2 = self._crear_factura(self.cliente_a, "1002")
        self.factura_b1 = self._crear_factura(self.cliente_b, "2001")

        self.despacho = DespachoCamion(
            codigo_despacho="D-DIR",
            estado="Confirmado",
            hora="09:30",
            ruta="Ruta Centro",
        )
        self.db.add(self.despacho)
        self.db.flush()
        for factura, cajas in (
            (self.factura_a1, 2),
            (self.factura_a2, 3),
            (self.factura_b1, 4),
        ):
            self.db.add(DetalleDespacho(
                despacho_id=self.despacho.id,
                factura_id=factura.id,
                cajas_enviadas=cajas,
            ))
        self.db.commit()

    def tearDown(self):
        cerrar_sesion(self.db)

    def _crear_cliente(self, codigo, direccion):
        cliente = Cliente(
            codigo_cliente=codigo,
            nombre=f"Cliente {codigo}",
            direccion=direccion,
        )
        self.db.add(cliente)
        self.db.flush()
        return cliente

    def _crear_factura(self, cliente, numero):
        factura = FacturaInventario(
            cliente_id=cliente.id,
            contenedor_id=self.contenedor.id,
            numero_factura=numero,
            cantidad_esperada=10,
            cantidad_recibida=10,
        )
        self.db.add(factura)
        self.db.flush()
        return factura

    def _detalles(self):
        return (
            self.db.query(DetalleDespacho)
            .filter(DetalleDespacho.despacho_id == self.despacho.id)
            .order_by(DetalleDespacho.id)
            .all()
        )

    def test_clientes_unicos_no_duplica_facturas(self):
        clientes = _clientes_unicos_despacho(self._detalles())
        self.assertEqual([c.codigo_cliente for c in clientes], ["CLI-A", "CLI-B"])

    def test_pdf_incluye_hoja_de_direcciones(self):
        import pymupdf

        datos = asyncio.run(_respuesta_a_bytes(
            exportar_pdf("D-DIR", db=self.db, current_user=_usuario_admin())
        ))
        documento = pymupdf.open(stream=datos, filetype="pdf")
        self.assertGreaterEqual(len(documento), 3)
        texto = documento[-1].get_text()
        self.assertIn("DIRECCIONES DE LOS CLIENTES EN EL CAMIÓN", texto)
        self.assertIn("Dirección A", texto)
        self.assertIn("Dirección B", texto)
        self.assertIn("CLI-A", texto)
        self.assertEqual(texto.count("Dirección A"), 1)

    def test_excel_incluye_hoja_de_direcciones(self):
        datos = asyncio.run(_respuesta_a_bytes(
            exportar_excel("D-DIR", db=self.db, current_user=_usuario_admin())
        ))
        libro = openpyxl.load_workbook(io.BytesIO(datos))
        self.assertIn("Direcciones", libro.sheetnames)
        hoja = libro["Direcciones"]

        valores = [
            celda.value
            for fila in hoja.iter_rows()
            for celda in fila
            if celda.value is not None
        ]
        self.assertIn("DIRECCIONES DE LOS CLIENTES EN EL CAMIÓN", valores)
        self.assertIn("Dirección A", valores)
        self.assertIn("Dirección B", valores)

        codigos = [
            hoja.cell(row=fila, column=1).value
            for fila in range(8, hoja.max_row + 1)
        ]
        self.assertEqual(codigos.count("CLI-A"), 1)

    def test_cliente_sin_direccion_muestra_el_fallback(self):
        self.cliente_b.direccion = None
        self.db.commit()

        datos = asyncio.run(_respuesta_a_bytes(
            exportar_excel("D-DIR", db=self.db, current_user=_usuario_admin())
        ))
        hoja = openpyxl.load_workbook(io.BytesIO(datos))["Direcciones"]
        valores = [
            celda.value
            for fila in hoja.iter_rows()
            for celda in fila
            if celda.value is not None
        ]
        self.assertIn("Sin dirección registrada", valores)

    def test_despacho_vacio_muestra_mensaje(self):
        self.db.add(DespachoCamion(
            codigo_despacho="D-VACIO-DIR",
            estado="Confirmado",
            hora="10:00",
        ))
        self.db.commit()

        pdf = asyncio.run(_respuesta_a_bytes(
            exportar_pdf("D-VACIO-DIR", db=self.db, current_user=_usuario_admin())
        ))
        import pymupdf

        texto = pymupdf.open(stream=pdf, filetype="pdf")[-1].get_text()
        self.assertIn("Sin clientes en el camión.", texto)

        excel = asyncio.run(_respuesta_a_bytes(
            exportar_excel("D-VACIO-DIR", db=self.db, current_user=_usuario_admin())
        ))
        hoja = openpyxl.load_workbook(io.BytesIO(excel))["Direcciones"]
        valores = [
            celda.value
            for fila in hoja.iter_rows()
            for celda in fila
            if celda.value is not None
        ]
        self.assertIn("Sin clientes en el camión.", valores)

    def test_tenant_solo_ve_sus_direcciones(self):
        tenant = _usuario_tenant("CLI-A")

        pdf = asyncio.run(_respuesta_a_bytes(
            exportar_pdf("D-DIR", db=self.db, current_user=tenant)
        ))
        import pymupdf

        texto = pymupdf.open(stream=pdf, filetype="pdf")[-1].get_text()
        self.assertIn("Dirección A", texto)
        self.assertNotIn("Dirección B", texto)

        excel = asyncio.run(_respuesta_a_bytes(
            exportar_excel("D-DIR", db=self.db, current_user=tenant)
        ))
        hoja = openpyxl.load_workbook(io.BytesIO(excel))["Direcciones"]
        valores = [
            celda.value
            for fila in hoja.iter_rows()
            for celda in fila
            if celda.value is not None
        ]
        self.assertIn("Dirección A", valores)
        self.assertNotIn("Dirección B", valores)


if __name__ == "__main__":
    unittest.main()
