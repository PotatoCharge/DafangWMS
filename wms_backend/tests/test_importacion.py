import asyncio
import copy
import io
import json
import os
import shutil
import unittest
import zipfile

from fastapi import HTTPException

from app.models import FacturaInventario, FotoComprobanteHuerfana, PaqueteImportado
from app.routes.importacion import (
    MAX_ZIP_BYTES,
    MAX_ZIP_UNCOMPRESSED_BYTES,
    _validar_limites_zip,
    upload_paquete_preprocesado,
)
from tests.helpers import cerrar_sesion, nueva_sesion


class FakeUpload:
    def __init__(self, data, filename="paquete.zip"):
        self._data = data
        self.filename = filename

    async def read(self):
        return self._data


def build_zip(manifest, extra=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("manifest.json", json.dumps(manifest))
        for name, content in (extra or {}).items():
            z.writestr(name, content)
    return buffer.getvalue()


class TestImportacionPaquete(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        self.manifest = {
            "import_hash": "test-hash-1",
            "contenedor": {"numero_interno": "C1", "serial": "S1"},
            "facturas": [{
                "numero_factura": "F1",
                "cliente": {"codigo": "CLI1", "nombre": "Cliente 1", "telefono": "000"},
                "monto_mercancia": 10.0,
                "cbm_total": 1.0,
                "cantidad_esperada": 1,
                "items": [],
            }],
            "huerfanas": [],
            "stats": {},
        }

    def tearDown(self):
        cerrar_sesion(self.db)

    def test_import_paquete_idempotente(self):
        data = build_zip(self.manifest)

        primero = asyncio.run(upload_paquete_preprocesado(FakeUpload(data), self.db))
        segundo = asyncio.run(upload_paquete_preprocesado(FakeUpload(data), self.db))

        self.assertEqual(primero["facturas_procesadas"], 1)
        self.assertEqual(primero["numero_interno"], "C1")
        self.assertEqual(segundo["numero_interno"], "C1")
        self.assertEqual(segundo["duplicados_saltados"], 1)
        self.assertEqual(self.db.query(FacturaInventario).count(), 1)
        self.assertEqual(self.db.query(PaqueteImportado).count(), 1)

    def test_path_traversal_zip(self):
        data = build_zip(self.manifest, {"static/images/../../evil.txt": b"x"})
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(upload_paquete_preprocesado(FakeUpload(data), self.db))
        self.assertEqual(ctx.exception.status_code, 400)

    def _importar(self, manifest, extra=None):
        return asyncio.run(
            upload_paquete_preprocesado(FakeUpload(build_zip(manifest, extra)), self.db)
        )

    def test_manifest_huerfana_absoluta_rechazada(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["huerfanas"] = [{"ruta_foto": "/etc/passwd", "fila_excel": 1}]

        with self.assertRaises(HTTPException) as ctx:
            self._importar(manifest)

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(self.db.query(FacturaInventario).count(), 0)
        self.assertEqual(self.db.query(FotoComprobanteHuerfana).count(), 0)

    def test_manifest_huerfana_traversal_rechazada(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["huerfanas"] = [{
            "ruta_foto": "static/images/_huerfanas/../../.env",
            "fila_excel": 1,
        }]

        with self.assertRaises(HTTPException) as ctx:
            self._importar(manifest)

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(self.db.query(FacturaInventario).count(), 0)

    def test_manifest_huerfana_nombre_no_generado_rechazado(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["huerfanas"] = [{
            "ruta_foto": "static/images/_huerfanas/C1/.env",
            "fila_excel": 1,
        }]

        with self.assertRaises(HTTPException) as ctx:
            self._importar(manifest)

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(self.db.query(FotoComprobanteHuerfana).count(), 0)

    def test_manifest_foto_factura_absoluta_rechazada(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["facturas"][0]["foto_factura_url"] = "/etc/passwd"

        with self.assertRaises(HTTPException) as ctx:
            self._importar(manifest)

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(self.db.query(FacturaInventario).count(), 0)

    def test_manifest_foto_item_traversal_rechazada(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["facturas"][0]["items"] = [{
            "descripcion_original": "X",
            "cantidad": 1,
            "foto_articulo_url": "../../.env",
        }]

        with self.assertRaises(HTTPException) as ctx:
            self._importar(manifest)

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(self.db.query(FacturaInventario).count(), 0)

    def test_manifest_valido_con_huerfana_se_importa(self):
        manifest = copy.deepcopy(self.manifest)
        ruta = "static/images/_huerfanas/C04TEST/HUERFANA_1_abcd.jpg"
        manifest["huerfanas"] = [{
            "ruta_foto": ruta,
            "numero_ocr": "1",
            "fila_excel": 1,
        }]
        self.addCleanup(shutil.rmtree, "static/images/_huerfanas/C04TEST", True)
        self.addCleanup(
            lambda: os.rmdir("static/images/_huerfanas")
            if os.path.isdir("static/images/_huerfanas")
            and not os.listdir("static/images/_huerfanas")
            else None
        )

        resultado = self._importar(manifest, {ruta: b"\xff\xd8\xff\xe0imagen-valida"})

        self.assertEqual(resultado["facturas_procesadas"], 1)
        self.assertTrue(os.path.isfile(ruta))
        self.assertEqual(self.db.query(FotoComprobanteHuerfana).count(), 1)

    def test_manifest_valido_con_fotos_de_factura_e_item(self):
        manifest = copy.deepcopy(self.manifest)
        foto_factura = "static/images/CLI1/F1/INV_F1_abcd.jpg"
        foto_item = "static/images/CLI1/F1/ITEM_F1_abcd.jpg"
        manifest["facturas"][0]["foto_factura_url"] = foto_factura
        manifest["facturas"][0]["items"] = [{
            "descripcion_original": "Caja",
            "cantidad": 1,
            "foto_articulo_url": foto_item,
        }]
        self.addCleanup(shutil.rmtree, "static/images/CLI1", True)

        resultado = self._importar(manifest, {
            foto_factura: b"\xff\xd8\xff\xe0foto-factura",
            foto_item: b"\xff\xd8\xff\xe0foto-item",
        })

        self.assertEqual(resultado["facturas_procesadas"], 1)
        self.assertTrue(os.path.isfile(foto_factura))
        self.assertTrue(os.path.isfile(foto_item))
        factura = self.db.query(FacturaInventario).first()
        self.assertEqual(factura.foto_factura_url, foto_factura)
        self.assertEqual(factura.items[0].foto_articulo_url, foto_item)

    def test_limites_zip_500mb_y_1500mb_proporcionales(self):
        self.assertEqual(MAX_ZIP_BYTES, 500 * 1024 * 1024)
        self.assertEqual(MAX_ZIP_UNCOMPRESSED_BYTES, 1500 * 1024 * 1024)

        class FakeZipInfo:
            def __init__(self, filename, file_size, compress_size):
                self.filename = filename
                self.file_size = file_size
                self.compress_size = compress_size

            def is_dir(self):
                return False

        class FakeZip:
            def __init__(self, infos):
                self._infos = infos

            def infolist(self):
                return self._infos

        # 100 entradas de 10 MB descomprimidos (1000 MB total) deben aceptarse (< 1500 MB)
        infos_ok = [
            FakeZipInfo(f"static/images/CLI1/F1/INV_{i}.jpg", 10 * 1024 * 1024, 5 * 1024 * 1024)
            for i in range(100)
        ]
        mapa = _validar_limites_zip(FakeZip(infos_ok))
        self.assertEqual(len(mapa), 100)

        # 151 entradas de 10 MB (1510 MB total) deben rechazarse con HTTP 413 (> 1500 MB)
        infos_exceso = [
            FakeZipInfo(f"static/images/CLI1/F1/INV_{i}.jpg", 10 * 1024 * 1024, 5 * 1024 * 1024)
            for i in range(151)
        ]
        with self.assertRaises(HTTPException) as ctx:
            _validar_limites_zip(FakeZip(infos_exceso))
        self.assertEqual(ctx.exception.status_code, 413)


if __name__ == "__main__":
    unittest.main()
