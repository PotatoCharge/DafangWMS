"""Subida de firma desde el celular: estado expuesto y validaciones del archivo."""

import io
import os
import tempfile
import unittest

from fastapi import HTTPException
from starlette.datastructures import UploadFile

from app.models import DetalleDespacho, Usuario
from app.routes.despachos import (
    MAX_FIRMA_BYTES,
    obtener_detalle_despacho,
    subir_firma_guia,
)
from tests.helpers import cerrar_sesion, crear_despacho, crear_factura, nueva_sesion


def _usuario_visor():
    return Usuario(
        username="visor",
        password_hash="x",
        rol="visor",
        activo=True,
        permisos="{}",
    )


class TestDetalleFirma(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        self.factura, _, _ = crear_factura(self.db, "F1", esperada=10, recibida=10)
        self.despacho = crear_despacho(self.db, self.factura, cajas=10)
        self.db.commit()

    def tearDown(self):
        cerrar_sesion(self.db)

    def _detalle(self):
        return (
            self.db.query(DetalleDespacho)
            .filter(DetalleDespacho.despacho_id == self.despacho.id)
            .first()
        )

    def test_sin_firma(self):
        datos = obtener_detalle_despacho(
            self.despacho.codigo_despacho, db=self.db, current_user=_usuario_visor()
        )
        self.assertEqual(len(datos["detalles"]), 1)
        self.assertFalse(datos["detalles"][0]["tiene_firma"])
        self.assertIsNone(datos["detalles"][0]["foto_firma"])

    def test_tiene_firma_sin_revelar_la_ruta(self):
        detalle = self._detalle()
        detalle.foto_firma_url = "static/images/CLI-F1/F1/firmas/FIRMA.jpg"
        self.db.commit()

        datos = obtener_detalle_despacho(
            self.despacho.codigo_despacho, db=self.db, current_user=_usuario_visor()
        )
        self.assertTrue(datos["detalles"][0]["tiene_firma"])
        # Sin permiso ver_firmas no se expone la ruta del archivo.
        self.assertIsNone(datos["detalles"][0]["foto_firma"])


class TestSubidaFirma(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Trabajar en un directorio temporal evita escribir en static/images real.
        self.dir_temporal = tempfile.TemporaryDirectory()
        self.cwd_anterior = os.getcwd()
        os.chdir(self.dir_temporal.name)

        self.db = nueva_sesion()
        self.factura, _, _ = crear_factura(self.db, "F2", esperada=10, recibida=10)
        self.despacho = crear_despacho(self.db, self.factura, cajas=10)
        self.db.commit()
        self.detalle = (
            self.db.query(DetalleDespacho)
            .filter(DetalleDespacho.despacho_id == self.despacho.id)
            .first()
        )

    def tearDown(self):
        cerrar_sesion(self.db)
        os.chdir(self.cwd_anterior)
        self.dir_temporal.cleanup()

    async def test_rechaza_extension_no_permitida(self):
        archivo = UploadFile(file=io.BytesIO(b"x"), filename="firma.exe", size=1)
        with self.assertRaises(HTTPException) as contexto:
            await subir_firma_guia(self.detalle.id, archivo, self.db)
        self.assertEqual(contexto.exception.status_code, 415)

    async def test_rechaza_pdf(self):
        # La firma es siempre una foto: un PDF no es un formato válido.
        archivo = UploadFile(file=io.BytesIO(b"%PDF-1.4"), filename="firma.pdf", size=8)
        with self.assertRaises(HTTPException) as contexto:
            await subir_firma_guia(self.detalle.id, archivo, self.db)
        self.assertEqual(contexto.exception.status_code, 415)

    async def test_rechaza_archivo_demasiado_grande(self):
        archivo = UploadFile(
            file=io.BytesIO(b"xx"), filename="foto.jpg", size=MAX_FIRMA_BYTES + 1
        )
        with self.assertRaises(HTTPException) as contexto:
            await subir_firma_guia(self.detalle.id, archivo, self.db)
        self.assertEqual(contexto.exception.status_code, 413)

    async def test_rechaza_archivo_vacio(self):
        archivo = UploadFile(file=io.BytesIO(b""), filename="foto.jpg", size=0)
        with self.assertRaises(HTTPException) as contexto:
            await subir_firma_guia(self.detalle.id, archivo, self.db)
        self.assertEqual(contexto.exception.status_code, 400)

    async def test_guarda_firma_y_reemplaza_la_anterior(self):
        primera = UploadFile(file=io.BytesIO(b"\xff\xd8\xffprimera"), filename="foto.jpg", size=11)
        resultado = await subir_firma_guia(self.detalle.id, primera, self.db)
        ruta = resultado["ruta_foto"]
        self.assertTrue(ruta.startswith("static/images/"))
        self.assertTrue(os.path.isfile(ruta))

        self.db.refresh(self.detalle)
        self.assertEqual(self.detalle.foto_firma_url, ruta)
        self.db.refresh(self.factura)
        self.assertEqual(self.factura.foto_guia_firmada_url, ruta)

        segunda = UploadFile(file=io.BytesIO(b"\xff\xd8\xffsegunda"), filename="foto.jpg", size=11)
        resultado_nuevo = await subir_firma_guia(self.detalle.id, segunda, self.db)
        self.assertNotEqual(resultado_nuevo["ruta_foto"], ruta)
        self.assertFalse(os.path.exists(ruta))
        self.assertTrue(os.path.isfile(resultado_nuevo["ruta_foto"]))


if __name__ == "__main__":
    unittest.main()
