import asyncio
import io
import shutil
import unittest
from pathlib import Path

from fastapi import UploadFile

from app.models import (
    Cliente,
    Contenedor,
    FacturaInventario,
    FotoComprobanteHuerfana,
    ItemFactura,
)
from app.routes.contenedores import eliminar_contenedor
from app.routes.facturas import (
    actualizar_factura,
    actualizar_item,
    asignar_foto_huerfana,
    eliminar_factura,
    eliminar_foto_factura,
    eliminar_foto_item,
    eliminar_item,
)
from app.rutas_seguras import revertir_archivos_movidos
from tests.helpers import cerrar_sesion, nueva_sesion

BASE_IMAGENES = Path("static/images")
JPEG_MINIMO = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"


class TestFotosCompartidas(unittest.TestCase):
    """Protege archivos físicos compartidos al eliminar, reemplazar o reubicar."""

    def setUp(self):
        self.db = nueva_sesion()
        self.carpetas_prueba = ("TESTCOMP1", "TESTCOMP2", "_huerfanas/C-COMP-1")
        for rel in self.carpetas_prueba:
            shutil.rmtree(BASE_IMAGENES / rel, ignore_errors=True)

        self.cli1 = Cliente(codigo_cliente="TESTCOMP1", nombre="Cliente Compartido 1")
        self.cli2 = Cliente(codigo_cliente="TESTCOMP2", nombre="Cliente Compartido 2")
        self.cont1 = Contenedor(numero_interno="C-COMP-1")
        self.cont2 = Contenedor(numero_interno="C-COMP-2")
        self.db.add_all([self.cli1, self.cli2, self.cont1, self.cont2])
        self.db.flush()

    def tearDown(self):
        cerrar_sesion(self.db)
        for rel in self.carpetas_prueba:
            shutil.rmtree(BASE_IMAGENES / rel, ignore_errors=True)

    def _crear_archivo(self, ruta_rel: str, contenido: bytes = JPEG_MINIMO) -> Path:
        ruta = Path(ruta_rel)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(contenido)
        return ruta

    def _crear_par_facturas_compartidas(self, numero: str = "6026"):
        ruta_fac = self._crear_archivo(
            f"static/images/TESTCOMP1/{numero}/PDF_INV_{numero}_a1.jpg",
            b"fac-bytes",
        )
        ruta_item = self._crear_archivo(
            f"static/images/TESTCOMP1/{numero}/ITEM_{numero}_b2.jpeg",
            b"item-bytes",
        )

        fac1 = FacturaInventario(
            cliente_id=self.cli1.id,
            contenedor_id=self.cont1.id,
            numero_factura=numero,
            cantidad_esperada=5,
            foto_factura_url=ruta_fac.as_posix(),
        )
        fac2 = FacturaInventario(
            cliente_id=self.cli1.id,
            contenedor_id=self.cont2.id,
            numero_factura=numero,
            cantidad_esperada=5,
            foto_factura_url=ruta_fac.as_posix(),
        )
        self.db.add_all([fac1, fac2])
        self.db.flush()

        item1 = ItemFactura(
            factura_id=fac1.id,
            descripcion_original="Prod",
            descripcion_traducida="Producto",
            cantidad=5,
            foto_articulo_url=ruta_item.as_posix(),
        )
        item2 = ItemFactura(
            factura_id=fac2.id,
            descripcion_original="Prod",
            descripcion_traducida="Producto",
            cantidad=5,
            foto_articulo_url=ruta_item.as_posix(),
        )
        self.db.add_all([item1, item2])
        self.db.commit()
        return fac1, fac2, item1, item2, ruta_fac, ruta_item

    def test_eliminar_factura_conserva_fotos_compartidas_y_borra_al_eliminar_ultima(self):
        fac1, fac2, _, _, ruta_fac, ruta_item = self._crear_par_facturas_compartidas("6026")

        eliminar_factura(fac1.id, db=self.db)
        self.assertTrue(ruta_fac.is_file())
        self.assertTrue(ruta_item.is_file())

        eliminar_factura(fac2.id, db=self.db)
        self.assertFalse(ruta_fac.exists())
        self.assertFalse(ruta_item.exists())

    def test_eliminar_contenedor_conserva_fotos_compartidas(self):
        _, _, _, _, ruta_fac, ruta_item = self._crear_par_facturas_compartidas("6024")

        eliminar_contenedor(self.cont1.id, db=self.db)
        self.assertTrue(ruta_fac.is_file())
        self.assertTrue(ruta_item.is_file())

        eliminar_contenedor(self.cont2.id, db=self.db)
        self.assertFalse(ruta_fac.exists())
        self.assertFalse(ruta_item.exists())

    def test_eliminar_y_actualizar_item_conserva_foto_compartida(self):
        _, _, item1, item2, _, ruta_item = self._crear_par_facturas_compartidas("6025")

        # 1) Borrar solo el campo foto del primer ítem no borra el archivo en disco
        eliminar_foto_item(item1.id, db=self.db)
        self.db.refresh(item1)
        self.assertIsNone(item1.foto_articulo_url)
        self.assertTrue(ruta_item.is_file())

        # 2) Reasignar y actualizar el ítem 1 con una foto nueva tampoco borra la compartida
        item1.foto_articulo_url = ruta_item.as_posix()
        self.db.commit()
        upload = UploadFile(filename="nuevo.jpg", file=io.BytesIO(JPEG_MINIMO))
        asyncio.run(
            actualizar_item(
                item_id=item1.id,
                descripcion="Producto actualizado",
                cantidad=5,
                medidas="",
                cbm=0.0,
                peso_unitario=0.0,
                peso_total=0.0,
                foto=upload,
                db=self.db,
            )
        )
        self.db.refresh(item1)
        self.assertTrue(Path(item1.foto_articulo_url).is_file())
        self.assertTrue(ruta_item.is_file())

        # 3) Eliminar el ítem 1 tampoco borra la compartida que usa item2
        ruta_nueva = Path(item1.foto_articulo_url)
        eliminar_item(item1.id, db=self.db)
        self.assertFalse(ruta_nueva.exists())
        self.assertTrue(ruta_item.is_file())

        # 4) Al eliminar finalmente la foto del último ítem sí se borra el archivo
        eliminar_foto_item(item2.id, db=self.db)
        self.assertFalse(ruta_item.exists())

    def test_eliminar_y_actualizar_foto_factura_conserva_compartida(self):
        fac1, fac2, _, _, ruta_fac, _ = self._crear_par_facturas_compartidas("6027")

        # eliminar_foto_factura en fac1 preserva el archivo mientras fac2 lo use
        eliminar_foto_factura(fac1.id, db=self.db)
        self.db.refresh(fac1)
        self.assertIsNone(fac1.foto_factura_url)
        self.assertTrue(ruta_fac.is_file())

        # Reasignar foto compartida y subir una nueva en fac1 preserva el original de fac2
        fac1.foto_factura_url = ruta_fac.as_posix()
        self.db.commit()
        upload = UploadFile(filename="fac_nueva.jpg", file=io.BytesIO(JPEG_MINIMO))
        asyncio.run(
            actualizar_factura(
                factura_id=fac1.id,
                numero_factura=None,
                contenedor_numero=None,
                codigo_cliente=None,
                monto_mercancia=None,
                cbm_total=None,
                cantidad_esperada=None,
                cantidad_recibida=None,
                estado_llegada=None,
                notas_faltante=None,
                foto=upload,
                db=self.db,
            )
        )
        self.db.refresh(fac1)
        self.assertTrue(Path(fac1.foto_factura_url).is_file())
        self.assertTrue(ruta_fac.is_file())

        # Eliminar finalmente la foto en fac2 sí elimina el archivo en disco
        eliminar_foto_factura(fac2.id, db=self.db)
        self.assertFalse(ruta_fac.exists())

    def test_reubicar_factura_compartida_copia_en_vez_de_mover_y_rollback_preserva_original(self):
        fac1, fac2, item1, item2, ruta_fac, ruta_item = self._crear_par_facturas_compartidas("6028")

        asyncio.run(
            actualizar_factura(
                factura_id=fac1.id,
                numero_factura=None,
                contenedor_numero=None,
                codigo_cliente="TESTCOMP2",
                monto_mercancia=None,
                cbm_total=None,
                cantidad_esperada=None,
                cantidad_recibida=None,
                estado_llegada=None,
                notas_faltante=None,
                foto=None,
                db=self.db,
            )
        )

        self.db.refresh(fac1)
        self.db.refresh(item1)
        self.db.refresh(fac2)
        self.db.refresh(item2)

        # Copia creada en TESTCOMP2 y original conservado en TESTCOMP1 para fac2
        self.assertEqual(fac1.foto_factura_url, "static/images/TESTCOMP2/6028/PDF_INV_6028_a1.jpg")
        self.assertEqual(item1.foto_articulo_url, "static/images/TESTCOMP2/6028/ITEM_6028_b2.jpeg")
        self.assertTrue(Path(fac1.foto_factura_url).is_file())
        self.assertTrue(Path(item1.foto_articulo_url).is_file())
        self.assertTrue(ruta_fac.is_file())
        self.assertTrue(ruta_item.is_file())
        self.assertEqual(fac2.foto_factura_url, ruta_fac.as_posix())
        self.assertEqual(item2.foto_articulo_url, ruta_item.as_posix())

        # Revertir copias no elimina los archivos originales compartidos
        revertir_archivos_movidos([
            (ruta_fac, Path(fac1.foto_factura_url)),
            (ruta_item, Path(item1.foto_articulo_url)),
        ])
        self.assertFalse(Path(fac1.foto_factura_url).exists())
        self.assertFalse(Path(item1.foto_articulo_url).exists())
        self.assertTrue(ruta_fac.is_file())
        self.assertTrue(ruta_item.is_file())

    def test_asignar_huerfana_no_mueve_foto_previa_si_es_compartida(self):
        fac1, fac2, _, _, ruta_fac, _ = self._crear_par_facturas_compartidas("6029")
        ruta_huerfana = self._crear_archivo(
            "static/images/_huerfanas/C-COMP-1/HUERFANA_test1234.jpg",
            JPEG_MINIMO,
        )
        huerf = FotoComprobanteHuerfana(
            contenedor_id=self.cont1.id,
            ruta_foto=ruta_huerfana.as_posix(),
            numero_ocr="6029",
        )
        self.db.add(huerf)
        self.db.commit()

        res = asignar_foto_huerfana(fac1.id, huerf.id, db=self.db)

        self.db.refresh(fac1)
        self.db.refresh(fac2)
        self.assertFalse(res["foto_anterior_devuelta_a_huerfanas"])
        self.assertIsNone(res["ruta_foto_anterior"])
        self.assertTrue(ruta_fac.is_file())
        self.assertEqual(fac2.foto_factura_url, ruta_fac.as_posix())
        self.assertTrue(Path(fac1.foto_factura_url).is_file())
        self.assertEqual(
            self.db.query(FotoComprobanteHuerfana)
            .filter(FotoComprobanteHuerfana.contenedor_id == self.cont1.id)
            .count(),
            0,
        )


if __name__ == "__main__":
    unittest.main()
