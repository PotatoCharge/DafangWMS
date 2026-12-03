# Despliegue desde cero — DAFANG WMS

Guía para un servidor Linux (probada con Ubuntu 24.04) con **systemd + Caddy**, dominio `dafang.felgve.com`, backend en `127.0.0.1:8001` y frontend estático en `/var/www/dafang`.

> Ajusta usuario, rutas y dominio si tu servidor es distinto. El repositorio no incluye dependencias: se instalan aquí.

## 1. Requisitos del servidor

- Ubuntu/Debian con acceso `sudo`.
- Python 3.12 o superior.
- Node.js 22 LTS (para compilar el frontend).
- Git, Caddy y un dominio con DNS apuntando al servidor.
- Base PostgreSQL/Neon vacía (o un branch nuevo) para producción.

### Paquetes base

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git curl ca-certificates ufw
python3 --version   # debe ser 3.12 o superior
```

### Node.js 22

```bash
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt install -y nodejs
node --version
npm --version
```

### Caddy

```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
  | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
  | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update
sudo apt install -y caddy
```

### Firewall

```bash
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

El backend **no** se expone: queda escuchando solo en `127.0.0.1:8001`.

## 2. Usuario y código

```bash
sudo mkdir -p /opt/wms
sudo useradd --system --home /opt/wms --shell /usr/sbin/nologin wms || true
sudo chown -R wms:wms /opt/wms

# Repositorio público
sudo -u wms git clone https://github.com/<usuario>/<repositorio>.git /opt/wms/app

# Repositorio privado: usa una deploy key o un token, nunca la contraseña en la URL.
```

Estructura esperada:

```text
/opt/wms/app/wms_backend
/opt/wms/app/wms_frontend
/var/www/dafang
```

## 3. Backend

### 3.1 Entorno virtual y dependencias

```bash
cd /opt/wms/app/wms_backend
sudo -u wms python3 -m venv .venv
sudo -u wms .venv/bin/pip install --upgrade pip
sudo -u wms .venv/bin/pip install -r requirements.txt
```

### 3.2 `.env`

```bash
sudo -u wms cp .env.example .env
sudo -u wms nano .env
sudo chmod 600 .env
```

Contenido mínimo:

```env
DATABASE_URL="postgresql://usuario:password@host:5432/nombre_db?sslmode=require"
SECRET_KEY="cadena_aleatoria_larga_y_estable"
SETUP_TOKEN="otra_cadena_aleatoria_larga"
CORS_ORIGINS="https://dafang.felgve.com"
PUBLIC_BASE_URL="https://dafang.felgve.com"
COOKIE_SECURE="true"
COOKIE_SAMESITE="lax"
# Opcional: llave independiente para credenciales OAuth de Drive (si falta, usa SECRET_KEY)
# BACKUP_ENCRYPTION_KEY="otra_cadena_aleatoria_larga_y_estable"
```

Generar secretos:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

- `COOKIE_SECURE="true"` es obligatorio en producción (HTTPS).
- `COOKIE_SAMESITE="lax"` funciona cuando Caddy sirve frontend y API en el mismo dominio (y es necesario para el retorno cross-site desde Google OAuth en `/respaldos`; **nunca** uses `"strict"` si vas a conectar Google Drive). Si frontend y backend están en dominios distintos, usa `none` (siempre con `COOKIE_SECURE=true`).
- `PUBLIC_BASE_URL` fija el dominio autorizado para construir el Redirect URI de Google Drive sin depender de cabeceras `X-Forwarded-*`.
- No cambies `SECRET_KEY` entre reinicios: invalida todas las sesiones (y las credenciales de Drive si no definiste `BACKUP_ENCRYPTION_KEY`).
- No agregues `http://localhost:5173` a `CORS_ORIGINS` en producción.

### 3.3 Directorio de imágenes

```bash
sudo -u wms mkdir -p /opt/wms/app/wms_backend/static/images
sudo -u wms chown -R wms:wms /opt/wms/app/wms_backend/static
```

`static/images` es donde la API guarda fotos y firmas. Debe ser escribible por `wms` y conviene respaldarlo.

### 3.4 Migraciones

```bash
cd /opt/wms/app/wms_backend
sudo -u wms .venv/bin/python -m alembic upgrade head
sudo -u wms .venv/bin/python -m alembic current
sudo -u wms .venv/bin/python -m alembic check
```

- Base nueva o vacía: `upgrade head` crea todo el esquema desde el baseline.
- Base existente que ya está en el baseline `5d2af1271821`: `upgrade head` aplica solo las migraciones nuevas.
- Base existente con las tablas pero sin historial de Alembic: `stamp --purge 5d2af1271821` y después `upgrade head`. El `stamp` no crea tablas; úsalo solo si el esquema real coincide con el baseline. `--purge` también repara una base cuyo `alembic_version` apunta a una revisión desconocida.
- **No uses `stamp --purge head` cuando hay migraciones pendientes**: marcaría la migración de dirección como aplicada sin crear la columna.
- Si `alembic current` ya muestra `53b0721a17ad` pero la columna `clientes.direccion` no existe, ejecuta `alembic downgrade -1` y luego `alembic upgrade head`; la migración es idempotente y vuelve a crear la columna.
- Consulta la revisión real con `alembic current` y las diferencias con `alembic check`.
- Si vas a reiniciar la base desde cero, sigue [docs/REINICIO_BASE_DATOS.md](docs/REINICIO_BASE_DATOS.md).

### 3.5 Servicio systemd

```bash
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
ExecStart=/opt/wms/app/wms_backend/.venv/bin/python -m uvicorn app.main:app \
  --host 127.0.0.1 --port 8001 \
  --proxy-headers --forwarded-allow-ips=127.0.0.1
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now wms-api
sudo systemctl status wms-api --no-pager
```

- Un solo worker por ahora: el rate limit del login es en memoria. Varios workers multiplicarían el límite.
- `--proxy-headers` permite que el rate limit vea la IP real del cliente detrás de Caddy.
- El `WorkingDirectory` es obligatorio para que `/archivos/...` resuelva `static/images`.

Comprobación local:

```bash
curl -i http://127.0.0.1:8001/
curl -i http://127.0.0.1:8001/api/auth/me   # 401
```

### 3.6 Crear el admin inicial

Con el backend arriba y `SETUP_TOKEN` configurado:

```bash
cd /opt/wms/app/wms_backend
TOKEN=$(sudo -u wms grep '^SETUP_TOKEN=' .env | cut -d= -f2- | tr -d '"')
curl -sS -X POST http://127.0.0.1:8001/api/auth/setup-inicial \
  -H "setup_token: ${TOKEN}"
```

Crea `admin / admin`. Entra a la web y cámbialo de inmediato. Si el admin ya existe, el endpoint solo lo informa. Si `SETUP_TOKEN` está vacío, responde 404.

Después del primer ingreso puedes dejar `SETUP_TOKEN` vacío para deshabilitar el endpoint.

## 4. Frontend

```bash
cd /opt/wms/app/wms_frontend
sudo -u wms npm ci
sudo -u wms env VITE_API_URL=https://dafang.felgve.com npm run build
```

Publicar en Caddy:

```bash
sudo mkdir -p /var/www/dafang
sudo rsync -a --delete /opt/wms/app/wms_frontend/dist/ /var/www/dafang/
sudo chown -R caddy:caddy /var/www/dafang
sudo chmod -R u+rwX,go+rX /var/www/dafang
```

Si el usuario de Caddy no es `caddy`:

```bash
ps -o user= -C caddy
# Ajusta el chown al usuario que corresponda (por ejemplo www-data).
```

- Solo se publica `dist/`; no subas `node_modules` ni el código fuente a la web.
- Si Caddy sirve el frontend y el API en el mismo dominio, también puedes compilar con `VITE_API_URL=` vacío para usar URLs relativas.
- No uses `npm run dev` como frontend de producción.

## 5. Caddy

Reemplaza el bloque de `dafang.felgve.com` (o créalo si el servidor está limpio):

```caddyfile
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
```

```bash
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
sudo systemctl status caddy --no-pager
```

- El `handle` sin matcher es el fallback de la SPA y debe ir al final.
- Si no quieres exponer Swagger, elimina `/docs*` y `/openapi.json`.
- Caddy gestiona el certificado TLS automáticamente si el DNS apunta al servidor y 80/443 están abiertos.

## 6. Verificación

```bash
curl -sS -o /dev/null -w 'home=%{http_code}\n' https://dafang.felgve.com/
curl -sS -o /dev/null -w 'login=%{http_code}\n' https://dafang.felgve.com/login
curl -sS -o /dev/null -w 'me=%{http_code}\n' https://dafang.felgve.com/api/auth/me
curl -sS -o /dev/null -w 'deep=%{http_code}\n' https://dafang.felgve.com/clientes/63218
```

`me` debe devolver **401** sin sesión, no 404.

En el navegador:

1. Login con `admin / admin` y cambio inmediato de contraseña.
2. DevTools → Cookies:
   - `wms_access`: `HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/`.
   - `wms_refresh`: `HttpOnly`, `Path=/api/auth`.
   - `wms_csrf`: sin `HttpOnly`.
3. Recarga: la sesión debe mantenerse.
4. Facturas: 20 por página, buscador, filtros y paginación.
5. Clientes, Contenedores, Despachos e Inventario.
6. Una imagen `/archivos/...` y el visor desde un enlace de Excel.
7. Editar algo para comprobar CSRF; logout y confirmar que `/api/auth/me` vuelve a 401.
8. `localStorage` no debe tener `wms_token` ni `wms_refresh_token`.

Logs:

```bash
sudo journalctl -u wms-api -f
sudo journalctl -u caddy -f
```

## 7. Actualizaciones futuras

```bash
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
```

En una actualización normal, `alembic upgrade head` aplica solo las migraciones pendientes. Si la base existente no tiene historial de Alembic o `alembic current` apunta a una revisión desconocida, ejecuta una vez `alembic stamp --purge 5d2af1271821` y después `upgrade head`. No uses `stamp --purge head` mientras haya migraciones pendientes: marcaría la migración como aplicada sin ejecutarla.

Si el baseline `5d2af1271821` fue generado directamente en el servidor y sigue como archivo no trackeado, muévelo a `/tmp` antes de `git pull` y compáralo con el archivo del repositorio; si son idénticos, continúa con la actualización. El procedimiento completo está en [docs/REINICIO_BASE_DATOS.md](docs/REINICIO_BASE_DATOS.md).

No borres `wms_backend/static/images` al actualizar: contiene las fotos y firmas. Git la ignora.

## 8. Seguridad mínima

- Cambiar `admin/admin` y crear usuarios nominales.
- `COOKIE_SECURE=true` y HTTPS.
- `.env` con `chmod 600`.
- `SETUP_TOKEN` vacío después de crear el admin.
- Backups periódicos de Neon **y** de `static/images` (disponible desde el módulo **Respaldos** en `/respaldos`).
- Mantener el backend en `127.0.0.1:8001`; solo Caddy expone 80/443.
- Si más adelante usas varios workers, mueve el rate limit de slowapi a Redis y ejecuta el scheduler de respaldos en un único proceso (`DISABLE_BACKUP_SCHEDULER=1` en workers adicionales).

## 9. Respaldos y Google Drive (`/respaldos`)

El sistema incluye un módulo exclusivo para usuarios con rol **`admin`** (`/respaldos`) que realiza:

- **Snapshots de base de datos** (`.sql.gz` con volcado lógico consistente `REPEATABLE READ READ ONLY`, compatible con PostgreSQL 18 / Neon sin requerir `pg_dump` ni `psql`).
- **Retención automática** en disco (`/opt/wms/backups` por defecto, configurable vía `BACKUP_DIR`) y en Google Drive.
- **Sincronización incremental de fotos** (`static/images` y opcionalmente `static/Facturas_Firmadas`) hacia Google Drive por *streaming* en bloques de 2 MiB (bajo consumo de RAM y sin empaquetar gigabytes en el disco del VPS).
- **Programación automática** configurable desde el frontend en hora local del servidor (`America/Caracas`).

### 9.1 Configurar Google Drive (OAuth 2.0)

1. En [Google Cloud Console](https://console.cloud.google.com/), crea o selecciona un proyecto y habilita **Google Drive API**.
2. En **Google Auth Platform → Público (Audience)**:
   - Selecciona **Externo** (para Gmail personal / Google One) o **Interno** (Google Workspace).
   - **Publica la aplicación** (*In production*) para evitar que los tokens de refresco caduquen cada 7 días (modo *Testing*).
   - El sistema solicita únicamente el alcance no restringido `https://www.googleapis.com/auth/drive.file` (crea y gestiona solo su propia carpeta `DafangWMS_Backups`).
3. En **Clientes → Crear cliente OAuth → Aplicación web**, añade el URI de redirección autorizado:
   ```text
   https://dafang.felgve.com/api/respaldos/gdrive/oauth/callback
   ```
4. Descarga `credentials.json`, entra en `https://dafang.felgve.com/respaldos` como administrador, impórtalo en la tarjeta de Google Drive y pulsa **Conectar con Google Drive**.

> No requiere modificar `/etc/caddy/Caddyfile` porque Caddy ya reenvía `/api/*` al backend. Asegúrate de tener configurado `PUBLIC_BASE_URL="https://dafang.felgve.com"` y `COOKIE_SAMESITE="lax"` (no `"strict"`, para que la sesión sobreviva al redirect desde Google). Las credenciales y el `refresh_token` se guardan cifrados con Fernet usando `BACKUP_ENCRYPTION_KEY` (o `SECRET_KEY` si no se define).

### 9.2 Verificación y restauración de un respaldo de BD

La restauración se realiza por CLI desde el servidor (sin exponer borrados destructivos en la interfaz web):

```bash
cd /opt/wms/app/wms_backend

# 1. Verificar integridad gzip, SHA-256 interno y manifiesto (solo lectura)
sudo -u wms .venv/bin/python scripts/restaurar_respaldo.py \
  /opt/wms/backups/dafang_db_YYYYMMDD_HHMMSS.sql.gz --verificar

# 2. Restaurar dentro de una única transacción (requiere esquema migrado con Alembic)
sudo -u wms .venv/bin/python scripts/restaurar_respaldo.py \
  /opt/wms/backups/dafang_db_YYYYMMDD_HHMMSS.sql.gz --confirmar-restauracion
```

