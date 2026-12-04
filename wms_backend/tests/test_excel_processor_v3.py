import io
import json
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import openpyxl
from PIL import Image

WMS_BACKEND_DIR = Path(__file__).resolve().parents[1]
PROCESADOR_DIR = WMS_BACKEND_DIR / "procesadorlocal"
for p in (str(WMS_BACKEND_DIR), str(PROCESADOR_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import excel_processor_local_v3 as v3
from app import rutas_seguras


def _img_bytes(fmt: str = "PNG", size=(40, 20), color=(200, 40, 40), mode="RGB") -> bytes:
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, format=fmt)
    return buf.getvalue()


def _construir_xlsx_sintetico(
    *,
    hojas: dict[str, list[list]],
    archivos_extra: dict[str, bytes] | None = None,
) -> bytes:
    wb = openpyxl.Workbook()
    primer_nombre, primeras_filas = next(iter(hojas.items()))
    ws = wb.active
    ws.title = primer_nombre
    for row in primeras_filas:
        ws.append(row)
    for nombre, filas in list(hojas.items())[1:]:
        ws_extra = wb.create_sheet(title=nombre)
        for row in filas:
            ws_extra.append(row)

    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    raw = buf.getvalue()
    if not archivos_extra:
        return raw

    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw), "r") as zin, zipfile.ZipFile(out, "w") as zout:
        reemplazados = set(archivos_extra.keys())
        for item in zin.infolist():
            if item.filename not in reemplazados:
                zout.writestr(item, zin.read(item.filename))
        for nombre_arc, contenido in archivos_extra.items():
            zout.writestr(nombre_arc, contenido)
    return out.getvalue()


class TestExcelProcessorLocalV3(unittest.TestCase):
    def test_01_dedup_aislado_por_cliente_y_rol_compatible_con_backend(self):
        img = _img_bytes("JPEG")
        xlsx_min = _construir_xlsx_sintetico(hojas={"Hoja1": [["A"]]})
        packer = v3.LocalImagePacker(xlsx_min)

        r_cli_a = packer.guardar_bytes(img, "ITEM_1001", "CLI_A", "1001", ".jpg")
        r_cli_b = packer.guardar_bytes(img, "ITEM_1001", "CLI_B", "1001", ".jpg")
        r_inv_a = packer.guardar_bytes(img, "INV_1001", "CLI_A", "1001", ".jpg")
        r_huerf = packer.guardar_bytes(img, "HUERFANA_1", "_huerfanas", "CONT99", ".jpg", es_huerfana=True)
        r_inv_dup = packer.guardar_bytes(img, "INV_1001", "CLI_A", "1001", ".jpg")

        self.assertIsNotNone(r_cli_a)
        self.assertIsNotNone(r_cli_b)
        self.assertIsNotNone(r_inv_a)
        self.assertIsNotNone(r_huerf)
        self.assertEqual(r_inv_a, r_inv_dup)
        self.assertEqual(len({r_cli_a, r_cli_b, r_inv_a, r_huerf}), 4)
        self.assertTrue(r_cli_a.startswith("static/images/CLI_A/1001/ITEM_1001_"))
        self.assertTrue(r_cli_b.startswith("static/images/CLI_B/1001/ITEM_1001_"))
        self.assertTrue(r_inv_a.startswith("static/images/CLI_A/1001/INV_1001_"))
        self.assertTrue(r_huerf.startswith("static/images/_huerfanas/CONT99/HUERFANA_1_"))

        # Verificar contra validadores de rutas y magic bytes del backend
        for ruta_rel, payload in packer.archivos_zip.items():
            ext = Path(ruta_rel).suffix.lower()
            self.assertTrue(rutas_seguras.validar_bytes_imagen(payload, ext))
            rutas_seguras.ruta_bajo_prefijo(Path("static", "images"), ruta_rel, "static/images")

        # Si importacion está disponible (con dependencias backend), validar manifiesto completo
        try:
            from app.routes import importacion
        except ImportError:
            importacion = None
        if importacion is not None:
            manifest = {
                "facturas": [
                    {
                        "foto_factura_url": r_inv_a,
                        "items": [{"foto_articulo_url": r_cli_a}],
                    },
                    {
                        "foto_factura_url": None,
                        "items": [{"foto_articulo_url": r_cli_b}],
                    },
                ],
                "huerfanas": [{"ruta_foto": r_huerf}],
            }
            rutas = importacion._validar_rutas_manifest(manifest, set(packer.archivos_zip.keys()))
            self.assertEqual(len(rutas), 4)

    def test_02_conversion_formatos_y_descarte_corruptos(self):
        xlsx_min = _construir_xlsx_sintetico(hojas={"Hoja1": [["A"]]})
        packer = v3.LocalImagePacker(xlsx_min)

        bmp_bytes = _img_bytes("BMP")
        gif_bytes = _img_bytes("GIF", mode="RGB")
        png_bytes = _img_bytes("PNG", mode="RGBA", color=(10, 20, 30, 180))

        r_bmp = packer.guardar_bytes(bmp_bytes, "INV_1", "CLI1", "1", ".bmp")
        r_gif = packer.guardar_bytes(gif_bytes, "INV_2", "CLI1", "2", ".gif")
        # Extensión declarada .jpg pero contenido PNG real -> corrige a .png
        r_png_mal_ext = packer.guardar_bytes(png_bytes, "INV_3", "CLI1", "3", ".jpg")
        # EMF o bytes corruptos -> descartados limpiamente sin lanzar excepción
        r_emf = packer.guardar_bytes(b"\x01\x00\x00\x00EMF_FAKE_BYTES", "INV_4", "CLI1", "4", ".emf")

        self.assertTrue(r_bmp.endswith(".jpg"))
        self.assertTrue(r_gif.endswith(".jpg"))
        self.assertTrue(r_png_mal_ext.endswith(".png"))
        self.assertIsNone(r_emf)
        for ruta_rel in (r_bmp, r_gif, r_png_mal_ext):
            ext = Path(ruta_rel).suffix.lower()
            self.assertTrue(rutas_seguras.validar_bytes_imagen(packer.archivos_zip[ruta_rel], ext))

    def test_03_sanitize_folder_name_unicode_y_reservadas(self):
        self.assertEqual(v3.sanitize_folder_name("JOSÉ_1", "cliente"), "JOSÉ_1")
        self.assertEqual(v3.sanitize_folder_name("张伟", "cliente"), "张伟")
        self.assertEqual(
            v3.sanitize_folder_name("JOSÉ", "cliente"),
            rutas_seguras.sanitizar_carpeta_ruta("JOSÉ", "cliente"),
        )
        # Bloqueo de carpetas reservadas
        self.assertEqual(v3.sanitize_folder_name("firmas", "cliente"), "cliente")
        self.assertEqual(v3.sanitize_folder_name("_huerfanas", "cliente"), "cliente")
        self.assertEqual(v3.sanitize_folder_name("..", "cliente"), "cliente")

        # Si cliente se llama _huerfanas pero prefijo es INV_, guardar_bytes NO escribe en _huerfanas
        xlsx_min = _construir_xlsx_sintetico(hojas={"Hoja1": [["A"]]})
        packer = v3.LocalImagePacker(xlsx_min)
        ruta = packer.guardar_bytes(_img_bytes("JPEG"), "INV_100", "_huerfanas", "firmas", ".jpg")
        self.assertTrue(ruta.startswith("static/images/cliente/factura/INV_100_"))

    def test_04_env_example_sin_api_key_real(self):
        env_example = (PROCESADOR_DIR / ".env.example").read_text(encoding="utf-8")
        self.assertIn("DEEPSEEK_API_KEY=", env_example)
        self.assertIn("WMS_SERVER_URL=", env_example)
        self.assertNotIn("sk-a934826957b84a9abbce1eb4fa432c2d", env_example)

    def test_05_07_09_ocr_pdf_sin_corte_prematuro_sin_rotar_ruido_y_10_digitos(self):
        img_pdf = _img_bytes("JPEG", size=(800, 1000))

        # Orientación 1 (90°) tiene cliente "NO.63218" con >20 pts; orientación 2 (270°) tiene factura real 1234567890 (10 dígitos)
        def fake_tesseract(pil_img, config="", timeout=2):
            w, h = pil_img.size
            # Imagen vertical (800x1000) -> _orden_orientaciones_pdf prueba primero [90, 270, 0, 180]
            # En 90° o 270° el recorte del encabezado es ancho (aprox 950 x 356..482)
            # Diferenciamos llamadas mediante un contador por secuencia de llamadas
            fake_tesseract.calls += 1
            if fake_tesseract.calls <= 5:
                return "NO.63218\nNo. 63218"
            return "No. 1234567890"

        fake_tesseract.calls = 0

        class FakePyTesseract:
            image_to_string = staticmethod(fake_tesseract)

        with patch.object(v3, "_OCR_AVAILABLE", True), patch.object(v3, "pytesseract", FakePyTesseract):
            num_final, num_crudo, metodo, ang = v3.leer_numero_ocr_pdf_con_angulo(
                img_pdf, cierres_esperados=["1234567890"]
            )
        self.assertEqual(num_final, "1234567890")
        self.assertEqual(num_crudo, "1234567890")
        self.assertIn("EXACTO", metodo)
        self.assertEqual(ang, 270)

        # Cuando solo hay números sueltos sin coincidencia ni No., no debe rotar huérfanas (ang == 0)
        def fake_ruido(_pil_img, config="", timeout=2):
            return "998877"

        class FakePyTesseractRuido:
            image_to_string = staticmethod(fake_ruido)

        with patch.object(v3, "_OCR_AVAILABLE", True), patch.object(v3, "pytesseract", FakePyTesseractRuido):
            nf, nc, met, ang_r = v3.leer_numero_ocr_pdf_con_angulo(img_pdf, cierres_esperados=["111222"])
        self.assertIsNone(nf)
        self.assertEqual(nc, "998877")
        self.assertEqual(met, "SIN_COINCIDENCIA")
        self.assertEqual(ang_r, 0)

    def test_06_ocr_excel_propaga_angulo_no_secuestra_voto_suelto_y_levenshtein_estricto(self):
        img = _img_bytes("JPEG", size=(300, 400))

        # El motor 0° lee un voto suelto (1 sola vez) que coincide por azar con otra factura "9999"
        # mientras el respaldo multi-orientación halla exactamente "12345" rotado 90°
        with (
            patch.object(v3, "_OCR_AVAILABLE", True),
            patch.object(v3, "_obtener_texto_ocr", return_value=["9999"]),
            patch.object(v3, "leer_numero_ocr_pdf_con_angulo", return_value=("12345", "12345", "EXACTO (Rotada 90°)", 90)),
        ):
            nf, nc, met, ang = v3.leer_numero_ocr_detallado_con_angulo(img, cierres_esperados=["9999", "12345"])
        self.assertEqual((nf, nc, ang), ("12345", "12345", 90))
        self.assertIn("EXACTO", met)

        # Levenshtein 0° no debe corregir tokens sin prefijo No. ni longitudes distintas
        with (
            patch.object(v3, "_OCR_AVAILABLE", True),
            patch.object(v3, "_obtener_texto_ocr", return_value=["1234", "1234"]),
            patch.object(v3, "leer_numero_ocr_pdf_con_angulo", return_value=(None, "1234", "SIN_COINCIDENCIA", 0)),
        ):
            nf2, _nc2, met2, ang2 = v3.leer_numero_ocr_detallado_con_angulo(img, cierres_esperados=["12345", "1239"])
        self.assertIsNone(nf2)
        self.assertEqual(met2, "SIN_COINCIDENCIA")
        self.assertEqual(ang2, 0)

        # Empaquetar imagen con rotar_angulo=90 endereza dimensiones 80x40 -> 40x80
        xlsx_min = _construir_xlsx_sintetico(hojas={"Hoja1": [["A"]]})
        packer = v3.LocalImagePacker(xlsx_min)
        ruta_rot = packer.guardar_bytes(_img_bytes("JPEG", size=(80, 40)), "INV_123", "CLI1", "123", ".jpg", rotar_angulo=90)
        im_out = Image.open(io.BytesIO(packer.archivos_zip[ruta_rot]))
        self.assertEqual(im_out.size, (40, 80))

    def test_08_determinismo_excel_ocr(self):
        xlsx_min = _construir_xlsx_sintetico(hojas={"Hoja1": [["A"]]})
        packer = v3.LocalImagePacker(xlsx_min)

        fotos = [(10, "xl/media/image2.jpg"), (2, "xl/media/image1.jpg")]
        cierres = [(5, "5555")]

        # Simulamos que fila 10 tarda menos que fila 2 -> aún así fila 2 debe ganar de forma determinista
        def fake_proc(_fb, media, frow, _esp):
            if frow == 2:
                import time
                time.sleep(0.03)
            return media, frow, "5555", "5555", "EXACTO (Rotada 180°)", 180

        logs_excel = []
        with patch.object(v3, "_procesar_una_foto", side_effect=fake_proc):
            asignadas, huerfanas = v3.asociar_fotos_facturas_por_ocr(
                cierres, fotos, packer, logs_excel.append, lambda _p: None
            )
        texto_logs = "\n".join(logs_excel)
        self.assertIn("📸 <b>[1/2]</b>", texto_logs)
        self.assertIn("📸 <b>[2/2]</b>", texto_logs)
        self.assertIn("duplicada", texto_logs)
        self.assertEqual(asignadas["5555"], ("xl/media/image1.jpg", 2, 180))
        self.assertEqual(len(huerfanas), 1)
        self.assertEqual(huerfanas[0][0], "xl/media/image2.jpg")
        self.assertEqual(huerfanas[0][3], 180)

    def test_08_pdf_multiples_clientes_misma_factura_va_a_huerfanas(self):
        import pymupdf

        filas = [
            ["Cliente A", "NO.CA", None, None, None, "Producto A", 2, "40*30*20", 10.0, 20.0, 0.2, None, None, None, 100.0, "NO.77777"],
            ["Cliente B", "NO.CB", None, None, None, "Producto B", 3, "40*30*20", 10.0, 30.0, 0.3, None, None, None, 150.0, "NO.77777"],
        ]
        xlsx_bytes = _construir_xlsx_sintetico(hojas={"Manifiesto": filas})

        with tempfile.TemporaryDirectory() as tmpdir:
            xlsx_path = os.path.join(tmpdir, "manifiesto.xlsx")
            pdf_path = os.path.join(tmpdir, "fotos.pdf")
            out_zip = os.path.join(tmpdir, "salida")  # Sin extensión .zip para probar fix #14

            with open(xlsx_path, "wb") as f:
                f.write(xlsx_bytes)

            doc = pymupdf.open()
            p1 = doc.new_page(width=400, height=500)
            p1.insert_text((50, 50), "No. 77777")
            doc.save(pdf_path)
            doc.close()

            logs_pdf = []
            with patch.object(v3, "leer_numero_ocr_pdf_con_angulo", return_value=("77777", "77777", "EXACTO", 0)):
                res = v3.ejecutar_preprocesamiento(
                    excel_path=xlsx_path, contenedor_manual="C261",
                    procesar_fotos_comprobantes=False, pdf_path=pdf_path,
                    output_zip_path=out_zip, log_fn=logs_pdf.append, progress_fn=lambda _p: None,
                )
            texto_logs_pdf = "\n".join(logs_pdf)
            self.assertIn("📄 <b>[Foto PDF 1/1]</b>", texto_logs_pdf)
            self.assertIn("Compartida por 2 clientes", texto_logs_pdf)

            zip_final = res["zip_path"]
            self.assertTrue(zip_final.endswith(".zip"))
            self.assertTrue(os.path.isfile(zip_final))
            self.assertFalse(os.path.exists(f"{zip_final}.tmp"))
            with zipfile.ZipFile(zip_final, "r") as z:
                manifest = json.loads(z.read("manifest.json").decode("utf-8"))
            self.assertEqual(len(manifest["facturas"]), 2)
            # Ninguna de las dos recibe la foto ambigua; va a huérfanas con warning
            self.assertIsNone(manifest["facturas"][0]["foto_factura_url"])
            self.assertIsNone(manifest["facturas"][1]["foto_factura_url"])
            self.assertEqual(len(manifest["huerfanas"]), 1)
            self.assertTrue(manifest["huerfanas"][0]["ruta_foto"].startswith("static/images/_huerfanas/C261/PDF_HUERFANA_PAG_1_"))

    def test_10_11_facturas_numericas_puras_y_cierre_items_finales(self):
        # Caso A: columna numérica pura sin NO. ni ceros a la izquierda
        filas_num = [
            ["Cliente X", "NO.CX", None, None, None, "产品1", 2, None, None, None, None, None, None, None, None, 12345],
            ["Cliente X", "NO.CX", None, None, None, "产品2", 3, None, None, None, None, None, None, None, None, None],  # Ítem final sin cierre
        ]
        xlsx_bytes = _construir_xlsx_sintetico(hojas={"Manifiesto": filas_num})
        with tempfile.TemporaryDirectory() as tmpdir:
            xlsx_path = os.path.join(tmpdir, "num.xlsx")
            zip_path = os.path.join(tmpdir, "num.zip")
            with open(xlsx_path, "wb") as f:
                f.write(xlsx_bytes)
            with patch.object(v3.Translator, "translate_batch", return_value={"产品1": ("Prod 1", "Mock", None), "产品2": ("Prod 2", "Mock", None)}):
                res = v3.ejecutar_preprocesamiento(
                    excel_path=xlsx_path, contenedor_manual="C10",
                    procesar_fotos_comprobantes=False, pdf_path=None,
                    output_zip_path=zip_path, log_fn=lambda _m: None, progress_fn=lambda _p: None,
                )
            with zipfile.ZipFile(res["zip_path"], "r") as z:
                manifest = json.loads(z.read("manifest.json").decode("utf-8"))
        self.assertEqual(len(manifest["facturas"]), 2)
        self.assertEqual(manifest["facturas"][0]["numero_factura"], "12345")
        self.assertTrue(manifest["facturas"][1]["numero_factura"].startswith("S/N-"))
        self.assertEqual(manifest["facturas"][1]["cantidad_items"], 3)

        # Caso B: en hoja estándar con "NO.", una celda numérica suelta (monto 1702) no se toma como factura
        col_elegida, permitir = v3.elegir_col_inv([
            tuple([None] * 14 + [1702, "NO.9001"]),
            tuple([None] * 14 + [2500, "NO.9002"]),
        ])
        self.assertEqual(col_elegida, 15)
        self.assertFalse(permitir)
        inv_none, _ = v3.detectar_inv_no(tuple([None] * 14 + [1702, 1702]), col_elegida, permitir)
        self.assertIsNone(inv_none)

    def test_12_multi_hoja_ignora_drawing2_y_normaliza_ruta_absoluta(self):
        drawing1 = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<xdr:twoCellAnchor><xdr:from><xdr:col>1</xdr:col><xdr:row>1</xdr:row></xdr:from>'
            '<xdr:pic><xdr:blipFill><a:blip r:embed="rId1"/></xdr:blipFill></xdr:pic>'
            '</xdr:twoCellAnchor></xdr:wsDr>'
        ).encode("utf-8")
        drawing1_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="/xl/media/hoja1.png"/>'
            '</Relationships>'
        ).encode("utf-8")
        drawing2 = drawing1.replace(b"<xdr:col>1</xdr:col><xdr:row>1</xdr:row>", b"<xdr:col>1</xdr:col><xdr:row>1</xdr:row>")
        drawing2_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/hoja2.png"/>'
            '</Relationships>'
        ).encode("utf-8")
        sheet1_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdD1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/>'
            '</Relationships>'
        ).encode("utf-8")
        sheet2_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdD2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing2.xml"/>'
            '</Relationships>'
        ).encode("utf-8")

        xlsx_bytes = _construir_xlsx_sintetico(
            hojas={"Hoja1": [["A"], ["B"]], "Hoja2": [["C"], ["D"]]},
            archivos_extra={
                "xl/worksheets/_rels/sheet1.xml.rels": sheet1_rels,
                "xl/worksheets/_rels/sheet2.xml.rels": sheet2_rels,
                "xl/drawings/drawing1.xml": drawing1,
                "xl/drawings/_rels/drawing1.xml.rels": drawing1_rels,
                "xl/drawings/drawing2.xml": drawing2,
                "xl/drawings/_rels/drawing2.xml.rels": drawing2_rels,
                "xl/media/hoja1.png": _img_bytes("PNG"),
                "xl/media/hoja2.png": _img_bytes("PNG"),
            },
        )
        packer = v3.LocalImagePacker(xlsx_bytes)
        self.assertEqual(packer.by_cell.get(1, {}).get(1), ["xl/media/hoja1.png"])

    def test_13_rescate_3b_excluye_fotos_huerfanas(self):
        import pymupdf

        drawing1 = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<xdr:twoCellAnchor><xdr:from><xdr:col>16</xdr:col><xdr:row>0</xdr:row></xdr:from>'
            '<xdr:pic><xdr:blipFill><a:blip r:embed="rId1"/></xdr:blipFill></xdr:pic>'
            '</xdr:twoCellAnchor></xdr:wsDr>'
        ).encode("utf-8")
        drawing1_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/foto_dup.png"/>'
            '</Relationships>'
        ).encode("utf-8")
        sheet1_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdD1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/>'
            '</Relationships>'
        ).encode("utf-8")

        filas = [
            ["Cliente 1", "NO.C1", None, None, None, "Item 1", 2, None, None, None, None, None, None, None, 100.0, "NO.88888"],
        ]
        xlsx_bytes = _construir_xlsx_sintetico(
            hojas={"Hoja1": filas},
            archivos_extra={
                "xl/worksheets/_rels/sheet1.xml.rels": sheet1_rels,
                "xl/drawings/drawing1.xml": drawing1,
                "xl/drawings/_rels/drawing1.xml.rels": drawing1_rels,
                "xl/media/foto_dup.png": _img_bytes("PNG"),
            },
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            xlsx_path = os.path.join(tmpdir, "test.xlsx")
            pdf_path = os.path.join(tmpdir, "vacio.pdf")
            zip_path = os.path.join(tmpdir, "out.zip")
            with open(xlsx_path, "wb") as f:
                f.write(xlsx_bytes)
            doc = pymupdf.open()
            doc.new_page(width=200, height=200)
            doc.save(pdf_path)
            doc.close()

            # Excel OCR envía foto_dup.png a huérfanas (sin match); Rescate 3B NO debe reutilizar esa huérfana
            with (
                patch.object(v3, "leer_numero_ocr_detallado_con_angulo", return_value=(None, "99999", "SIN_COINCIDENCIA", 0)) as mock_excel_ocr,
                patch.object(v3, "leer_numero_ocr_pdf_con_angulo", return_value=(None, None, "ILEGIBLE", 0)),
            ):
                res = v3.ejecutar_preprocesamiento(
                    excel_path=xlsx_path, contenedor_manual="C3B",
                    procesar_fotos_comprobantes=True, pdf_path=pdf_path,
                    output_zip_path=zip_path, log_fn=lambda _m: None, progress_fn=lambda _p: None,
                )
            # Solo debe haberse llamado una vez (en Fase OCR Excel, nunca de nuevo en Rescate 3B)
            self.assertEqual(mock_excel_ocr.call_count, 1)
            with zipfile.ZipFile(res["zip_path"], "r") as z:
                manifest = json.loads(z.read("manifest.json").decode("utf-8"))
            self.assertIsNone(manifest["facturas"][0]["foto_factura_url"])

    def test_14_limites_500mb_1500mb_y_validacion_zip(self):
        self.assertEqual(v3.MAX_ZIP_BYTES, 500 * 1024 * 1024)
        self.assertEqual(v3.MAX_ZIP_UNCOMPRESSED_BYTES, 1500 * 1024 * 1024)

    def test_17_traduccion_diccionario_telefonos_cache_y_recoleccion(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_file = os.path.join(tmpdir, "cache.json")
            key_chat = v3.Translator._cache_key_model("测试货物", "deepseek-chat")
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump({key_chat: {"t": "Mercancía de prueba", "s": "DeepSeek", "modelo": "deepseek-chat"}}, f)

            tr = v3.Translator(api_key="", cache_path=cache_file)
            # Compuestos con claves de 1 char NO deben traducirse parcialmente por diccionario
            self.assertIsNone(tr._traducir_diccionario("钢笔"))
            self.assertIsNone(tr._traducir_diccionario("书包"))
            # Exacto de 1 char sigue funcionando
            self.assertEqual(tr._traducir_diccionario("钢"), ("Acero", "Diccionario Local"))
            # Reutiliza entradas guardadas bajo deepseek-chat aunque DEEPSEEK_MODEL sea deepseek-flash
            self.assertEqual(tr._cache_get("测试货物"), "Mercancía de prueba")

        # Restauración de teléfonos degradados sin corchetes
        rest = v3._restaurar_telefonos("Llamar a TEL1 urgente", {"⟦TEL1⟧": "04141234567"})
        self.assertEqual(rest, "Llamar a 04141234567 urgente")

        # División automática de lote cuando DeepSeek falla en lotes grandes (>10 ítems)
        tr_api = v3.Translator(api_key="sk-test-fake", cache_path=os.path.join(tempfile.gettempdir(), "no_cache_v3_test.json"))
        tr_api._deepseek_disabled = False
        lote_grande = [f"词{i}" for i in range(16)]

        def fake_llamar(sublote):
            if len(sublote) > 10:
                raise RuntimeError("JSON truncado")
            return {t: f"ES_{t}" for t in sublote}

        with patch.object(tr_api, "_llamar_deepseek", side_effect=fake_llamar):
            res_div = tr_api._traducir_lote_con_division(lote_grande)
        self.assertEqual(len(res_div), 16)
        self.assertEqual(res_div["词0"], "ES_词0")

        # Recolección alineada con extraer_notas_de_fila (nota china en col_desc y col derecha)
        filas = [
            ["Cliente", "NO.1", None, None, None, "产品A", 1, None, None, None, None, None, None, None, None, "NO.5001", "加急送货"],
            ["Cliente", "NO.1", None, None, None, "备注:先放仓库", 1, None, None, None, None, None, None, None, None, "NO.5001", "已送"],
        ]
        textos = v3.recolectar_textos_traduccion(filas, col_desc=5, col_inv_dinamica=15)
        self.assertIn("产品A", textos)
        self.assertIn("备注:先放仓库", textos)
        self.assertIn("加急送货", textos)
        self.assertNotIn("已送", textos)

    def test_16_19_21_26_cancelacion_nan_whitelist_y_sin_funciones_muertas(self):
        # NaN / Inf seguros (#19)
        self.assertEqual(v3.parse_float(float("nan")), 0.0)
        self.assertEqual(v3.parse_float("inf"), 0.0)
        self.assertIsNone(v3.parse_int_qty(float("inf")))
        self.assertIsNone(v3.parse_int_qty(float("nan")))
        self.assertIsNone(v3._es_cbm(float("nan")))

        # Whitelist sin Ü (#21) y sin funciones muertas (#26)
        self.assertNotIn("Ü", v3._TESSERACT_WHITELIST)
        self.assertIn("°º", v3._TESSERACT_WHITELIST)
        for muerta in ("detectar_medida", "leer_numero_ocr", "leer_numero_ocr_pdf", "_rotar_bytes_180"):
            self.assertFalse(hasattr(v3, muerta), f"{muerta} debería haberse eliminado en v3")

        # Cancelación limpia (#16)
        ev = threading.Event()
        ev.set()
        with tempfile.TemporaryDirectory() as tmpdir:
            xlsx_path = os.path.join(tmpdir, "x.xlsx")
            with open(xlsx_path, "wb") as f:
                f.write(_construir_xlsx_sintetico(hojas={"Hoja1": [["A"]]}))
            with self.assertRaises(v3.ProcesoCanceladoError):
                v3.ejecutar_preprocesamiento(
                    excel_path=xlsx_path, contenedor_manual="C1",
                    procesar_fotos_comprobantes=False, pdf_path=None,
                    output_zip_path=os.path.join(tmpdir, "out.zip"),
                    log_fn=lambda _m: None, progress_fn=lambda _p: None,
                    cancel_event=ev,
                )

    def test_18_guardar_deepseek_api_key_en_env(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = os.path.join(tmpdir, ".env")
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("WMS_SERVER_URL", None)
                # Creación atómica desde cero (debe incluir WMS_SERVER_URL=)
                ok = v3.guardar_deepseek_api_key_en_env("  sk-primera-clave-123456789  ", env_path)
                self.assertTrue(ok)
                self.assertTrue(os.path.isfile(env_path))
                self.assertFalse(os.path.exists(f"{env_path}.tmp"))
                self.assertEqual(os.environ.get("DEEPSEEK_API_KEY"), "sk-primera-clave-123456789")
                contenido_inicial = Path(env_path).read_text(encoding="utf-8")
                self.assertIn("WMS_SERVER_URL=\n", contenido_inicial)
                if os.name == "posix":
                    self.assertEqual(os.stat(env_path).st_mode & 0o777, 0o600)

                # Actualización preservando comentarios y otras variables
                with open(env_path, "w", encoding="utf-8") as f:
                    f.write("# Comentario\nOTRA_VAR=valor1\nexport DEEPSEEK_API_KEY=vieja\nDEEPSEEK_MODEL=deepseek-chat\n")
                ok2 = v3.guardar_deepseek_api_key_en_env("sk-segunda-clave-987654321", env_path)
                self.assertTrue(ok2)
                contenido = Path(env_path).read_text(encoding="utf-8")
                self.assertIn("# Comentario\n", contenido)
                self.assertIn("OTRA_VAR=valor1\n", contenido)
                self.assertIn("DEEPSEEK_API_KEY=sk-segunda-clave-987654321\n", contenido)
                self.assertIn("DEEPSEEK_MODEL=deepseek-chat\n", contenido)
                self.assertEqual(os.environ.get("DEEPSEEK_API_KEY"), "sk-segunda-clave-987654321")

                # Rechaza vacíos, saltos de línea, asteriscos o placeholder
                for invalida in ("", "   ", "sk-a\nb", "********", v3._DEEPSEEK_PLACEHOLDER):
                    self.assertFalse(v3.guardar_deepseek_api_key_en_env(invalida, env_path))

                # Persistencia de WMS_SERVER_URL preservando DEEPSEEK_API_KEY, normalizando esquema y '/' final
                self.assertTrue(v3.guardar_server_url_en_env("  https://dafang.felgve.com/  ", env_path))
                contenido_con_url = Path(env_path).read_text(encoding="utf-8")
                self.assertIn("DEEPSEEK_API_KEY=sk-segunda-clave-987654321\n", contenido_con_url)
                self.assertIn("WMS_SERVER_URL=https://dafang.felgve.com\n", contenido_con_url)
                self.assertEqual(os.environ.get("WMS_SERVER_URL"), "https://dafang.felgve.com")

                self.assertTrue(v3.guardar_server_url_en_env("dafang.felgve.com", env_path))
                self.assertEqual(os.environ.get("WMS_SERVER_URL"), "https://dafang.felgve.com")
                self.assertTrue(v3.guardar_server_url_en_env("localhost:8000/", env_path))
                self.assertEqual(os.environ.get("WMS_SERVER_URL"), "http://localhost:8000")
                self.assertIn("WMS_SERVER_URL=http://localhost:8000\n", Path(env_path).read_text(encoding="utf-8"))

                for url_invalida in ("", "solo-texto", "ftp://algo.com", "https://mal.com\nX=1", "https://con espacios.com"):
                    self.assertFalse(v3.guardar_server_url_en_env(url_invalida, env_path))

    def test_19_cargar_env_local_parser_puro(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = os.path.join(tmpdir, ".env")
            with open(env_path, "w", encoding="utf-8") as f:
                f.write("# Config\nDEEPSEEK_API_KEY=\"sk-cargada-puro-12345\"\nexport EXTRA_KEY='hola mundo'\n")
            with (
                patch.object(v3, "load_dotenv", None),
                patch.dict(os.environ, {}, clear=False),
            ):
                os.environ.pop("DEEPSEEK_API_KEY", None)
                os.environ.pop("EXTRA_KEY", None)
                v3._cargar_env_local(env_path)
                self.assertEqual(os.environ.get("DEEPSEEK_API_KEY"), "sk-cargada-puro-12345")
                self.assertEqual(os.environ.get("EXTRA_KEY"), "hola mundo")

    @unittest.skipUnless(v3._HAS_PYSIDE6, "PySide6 no disponible")
    def test_20_gui_api_key_autoguardado_y_mascara(self):
        from PySide6.QtWidgets import QApplication, QLineEdit

        if not os.environ.get("QT_QPA_PLATFORM") and not os.environ.get("DISPLAY"):
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)

        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = os.path.join(tmpdir, ".env")
            with (
                patch.object(v3, "ENV_FILE_PATH", env_path),
                patch.dict(
                    os.environ,
                    {
                        "DEEPSEEK_API_KEY": "sk-inicial-secreta-123456",
                        "WMS_SERVER_URL": "https://inicial.dafang.com/",
                    },
                    clear=False,
                ),
            ):
                ventana = v3.VentanaProcesadorLocal()

                # Campo URL habilitado incluso con chk_subir_auto desmarcado
                self.assertFalse(ventana.chk_subir_auto.isChecked())
                self.assertTrue(ventana.input_url.isEnabled())

                # Precarga oculta con **** sin exponer la clave en logs y URL precargada sin barra final
                self.assertEqual(ventana.input_deepseek_key.echoMode(), QLineEdit.Password)
                self.assertIn("lineedit-password-character: 42", ventana.input_deepseek_key.styleSheet())
                self.assertEqual(ventana.input_deepseek_key.text(), "sk-inicial-secreta-123456")
                self.assertEqual(ventana.input_url.text(), "https://inicial.dafang.com")
                self.assertNotIn("sk-inicial-secreta-123456", ventana.txt_log.toPlainText())

                # Pegar/editar nueva clave y URL guarda automáticamente en .env y las mantiene en la GUI
                nueva_key = "sk-nueva-pegada-987654321"
                ventana.input_deepseek_key.setText(nueva_key)
                ventana.input_deepseek_key.textEdited.emit(nueva_key)
                ventana.input_deepseek_key.editingFinished.emit()

                nueva_url = "https://nuevo-backend.felgve.com/"
                ventana.input_url.setText(nueva_url)
                ventana.input_url.textEdited.emit(nueva_url)
                ventana.input_url.editingFinished.emit()

                self.assertTrue(os.path.isfile(env_path))
                contenido_env = Path(env_path).read_text(encoding="utf-8")
                self.assertIn(f"DEEPSEEK_API_KEY={nueva_key}", contenido_env)
                self.assertIn("WMS_SERVER_URL=https://nuevo-backend.felgve.com", contenido_env)
                self.assertEqual(ventana.input_deepseek_key.text(), nueva_key)
                self.assertEqual(ventana.input_deepseek_key.echoMode(), QLineEdit.Password)
                self.assertIn("guardada automáticamente en .env", ventana.txt_log.toPlainText())
                self.assertNotIn(nueva_key, ventana.txt_log.toPlainText())
                ventana.close()

        # Cierre rápido sin blur ni esperar timer: closeEvent normaliza dominio sin esquema y lo guarda en .env
        with tempfile.TemporaryDirectory() as tmpdir2:
            env_path2 = os.path.join(tmpdir2, ".env")
            with patch.object(v3, "ENV_FILE_PATH", env_path2), patch.dict(os.environ, {}, clear=False):
                os.environ.pop("DEEPSEEK_API_KEY", None)
                os.environ.pop("WMS_SERVER_URL", None)
                ventana2 = v3.VentanaProcesadorLocal()
                self.assertFalse(ventana2.chk_subir_auto.isChecked())
                self.assertTrue(ventana2.input_url.isEnabled())
                ventana2.input_url.setText("mi-backend.felgve.com")
                ventana2.close()

                self.assertTrue(os.path.isfile(env_path2))
                contenido2 = Path(env_path2).read_text(encoding="utf-8")
                self.assertIn("WMS_SERVER_URL=https://mi-backend.felgve.com\n", contenido2)

    def test_21_deepseek_thinking_disabled_reintento_parcial_y_json_mode(self):
        class FakeResp:
            def __init__(self, status_code: int, payload_dict=None, text: str = "", headers=None):
                self.status_code = status_code
                self._payload = payload_dict
                self.headers = headers or {}
                if text:
                    self.text = text
                elif payload_dict is not None:
                    self.text = json.dumps(payload_dict, ensure_ascii=False)
                else:
                    self.text = ""

            def json(self):
                return self._payload

        with tempfile.TemporaryDirectory() as tmpdir:
            # 1) ReadTimeout en intento 0 -> intento 1 conserva thinking=disabled y response_format=json_object
            #    + timeout=(20, >=300) + respuesta parcial 3/5 -> reintenta 2 faltantes con DeepSeek (5/5 sin MyMemory)
            calls_1 = []

            def fake_post_1(_url, headers=None, json=None, timeout=None):
                import json as _json
                calls_1.append({"json": json, "timeout": timeout})
                req_items = _json.loads(json["messages"][1]["content"])
                if len(calls_1) == 1:
                    raise v3.requests.exceptions.ReadTimeout("Read timed out")
                if len(calls_1) == 2:
                    # Devuelve solo 3 de 5 claves
                    parcial = {
                        k: f"Trad_{v}"
                        for idx, (k, v) in enumerate(req_items.items())
                        if idx < 3
                    }
                    return FakeResp(
                        200,
                        {"choices": [{"finish_reason": "stop", "message": {"content": _json.dumps(parcial, ensure_ascii=False)}}]},
                    )
                completo = {k: f"Trad_{v}" for k, v in req_items.items()}
                return FakeResp(
                    200,
                    {"choices": [{"finish_reason": "stop", "message": {"content": _json.dumps(completo, ensure_ascii=False)}}]},
                )

            tr1 = v3.Translator(api_key="sk-test-fake-123456", cache_path=os.path.join(tmpdir, "c1.json"))
            cadenas_5 = ["苹果手机", "咖啡机配件", "儿童玩具", "不锈钢锅", "电动车灯"]
            with (
                patch.object(v3.requests, "post", side_effect=fake_post_1),
                patch.object(tr1, "_dormir_cancelable", return_value=None),
                patch.object(tr1, "_traducir_mymemory", side_effect=AssertionError("No debe usar MyMemory")),
            ):
                res1 = tr1.translate_batch(cadenas_5)

            self.assertEqual(len(calls_1), 3)
            for c in calls_1:
                self.assertIsInstance(c["timeout"], tuple)
                self.assertEqual(c["timeout"][0], 20)
                self.assertGreaterEqual(c["timeout"][1], 300)
                self.assertEqual(c["json"].get("thinking"), {"type": "disabled"})
                self.assertEqual(c["json"].get("response_format"), {"type": "json_object"})
            for s in cadenas_5:
                self.assertEqual(res1[s][0], f"Trad_{s}")
                self.assertEqual(res1[s][1], "DeepSeek")

            # 2) HTTP 400 por thinking -> desactiva solo thinking y mantiene response_format
            calls_400 = []

            def fake_post_400(_url, headers=None, json=None, timeout=None):
                import json as _json
                calls_400.append(json)
                if len(calls_400) == 1:
                    return FakeResp(400, text='{"error":{"message":"unknown field: thinking"}}')
                req_items = _json.loads(json["messages"][1]["content"])
                resp_map = {k: f"ES_{v}" for k, v in req_items.items()}
                return FakeResp(
                    200,
                    {"choices": [{"finish_reason": "stop", "message": {"content": _json.dumps(resp_map, ensure_ascii=False)}}]},
                )

            tr2 = v3.Translator(api_key="sk-test-fake-123456", cache_path=os.path.join(tmpdir, "c2.json"))
            with (
                patch.object(v3.requests, "post", side_effect=fake_post_400),
                patch.object(tr2, "_dormir_cancelable", return_value=None),
            ):
                res2 = tr2.translate_batch(["陶瓷花瓶"])
            self.assertEqual(len(calls_400), 2)
            self.assertNotIn("thinking", calls_400[1])
            self.assertEqual(calls_400[1].get("response_format"), {"type": "json_object"})
            self.assertEqual(res2["陶瓷花瓶"][0], "ES_陶瓷花瓶")

            # 3) finish_reason="length" truncado en lote de 4 -> divide de inmediato (sin agotar reintentos) y rescata 4/4
            sizes_trunc = []

            def fake_post_trunc(_url, headers=None, json=None, timeout=None):
                import json as _json
                req_items = _json.loads(json["messages"][1]["content"])
                sizes_trunc.append(len(req_items))
                if len(req_items) == 4:
                    return FakeResp(
                        200,
                        {"choices": [{"finish_reason": "length", "message": {"content": '{"t0001": "Uno"'}}]},
                    )
                resp_map = {k: f"OK_{v}" for k, v in req_items.items()}
                return FakeResp(
                    200,
                    {"choices": [{"finish_reason": "stop", "message": {"content": _json.dumps(resp_map, ensure_ascii=False)}}]},
                )

            tr3 = v3.Translator(api_key="sk-test-fake-123456", cache_path=os.path.join(tmpdir, "c3.json"))
            cadenas_4 = ["物品甲", "物品乙", "物品丙", "物品丁"]
            with (
                patch.object(v3.requests, "post", side_effect=fake_post_trunc),
                patch.object(tr3, "_dormir_cancelable", return_value=None),
                patch.object(tr3, "_traducir_mymemory", return_value=None),
            ):
                res3 = tr3.translate_batch(cadenas_4)
            # Solo 1 llamada de tamaño 4 (corte inmediato al ver length) + 2 sublotes de tamaño 2
            self.assertEqual(sizes_trunc.count(4), 1)
            self.assertEqual(sizes_trunc, [4, 2, 2])
            for s in cadenas_4:
                self.assertEqual(res3[s][0], f"OK_{s}")
                self.assertEqual(res3[s][1], "DeepSeek")

            # 4) Si DeepSeek falla definitivamente y MyMemory no está disponible, reporta el error real de DeepSeek
            tr4 = v3.Translator(api_key="sk-test-fake-123456", cache_path=os.path.join(tmpdir, "c4.json"))
            with (
                patch.object(v3.requests, "post", return_value=FakeResp(502, text="Bad Gateway")),
                patch.object(tr4, "_dormir_cancelable", return_value=None),
                patch.object(tr4, "_traducir_mymemory", return_value=None),
            ):
                res4 = tr4.translate_batch(["故障测试"])
            self.assertEqual(res4["故障测试"][1], "Sin traducir (Original)")
            self.assertIn("502", res4["故障测试"][2])
            self.assertNotEqual(res4["故障测试"][2], "DeepSeek/MyMemory no disponibles")

    @unittest.skipUnless(v3._HAS_CV2, "OpenCV/NumPy no disponibles")
    def test_22_camscanner_magic_color_recorte_enderezar_y_solo_facturas_excel(self):
        import cv2
        import numpy as np

        self.assertEqual(v3.extraer_numero_parentesis("2026-9-17（113）8267  普货.xlsx"), "113")
        self.assertEqual(v3.extraer_contenedor_parentesis("2026-9-17（113）8267  普货.xlsx"), "113")
        self.assertIsNone(v3.extraer_contenedor_parentesis("manifiesto.xlsx"))

        # Imagen sintética de factura con fondo sombreado amarillento/gris, texto negro y tinta roja
        img = np.zeros((300, 400, 3), dtype=np.uint8)
        grad = np.linspace(155, 195, 400, dtype=np.uint8)
        img[:, :, 0] = grad[None, :] - 10  # B
        img[:, :, 1] = grad[None, :]       # G
        img[:, :, 2] = grad[None, :] + 5   # R
        # Líneas horizontales negras de tabla
        cv2.line(img, (20, 60), (380, 60), (15, 15, 15), 2)
        cv2.line(img, (20, 240), (380, 240), (15, 15, 15), 2)
        # Número de factura rojo en cuadrante superior derecho
        cv2.rectangle(img, (260, 20), (360, 50), (15, 15, 220), -1)
        ok_enc, buf_png = cv2.imencode(".png", img)
        self.assertTrue(ok_enc)
        raw_factura_png = buf_png.tobytes()

        # 1) Modo Color (Realce Mágico): blanquea fondo y conserva tinta roja
        bytes_color, np_color = v3.procesar_camscanner(
            raw_factura_png, modo="color", enderezar=True, intensidad=55, formato_salida=".jpg"
        )
        self.assertIsNotNone(bytes_color)
        self.assertTrue(rutas_seguras.validar_bytes_imagen(bytes_color, ".jpg"))
        fondo_orig = float(np.mean(img[100:200, 50:200]))
        fondo_esc = float(np.mean(np_color[100:200, 50:200]))
        self.assertGreater(fondo_esc, fondo_orig + 40.0)
        self.assertGreater(fondo_esc, 240.0)
        parche_rojo = np_color[25:45, 270:350]  # BGR
        diff_rg = float(np.mean(parche_rojo[:, :, 2].astype(np.float32) - parche_rojo[:, :, 1].astype(np.float32)))
        self.assertGreater(diff_rg, 80.0)

        # 2) Modo Alto Contraste B/N
        bytes_bw, np_bw = v3.procesar_camscanner(
            raw_factura_png, modo="bw", enderezar=True, intensidad=55, formato_salida=".jpg"
        )
        self.assertIsNotNone(bytes_bw)
        self.assertEqual(len(np_bw.shape), 2)
        self.assertTrue(rutas_seguras.validar_bytes_imagen(bytes_bw, ".jpg"))

        # 3) Modo Original sin enderezar conserva bytes intactos
        bytes_orig, _ = v3.procesar_camscanner(raw_factura_png, modo="original", enderezar=False)
        self.assertEqual(bytes_orig, raw_factura_png)

        # 4) Recorte de hoja externa sobre marco oscuro (~56% del área total)
        marco = np.full((300, 400, 3), 25, dtype=np.uint8)
        cv2.rectangle(marco, (50, 40), (350, 260), (240, 240, 240), -1)
        recortada = v3.intentar_recorte_hoja_externa(marco)
        self.assertLess(recortada.shape[0], 295)
        self.assertLess(recortada.shape[1], 395)
        self.assertGreater(float(np.median(recortada)), 200.0)

        # 5) Enderezado por líneas inclinadas ~4°
        lienzo = np.full((300, 400, 3), 255, dtype=np.uint8)
        for y in (70, 120, 170, 220):
            cv2.line(lienzo, (40, y), (360, y), (0, 0, 0), 2)
        mat = cv2.getRotationMatrix2D((200.0, 150.0), 4.0, 1.0)
        inclinada = cv2.warpAffine(lienzo, mat, (400, 300), borderValue=(255, 255, 255))
        nivelada = v3.enderezar_por_lineas(inclinada)
        self.assertEqual(nivelada.shape, inclinada.shape)

        # 6) Integración ejecutar_preprocesamiento: solo escanea fotos de factura (INV_*), NO fotos de artículo (ITEM_*)
        item_img = np.full((120, 120, 3), (45, 70, 130), dtype=np.uint8)
        _, buf_item = cv2.imencode(".png", item_img)
        raw_item_png = buf_item.tobytes()

        drawing1 = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<xdr:twoCellAnchor><xdr:from><xdr:col>1</xdr:col><xdr:row>0</xdr:row></xdr:from>'
            '<xdr:pic><xdr:blipFill><a:blip r:embed="rIdItem"/></xdr:blipFill></xdr:pic>'
            '</xdr:twoCellAnchor>'
            '<xdr:twoCellAnchor><xdr:from><xdr:col>16</xdr:col><xdr:row>0</xdr:row></xdr:from>'
            '<xdr:pic><xdr:blipFill><a:blip r:embed="rIdInv"/></xdr:blipFill></xdr:pic>'
            '</xdr:twoCellAnchor></xdr:wsDr>'
        ).encode("utf-8")
        drawing1_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdItem" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/item.png"/>'
            '<Relationship Id="rIdInv" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/inv.png"/>'
            '</Relationships>'
        ).encode("utf-8")
        sheet1_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdD1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/>'
            '</Relationships>'
        ).encode("utf-8")
        filas = [
            ["Cliente A", "NO.CA", None, None, None, "Producto A", 2, "40*30*20", 10.0, 20.0, 0.2, None, None, None, 100.0, "NO.9001"],
        ]
        xlsx_bytes = _construir_xlsx_sintetico(
            hojas={"Manifiesto": filas},
            archivos_extra={
                "xl/worksheets/_rels/sheet1.xml.rels": sheet1_rels,
                "xl/drawings/drawing1.xml": drawing1,
                "xl/drawings/_rels/drawing1.xml.rels": drawing1_rels,
                "xl/media/item.png": raw_item_png,
                "xl/media/inv.png": raw_factura_png,
            },
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            xlsx_path = os.path.join(tmpdir, "manifiesto.xlsx")
            zip_path = os.path.join(tmpdir, "out.zip")
            with open(xlsx_path, "wb") as f:
                f.write(xlsx_bytes)
            with patch.object(v3, "leer_numero_ocr_detallado_con_angulo", return_value=("9001", "9001", "EXACTO", 0)):
                res = v3.ejecutar_preprocesamiento(
                    excel_path=xlsx_path,
                    contenedor_manual="C9001",
                    procesar_fotos_comprobantes=True,
                    pdf_path=None,
                    output_zip_path=zip_path,
                    log_fn=lambda _m: None,
                    progress_fn=lambda _p: None,
                )
            self.assertEqual(res["fotos_escaneadas"], 1)
            with zipfile.ZipFile(res["zip_path"], "r") as z:
                manifest = json.loads(z.read("manifest.json").decode("utf-8"))
                ruta_inv = manifest["facturas"][0]["foto_factura_url"]
                ruta_item = manifest["facturas"][0]["items"][0]["foto_articulo_url"]
                self.assertTrue(ruta_inv.endswith(".jpg"))
                inv_out = cv2.imdecode(np.frombuffer(z.read(ruta_inv), np.uint8), cv2.IMREAD_COLOR)
                item_out = cv2.imdecode(np.frombuffer(z.read(ruta_item), np.uint8), cv2.IMREAD_COLOR)
                # La factura queda blanqueada por Realce Mágico; el artículo conserva su color original oscuro
                self.assertGreater(float(np.mean(inv_out[100:200, 50:200])), 240.0)
                self.assertLess(float(np.mean(item_out)), 100.0)

        # 7) Respaldo OCR CamScanner dentro de leer_numero_ocr_detallado_con_angulo
        with (
            patch.object(v3, "_OCR_AVAILABLE", True),
            patch.object(v3, "_obtener_texto_ocr", return_value=[]),
            patch.object(
                v3,
                "leer_numero_ocr_pdf_con_angulo",
                side_effect=[(None, None, "ILEGIBLE", 0), ("55443", "55443", "EXACTO", 0)],
            ),
        ):
            nf, nc, met, ang = v3.leer_numero_ocr_detallado_con_angulo(
                raw_factura_png, cierres_esperados=["55443"]
            )
        self.assertEqual((nf, nc, met, ang), ("55443", "55443", "EXACTO [CamScanner]", 0))

    @unittest.skipUnless(v3._HAS_PYSIDE6 and v3._HAS_CV2, "PySide6 u OpenCV no disponibles")
    def test_23_gui_escaneo_camscanner_parentesis_y_preview(self):
        import cv2
        import numpy as np
        from PySide6.QtWidgets import QApplication

        if not os.environ.get("QT_QPA_PLATFORM") and not os.environ.get("DISPLAY"):
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)

        img = np.full((240, 320, 3), 185, dtype=np.uint8)
        cv2.line(img, (20, 60), (300, 60), (15, 15, 15), 2)
        cv2.rectangle(img, (210, 20), (290, 48), (15, 15, 220), -1)
        _, buf_png = cv2.imencode(".png", img)

        drawing1 = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<xdr:twoCellAnchor><xdr:from><xdr:col>16</xdr:col><xdr:row>0</xdr:row></xdr:from>'
            '<xdr:pic><xdr:blipFill><a:blip r:embed="rIdInv"/></xdr:blipFill></xdr:pic>'
            '</xdr:twoCellAnchor></xdr:wsDr>'
        ).encode("utf-8")
        drawing1_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdInv" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/inv.png"/>'
            '</Relationships>'
        ).encode("utf-8")
        sheet1_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdD1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/>'
            '</Relationships>'
        ).encode("utf-8")
        xlsx_bytes = _construir_xlsx_sintetico(
            hojas={"Manifiesto": [["Cliente", "NO.1", None, None, None, "Prod", 1, None, None, None, None, None, None, None, None, "NO.9001"]]},
            archivos_extra={
                "xl/worksheets/_rels/sheet1.xml.rels": sheet1_rels,
                "xl/drawings/drawing1.xml": drawing1,
                "xl/drawings/_rels/drawing1.xml.rels": drawing1_rels,
                "xl/media/inv.png": buf_png.tobytes(),
            },
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = os.path.join(tmpdir, ".env")
            xlsx_path = os.path.join(tmpdir, "2026-9-17（113）8267  普货.xlsx")
            with open(xlsx_path, "wb") as f:
                f.write(xlsx_bytes)

            with patch.object(v3, "ENV_FILE_PATH", env_path), patch.dict(os.environ, {}, clear=False):
                os.environ.pop("DEEPSEEK_API_KEY", None)
                os.environ.pop("WMS_SERVER_URL", None)
                ventana = v3.VentanaProcesadorLocal()
                self.assertEqual(ventana.combo_modo_escaneo.currentData(), "color")
                self.assertTrue(ventana.chk_enderezar_guia.isChecked())
                self.assertEqual(ventana.slider_intensidad_escaneo.value(), 55)
                self.assertTrue(ventana.slider_intensidad_escaneo.isEnabled())

                # Cambiar a modo original deshabilita slider de contraste
                idx_orig = ventana.combo_modo_escaneo.findData("original")
                ventana.combo_modo_escaneo.setCurrentIndex(idx_orig)
                self.assertFalse(ventana.slider_intensidad_escaneo.isEnabled())

                # Obtener fotos y abrir diálogo de vista previa dual
                file_bytes, fotos = v3.obtener_fotos_factura_preview_excel(xlsx_path)
                self.assertEqual(fotos, [(0, "xl/media/inv.png")])
                dlg = v3.DialogoVistaPreviaEscaneo(
                    file_bytes, fotos, modo="color", enderezar=True, intensidad=65, parent=ventana
                )
                self.assertIsNotNone(dlg.lbl_orig.pixmap())
                self.assertFalse(dlg.lbl_orig.pixmap().isNull())
                self.assertIsNotNone(dlg.lbl_proc.pixmap())
                self.assertFalse(dlg.lbl_proc.pixmap().isNull())

                idx_bw = dlg.combo_modo.findData("bw")
                dlg.combo_modo.setCurrentIndex(idx_bw)
                dlg.chk_enderezar.setChecked(False)
                dlg.slider_intensidad.setValue(70)
                self.assertEqual(dlg.parametros_seleccionados(), ("bw", False, 70))
                dlg.close()
                ventana.close()

    def test_24_anclas_visuales_rowoff_coloff_onecell_y_no_robo_vecino(self):
        import hashlib

        # Construir workbook con alturas 55 pt y anchos de columna C/D reales
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Manifiesto"
        ws.column_dimensions["C"].width = 15.375
        ws.column_dimensions["D"].width = 10.25
        items_desc = ["遥控器", "焊机", "太阳能灯", "头盔耳机", "遥控机械狗玩具", "打气筒"]
        for r_idx, desc in enumerate(items_desc):
            inv_cell = "NO.489" if r_idx == len(items_desc) - 1 else None
            ws.append(["Cliente", "NO.21657", "0412-4353111", None, 46246, desc, 2, None, None, None, None, None, None, None, None, inv_cell])
            ws.row_dimensions[r_idx + 1].height = 55.0

        buf_wb = io.BytesIO()
        wb.save(buf_wb)
        wb.close()
        raw_xlsx = buf_wb.getvalue()

        # 6 imágenes únicas con anclas que rozan la fila anterior / columna 2 (caso real factura 489)
        anchors_spec = [
            ("rId0", "f0.png", (10, 20, 30),  0, 113665, 3, 1905,    0, 614680, 3, 502285),
            ("rId1", "f1.png", (40, 50, 60),  0, 662940, 3, 23495,   1, 652780, 3, 695960),
            ("rId2", "f2.png", (70, 80, 90),  1, 657225, 3, 33020,   2, 621665, 3, 694690),
            ("rId3", "f3.png", (100, 110, 120), 2, 678180, 2, 1158240, 4, 7620, 3, 711200),
            ("rId4", "f4.png", (130, 140, 150), 4, 86360,  3, 53975,   5, 86995,  3, 751840),
            ("rId5", "f5.png", (160, 170, 180), 4, 679450, 2, 1151890, 5, 695325, 3, 692785),
        ]
        # Agregar también una oneCellAnchor en row 5? Mejor probamos oneCellAnchor aparte abajo para no interferir.
        anchors_xml = []
        rels_xml = []
        archivos_extra = {}
        md5_esperado = {}
        for rid, fname, color, fr, fro, fc, fco, tr, tro, tc, tco in anchors_spec:
            img_b = _img_bytes("PNG", size=(60, 60), color=color)
            archivos_extra[f"xl/media/{fname}"] = img_b
            md5_esperado[fname] = hashlib.md5(img_b).hexdigest()[:12]
            anchors_xml.append(
                f'<xdr:twoCellAnchor>'
                f'<xdr:from><xdr:col>{fc}</xdr:col><xdr:colOff>{fco}</xdr:colOff><xdr:row>{fr}</xdr:row><xdr:rowOff>{fro}</xdr:rowOff></xdr:from>'
                f'<xdr:to><xdr:col>{tc}</xdr:col><xdr:colOff>{tco}</xdr:colOff><xdr:row>{tr}</xdr:row><xdr:rowOff>{tro}</xdr:rowOff></xdr:to>'
                f'<xdr:pic><xdr:blipFill><a:blip r:embed="{rid}"/></xdr:blipFill></xdr:pic>'
                f'</xdr:twoCellAnchor>'
            )
            rels_xml.append(
                f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/{fname}"/>'
            )

        drawing_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            + "".join(anchors_xml)
            + "</xdr:wsDr>"
        ).encode("utf-8")
        drawing_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(rels_xml)
            + "</Relationships>"
        ).encode("utf-8")
        sheet_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdD1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/>'
            "</Relationships>"
        ).encode("utf-8")

        archivos_extra["xl/worksheets/_rels/sheet1.xml.rels"] = sheet_rels
        archivos_extra["xl/drawings/drawing1.xml"] = drawing_xml
        archivos_extra["xl/drawings/_rels/drawing1.xml.rels"] = drawing_rels

        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(raw_xlsx), "r") as zin, zipfile.ZipFile(out, "w") as zout:
            for item in zin.infolist():
                if item.filename not in archivos_extra:
                    zout.writestr(item, zin.read(item.filename))
            for k, v in archivos_extra.items():
                zout.writestr(k, v)
        xlsx_shifted = out.getvalue()

        packer = v3.LocalImagePacker(xlsx_shifted)
        for r_idx in range(6):
            self.assertEqual(packer.by_cell.get(r_idx, {}).get(3), [f"xl/media/f{r_idx}.png"])

        with tempfile.TemporaryDirectory() as tmpdir:
            xlsx_path = os.path.join(tmpdir, "shifted_489.xlsx")
            zip_path = os.path.join(tmpdir, "out.zip")
            with open(xlsx_path, "wb") as f:
                f.write(xlsx_shifted)
            with patch.object(v3.Translator, "translate_batch", return_value={d: (d, "Mock", None) for d in items_desc}):
                res = v3.ejecutar_preprocesamiento(
                    excel_path=xlsx_path,
                    contenedor_manual="C264",
                    procesar_fotos_comprobantes=False,
                    pdf_path=None,
                    output_zip_path=zip_path,
                    log_fn=lambda _m: None,
                    progress_fn=lambda _p: None,
                )
            with zipfile.ZipFile(res["zip_path"], "r") as z:
                manifest = json.loads(z.read("manifest.json").decode("utf-8"))
            items_out = manifest["facturas"][0]["items"]
            self.assertEqual(len(items_out), 6)
            for idx, it in enumerate(items_out):
                self.assertEqual(it["descripcion_original"], items_desc[idx])
                self.assertIn(md5_esperado[f"f{idx}.png"], it["foto_articulo_url"])

        # Probar oneCellAnchor con xdr:ext que desborda a la fila y columna siguiente
        import xml.etree.ElementTree as ET
        ns = {
            "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
            "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
        }
        one_cell_el = ET.fromstring(
            '<xdr:oneCellAnchor xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing">'
            '<xdr:from><xdr:col>2</xdr:col><xdr:colOff>1150000</xdr:colOff><xdr:row>0</xdr:row><xdr:rowOff>680000</xdr:rowOff></xdr:from>'
            '<xdr:ext cx="600000" cy="600000"/>'
            '</xdr:oneCellAnchor>'
        )
        res_one = v3._resolver_celda_visual_anchor(one_cell_el, ns, {0: 55.0, 1: 55.0}, {2: 15.375, 3: 10.25}, 15.0, 8.43)
        self.assertEqual(res_one[:2], (1, 3))

        # Protección anti-robo en buscar_en_bloque: ítem 0 sin foto no roba la única foto del ítem 1
        packer_guard = v3.LocalImagePacker(_construir_xlsx_sintetico(hojas={"Hoja1": [["A"]]}))
        packer_guard.by_cell = {1: {3: ["xl/media/solo_1.png"]}}
        packer_guard._col_counts_items = {3: 1}
        usadas_g: set = set()
        self.assertIsNone(packer_guard.buscar_en_bloque(0, 0, (), range(4), usadas_g, filas_con_item={0, 1}))
        self.assertEqual(
            packer_guard.buscar_en_bloque(1, 0, (), range(4), usadas_g, filas_con_item={0, 1}),
            "xl/media/solo_1.png",
        )


if __name__ == "__main__":
    unittest.main()
