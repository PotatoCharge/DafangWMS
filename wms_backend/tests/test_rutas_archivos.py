import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException

from app.models import (
    Contenedor,
    DespachoCamion,
    DetalleDespacho,
    FacturaInventario,
    FotoComprobanteHuerfana,
)
from app.routes.contenedores import eliminar_contenedor
from app.routes.despachos import eliminar_despacho_completo
from app.routes.facturas import (
    asignar_foto_huerfana,
    eliminar_factura,
    eliminar_huerfana,
)
from app.rutas_seguras import (
    RutaNoPermitida,
    ruta_bajo_prefijo,
    ruta_de_foto,
    ruta_de_huerfana,
    ruta_de_imagen,
)
from tests.helpers import cerrar_sesion, crear_despacho, crear_factura, nueva_sesion

BASE_IMAGENES = Path("static/images")


class TestRutasDeArchivosEnBaseDeDatos(unittest.TestCase):
    """C-04: las rutas guardadas en base no pueden mover/borrar fuera de base."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db = nueva_sesion()
        self.rutas_creadas = []
        self.externo = Path(self.tmpdir.name) / "privado" / "secreto.env"
        self.externo.parent.mkdir(parents=True, exist_ok=True)
        self.externo.write_bytes(b"SECRETO=no-debe-tocarse")

    def tearDown(self):
        cerrar_sesion(self.db)
        for ruta in self.rutas_creadas:
            try:
                ruta.unlink()
            except FileNotFoundError:
                pass
        carpetas = {ruta.parent for ruta in self.rutas_creadas}
        carpetas |= {carpeta.parent for carpeta in carpetas}
        for carpeta in sorted(carpetas, key=lambda p: len(p.parts), reverse=True):
            try:
                carpeta.rmdir()
            except OSError:
                pass
        self.tmpdir.cleanup()

    def _crear_archivo(self, ruta_relativa, contenido=b"imagen"):
        ruta = Path(ruta_relativa)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(contenido)
        self.rutas_creadas.append(ruta)
        return ruta

    def _huerfana(self, contenedor_id, ruta_foto):
        h = FotoComprobanteHuerfana(
            contenedor_id=contenedor_id,
            ruta_foto=str(ruta_foto),
        )
        self.db.add(h)
        self.db.commit()
        return h

    def test_asignar_huerfana_externa_no_mueve_ni_borra(self):
        factura, contenedor, _ = crear_factura(self.db, "A1")
        h = self._huerfana(contenedor.id, self.externo)

        with self.assertRaises(HTTPException) as ctx:
            asignar_foto_huerfana(factura.id, h.id, self.db)

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertTrue(self.externo.is_file())
        self.db.refresh(factura)
        self.assertIsNone(factura.foto_factura_url)
        self.assertIsNotNone(
            self.db.query(FotoComprobanteHuerfana).filter_by(id=h.id).first()
        )

    def test_asignar_huerfana_con_nombre_no_generado_se_rechaza(self):
        factura, contenedor, _ = crear_factura(self.db, "A2")
        origen = self._crear_archivo(
            "static/images/_huerfanas/CTEST/.env",
            b"SECRETO=no-debe-salir",
        )
        h = self._huerfana(contenedor.id, origen)

        with self.assertRaises(HTTPException) as ctx:
            asignar_foto_huerfana(factura.id, h.id, self.db)

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertTrue(origen.is_file())
        self.db.refresh(factura)
        self.assertIsNone(factura.foto_factura_url)

    def test_asignar_huerfana_valida_la_mueve(self):
        factura, contenedor, cliente = crear_factura(self.db, "F-04")
        origen = self._crear_archivo(
            "static/images/_huerfanas/CTEST/HUERFANA_1_abcd.jpg",
            b"foto-valida",
        )
        h = self._huerfana(contenedor.id, origen)

        resultado = asignar_foto_huerfana(factura.id, h.id, self.db)
        destino = Path(resultado["url"])
        self.rutas_creadas.append(destino)

        self.assertTrue(destino.is_file())
        self.assertEqual(destino.read_bytes(), b"foto-valida")
        self.assertEqual(destino.parent, BASE_IMAGENES / cliente.codigo_cliente / "F-04")
        self.assertTrue(destino.name.startswith("INV_F-04_"))
        self.assertEqual(destino.suffix, ".jpg")
        self.assertFalse(origen.exists())
        self.db.refresh(factura)
        self.assertEqual(factura.foto_factura_url, resultado["url"])
        self.assertIsNone(
            self.db.query(FotoComprobanteHuerfana).filter_by(id=h.id).first()
        )

    def test_asignar_huerfana_con_swap_devuelve_la_anterior(self):
        factura, contenedor, cliente = crear_factura(self.db, "S1")
        previa = self._crear_archivo(
            f"static/images/{cliente.codigo_cliente}/S1/INV_previa.jpg",
            b"foto-previa",
        )
        factura.foto_factura_url = previa.as_posix()
        self.db.commit()
        origen = self._crear_archivo(
            "static/images/_huerfanas/CTEST/HUERFANA_2_efgh.jpg",
            b"foto-nueva",
        )
        h = self._huerfana(contenedor.id, origen)

        resultado = asignar_foto_huerfana(factura.id, h.id, self.db)
        destino = Path(resultado["url"])
        self.rutas_creadas.append(destino)
        ruta_previa = resultado["ruta_foto_anterior"]
        if ruta_previa:
            self.rutas_creadas.append(Path(ruta_previa))

        self.assertTrue(resultado["foto_anterior_devuelta_a_huerfanas"])
        self.assertTrue(destino.is_file())
        self.assertTrue(destino.name.startswith("INV_S1_"))
        self.assertFalse(previa.exists())
        self.assertIsNotNone(ruta_previa)
        self.assertTrue(Path(ruta_previa).is_file())
        self.assertTrue(Path(ruta_previa).name.startswith("HUERFANA_SWAP_"))
        h_devuelta = self.db.query(FotoComprobanteHuerfana).filter_by(ruta_foto=ruta_previa).first()
        self.assertIsNotNone(h_devuelta)

        # La foto devuelta por swap debe poder reasignarse inmediatamente a otra factura
        factura2 = FacturaInventario(
            cliente_id=cliente.id,
            contenedor_id=contenedor.id,
            numero_factura="S2",
            cantidad_esperada=5,
            cantidad_recibida=0,
        )
        self.db.add(factura2)
        self.db.flush()
        res2 = asignar_foto_huerfana(factura2.id, h_devuelta.id, self.db)
        destino2 = Path(res2["url"])
        self.rutas_creadas.append(destino2)
        self.assertTrue(destino2.is_file())
        self.assertEqual(destino2.read_bytes(), b"foto-previa")
        self.assertTrue(destino2.name.startswith("INV_S2_"))

    def test_asignar_huerfana_pdf_inv_previo_de_swap_la_renombra(self):
        factura, contenedor, cliente = crear_factura(self.db, "5859")
        origen = self._crear_archivo(
            "static/images/_huerfanas/275/PDF_INV_5985_04104fe469cb.jpg",
            b"foto-pdf-swappeada",
        )
        h = self._huerfana(contenedor.id, origen)

        resultado = asignar_foto_huerfana(factura.id, h.id, self.db)
        destino = Path(resultado["url"])
        self.rutas_creadas.append(destino)

        self.assertTrue(destino.is_file())
        self.assertEqual(destino.read_bytes(), b"foto-pdf-swappeada")
        self.assertEqual(destino.parent, BASE_IMAGENES / cliente.codigo_cliente / "5859")
        self.assertTrue(destino.name.startswith("INV_5859_"))
        self.assertFalse(origen.exists())
        self.db.refresh(factura)
        self.assertEqual(factura.foto_factura_url, resultado["url"])
        self.assertIsNone(
            self.db.query(FotoComprobanteHuerfana).filter_by(id=h.id).first()
        )

    def test_eliminar_factura_no_borra_archivo_externo(self):
        factura, _, _ = crear_factura(self.db, "A3")
        factura.foto_factura_url = str(self.externo)
        self.db.commit()

        eliminar_factura(factura.id, self.db)

        self.assertTrue(self.externo.is_file())
        self.assertIsNone(
            self.db.query(FacturaInventario).filter_by(id=factura.id).first()
        )

    def test_eliminar_factura_borra_su_foto_valida(self):
        factura, _, cliente = crear_factura(self.db, "V1")
        foto = self._crear_archivo(
            f"static/images/{cliente.codigo_cliente}/V1/INV_valida.jpg",
            b"foto-valida",
        )
        factura.foto_factura_url = foto.as_posix()
        self.db.commit()

        eliminar_factura(factura.id, self.db)

        self.assertFalse(foto.exists())

    def test_eliminar_huerfana_borra_archivo_valido(self):
        _, contenedor, _ = crear_factura(self.db, "V2")
        foto = self._crear_archivo(
            "static/images/_huerfanas/CTEST/HUERFANA_3_ijkl.jpg",
            b"huerfana-valida",
        )
        h = self._huerfana(contenedor.id, foto)

        eliminar_huerfana(h.id, self.db)

        self.assertFalse(foto.exists())

    def test_eliminar_huerfana_no_borra_archivo_externo(self):
        _, contenedor, _ = crear_factura(self.db, "A4")
        h = self._huerfana(contenedor.id, self.externo)

        eliminar_huerfana(h.id, self.db)

        self.assertTrue(self.externo.is_file())
        self.assertIsNone(
            self.db.query(FotoComprobanteHuerfana).filter_by(id=h.id).first()
        )

    def test_eliminar_contenedor_no_borra_archivos_externos(self):
        factura, contenedor, _ = crear_factura(self.db, "A5")
        externo2 = Path(self.tmpdir.name) / "privado" / "firma.jpg"
        externo2.write_bytes(b"firma-externa")
        factura.foto_factura_url = str(self.externo)
        h = self._huerfana(contenedor.id, externo2)
        self.db.commit()

        eliminar_contenedor(contenedor.id, self.db)

        self.assertTrue(self.externo.is_file())
        self.assertTrue(externo2.is_file())
        self.assertIsNone(
            self.db.query(Contenedor).filter_by(id=contenedor.id).first()
        )
        self.assertIsNone(
            self.db.query(FotoComprobanteHuerfana).filter_by(id=h.id).first()
        )

    def test_eliminar_despacho_no_borra_firma_externa(self):
        factura, _, _ = crear_factura(self.db, "A6")
        despacho = crear_despacho(self.db, factura, cajas=1)
        detalle = self.db.query(DetalleDespacho).filter_by(despacho_id=despacho.id).first()
        detalle.foto_firma_url = str(self.externo)
        self.db.commit()
        codigo = despacho.codigo_despacho

        eliminar_despacho_completo(codigo, self.db)

        self.assertTrue(self.externo.is_file())
        self.assertIsNone(
            self.db.query(DespachoCamion).filter_by(codigo_despacho=codigo).first()
        )

    def test_helper_prefijo_rechaza_absolutas_y_traversal(self):
        for valor in (
            "/etc/passwd",
            "static/images/../.env",
            "static/images/_huerfanas/../../.env",
            "static/images/cliente/../../.env",
        ):
            with self.subTest(valor=valor):
                with self.assertRaises(RutaNoPermitida):
                    ruta_bajo_prefijo("static/images", valor, "static/images")

    def test_helpers_de_raices(self):
        self.assertIsNotNone(ruta_de_imagen("static/images/C1/F1/INV_x.jpg"))
        self.assertIsNotNone(ruta_de_huerfana("static/images/_huerfanas/C1/HUERFANA_1.jpg"))
        self.assertIsNotNone(ruta_de_foto("static/images/C1/F1/FIRMA_x.jpg"))
        with self.assertRaises(RutaNoPermitida):
            ruta_de_huerfana("static/images/C1/F1/INV_x.jpg")
        with self.assertRaises(RutaNoPermitida):
            ruta_de_imagen("static/Facturas_Firmadas/C1/firma.jpg")


if __name__ == "__main__":
    unittest.main()
