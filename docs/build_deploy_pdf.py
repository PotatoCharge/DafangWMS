import os
from datetime import datetime

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

SALIDA_DOCX = os.path.join(os.path.dirname(__file__), "DAFANG-WMS-Despliegue.docx")

AZUL = RGBColor(0x0F, 0x3A, 0x5F)
AZUL_CLARO = RGBColor(0x02, 0x84, 0xC7)
GRIS = RGBColor(0x64, 0x74, 0x8B)
NEGRO = RGBColor(0x0F, 0x17, 0x2A)


def sombrear_parrafo(parrafo, color):
    p_pr = parrafo._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color)
    p_pr.append(shd)


def borde_izquierdo(parrafo, color="94A3B8"):
    p_pr = parrafo._p.get_or_add_pPr()
    p_bdr = OxmlElement("w:pBdr")
    left = OxmlElement("w:left")
    left.set(qn("w:val"), "single")
    left.set(qn("w:sz"), "18")
    left.set(qn("w:space"), "6")
    left.set(qn("w:color"), color)
    p_bdr.append(left)
    p_pr.append(p_bdr)


def sombrear_celda(celda, color):
    tc_pr = celda._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color)
    tc_pr.append(shd)


def agregar_codigo(doc, texto):
    parrafo = doc.add_paragraph(style="CodeBlock")
    sombrear_parrafo(parrafo, "F1F5F9")
    borde_izquierdo(parrafo)
    lineas = texto.strip("\n").split("\n")
    for indice, linea in enumerate(lineas):
        run = parrafo.add_run(linea)
        run.font.name = "Consolas"
        run.font.size = Pt(8.2)
        run.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)
        if indice < len(lineas) - 1:
            run.add_break()
    return parrafo


def agregar_callout(doc, titulo, texto, color="E0F2FE"):
    tabla = doc.add_table(rows=1, cols=1)
    tabla.alignment = WD_TABLE_ALIGNMENT.CENTER
    tabla.style = "Table Grid"
    celda = tabla.cell(0, 0)
    sombrear_celda(celda, color)
    parrafo = celda.paragraphs[0]
    parrafo.paragraph_format.space_before = Pt(4)
    parrafo.paragraph_format.space_after = Pt(4)
    run = parrafo.add_run(titulo + " ")
    run.bold = True
    run.font.color.rgb = AZUL
    run.font.size = Pt(9.5)
    run2 = parrafo.add_run(texto)
    run2.font.size = Pt(9.5)
    doc.add_paragraph()


def marcar_fila_sin_corte(fila):
    tr_pr = fila._tr.get_or_add_trPr()
    cant_split = OxmlElement("w:cantSplit")
    tr_pr.append(cant_split)


def repetir_encabezado(tabla):
    fila = tabla.rows[0]
    tr_pr = fila._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)


def agregar_tabla(doc, encabezados, filas, anchos=None):
    tabla = doc.add_table(rows=1, cols=len(encabezados))
    tabla.style = "Table Grid"
    tabla.alignment = WD_TABLE_ALIGNMENT.CENTER
    marcar_fila_sin_corte(tabla.rows[0])
    repetir_encabezado(tabla)
    for i, encabezado in enumerate(encabezados):
        celda = tabla.rows[0].cells[i]
        sombrear_celda(celda, "0F3A5F")
        parrafo = celda.paragraphs[0]
        run = parrafo.add_run(encabezado)
        run.bold = True
        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        run.font.size = Pt(9)
        if anchos:
            celda.width = Cm(anchos[i])
    for fila in filas:
        nueva_fila = tabla.add_row()
        marcar_fila_sin_corte(nueva_fila)
        celdas = nueva_fila.cells
        for i, valor in enumerate(fila):
            celdas[i].text = ""
            parrafo = celdas[i].paragraphs[0]
            run = parrafo.add_run(valor)
            run.font.size = Pt(9)
            if anchos:
                celdas[i].width = Cm(anchos[i])
    doc.add_paragraph()
    return tabla


def agregar_bullets(doc, items):
    for item in items:
        parrafo = doc.add_paragraph(style="List Bullet")
        parrafo.paragraph_format.space_after = Pt(3)
        parrafo.add_run(item).font.size = Pt(10)


def agregar_numero(doc, numero, titulo):
    parrafo = doc.add_paragraph()
    parrafo.paragraph_format.space_before = Pt(10)
    parrafo.paragraph_format.space_after = Pt(4)
    run = parrafo.add_run(f"{numero}. {titulo}")
    run.bold = True
    run.font.size = Pt(11)
    run.font.color.rgb = AZUL_CLARO


def agregar_pie_de_pagina(seccion):
    pie = seccion.footer.paragraphs[0]
    pie.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = pie.add_run("DAFANG WMS · Guía de despliegue · página ")
    run.font.size = Pt(8)
    run.font.color.rgb = GRIS

    run_pagina = pie.add_run()
    run_pagina.font.size = Pt(8)
    run_pagina.font.color.rgb = GRIS
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run_pagina._r.append(begin)
    run_pagina._r.append(instr)
    run_pagina._r.append(end)


def crear_documento():
    doc = Document()

    seccion = doc.sections[0]
    seccion.page_width = Cm(21)
    seccion.page_height = Cm(29.7)
    seccion.top_margin = Cm(2)
    seccion.bottom_margin = Cm(1.8)
    seccion.left_margin = Cm(2.1)
    seccion.right_margin = Cm(2.1)
    seccion.header_distance = Cm(0.9)
    seccion.footer_distance = Cm(0.8)
    seccion.different_first_page_header_footer = True

    estilos = doc.styles
    normal = estilos["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = NEGRO
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.12

    h1 = estilos["Heading 1"]
    h1.font.name = "Calibri"
    h1.font.size = Pt(16)
    h1.font.bold = True
    h1.font.color.rgb = AZUL
    h1.paragraph_format.space_before = Pt(18)
    h1.paragraph_format.space_after = Pt(8)
    h1.paragraph_format.keep_with_next = True

    h2 = estilos["Heading 2"]
    h2.font.name = "Calibri"
    h2.font.size = Pt(12.5)
    h2.font.bold = True
    h2.font.color.rgb = AZUL_CLARO
    h2.paragraph_format.space_before = Pt(12)
    h2.paragraph_format.space_after = Pt(4)
    h2.paragraph_format.keep_with_next = True

    code_style = estilos.add_style("CodeBlock", 1)
    code_style.base_style = estilos["Normal"]
    code_style.font.name = "Consolas"
    code_style.font.size = Pt(8.2)
    code_style.paragraph_format.space_before = Pt(2)
    code_style.paragraph_format.space_after = Pt(7)
    code_style.paragraph_format.line_spacing = 1.0
    code_style.paragraph_format.left_indent = Cm(0.2)
    code_style.paragraph_format.right_indent = Cm(0.2)

    cabecera = seccion.header.paragraphs[0]
    cabecera.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    run_cab = cabecera.add_run("DAFANG WMS · Documento operativo")
    run_cab.font.size = Pt(8)
    run_cab.font.color.rgb = GRIS

    agregar_pie_de_pagina(seccion)

    # Portada
    for _ in range(5):
        doc.add_paragraph()
    titulo = doc.add_paragraph()
    titulo.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = titulo.add_run("DAFANG WMS")
    run.font.size = Pt(30)
    run.font.bold = True
    run.font.color.rgb = AZUL

    subtitulo = doc.add_paragraph()
    run = subtitulo.add_run("Despliegue desde cero")
    run.font.size = Pt(22)
    run.font.bold = True
    run.font.color.rgb = AZUL_CLARO

    linea = doc.add_paragraph()
    run = linea.add_run("Servidor Linux · Caddy · systemd · Neon · FastAPI + Vue 3")
    run.font.size = Pt(11)
    run.font.color.rgb = GRIS

    doc.add_paragraph()
    detalle = doc.add_paragraph()
    run = detalle.add_run(
        "Guía operativa para publicar el repositorio limpio, instalar dependencias en el servidor, "
        "configurar HTTPS, cookies seguras, migraciones y verificar el sistema."
    )
    run.font.size = Pt(10.5)
    run.font.color.rgb = NEGRO

    doc.add_paragraph()
    fecha = doc.add_paragraph()
    run = fecha.add_run(f"Versión 1.0 · {datetime.now().strftime('%d/%m/%Y')}")
    run.font.size = Pt(9)
    run.font.color.rgb = GRIS

    doc.add_page_break()

    # Contenido
    doc.add_heading("Contenido", level=1)
    contenido = [
        "1. Estado del repositorio y limpieza realizada",
        "2. Subir el proyecto a GitHub",
        "3. Requisitos e instalación base del servidor",
        "4. Usuario, código y estructura",
        "5. Backend: entorno, .env, migraciones y systemd",
        "6. Crear el administrador inicial",
        "7. Frontend: build y publicación",
        "8. Caddy: HTTPS, API y SPA",
        "9. Verificación posterior al despliegue",
        "10. Actualizaciones futuras",
        "11. Seguridad y checklist final",
    ]
    for item in contenido:
        p = doc.add_paragraph(item)
        p.paragraph_format.space_after = Pt(2)

    # 1
    doc.add_heading("1. Estado del repositorio y limpieza realizada", level=1)
    doc.add_paragraph(
        "El proyecto quedó preparado para subirse a GitHub sin dependencias locales. "
        "Las dependencias se instalan en el servidor con pip y npm."
    )

    doc.add_heading("Elementos retirados o movidos", level=2)
    agregar_tabla(
        doc,
        ["Elemento", "Acción", "Detalle"],
        [
            ("wms_backend/.venv/", "Eliminado", "Entorno virtual local (≈19 MB)"),
            ("wms_frontend/node_modules/", "Eliminado", "Dependencias Node (≈94 MB)"),
            ("wms_frontend/dist/", "Eliminado", "Build de producción local"),
            ("wms_backend/piptmp2/", "Eliminado", "Temporales de pip"),
            ("__pycache__ / .pytest_cache", "Eliminados", "Cachés de Python"),
            ("wms_backend/.env", "Movido fuera del proyecto", "proyecto-legacy-backup\\wms_backend.env"),
            ("requirements1.txt", "Movido fuera del proyecto", "Versión antigua; usar requirements.txt"),
            ("UsuariosModulo.vue (raíz)", "Movido fuera del proyecto", "Duplicado viejo del componente"),
        ],
        anchos=[5.6, 4.0, 6.8],
    )

    agregar_callout(
        doc,
        "Importante:",
        "wms_backend/static/images sigue existiendo localmente (≈135 MB de fotos y firmas). "
        "Está ignorada por git, pero no la subas a GitHub. Si usas la web de GitHub para arrastrar "
        "archivos, no incluyas esa carpeta.",
        color="FEF3C7",
    )

    doc.add_paragraph("Se agregaron:")
    agregar_bullets(doc, [
        ".gitignore raíz con .env, .venv, node_modules, dist, cachés y static/images.",
        "README.md con estructura, arranque local y tests.",
        "DEPLOY.md con esta guía en formato Markdown.",
        "wms_backend/static/images/.gitkeep para conservar la carpeta vacía.",
    ])

    # 2
    doc.add_heading("2. Subir el proyecto a GitHub", level=1)
    doc.add_paragraph(
        "El repositorio no tiene .git inicializado en este equipo. Puedes hacerlo con Git, "
        "GitHub Desktop o la interfaz web. Antes de subir, confirma que git status no muestre "
        ".env, node_modules, .venv, dist ni static/images."
    )
    agregar_codigo(doc, """
git init
git add .
git commit -m "DAFANG WMS - bloques 1 a 8"
git branch -M main
git remote add origin https://github.com/<usuario>/<repositorio>.git
git push -u origin main
""")

    # 3
    doc.add_heading("3. Requisitos e instalación base del servidor", level=1)
    doc.add_paragraph(
        "Se asume Ubuntu/Debian, acceso sudo, dominio dafang.felgve.com, backend en "
        "127.0.0.1:8001 y frontend estático en /var/www/dafang. Ajusta rutas y dominio si hace falta."
    )
    agregar_bullets(doc, [
        "Python 3.12 o superior.",
        "Node.js 22 LTS para compilar el frontend.",
        "Git, Caddy y un dominio con DNS apuntando al servidor.",
        "Base PostgreSQL/Neon vacía o un branch nuevo para producción.",
    ])

    doc.add_heading("Paquetes base", level=2)
    agregar_codigo(doc, """
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git curl ca-certificates ufw
python3 --version    # debe ser 3.12 o superior
""")

    doc.add_heading("Node.js 22", level=2)
    agregar_codigo(doc, """
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt install -y nodejs
node --version
npm --version
""")

    doc.add_heading("Caddy", level=2)
    agregar_codigo(doc, """
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \\
  | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \\
  | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update
sudo apt install -y caddy
""")

    doc.add_heading("Firewall", level=2)
    agregar_codigo(doc, """
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
""")
    doc.add_paragraph(
        "El backend no se expone: escucha solo en 127.0.0.1:8001. Caddy publica 80/443."
    )

    # 4
    doc.add_heading("4. Usuario, código y estructura", level=1)
    agregar_codigo(doc, """
sudo mkdir -p /opt/wms
sudo useradd --system --home /opt/wms --shell /usr/sbin/nologin wms || true
sudo chown -R wms:wms /opt/wms

sudo -u wms git clone https://github.com/<usuario>/<repositorio>.git /opt/wms/app
""")
    doc.add_paragraph(
        "Para un repositorio privado usa una deploy key o un token, nunca la contraseña en la URL."
    )
    agregar_codigo(doc, """
/opt/wms/app/wms_backend
/opt/wms/app/wms_frontend
/var/www/dafang
""")

    # 5
    doc.add_heading("5. Backend: entorno, .env, migraciones y systemd", level=1)

    doc.add_heading("5.1 Entorno virtual y dependencias", level=2)
    agregar_codigo(doc, """
cd /opt/wms/app/wms_backend
sudo -u wms python3 -m venv .venv
sudo -u wms .venv/bin/pip install --upgrade pip
sudo -u wms .venv/bin/pip install -r requirements.txt
""")

    doc.add_heading("5.2 Archivo .env", level=2)
    agregar_codigo(doc, """
sudo -u wms cp .env.example .env
sudo -u wms nano .env
sudo chmod 600 .env
""")
    doc.add_paragraph("Contenido mínimo:")
    agregar_codigo(doc, """
DATABASE_URL="postgresql://usuario:password@host:5432/nombre_db?sslmode=require"
SECRET_KEY="cadena_aleatoria_larga_y_estable"
SETUP_TOKEN="otra_cadena_aleatoria_larga"
CORS_ORIGINS="https://dafang.felgve.com"
COOKIE_SECURE="true"
""")
    doc.add_paragraph("Generar secretos:")
    agregar_codigo(doc, 'python3 -c "import secrets; print(secrets.token_urlsafe(48))"')
    agregar_bullets(doc, [
        "COOKIE_SECURE=true es obligatorio en producción con HTTPS.",
        "No cambies SECRET_KEY entre reinicios: invalida todas las sesiones.",
        "No agregues http://localhost:5173 a CORS_ORIGINS en producción.",
    ])

    doc.add_heading("5.3 Directorio de imágenes", level=2)
    agregar_codigo(doc, """
sudo -u wms mkdir -p /opt/wms/app/wms_backend/static/images
sudo -u wms chown -R wms:wms /opt/wms/app/wms_backend/static
""")
    doc.add_paragraph(
        "static/images guarda fotos y firmas. Debe ser escribible por wms y conviene respaldarlo."
    )

    doc.add_heading("5.4 Migraciones", level=2)
    agregar_codigo(doc, """
cd /opt/wms/app/wms_backend
sudo -u wms .venv/bin/python -m alembic upgrade head
sudo -u wms .venv/bin/python -m alembic current
sudo -u wms .venv/bin/python -m alembic check
""")
    agregar_bullets(doc, [
        "Base nueva o vacía: upgrade head crea todo el esquema desde el baseline.",
        "Base existente con las tablas: stamp --purge head registra el baseline sin crear nada.",
        "No hay un ID de head fijo: consulta el valor real con alembic heads o alembic current.",
        "Para reiniciar la base desde cero, sigue docs/REINICIO_BASE_DATOS.md.",
    ])

    doc.add_heading("5.5 Servicio systemd", level=2)
    agregar_codigo(doc, """
sudo tee /etc/systemd/system/wms-api.service > /dev/null <<'EOF'
[Unit]
Description=DAFANG WMS API
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=wms
Group=wms
WorkingDirectory=/opt/wms/app/wms_backend
Environment=PYTHONUNBUFFERED=1
ExecStart=/opt/wms/app/wms_backend/.venv/bin/python -m uvicorn app.main:app \\
  --host 127.0.0.1 --port 8001 \\
  --proxy-headers --forwarded-allow-ips=127.0.0.1
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now wms-api
sudo systemctl status wms-api --no-pager
""")
    agregar_bullets(doc, [
        "Un solo worker: el rate limit del login es en memoria.",
        "proxy-headers permite que el rate limit vea la IP real detrás de Caddy.",
        "WorkingDirectory es obligatorio para que /archivos resuelva static/images.",
    ])
    doc.add_paragraph("Comprobación local:")
    agregar_codigo(doc, """
curl -i http://127.0.0.1:8001/
curl -i http://127.0.0.1:8001/api/auth/me    # 401
""")

    # 6
    doc.add_heading("6. Crear el administrador inicial", level=1)
    doc.add_paragraph(
        "Con el backend arriba y SETUP_TOKEN configurado:"
    )
    agregar_codigo(doc, """
cd /opt/wms/app/wms_backend
TOKEN=$(sudo -u wms grep '^SETUP_TOKEN=' .env | cut -d= -f2- | tr -d '"')
curl -sS -X POST http://127.0.0.1:8001/api/auth/setup-inicial \\
  -H "setup_token: ${TOKEN}"
""")
    doc.add_paragraph(
        "Crea admin / admin. Entra a la web y cambia la contraseña de inmediato. "
        "Si el admin ya existe, el endpoint solo lo informa. Si SETUP_TOKEN está vacío, responde 404. "
        "Después del primer ingreso puedes dejar SETUP_TOKEN vacío para deshabilitar el endpoint."
    )

    # 7
    doc.add_heading("7. Frontend: build y publicación", level=1)
    agregar_codigo(doc, """
cd /opt/wms/app/wms_frontend
sudo -u wms npm ci
sudo -u wms env VITE_API_URL=https://dafang.felgve.com npm run build
""")
    doc.add_paragraph("Publicar en Caddy:")
    agregar_codigo(doc, """
sudo mkdir -p /var/www/dafang
sudo rsync -a --delete /opt/wms/app/wms_frontend/dist/ /var/www/dafang/
sudo chown -R caddy:caddy /var/www/dafang
sudo chmod -R u+rwX,go+rX /var/www/dafang
""")
    agregar_bullets(doc, [
        "Solo se publica dist/; no subas node_modules ni el código fuente a la web.",
        "Si Caddy sirve frontend y API en el mismo dominio, puedes compilar con VITE_API_URL= vacío.",
        "No uses npm run dev como frontend de producción.",
        "Si el usuario de Caddy no es caddy, ajusta el chown (por ejemplo www-data).",
    ])

    # 8
    doc.add_heading("8. Caddy: HTTPS, API y SPA", level=1)
    agregar_codigo(doc, """
dafang.felgve.com {
    encode gzip zstd

    handle /api/* {
        reverse_proxy 127.0.0.1:8001
    }
    handle /docs* {
        reverse_proxy 127.0.0.1:8001
    }
    handle /openapi.json {
        reverse_proxy 127.0.0.1:8001
    }
    handle /archivos/* {
        reverse_proxy 127.0.0.1:8001
    }

    handle {
        root * /var/www/dafang
        try_files {path} /index.html
        file_server
    }
}
""")
    agregar_codigo(doc, """
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
sudo systemctl status caddy --no-pager
""")
    agregar_bullets(doc, [
        "El handle sin matcher es el fallback de la SPA y debe ir al final.",
        "Si no quieres exponer Swagger, elimina /docs* y /openapi.json.",
        "Caddy obtiene el certificado TLS automáticamente si el DNS apunta al servidor.",
    ])

    # 9
    doc.add_heading("9. Verificación posterior al despliegue", level=1)
    agregar_codigo(doc, """
curl -sS -o /dev/null -w 'home=%{http_code}\\n' https://dafang.felgve.com/
curl -sS -o /dev/null -w 'login=%{http_code}\\n' https://dafang.felgve.com/login
curl -sS -o /dev/null -w 'me=%{http_code}\\n' https://dafang.felgve.com/api/auth/me
curl -sS -o /dev/null -w 'deep=%{http_code}\\n' https://dafang.felgve.com/clientes/63218
""")
    doc.add_paragraph("me debe devolver 401 sin sesión, no 404.")
    doc.add_paragraph("En el navegador:")
    agregar_bullets(doc, [
        "Login con admin/admin y cambio inmediato de contraseña.",
        "Cookies: wms_access HttpOnly, Secure, SameSite=Lax, Path=/.",
        "wms_refresh HttpOnly, Path=/api/auth.",
        "wms_csrf sin HttpOnly.",
        "Recarga: la sesión debe mantenerse.",
        "Facturas: 20 por página, buscador, filtros y paginación.",
        "Clientes, Contenedores, Despachos e Inventario.",
        "Una imagen /archivos/... y el visor desde un enlace de Excel.",
        "Editar algo para comprobar CSRF; logout y confirmar que /api/auth/me vuelve a 401.",
        "localStorage sin wms_token ni wms_refresh_token.",
    ])
    doc.add_paragraph("Logs:")
    agregar_codigo(doc, """
sudo journalctl -u wms-api -f
sudo journalctl -u caddy -f
""")

    # 10
    doc.add_heading("10. Actualizaciones futuras", level=1)
    agregar_codigo(doc, """
cd /opt/wms/app
sudo -u wms git pull --ff-only

# Backend
sudo -u wms wms_backend/.venv/bin/pip install -r wms_backend/requirements.txt
cd wms_backend
sudo -u wms .venv/bin/python -m alembic upgrade head
sudo systemctl restart wms-api

# Frontend
cd ../wms_frontend
sudo -u wms npm ci
sudo -u wms env VITE_API_URL=https://dafang.felgve.com npm run build
sudo rsync -a --delete dist/ /var/www/dafang/
sudo chown -R caddy:caddy /var/www/dafang
sudo systemctl reload caddy
""")
    doc.add_paragraph(
        "No borres wms_backend/static/images al actualizar: contiene las fotos y firmas. Git la ignora."
    )
    doc.add_paragraph(
        "Si la actualización introduce un baseline nuevo y la base ya existía, ejecuta una vez "
        "alembic stamp --purge head antes de alembic upgrade head."
    )

    # 11
    doc.add_page_break()
    doc.add_heading("11. Seguridad y checklist final", level=1)
    agregar_tabla(
        doc,
        ["Check", "Acción"],
        [
            ("☐", "Cambiar admin/admin y crear usuarios nominales."),
            ("☐", "COOKIE_SECURE=true y HTTPS funcionando."),
            ("☐", ".env con chmod 600 y fuera del repositorio."),
            ("☐", "SETUP_TOKEN vacío después de crear el admin."),
            ("☐", "Backup periódico de Neon y de static/images."),
            ("☐", "Backend en 127.0.0.1:8001; solo Caddy expone 80/443."),
            ("☐", "Verificar login, recarga, imágenes, visor, CSRF y logout."),
            ("☐", "Si se usan varios workers, mover el rate limit de slowapi a Redis."),
        ],
        anchos=[1.2, 15.2],
    )

    doc.add_paragraph(
        "Fin de la guía. El repositorio queda sin dependencias locales; instálalas en el servidor "
        "con los comandos de este documento."
    )

    doc.core_properties.title = "DAFANG WMS - Despliegue desde cero"
    doc.core_properties.subject = "Guía de despliegue en servidor Linux con Caddy y systemd"
    doc.core_properties.author = "DAFANG WMS"
    doc.save(SALIDA_DOCX)
    print(SALIDA_DOCX)


if __name__ == "__main__":
    crear_documento()
