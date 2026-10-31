import os
from datetime import datetime
from fpdf import FPDF
from fpdf.enums import XPos, YPos

SALIDA_PDF = os.path.join(os.path.dirname(__file__), "DAFANG-WMS-Modulo-Legacy.pdf")


class LegacyDocPDF(FPDF):
    def header(self):
        if self.page_no() == 1:
            return
        self.set_font("Helvetica", "B", 8.5)
        self.set_text_color(100, 116, 139)
        self.cell(
            0,
            6,
            "DAFANG WMS - Documentacion Tecnica del Modulo Legacy (PostgreSQL + Facturas_Firmadas)",
            align="L",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        self.set_draw_color(203, 213, 225)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(4)

    def footer(self):
        self.set_y(-14)
        self.set_draw_color(226, 232, 240)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(2)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(100, 116, 139)
        fecha_str = datetime.now().strftime("%Y-%m-%d")
        self.cell(0, 6, f"DAFANG WMS | Generado el {fecha_str}", align="L")
        self.cell(0, 6, f"Pagina {self.page_no()}/{{nb}}", align="R")

    def seccion_titulo(self, numero: str, titulo: str):
        self.ln(3)
        self.set_fill_color(15, 58, 95)
        self.set_text_color(255, 255, 255)
        self.set_font("Helvetica", "B", 11.5)
        self.cell(
            0,
            8.5,
            f"  {numero}. {titulo}",
            fill=True,
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        self.ln(2.5)

    def parrafo(self, texto: str):
        self.set_font("Helvetica", "", 10)
        self.set_text_color(15, 23, 42)
        self.multi_cell(0, 5.5, texto, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1.5)

    def bullet(self, titulo_bold: str, texto: str):
        self.set_x(self.l_margin + 3)
        self.set_font("Helvetica", "B", 9.8)
        self.set_text_color(2, 132, 199)
        self.write(5.5, "- ")
        self.set_text_color(15, 23, 42)
        if titulo_bold:
            self.write(5.5, f"{titulo_bold}: ")
        self.set_font("Helvetica", "", 9.8)
        self.write(5.5, texto)
        self.ln(6)

    def bloque_codigo(self, codigo: str):
        self.set_fill_color(241, 245, 249)
        self.set_draw_color(148, 163, 184)
        self.set_font("Courier", "", 8.8)
        self.set_text_color(30, 41, 59)
        lineas = codigo.strip("\n").split("\n")
        alto_linea = 4.8
        padding = 3
        alto_total = len(lineas) * alto_linea + padding * 2
        if self.get_y() + alto_total > self.page_break_trigger:
            self.add_page()
        y_ini = self.get_y()
        x_ini = self.l_margin
        ancho = self.w - self.l_margin - self.r_margin
        self.rect(x_ini, y_ini, ancho, alto_total, style="DF")
        self.set_xy(x_ini + 3, y_ini + padding)
        for lin in lineas:
            self.cell(0, alto_linea, lin, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            self.set_x(x_ini + 3)
        self.set_y(y_ini + alto_total + 2.5)


def generar_pdf():
    pdf = LegacyDocPDF(orientation="P", unit="mm", format="A4")
    pdf.set_Margins = (16, 16, 16)
    pdf.set_margins(16, 16, 16)
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.alias_nb_pages()
    pdf.add_page()

    # BANNER DE PORTADA / ENCABEZADO
    pdf.set_fill_color(15, 23, 42)
    pdf.rect(16, 14, 178, 28, style="F")
    pdf.set_xy(22, 19)
    pdf.set_font("Helvetica", "B", 16)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(0, 8, "DAFANG WMS - Modulo Legacy e Historico", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_x(22)
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(148, 163, 184)
    pdf.cell(
        0,
        6,
        "Guia de arquitectura, migracion a PostgreSQL, gestion de firmas y Excel Global",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.set_y(47)

    # RESUMEN DE VOLUMEN DE DATOS
    pdf.set_fill_color(224, 242, 254)
    pdf.set_draw_color(186, 230, 253)
    pdf.rect(16, pdf.get_y(), 178, 16, style="DF")
    pdf.set_xy(20, pdf.get_y() + 3)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.set_text_color(3, 105, 161)
    pdf.cell(
        0,
        5,
        "Resumen de datos migrados desde DAFAN PROGRAMA (gestor_despachos.db):",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.set_x(20)
    pdf.set_font("Helvetica", "", 9.2)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(
        0,
        5,
        "132 Clientes  |  1,365 Facturas  |  1,408 Despachos  |  1,070 Con Firma  |  295 Pendientes de Firma",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(6)

    # SECCION 1
    pdf.seccion_titulo("1", "Arquitectura: Tablas Independientes en la BD Principal")
    pdf.parrafo(
        "Toda la informacion estructurada de Legacy vive y se consulta directamente desde la "
        "base de datos principal (PostgreSQL) en tres tablas propias con prefijo 'legacy_', "
        "sin contaminar las tablas operativas del WMS nuevo (facturas_inventario, despachos_camion):"
    )
    pdf.bullet(
        "LegacyCliente (legacy_clientes)",
        "Guarda el ID original, el codigo/nombre del cliente (ej. 13598, 82715) y la fecha creado_en.",
    )
    pdf.bullet(
        "LegacyFactura (legacy_facturas)",
        "Guarda cliente_id, numero_factura (NO.xxxx), monto_total, container, hora_registro y foto_firma_url.",
    )
    pdf.bullet(
        "LegacyDespacho (legacy_despachos)",
        "Guarda factura_id, fecha_despacho, cantidad de cajas, container y foto_firma_url por entrega.",
    )
    pdf.bullet(
        "Carpeta de fotos (wms_backend/static/Facturas_Firmadas)",
        "Almacena las 1,076 imagenes de guias firmadas organizadas por carpeta de cliente (<cliente>/NO.xxxx.jpg).",
    )

    # SECCION 2
    pdf.seccion_titulo("2", "Migracion de Alembic y Volcado de Datos (SQLite -> PostgreSQL)")
    pdf.parrafo(
        "Las tablas legacy_* forman parte del baseline de Alembic y de los modelos SQLAlchemy. La funcion "
        "migrar_sqlite_a_bd_principal() en app/services/legacy_db.py vuelca los 2,905 registros "
        "de gestor_despachos.db a PostgreSQL, vincula las 1,070 fotos existentes y sincroniza las secuencias."
    )
    pdf.bullet(
        "Modo 1 - Automatico al iniciar",
        "Si las tablas legacy_* estan vacias en PostgreSQL cuando entras al modulo Legacy por primera vez, "
        "el backend importa automaticamente static/gestor_despachos.db y desde ese momento lee 100% de PostgreSQL.",
    )
    pdf.bullet(
        "Modo 2 - Boton en la interfaz web",
        "En la pestana Legacy tienes el boton 'Sincronizar SQLite' (POST /api/legacy/sincronizar-sqlite).",
    )
    pdf.bullet(
        "Modo 3 - Por consola (CLI)",
        "Puedes ejecutar la migracion de esquema y datos manualmente con los siguientes comandos:",
    )
    pdf.bloque_codigo(
        "cd wms_backend\n"
        "alembic upgrade head\n"
        "python scripts/migrar_legacy_sqlite.py"
    )

    # SECCION 3
    pdf.seccion_titulo("3", "Subida y Reemplazo de Firmas Faltantes")
    pdf.parrafo(
        "Para las 295 facturas del historico que aun tienen pendiente su foto de firma, el modulo "
        "Legacy en Vue (src/components/LegacyModulo.vue) permite subirlas directamente sin abrir el programa antiguo:"
    )
    pdf.bullet(
        "Filtro rapido 'Pendientes de Firma'",
        "Al hacer clic en la tarjeta 'Pendientes de Firma (295)', la tabla filtra solo las facturas sin foto.",
    )
    pdf.bullet(
        "Boton 'Subir Firma / Reemplazar'",
        "Envia la imagen a POST /api/legacy/facturas/{factura_id}/firma (requiere permiso crear o editar).",
    )
    pdf.bullet(
        "Guardado en disco y en PostgreSQL",
        "Guarda la imagen en static/Facturas_Firmadas/<cliente>/NO.xxxx.jpg (o NO.xxxx__D<id>.jpg si tiene "
        "varios despachos) y actualiza la columna foto_firma_url en legacy_facturas y legacy_despachos.",
    )
    pdf.bullet(
        "Respaldo seguro (_Eliminadas)",
        "Si reemplazas una foto existente, la anterior se mueve a static/Facturas_Firmadas/_Eliminadas/<cliente>/ "
        "con sello de fecha y hora para evitar perdidas accidentales.",
    )

    # SECCION 4
    pdf.seccion_titulo("4", "Integracion con Excel Firmas Global y Visor Web Seguro")
    pdf.bullet(
        "Excel Firmas Global (/api/despachos/excel-firmas-global/todos y /api/legacy/excel-firmas-global)",
        "Al exportar el Excel global de firmas, el sistema unifica automaticamente los registros de "
        "legacy_facturas/legacy_despachos con los despachos nuevos del WMS en las hojas de cada cliente.",
    )
    pdf.bullet(
        "Visor Web de Firmas (/api/auth/visor-firmas y /api/auth/firmas-factura)",
        "Cuando se hace clic en 'Ver Firma' desde el Excel descargado, el visor busca la factura tanto en "
        "FacturaInventario como en LegacyFactura (con o sin prefijo NO.) y muestra la foto protegida.",
    )
    pdf.bullet(
        "Seguridad y Multi-Tenant (/archivos/static/Facturas_Firmadas/...)",
        "El módulo utiliza el permiso 'mod_legacy' (configurable en Usuarios -> Permisos) y respeta "
        "el permiso 'ver_firmas' y los codigos de cliente asignados a usuarios tipo cliente/tenant.",
    )

    # SECCION 5
    pdf.seccion_titulo("5", "Resumen de Archivos Creados y Modificados")
    pdf.bloque_codigo(
        "wms_backend/app/models.py                                 # Modelos LegacyCliente, LegacyFactura, LegacyDespacho\n"
        "wms_backend/alembic/versions/                             # Baseline de Alembic (incluye legacy_*)\n"
        "wms_backend/app/services/legacy_db.py                     # Servicio ORM, migracion y gestion de firmas\n"
        "wms_backend/app/routes/legacy.py                          # Endpoints /api/legacy/*\n"
        "wms_backend/scripts/migrar_legacy_sqlite.py               # Script CLI de migracion\n"
        "wms_backend/app/main.py                                   # Rutas /api/legacy y /archivos/static/Facturas_Firmadas\n"
        "wms_backend/app/routes/despachos.py                       # Integracion en Excel Firmas Global\n"
        "wms_backend/app/routes/auth.py                            # Integracion en Visor Seguro de Firmas\n"
        "wms_backend/app/security.py                               # Permiso mod_legacy\n"
        "wms_frontend/src/components/LegacyModulo.vue              # Interfaz Vue del modulo Legacy\n"
        "wms_frontend/src/App.vue, router/index.js, permisos.js    # Navegacion y permisos en frontend"
    )

    pdf.output(SALIDA_PDF)
    print(f"PDF generado en: {SALIDA_PDF}")


if __name__ == "__main__":
    generar_pdf()
