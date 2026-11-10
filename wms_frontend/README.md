# DAFANG WMS — Frontend

Vue 3 (Composition API) + Vite + Pinia + Vue Router.

## Requisitos

- Node.js 20 o superior.

## Instalación

```powershell
cd wms_frontend
npm install
```

## Configuración

En desarrollo, `src/config.js` usa URLs relativas (`API_URL=''`) y Vite hace proxy de `/api` y `/archivos` hacia el backend, de modo que frontend y API quedan en el mismo origen y las cookies `SameSite=Lax` funcionan. El destino del proxy se cambia con `VITE_PROXY_TARGET` (default `http://127.0.0.1:8000`):

```powershell
$env:VITE_PROXY_TARGET='http://127.0.0.1:8001'; npm run dev
```

Para producción, `VITE_API_URL` se fija en el build. Por defecto apunta a `http://127.0.0.1:8000` si no se define:

```env
VITE_API_URL=https://dafang.felgve.com
```

Si Caddy sirve `dist/` y hace `reverse_proxy` de `/api` y `/archivos`, también se puede compilar con `VITE_API_URL=` (vacío) para usar URLs relativas.

## Desarrollo

```powershell
npm run dev
```

Vite sirve la app en `http://localhost:5173` y hace fallback de `index.html`, por lo que las rutas como `/clientes/63218` funcionan al refrescar.

## Build

```powershell
npm run build
```

En producción, el servidor debe devolver `index.html` para cualquier ruta que no sea un archivo estático (history mode de Vue Router).

## Rutas

- `/login`
- `/facturas`
- `/inventario`
- `/clientes` y `/clientes/:codigo`
- `/contenedores` y `/contenedores/:numero`
- `/despachos`
- `/usuarios`

Cada ruta declara el permiso `mod_*`; el guard redirige a la primera vista permitida si falta.

## Paginación y búsqueda

Los listados de Facturas, Clientes, Contenedores y Despachos piden al backend solo la página visible (20 filas) con los filtros aplicados en SQL. El store conserva página, filtros y total:

```js
data.cargarFacturas({ page: 1, q: '9602', estado: '', contenedor: '' })
data.cargarClientes({ page: 2, q: '' })
data.cargarContenedores({ page: 1, q: '262' })
data.cargarHistorial({ page: 1, q: '2026-01' })
```

`Paginador.vue` es el control compartido. Los selectores y autocompletados usan endpoints puntuales (`/facturas/opciones`, `/contenedores/opciones`, `q` en clientes) para no depender de la página cargada. El detalle de un cliente, contenedor o despacho sigue trayendo su conjunto acotado por entidad.

## Estructura

```text
src/
  config.js                    # API_URL y lista de vistas
  router/index.js              # rutas y guard de permisos
  assets/styles/global.css     # CSS global (extraído de App.vue)
  composables/permisos.js      # defaults y etiquetas de permisos
  stores/auth.js               # sesión, permisos y logout
  stores/data.js               # listas paginadas, opciones y búsquedas puntuales
  components/
    Paginador.vue              # control de página compartido
    UsuariosModulo.vue         # orquestador de usuarios
    UsuarioFormModal.vue       # formulario/modal de usuario
    PermisosCheckboxes.vue     # matriz de permisos
    MultiClienteSelect.vue     # selector multi-cliente con búsqueda server-side
  App.vue                      # shell, login, navegación, toasts y visor de imágenes
```

## Notas

- La sesión vive en cookies `HttpOnly` (`wms_access`, `wms_refresh`) y el token CSRF en `wms_csrf`; no se guarda ningún token en `localStorage`.
- `src/stores/auth.js` renueva la sesión con `POST /api/auth/refresh` antes de montar el router (y usa `GET /api/auth/me` para reconstruir permisos); el logout llama a `POST /api/auth/logout`.
- `src/composables/useSesionActiva.js` implementa la sesión deslizante: con actividad renueva cada 5 minutos; tras una hora sin actividad, el refresh devuelve 401 y se vuelve al login.
- Las peticiones que modifican estado envían `X-CSRF-Token`; axios usa `withCredentials`.
- Las imágenes `/archivos/...` se autentican con la cookie. El visor de firmas conserva su propio `?token=` de 5 minutos.
- En producción con Caddy conviene compilar con `VITE_API_URL=https://dafang.felgve.com` (o vacío si se usan URLs relativas). El proxy de Vite solo existe en desarrollo.
- No hay tests de frontend todavía.
