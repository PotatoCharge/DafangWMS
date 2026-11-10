# DAFANG WMS — Backend

API REST en FastAPI para inventario, contenedores, despachos, clientes y cobranzas.

## Requisitos

- Python 3.12 o superior (probado con 3.14).
- PostgreSQL, local o en Neon.
- No requiere Tesseract: el OCR vive en el preprocesador local, no en la API.

## Instalación

```powershell
cd wms_backend
python -m venv .venv --system-site-packages
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Crear el archivo de entorno a partir de la plantilla:

```powershell
Copy-Item .env.example .env
```

Completar en `.env`:

| Variable | Uso |
|---|---|
| `DATABASE_URL` | Cadena de conexión PostgreSQL/Neon |
| `SECRET_KEY` | Firma de los JWT (mínimo 32 caracteres aleatorios) |
| `SETUP_TOKEN` | Token para crear el admin inicial |
| `CORS_ORIGINS` | Orígenes permitidos, separados por coma |
| `COOKIE_SECURE` | `true` en producción con HTTPS; `false` en local |

Generar valores aleatorios:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

`.env` está en `.gitignore`; no debe subirse al repositorio.

## Ejecución

```powershell
cd wms_backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- API: `http://127.0.0.1:8000`
- Swagger: `http://127.0.0.1:8000/docs`
- Las imágenes se sirven por `GET /archivos/...` con autenticación, no por `/static`.

### Autenticación por cookie (DEUDA-09)

El login setea `wms_access` y `wms_refresh` como cookies `HttpOnly`/`SameSite=Lax`, más `wms_csrf` para double-submit. El access token ya no se guarda en `localStorage`; el frontend reconstruye la sesión con `GET /api/auth/me` y cierra con `POST /api/auth/logout`.

- `Authorization: Bearer ...` y `?token=...` siguen aceptados para el visor de firmas, Swagger y enlaces existentes.
- Todo `POST`/`PUT`/`PATCH`/`DELETE` con cookie de sesión exige el header `X-CSRF-Token` igual a la cookie `wms_csrf`. Los clientes con Bearer están exentos.
- El refresh token ya no se devuelve en el body del login; viaja solo en la cookie.
- La sesión es deslizante: la ventana de inactividad es de 1 hora. Mientras haya actividad, el frontend renueva ambos tokens cada 5 minutos con el latido `useSesionActiva`; tras una hora sin actividad, el refresh responde 401 y se vuelve al login. Los tokens anteriores a este esquema (sin `iat`) se rechazan.
- En producción, `COOKIE_SECURE=true` y frontend/API en el mismo site (Caddy sirviendo `dist/` y proxy de `/api` y `/archivos`).

Antes de arrancar, aplicar las migraciones:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

## Migraciones

El esquema se versiona con Alembic. El repositorio incluye el baseline `5d2af1271821` y las migraciones posteriores (entre ellas la que agrega `clientes.direccion`). Consulta el head real con `alembic heads`.

```powershell
# Base nueva o vacía: crea todo el esquema y aplica las migraciones
.\.venv\Scripts\python.exe -m alembic upgrade head

# Base existente con las tablas pero sin historial: marca el baseline y actualiza
.\.venv\Scripts\python.exe -m alembic stamp --purge 5d2af1271821
.\.venv\Scripts\python.exe -m alembic upgrade head

# Estado y diferencias con los modelos
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic check
```

- `upgrade head` aplica solo las migraciones pendientes. En una base vacía crea todo el esquema.
- Si la base ya está en `5d2af1271821`, no hace falta `stamp`: `upgrade head` agrega únicamente la columna nueva.
- `stamp --purge 5d2af1271821` no crea tablas: úsalo solo cuando el esquema real ya coincide con ese baseline. Si la base no tiene historial o `alembic current` apunta a una revisión desconocida, este es el paso previo a `upgrade head`.
- **No uses `stamp --purge head` cuando hay migraciones pendientes**: marcaría la migración de dirección como aplicada sin crear la columna.
- Si `alembic current` ya muestra `53b0721a17ad` pero la columna `clientes.direccion` no existe, ejecuta `alembic downgrade -1` y luego `alembic upgrade head`; la migración es idempotente y vuelve a crear la columna.
- `alembic current` muestra la revisión aplicada y `alembic check` compara los modelos con la base.
- Para reiniciar el historial y empezar desde una base vacía, sigue [docs/REINICIO_BASE_DATOS.md](../docs/REINICIO_BASE_DATOS.md).

## Crear el admin inicial

Con `SETUP_TOKEN` configurado:

```powershell
$setup = ((Get-Content .env | Select-String '^SETUP_TOKEN=').Line -split '=',2)[1].Trim('"')
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/api/auth/setup-inicial' -Headers @{ setup_token = $setup }
```

Crea `admin / admin`. Cambia la contraseña después del primer ingreso. Si el admin ya existe, el endpoint solo lo informa. Si `SETUP_TOKEN` está vacío, responde 404.

## Tests

```powershell
cd wms_backend
.\.venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

También son compatibles con pytest:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
```

Los tests usan SQLite en memoria y no tocan la base real. Cubren:

- máquina de estados de la factura (En Tránsito, Recibida, Llegada Parcial, En Carga, Despacho Parcial, Entregado, Por Confirmar);
- aislamiento multi-tenant;
- importación de paquete idempotente;
- protección contra path traversal en ZIP;
- recepción por ítem y recepción/reversión masiva;
- cookies de sesión, CSRF, refresh, logout y compatibilidad del visor/imágenes;
- búsqueda, paginación, límites y aislamiento tenant de los listados.

## Estructura

```text
app/
  main.py              # FastAPI, CORS, /archivos (el esquema lo gestiona Alembic)
  database.py          # engine y sesión SQLAlchemy
  models.py            # tablas
  schemas.py
  security.py          # JWT, bcrypt, permisos
  auth_cookies.py      # cookies HttpOnly, CSRF y logout
  security_tenant.py   # filtros por cliente asignado
  pagination.py        # helpers de skip/limit y búsqueda LIKE
  utils.py             # guardado de archivos subidos
  routes/
    auth.py
    clientes.py
    contenedores.py
    despachos.py
    facturas.py
    importacion.py
    pagos.py
  services/
    excel_processor.py # procesamiento de Excel/PDF (no modificar)
    recalcular.py      # recálculo central de estados
alembic/
  versions/            # revisiones del esquema
templates/
  visor_firmas.html    # visor de firmas (ya no vive dentro de auth.py)
tests/
excel_processor_local.py # preprocesador local PySide6 (no forma parte de la API)
```

## Paginación y búsqueda (PERF-01)

Los listados principales filtran y paginan en SQL; el frontend ya no descarga la lista completa para filtrar en el navegador.

| Endpoint | Búsqueda / filtros |
|---|---|
| `GET /api/inventario/facturas` | `q` (N° factura, cliente, código o contenedor), `estado`, `contenedor`, `cliente` (código exacto), `solo_disponibles` |
| `GET /api/inventario/facturas/opciones` | Contenedores y clientes distintos con facturas visibles |
| `GET /api/inventario/factura/{id}` | Factura individual completa (detalle de Despachos) |
| `GET /api/inventario/clientes` | `q` por código o nombre |
| `GET /api/inventario/contenedores` | `q` por número interno o serial |
| `GET /api/inventario/contenedores/opciones` | Lista liviana para selectores |
| `GET /api/despachos/historial` | `q` por código, fecha, ruta, responsable, factura o cliente |
| `GET /api/legacy/panel` | `q`, `cliente`, `container`, `fecha_despacho`, `estado_firma`; devuelve resumen, filtros y página en una sola llamada |
| `GET /api/legacy/facturas` | Mismos filtros que `/panel`; solo la página de facturas |

Los clientes devuelven `telefono` y `direccion` tanto en el listado como en el perfil. La salida PDF/Excel de un despacho incluye una hoja adicional con las direcciones de los clientes que van en el camión. En `PUT /api/inventario/cliente/{id}`, si se omite `direccion` se conserva la anterior; enviar `null` o vacío la borra.

- `skip`/`limit` siguen funcionando. Con `limit > 0` se devuelve `{items,total,skip,limit}`; con `limit=0` se mantiene el array por compatibilidad.
- `limit` se acota a 100.
- Los filtros respetan el aislamiento multi-tenant; la búsqueda de Despachos por factura/cliente usa un `EXISTS` con el mismo filtro de tenant.
- Las consultas de Facturas, detalle de Contenedor y perfil de Cliente cargan relaciones con eager loading para evitar N+1.

## Pagos

Un pago se registra contra la **factura comercial** (`cliente_id + numero_factura`), no contra una fila de contenedor. Si la factura está dividida en varios contenedores, el total es la suma de las partes y el estado se replica en todas las filas.

- `GET /api/pagos/factura/{numero}`: resumen, contenedores, pagos y deuda.
- `POST /api/pagos/registrar/{numero}`: registra un pago.
- `DELETE /api/pagos/{pago_id}`: elimina un pago y recalcula el estado.

## Notas

- `excel_processor.py` y `excel_processor_local.py` son intocables: cualquier cambio en sus contratos rompe la importación.
- Las facturas pueden crearse sin ítems; no agregar validaciones que lo impidan.
- El esquema se gestiona con Alembic (`alembic upgrade head`); `main.py` ya no crea tablas.
- Al arrancar, si las tablas Legacy están vacías y existe `gestor_despachos.db`, se migra automáticamente (serializado) para que la pestaña Legacy no bloquee la primera visita.
- `SameSite=Lax` exige frontend y API en el mismo site. Si se cambia de dominio, revisar el diseño de cookies antes de desplegar.
- Rotar `SECRET_KEY`, `SETUP_TOKEN` y la contraseña de la base antes de desplegar.
