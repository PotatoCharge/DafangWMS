import asyncio
import io
import json
import unittest
import zipfile

from fastapi import HTTPException

from app.models import FacturaInventario, PaqueteImportado
from app.routes.importacion import upload_paquete_preprocesado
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


if __name__ == "__main__":
    unittest.main()
