import asyncio
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException, UploadFile
from fastapi.testclient import TestClient

from app.database import get_db
from app.main import app
from app.models import (
    Cliente,
    Contenedor,
    DespachoCamion,
    DetalleDespacho,
    FacturaInventario,
    ItemFactura,
    Usuario,
)
from app.routes.clientes import ClienteCreateUpdate, actualizar_cliente
from app.routes.facturas import actualizar_factura
from app.security import create_access_token
from tests.helpers import cerrar_sesion, nueva_sesion

BASE_IMAGENES = Path("static/images")


class TestReubicacionFotosAlCambiarCliente(unittest.TestCase):
    """Al reasignar cliente o número de factura, sus fotos se mueven con ella."""

    def setUp(self):
        self.db = nueva_sesion()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.carpetas_prueba = ("TEST19645", "TEST91382", "TESTREN99", "TESTCLI88")
        for cod in self.carpetas_prueba:
            shutil.rmtree(BASE_IMAGENES / cod, ignore_errors=True)

        self.cli_origen = Cliente(codigo_cliente="TEST19645", nombre="Origen")
        self.cli_destino = Cliente(codigo_cliente="TEST91382", nombre="Destino")
        self.contenedor = Contenedor(numero_interno="C-REUB-1")
        self.db.add_all([self.cli_origen, self.cli_destino, self.contenedor])
        self.db.flush()

        self.user_destino = Usuario(
            username="tenant-dest",
            password_hash="x",
            rol="cliente",
            codigo_cliente_asignado="TEST91382",
            activo=True,
            permisos=json.dumps({
                "ver_foto_factura": True,
                "ver_foto_item": True,
                "ver_firmas": True,
            }),
        )
        self.user_origen = Usuario(
            username="tenant-orig",
            password_hash="x",
            rol="cliente",
            codigo_cliente_asignado="TEST19645",
            activo=True,
            permisos=json.dumps({
                "ver_foto_factura": True,
                "ver_foto_item": True,
                "ver_firmas": True,
            }),
        )
        self.db.add_all([self.user_destino, self.user_origen])
        self.db.flush()

        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)

    def tearDown(self):
        app.dependency_overrides.clear()
        self.client.close()
        cerrar_sesion(self.db)
        for cod in self.carpetas_prueba:
            shutil.rmtree(BASE_IMAGENES / cod, ignore_errors=True)
        self.tmpdir.cleanup()

    def _crear_archivo(self, ruta_rel: str, contenido: bytes = b"img") -> Path:
        ruta = Path(ruta_rel)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(contenido)
        return ruta

    def _crear_factura_con_fotos(self, numero: str = "6020"):
        ruta_fac = self._crear_archivo(
            f"static/images/TEST19645/{numero}/PDF_INV_{numero}_a1.jpg",
            b"foto-factura",
        )
        ruta_item = self._crear_archivo(
            f"static/images/TEST19645/{numero}/ITEM_{numero}_b2.jpeg",
            b"foto-item",
        )
        ruta_firma = self._crear_archivo(
            f"static/images/TEST19645/{numero}/firmas/FIRMA_CAMION_1_c3.jpg",
            b"foto-firma",
        )

        fac = FacturaInventario(
            cliente_id=self.cli_origen.id,
            contenedor_id=self.contenedor.id,
            numero_factura=numero,
            foto_factura_url=ruta_fac.as_posix(),
            foto_guia_firmada_url=ruta_firma.as_posix(),
        )
        self.db.add(fac)
        self.db.flush()

        item = ItemFactura(
            factura_id=fac.id,
            descripcion_original="Test",
            descripcion_traducida="Prueba",
            cantidad=1,
            foto_articulo_url=ruta_item.as_posix(),
        )
        desp = DespachoCamion(codigo_despacho=f"D-REUB-{numero}")
        self.db.add_all([item, desp])
        self.db.flush()

        det = DetalleDespacho(
            despacho_id=desp.id,
            factura_id=fac.id,
            cajas_enviadas=1,
            foto_firma_url=ruta_firma.as_posix(),
        )
        self.db.add(det)
        self.db.commit()
        return fac, item, det, ruta_fac, ruta_item, ruta_firma

    def test_reasignar_cliente_mueve_fotos_y_autoriza_en_archivos(self):
        fac, item, det, old_fac, old_item, old_firma = self._crear_factura_con_fotos("6020")

        asyncio.run(
            actualizar_factura(
                factura_id=fac.id,
                numero_factura=None,
                contenedor_numero=None,
                codigo_cliente="TEST91382",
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

        self.db.refresh(fac)
        self.db.refresh(item)
        self.db.refresh(det)

        self.assertEqual(fac.cliente_id, self.cli_destino.id)
        self.assertEqual(fac.foto_factura_url, "static/images/TEST91382/6020/PDF_INV_6020_a1.jpg")
        self.assertEqual(item.foto_articulo_url, "static/images/TEST91382/6020/ITEM_6020_b2.jpeg")
        self.assertEqual(fac.foto_guia_firmada_url, "static/images/TEST91382/6020/firmas/FIRMA_CAMION_1_c3.jpg")
        self.assertEqual(det.foto_firma_url, fac.foto_guia_firmada_url)

        self.assertFalse(old_fac.exists())
        self.assertFalse(old_item.exists())
        self.assertFalse(old_firma.exists())
        self.assertFalse((BASE_IMAGENES / "TEST19645" / "6020").exists())
        self.assertTrue(Path(fac.foto_factura_url).is_file())
        self.assertTrue(Path(item.foto_articulo_url).is_file())
        self.assertTrue(Path(det.foto_firma_url).is_file())

        tok_dest = create_access_token({"sub": "tenant-dest"})
        tok_orig = create_access_token({"sub": "tenant-orig"})

        for ruta, esperado in (
            (fac.foto_factura_url, b"foto-factura"),
            (item.foto_articulo_url, b"foto-item"),
            (det.foto_firma_url, b"foto-firma"),
        ):
            r_ok = self.client.get(f"/archivos/{ruta}", headers={"Authorization": f"Bearer {tok_dest}"})
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(r_ok.content, esperado)

            r_no = self.client.get(f"/archivos/{ruta}", headers={"Authorization": f"Bearer {tok_orig}"})
            self.assertEqual(r_no.status_code, 403)

    def test_reasignar_cliente_con_foto_nueva_la_guarda_en_cliente_nuevo(self):
        fac, _, _, _, _, _ = self._crear_factura_con_fotos("6021")
        upload = UploadFile(
            filename="nueva.jpg",
            file=io.BytesIO(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"),
        )

        asyncio.run(
            actualizar_factura(
                factura_id=fac.id,
                numero_factura=None,
                contenedor_numero=None,
                codigo_cliente="TEST91382",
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

        self.db.refresh(fac)
        self.assertTrue(fac.foto_factura_url.startswith("static/images/TEST91382/6021/INV_UPD_6021_"))
        self.assertTrue(Path(fac.foto_factura_url).is_file())

    def test_cambiar_numero_factura_mueve_fotos_a_nueva_carpeta(self):
        fac, item, _, old_fac, old_item, _ = self._crear_factura_con_fotos("6022")

        asyncio.run(
            actualizar_factura(
                factura_id=fac.id,
                numero_factura="6022B",
                contenedor_numero=None,
                codigo_cliente=None,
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

        self.db.refresh(fac)
        self.db.refresh(item)
        self.assertEqual(fac.foto_factura_url, "static/images/TEST19645/6022B/PDF_INV_6022_a1.jpg")
        self.assertEqual(item.foto_articulo_url, "static/images/TEST19645/6022B/ITEM_6022_b2.jpeg")
        self.assertFalse(old_fac.exists())
        self.assertFalse(old_item.exists())
        self.assertTrue(Path(fac.foto_factura_url).is_file())

    def test_conflicto_duplicado_no_mueve_archivos(self):
        fac1, _, _, ruta1, _, _ = self._crear_factura_con_fotos("6023")
        fac2 = FacturaInventario(
            cliente_id=self.cli_destino.id,
            contenedor_id=self.contenedor.id,
            numero_factura="6024",
        )
        self.db.add(fac2)
        self.db.commit()

        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(
                actualizar_factura(
                    factura_id=fac1.id,
                    numero_factura="6024",
                    contenedor_numero=None,
                    codigo_cliente="TEST91382",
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

        self.assertEqual(ctx.exception.status_code, 409)
        self.assertTrue(ruta1.is_file())
        self.db.refresh(fac1)
        self.assertEqual(fac1.foto_factura_url, ruta1.as_posix())

    def test_ignora_rutas_externas_o_fuera_de_static_images(self):
        externo = Path(self.tmpdir.name) / "secreto.jpg"
        externo.write_bytes(b"externo")
        fac = FacturaInventario(
            cliente_id=self.cli_origen.id,
            contenedor_id=self.contenedor.id,
            numero_factura="6025",
            foto_factura_url=str(externo),
            foto_guia_firmada_url="static/Facturas_Firmadas/TEST19645/firma.jpg",
        )
        self.db.add(fac)
        self.db.commit()

        asyncio.run(
            actualizar_factura(
                factura_id=fac.id,
                numero_factura=None,
                contenedor_numero=None,
                codigo_cliente="TEST91382",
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

        self.db.refresh(fac)
        self.assertTrue(externo.is_file())
        self.assertEqual(fac.foto_factura_url, str(externo))
        self.assertEqual(fac.foto_guia_firmada_url, "static/Facturas_Firmadas/TEST19645/firma.jpg")

    def test_actualizar_codigo_cliente_reubica_fotos_de_sus_facturas(self):
        fac, item, det, old_fac, old_item, old_firma = self._crear_factura_con_fotos("6026")

        actualizar_cliente(
            self.cli_origen.id,
            ClienteCreateUpdate(
                codigo_cliente="TESTCLI88",
                nombre=self.cli_origen.nombre,
                telefono=self.cli_origen.telefono,
            ),
            db=self.db,
        )

        self.db.refresh(fac)
        self.db.refresh(item)
        self.db.refresh(det)

        self.assertEqual(fac.foto_factura_url, "static/images/TESTCLI88/6026/PDF_INV_6026_a1.jpg")
        self.assertEqual(item.foto_articulo_url, "static/images/TESTCLI88/6026/ITEM_6026_b2.jpeg")
        self.assertEqual(det.foto_firma_url, "static/images/TESTCLI88/6026/firmas/FIRMA_CAMION_1_c3.jpg")
        self.assertFalse(old_fac.exists())
        self.assertFalse(old_item.exists())
        self.assertFalse(old_firma.exists())
        self.assertTrue(Path(fac.foto_factura_url).is_file())
        self.assertTrue(Path(item.foto_articulo_url).is_file())
        self.assertTrue(Path(det.foto_firma_url).is_file())


if __name__ == "__main__":
    unittest.main()
