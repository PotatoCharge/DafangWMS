"""PDF del despacho: nombres chinos y reparto de las filas en la hoja."""

import asyncio
import unittest

from app.models import (
    Chofer,
    Cliente,
    Contenedor,
    DespachoCamion,
    DetalleDespacho,
    FacturaInventario,
    Usuario,
)
from app.routes.despachos import (
    PDF_ALTO_FILA_MAX,
    PDF_ALTO_FILA_MIN,
    _alto_fila_pdf,
    _buscar_fuente_cjk,
    _es_latin1,
    exportar_pdf,
)
from tests.helpers import cerrar_sesion, nueva_sesion

NOMBRE_CHINO = "深圳市飞力士进出口有限公司"


def _usuario_admin():
    return Usuario(
        username="admin",
        password_hash="x",
        rol="admin",
        activo=True,
        permisos="{}",
    )


class TestAltoFilaPdf(unittest.TestCase):
    def test_muchas_filas_usan_el_minimo(self):
        self.assertEqual(_alto_fila_pdf(120, 200), PDF_ALTO_FILA_MIN)

    def test_pocas_filas_usan_el_maximo(self):
        self.assertEqual(_alto_fila_pdf(120, 5), PDF_ALTO_FILA_MAX)

    def test_reparte_el_espacio_disponible(self):
        self.assertEqual(_alto_fila_pdf(120, 20), 6.0)

    def test_sin_filas_usa_el_maximo(self):
        self.assertEqual(_alto_fila_pdf(120, 0), PDF_ALTO_FILA_MAX)


class TestEsLatin1(unittest.TestCase):
    def test_texto_con_acentos(self):
        self.assertTrue(_es_latin1("Distribuidora El Sol, C.A."))

    def test_texto_chino(self):
        self.assertFalse(_es_latin1(NOMBRE_CHINO))


class TestPdfClienteChino(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        contenedor = Contenedor(numero_interno="CONT-CN", estado="Recibida")
        chofer = Chofer(nombre="José Pérez", cedula_placa="AB123CD")
        cliente = Cliente(codigo_cliente="28379", nombre=NOMBRE_CHINO)
        self.db.add_all([contenedor, chofer, cliente])
        self.db.flush()

        despacho = DespachoCamion(
            codigo_despacho="D-CN",
            estado="Confirmado",
            hora="14:00",
            chofer_id=chofer.id,
        )
        self.db.add(despacho)
        self.db.flush()

        factura = FacturaInventario(
            cliente_id=cliente.id,
            contenedor_id=contenedor.id,
            numero_factura="1001",
            cantidad_esperada=10,
            cantidad_recibida=10,
        )
        self.db.add(factura)
        self.db.flush()
        self.db.add(DetalleDespacho(
            despacho_id=despacho.id,
            factura_id=factura.id,
            cajas_enviadas=5,
        ))
        self.db.commit()

    def tearDown(self):
        cerrar_sesion(self.db)

    @unittest.skipIf(
        _buscar_fuente_cjk() is None,
        "El sistema no tiene instalada una fuente con ideogramas chinos (fonts-noto-cjk).",
    )
    def test_el_nombre_chino_se_imprime_en_el_pdf(self):
        import pymupdf

        respuesta = exportar_pdf("D-CN", db=self.db, current_user=_usuario_admin())

        async def _bytes(resp):
            partes = []
            async for trozo in resp.body_iterator:
                partes.append(trozo)
            return b"".join(partes)

        datos = asyncio.run(_bytes(respuesta))
        texto = pymupdf.open(stream=datos, filetype="pdf")[0].get_text()
        self.assertIn(NOMBRE_CHINO, texto)
        self.assertNotIn("???", texto)


if __name__ == "__main__":
    unittest.main()
