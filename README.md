# DAFANG WMS

WMS para inventario, contenedores, despachos, clientes y cobranzas.

- **Backend:** FastAPI + SQLAlchemy + PostgreSQL/Neon + JWT + Alembic.
- **Frontend:** Vue 3 + Vite + Pinia + Vue Router, JavaScript.
- **Móvil (Android):** Flutter (Material 3) nativo para Android.

## Estructura

```text
wms_backend/   API, migraciones, tests y visor de firmas
wms_frontend/  SPA de Vue
wms_movil/     App móvil nativa para Android (Flutter)
DEPLOY.md      Guía de despliegue desde cero
```

Las dependencias **no** están incluidas en el repositorio. Se instalan en el servidor o en cada equipo de desarrollo.

## Requisitos

- Python 3.12 o superior.
- Node.js 20/22 (recomendado Node 22 LTS).
- Flutter SDK (para compilar `wms_movil`).
- PostgreSQL o Neon para el backend.
- Caddy (o otro reverse proxy) para producción.

## Desarrollo local

### Backend

```powershell
cd wms_backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
Copy-Item .env.example .env
# Editar .env con DATABASE_URL, SECRET_KEY, SETUP_TOKEN y CORS_ORIGINS
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Crear el admin inicial (con `SETUP_TOKEN` configurado):

```powershell
$setup = ((Get-Content .env | Select-String '^SETUP_TOKEN=').Line -split '=',2)[1].Trim('"')
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/api/auth/setup-inicial' -Headers @{ setup_token = $setup }
```

Queda `admin / admin`; cámbialo después del primer ingreso.

### Frontend

```powershell
cd wms_frontend
npm ci
npm run dev
```

Vite usa URLs relativas y su proxy hacia `http://127.0.0.1:8000`; si el backend está en otro puerto:

```powershell
$env:VITE_PROXY_TARGET='http://127.0.0.1:8001'; npm run dev
```

Más detalle en [wms_backend/README.md](wms_backend/README.md), [wms_frontend/README.md](wms_frontend/README.md) y [wms_movil/README.md](wms_movil/README.md).

## Tests

```powershell
cd wms_backend
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

Los tests usan SQLite en memoria y no tocan la base real. También son compatibles con `pytest`.

## Seguridad

- `.env` nunca se sube al repositorio; la plantilla es `.env.example`.
- En producción: `COOKIE_SECURE=true` y HTTPS.
- `SECRET_KEY` estable entre reinicios; `SETUP_TOKEN` solo para crear el primer admin.
- No subir `static/images/` (fotos y firmas de clientes); está ignorado por git.
- Rotar credenciales de base de datos y contraseñas de usuarios antes de publicar.

## Despliegue

Ver [DEPLOY.md](DEPLOY.md) para montar el proyecto desde cero en un servidor Linux con systemd y Caddy.
