# DAFANG WMS — Análisis técnico profundo

**Fecha del análisis:** 2026-11-03  
**Commit analizado:** `1a9bd01` — rama `wms_legacy`  
**Alcance:** `wms_backend` (FastAPI), `wms_frontend` (Vue 3), `docs/`, despliegue, tests y configuración.  
**Método:** lectura del código completo, ejecución de la suite (47 tests), build de producción, inspección de metadatos de SQLAlchemy, auditoría de dependencias y pruebas de concepto controladas en `/tmp` para los hallazgos de seguridad. **No se modificó código de la aplicación.**

> Este documento contiene hallazgos de seguridad accionables. No debe publicarse fuera del equipo ni subirse a un repositorio público mientras no se corrijan los puntos críticos.

> **Actualización 2026-11-05:** se incorporó el baseline `5d2af1271821` y la migración `53b0721a17ad`; el hallazgo C-01 (baseline ausente) queda corregido. El resto del documento sigue siendo una foto del commit `1a9bd01`.

---

## 1. Resumen ejecutivo

DAFANG WMS es una aplicación funcional y con una base técnica razonable: FastAPI + SQLAlchemy + PostgreSQL, Vue 3 + Pinia, cookies `HttpOnly` con CSRF, aislamiento multi-tenant en las lecturas, una máquina de estados de facturas cubierta por tests y una guía de despliegue detallada. Para el tamaño del equipo y del dominio, el nivel de estructura es bueno.

Sin embargo, el proyecto **no está listo para una instalación nueva, una recuperación ante desastres ni una exposición multi-cliente** sin corregir varios defectos críticos. Los tres más graves son:

1. **No existe el baseline de Alembic.** `alembic/versions/` no está en el repositorio y `alembic upgrade head` termina con código 0 sin crear ninguna tabla. Una instalación limpia arranca pero falla en la primera consulta. Los documentos que indican lo contrario están desactualizados.
2. **Hay una clave de API de DeepSeek real versionada** en `wms_backend/procesadorlocal/.env.example` desde el commit `c9de4cd`, presente en 9 commits de la historia.
3. **El control de archivos es explotable.** `/archivos` valida la carpeta del cliente sobre el segmento crudo de la URL, por lo que un usuario tenant puede leer firmas/fotos de otro cliente con `..`; además, el manifiesto del ZIP permite mover o borrar archivos arbitrarios del servidor (incluido `.env`) a través de rutas no validadas.

A esto se suman: escalada de privilegios con `mod_usuarios`, IDOR multi-tenant en mutaciones, XSS almacenado en el visor de firmas, token de visor que sirve como bearer global, endpoints de fotos huérfanas sin autenticación, ZIP bombs/event loop bloqueado, ausencia de índices en claves foráneas, N+1 en listados y exportaciones, y una configuración de build que apunta a `localhost`.

**Veredicto:** MVP funcional para una operación interna controlada, con deuda de seguridad y operación significativa. No recomendaría abrirlo a clientes externos ni desplegarlo desde cero hasta cerrar los hallazgos C-01 a C-06 y H-01 a H-04.

### 1.1 Top 10 riesgos

| ID | Severidad | Hallazgo | Impacto |
|---|---|---|---|
| C-01 | Crítico | Baseline de Alembic ausente | Instalación/restauración rota; `upgrade head` “exitoso” sin tablas |
| C-02 | Crítico | Clave DeepSeek versionada | Consumo/abuso de la API y filtración de datos a terceros |
| C-03 | Crítico | Traversal en `/archivos` | Un tenant lee firmas/fotos de otro cliente; acceso a `_Eliminadas` |
| C-04 | Crítico | Rutas del manifiesto sin validar | Lectura de `.env`/código y borrado arbitrario de archivos |
| C-05 | Crítico | Escalada vía `mod_usuarios` | Un operador se convierte en admin y toma el sistema |
| C-06 | Crítico | XSS almacenado + token de visor global | Robo de token, acciones como el usuario, persistencia 5 min renovables |
| H-01 | Alto | Fotos huérfanas sin autenticación | Enumeración de metadatos de contenedores/facturas/fotos |
| H-02 | Alto | ZIP bomb y event loop bloqueado | Caída del único worker por un ZIP grande |
| H-03 | Alto | IDOR tenant en escrituras | Un tenant con `editar` modifica facturas de otro cliente |
| H-04 | Alto | Permisos `mod_*` solo en la UI | Cualquier autenticado enumera clientes/contenedores/facturas |

### 1.2 Semáforo por dimensión

| Dimensión | Nota | Comentario |
|---|---:|---|
| Arquitectura | 6,5/10 | Separación por routers/servicios correcta; routers y servicios demasiado grandes |
| Seguridad | 3,5/10 | Buenas bases (cookies, CSRF, bcrypt, tenant en lecturas), pero con fallos críticos |
| Integridad de datos | 5/10 | Máquina de estados testeada; dinero en `float`, escrituras sin tenant, borrados no atómicos |
| Rendimiento | 4/10 | Sin índices en FKs, N+1, listados sin tope, exportaciones en memoria |
| Calidad y tests | 5/10 | 47 tests útiles pero sin cobertura de los módulos grandes ni del frontend |
| Operación/despliegue | 3/10 | Sin migraciones, sin CI, sin observabilidad, backups manuales |
| UX | 6/10 | Funcional y responsive; 68 `alert/confirm`, accesibilidad baja |
| Documentación | 6/10 | Extensa y útil, pero con desfases peligrosos (Alembic, scripts, `.xls`) |

---

## 2. Contexto y arquitectura

### 2.1 Stack y volumen

| Componente | Tecnología | Observaciones |
|---|---|---|
| Backend | Python 3.14 en el entorno analizado, FastAPI, SQLAlchemy 2.x, Alembic, Pydantic 2 | `requirements.txt` con mínimos `>=`, sin lockfile |
| Base de datos | PostgreSQL/Neon; SQLite en tests y demo | `pool_pre_ping`, `pool_recycle=300`, pool por defecto |
| Frontend | Vue 3.5, Vite 8, Pinia 2, Vue Router 4, Axios | JavaScript, sin TypeScript ni lint |
| Autenticación | JWT HS256, bcrypt, cookies HttpOnly + CSRF double-submit | Access 1 h, refresh 7 días |
| Archivos | Disco local `static/images`, `static/Facturas_Firmadas` | Sin object storage ni antivirus |
| Despliegue | systemd + Caddy en Ubuntu, frontend estático | Un solo worker uvicorn documentado |

**Volumen:** ~7.450 líneas Python en `app/`, ~2.580 en `procesadorlocal/`, ~6.180 líneas Vue, 77 endpoints, 15 tablas, 47 tests. La duplicación entre `app/services/excel_processor.py` y `procesadorlocal/excel_processor_local.py` es alta (~57% de líneas idénticas según la comparación AST/difflib).

### 2.2 Arquitectura del backend

```
Caddy (TLS, /api, /archivos, SPA)
        │
        ▼
FastAPI app (main.py)
  ├─ dependencia global CSRF (auth_cookies.verificar_csrf)
  ├─ CORS
  ├─ /archivos (auth + tenant + permisos por prefijo)
  ├─ /api/auth ............ login, refresh, me, logout, usuarios, visor
  ├─ /api/inventario ...... facturas, clientes, contenedores, importación
  ├─ /api/despachos ....... choferes, viajes, firmas, exportaciones
  ├─ /api/pagos ........... cobranza por factura comercial (sin UI)
  └─ /api/legacy .......... histórico SQLite → PostgreSQL, visor de firmas
        │
        ▼
SQLAlchemy Session → PostgreSQL/Neon
        │
        ├─ static/images/<cliente>/<factura>/...
        └─ static/Facturas_Firmadas/<cliente>/...
```

Capas reales:

- **Routers** (`app/routes/*.py`): validación de entrada, reglas de negocio y serialización a `dict`. Varios superan 400 líneas y mezclan dominio, permisos y filesystem.
- **Servicios** (`app/services/`): `excel_processor.py` (importación Excel/PDF/OCR), `legacy_db.py` (migración y consultas legacy), `recalcular.py` (máquina de estados).
- **Seguridad** (`security.py`, `auth_cookies.py`, `security_tenant.py`): JWT, permisos, cookies, CSRF y filtro por cliente.
- **Infraestructura**: `database.py`, `models.py`, `pagination.py`, `utils.py`, `templates/visor_firmas.html`.

No hay capa de repositorios, `response_model` ni contratos Pydantic para las respuestas: los routers devuelven diccionarios construidos a mano. Esto facilita el desarrollo inicial pero impide validar y documentar el contrato, y explica parte de la deriva entre backend y frontend.

### 2.3 Arquitectura del frontend

`App.vue` funciona como shell: login, cabecera, navegación por permisos, visor de imágenes con zoom, toasts e interceptores de Axios. El router solo declara rutas vacías (`EmptyView`); la vista real se decide con `route.meta.vista` y los módulos se montan con `v-if` + `v-show`, manteniéndolos vivos.

- **Estado:** `auth` (sesión, permisos, CSRF en memoria) y `data` (listas paginadas, filtros y caché de facturas). El resto es estado local.
- **API:** Axios global con `withCredentials`, URLs por template literal en 14 archivos; `backendUrl` se pasa como prop por varios niveles. No hay cliente API tipado.
- **Fortalezas:** sin `v-html` en el SPA, guardas de ruta, debounce de 250 ms, contadores `seq` contra respuestas fuera de orden, `single-flight` de refresh, diseño responsive.
- **Debilidades:** componentes de 780-874 líneas, 68 `alert/confirm`, sin tests, sin lint/TS, sin error boundary, sin vista 404, accesibilidad baja y bundle único de 319 KB.

---

## 3. Modelo de dominio y datos

### 3.1 Entidades principales

| Tabla | Rol | Relaciones clave |
|---|---|---|
| `clientes` | Directorio comercial | 1-N `facturas_inventario`, `pagos_factura` |
| `contenedores` | Viaje/contenedor físico | 1-N facturas, paquetes importados, fotos huérfanas |
| `facturas_inventario` | Factura por contenedor | N-1 cliente/contenedor; 1-N ítems, pagos, detalles |
| `items_factura` | Cajas/artículos | N-1 factura |
| `choferes` | Conductores | 1-N despachos |
| `despachos_camion` | Camión/salida | 1-N detalles |
| `detalles_despacho` | Factura cargada en un camión | N-1 despacho/factura |
| `pagos` | Pago legado por fila de factura | N-1 factura (sin uso) |
| `pagos_factura` | Pago por factura comercial | N-1 cliente; clave lógica `(cliente, número)` |
| `usuarios` | Cuentas y permisos | `codigo_cliente_asignado` como texto separado por comas |
| `paquetes_importados` | Idempotencia del ZIP | N-1 contenedor; único `(hash, contenedor)` |
| `legacy_*` | Histórico migrado | Espejo de SQLite; identidad por nombre de cliente |

### 3.2 Máquina de estados de la factura

`recalcular_estado_factura` (`wms_backend/app/services/recalcular.py`) define los estados efectivos:

| Estado | Condición |
|---|---|
| `En Tránsito` | Sin recepción y contenedor no recibido |
| `Por Confirmar` | Contenedor recibido, factura sin cajas recibidas |
| `Llegada Parcial` | `0 < recibidas < esperadas` |
| `Recibida` | `recibidas >= esperadas` |
| `En Carga` | Existe al menos un despacho en estado `En Carga` |
| `Despacho Parcial` | Despachadas > 0 y menores que recibidas |
| `Entregado` | Despachadas >= recibidas |
| `No Recibido` | Marcada manualmente; recibidas = 0 |

La lógica está cubierta por 8 tests y es uno de los puntos más sólidos. Aun así:

- `DespachoCamion.estado` es texto libre; `cambiar_estado_despacho` acepta cualquier valor (`wms_backend/app/routes/despachos.py:335`). Un estado como `Anulado` haría que `recalcular_estado_factura` contara las cajas como despachadas y marcara `Entregado`/`Despacho Parcial`.
- `actualizar_factura` permite fijar `cantidad_recibida` sin recalcular ítems ni estado (`wms_backend/app/routes/facturas.py:188`).
- `eliminar_item` no ajusta `cantidad_esperada` (`wms_backend/app/routes/facturas.py:331`).
- `recibir_item` acepta cantidades negativas o superiores a la cantidad del ítem (solo hay validación de contenedor en tránsito).
- Editar la cantidad de un ítem ajusta la factura, y editar luego la factura puede pisar ese ajuste (doble ajuste frontend/backend).

### 3.3 Debilidades estructurales del modelo

1. **Dinero en `Float`.** `monto_mercancia`, `monto_total` y pagos usan `float`; se redondea a 2 decimales y se compara con una tolerancia absoluta de 0.1 (`wms_backend/app/routes/pagos.py:18`). Para cobranza se recomienda `Numeric(12,2)`/`Decimal` y tolerancia relativa o cero.
2. **Identidad de factura incompleta.** `UniqueConstraint("numero_factura", "contenedor_id")` impide representar el mismo número para dos clientes en el mismo contenedor; a la vez, la importación busca por número+contenedor e ignora el cliente, por lo que fusiona facturas homónimas de clientes distintos. La clave de negocio debería incluir `cliente_id` (o un identificador comercial explícito).
3. **Tenant como string.** `Usuario.codigo_cliente_asignado` es un CSV sin FK ni tabla puente. No hay integridad referencial, el cambio de código de un cliente deja usuarios huérfanos y el filtro legacy usa el **nombre** del cliente, no el código.
4. **Sin índices en claves foráneas.** PostgreSQL no indexa FKs automáticamente. Faltan índices en `facturas_inventario.cliente_id`, `facturas_inventario.contenedor_id`, `items_factura.factura_id`, `detalles_despacho.despacho_id`, `detalles_despacho.factura_id`, `pagos.factura_id` y `paquetes_importados.contenedor_id`. Es el problema de rendimiento más fácil de corregir y el de mayor impacto.
5. **Estados y tipos libres.** `estado_llegada`, `estado_pago`, `rol`, `metodo_pago` y `Contenedor.estado` son `String` sin CHECK/enum. La UI y el backend mantienen listas duplicadas.
6. **Zona horaria inconsistente.** Los modelos usan `utcnow()` naive (`wms_backend/app/models.py:8`), pero los despachos usan `datetime.now()` local (`wms_backend/app/routes/despachos.py:438` en adelante) y los reportes filtran por fecha local. Si el servidor está en UTC (habitual), un despacho de las 20:00 en Caracas se registra al día siguiente y el balance diario se desplaza.
7. **Borrados no atómicos.** Se eliminan archivos físicos antes del `commit` de la base (`facturas.py:254`, `contenedores.py:192`, `despachos.py:386`). Un fallo de base deja archivos borrados sin posibilidad de recuperación y filas inconsistentes.
8. **Sin auditoría.** No hay tabla de eventos ni campos `created_by`/`updated_by`/`deleted_at`. No se puede responder “quién cambió el monto”, “quién borró la firma” o “quién reabrió el camión”.

---

## 4. API y autorización

### 4.1 Inventario

| Módulo | Endpoints | Protección global |
|---|---:|---|
| `/api/auth` | 12 | Mixta; usuarios con `requerir_admin`; visor público |
| `/api/inventario` (facturas) | 19 | Por endpoint; lecturas solo `get_current_user`; escrituras `editar/eliminar` |
| `/api/inventario` (clientes) | 5 | Router con `get_current_user`; escrituras por permiso |
| `/api/inventario` (contenedores) | 7 | Router con `get_current_user`; escrituras por permiso |
| `/api/inventario` (importación) | 3 | Router con `crear` o `editar` |
| `/api/despachos` | 19 | Router con `mod_despachos` **o** `editar`; endpoints refuerzan |
| `/api/pagos` | 3 | Router con `editar`; borrado con `eliminar` |
| `/api/legacy` | 7 | Router con `mod_legacy`; subida con `editar`/`crear` |
| `/archivos` + `/` | 2 | `/archivos` autenticado; `/` público |

Total: **77 endpoints**.

### 4.2 Matriz de autorización: lo que se declara vs. lo que se aplica

| Capacidad | UI | Backend | Veredicto |
|---|---|---|---|
| Ver facturas | `mod_facturas` | Cualquier autenticado | **Brecha**: `mod_facturas` no se exige |
| Ver clientes | `mod_clientes` | Cualquier autenticado | **Brecha** |
| Ver contenedores | `mod_contenedores` | Cualquier autenticado | **Brecha** |
| Ver despachos | `mod_despachos` | `mod_despachos` **o** `editar` | Aceptable si `editar` es staff; conviene separar |
| Ver pagos | No hay UI | `editar` | **Brecha funcional**: un lector no puede cobrar/consultar |
| Gestionar usuarios | `mod_usuarios` | Admin **o** `mod_usuarios` | **Crítico**: `mod_usuarios` equivale a admin |
| Editar facturas | `editar` | `editar`, sin tenant | **IDOR** si un tenant recibe `editar` |
| Eliminar facturas | `eliminar` | `eliminar`, sin tenant | **IDOR** |
| Ver firmas | `ver_firmas` | `ver_firmas` en `/archivos` y visor | Correcto salvo traversal |
| Ver fotos de factura/ítem | `ver_foto_*` | `ver_foto_*` en `/archivos` | Correcto salvo traversal |
| Importar | `crear` | `crear`/`editar` | Correcto |

### 4.3 Autenticación y sesión

Flujo actual:

1. `POST /api/auth/login` valida con bcrypt, genera access (1 h), refresh (7 d) y CSRF; setea `wms_access` (HttpOnly, `/`), `wms_refresh` (HttpOnly, `/api/auth`) y `wms_csrf` (legible por JS).
2. El SPA reconstruye la sesión con `GET /api/auth/me`; si 401, llama a `/refresh` y reintenta.
3. Axios añade `X-CSRF-Token` en mutaciones; el backend exige el header cuando hay cookie de sesión y no hay `Authorization`.
4. Logout borra cookies, pero no revoca tokens.

**Problemas:**

- **Sin revocación.** Un refresh token robado sigue siendo válido 7 días. Cambiar contraseña, desactivar/renombrar un usuario o hacer logout no invalida los JWT ya emitidos. No hay `jti`, lista negra ni `token_version`.
- **Sin rotación de refresh.** El refresh no rota; no hay detección de reutilización.
- **“5 minutos” del visor es solo cliente.** El JWT del visor expira a 5 min, pero `/renovar-token-visor` lo renueva sin rate limit y el temporizador de inactividad vive en JavaScript; un script puede mantenerlo vivo indefinidamente.
- **Token de visor sin tipo/scope.** `crear_token_temporal_visor` no añade `type` (`auth.py:68`); `get_current_user` solo rechaza `type=="refresh"` (`security.py:111`), así que el token del visor es un bearer completo para toda la API.
- **Token en query.** `get_current_user` acepta `?token=` en cualquier endpoint (`security.py:96`). Se usa para `<img src>` del visor, pero queda en logs, historial y `Referer`.
- **Cookies por defecto inseguras.** `COOKIE_SAMESITE` cae a `none` y `COOKIE_SECURE` a `false` si faltan variables (`auth_cookies.py:26-29`); la combinación es inválida en navegadores modernos y peligrosa si se despliega sin `.env` completo.
- **Sin política de contraseñas.** Mínimo 8 caracteres, sin complejidad, sin caducidad, sin autoservicio de cambio (solo un admin puede cambiarla), sin MFA ni bloqueo por intentos. El admin inicial es `admin/admin`.
- **Sin auditoría de accesos.** No hay registro de logins fallidos, IP, user-agent o cambios de permisos.

---

## 5. Seguridad

### 5.1 Modelo de amenazas considerado

Actores: visitante no autenticado, usuario tenant (cliente/broker), operador de almacén con `crear/editar/eliminar`, administrador, proveedor que envía Excel/PDF, insider y atacante con un clon del repositorio.

Superficies: login, API autenticada, `/archivos`, visor HTML, importación ZIP/Excel, exportaciones, SQLite legacy, base de datos y despliegue.

### 5.2 Hallazgos críticos

#### C-01 — No hay baseline de Alembic; las instalaciones nuevas no crean el esquema

**Evidencia**

- `wms_backend/alembic/` contiene solo `env.py`, `README` y `script.py.mako`; **no existe `alembic/versions/`**.
- El commit `b42635c` (“Alembic Initial”) eliminó las cuatro revisiones anteriores (`0e41d3d…`, `bffe5fc…`, `db86dd4…`, `e4a1b9c…`) y agregó `docs/REINICIO_BASE_DATOS.md`, pero el baseline nuevo nunca se generó ni se commiteó.
- No hay `Base.metadata.create_all()` en el arranque.
- Verificado: `DATABASE_URL=sqlite:////tmp/wms_check.db alembic upgrade head` termina con código 0 y **no crea el archivo ni las tablas**; `alembic heads` no devuelve revisiones.
- `wms_backend/README.md`, `DEPLOY.md` y `docs/REINICIO_BASE_DATOS.md` instruyen `alembic upgrade head` y asumen el baseline.

**Impacto**

- Una instalación nueva, un entorno de staging o una restauración tras desastre arrancan la API pero fallan en la primera consulta (`relation does not exist`). El comando de migración “pasa”, lo que retrasa el diagnóstico.
- Los tests no lo detectan porque crean el esquema con `Base.metadata.create_all` en SQLite.
- La base actual de producción puede seguir funcionando si ya tenía las tablas, pero el repositorio no puede recrearlas.

**Remediación**

1. Crear una base vacía de staging, apuntar `DATABASE_URL` y generar **un** baseline con `alembic revision --autogenerate -m "initial_schema"`.
2. Revisar el archivo: 15 tablas, FKs, `UniqueConstraint`, índices; añadir los índices de FK que faltan (ver H-08).
3. Commitear `alembic/versions/*.py`, ejecutar `alembic upgrade head` en limpio y `alembic check` en CI.
4. Añadir un *fail-fast* al arranque: si `alembic_version` no existe o la versión no es la esperada, registrar un error claro y negarse a arrancar (o exponer un healthcheck que falle).
5. Corregir la documentación y eliminar la instrucción de `stamp --purge` como atajo general.

#### C-02 — Clave de API real versionada en Git

**Evidencia**

- `wms_backend/procesadorlocal/.env.example:1` contiene una clave con formato real de DeepSeek (`sk-…`, valor redactado en este informe).
- Aparece en 9 commits desde `c9de4cd` (“excel_processor_local_deepseek”); cualquier clon, fork, backup o caché de CI la conserva.
- El procesador local la usa para traducir descripciones de productos (`procesadorlocal/excel_processor_local.py:715-802`). El backend no la usa, pero eso no reduce el riesgo.

**Impacto**

- Consumo fraudulento de la cuenta, costos y posible filtración de descripciones comerciales a terceros.
- Aunque el remoto parece privado (GitHub pidió credenciales), la clave está en el historial y en copias locales; la rotación es obligatoria.

**Remediación**

1. **Revocar y rotar la clave ahora** en el panel de DeepSeek.
2. Reemplazar el valor por un placeholder en `.env.example` y cargar la clave desde un gestor de secretos o variable de entorno local.
3. Purgar el historial (`git filter-repo --path wms_backend/procesadorlocal/.env.example --invert-paths` o BFG), forzar el push y pedir a todos los clones que rehagan el checkout.
4. Invalidar cachés de CI y cualquier artefacto que incluya el archivo.
5. Añadir escaneo de secretos (gitleaks/trufflehog) en pre-commit y CI.

#### C-03 — Traversal en `/archivos`: fuga entre clientes y acceso a archivadas

**Evidencia**

- `obtener_archivo_protegido` toma `carpeta_cliente = partes[2]` del **segmento crudo** de la URL (`wms_backend/app/main.py:105`) y luego resuelve el archivo con `realpath` por separado (`main.py:88-90`).
- El control de tenant compara ese segmento crudo (`main.py:116-123`), no la ruta resuelta.
- Verificado con un usuario tenant `13598`:
  - `static/Facturas_Firmadas/13598/../82715/ajena.jpg` → `200`, sirve el archivo de `82715`.
  - `static/Facturas_Firmadas/13598/../_Eliminadas/archivada.jpg` → `200`, evade el bloqueo de fotos archivadas.
  - Lo mismo aplica a `static/images/...`.
- El bloqueo de `_Eliminadas` también compara el segmento crudo (`main.py:109`).

**Impacto**

- Un usuario de un cliente con `ver_firmas` o `ver_foto_*` puede leer firmas/fotos de otros clientes si conoce o adivina el nombre. Las firmas legacy tienen nombres predecibles (`NO.<factura>.jpg`), así que el ataque es realista.
- Se pueden leer fotos archivadas que el sistema pretende ocultar.
- Combinado con C-04, sirve para exfiltrar archivos movidos a `static/images`.

**Remediación**

- Resolver la ruta **antes** de autorizar: `ruta_resuelta = Path(base, ruta).resolve()`; rechazar cualquier segmento `.`/`..`, barras invertidas o `%2f`; comprobar `commonpath` contra la carpeta del cliente resuelta, no contra la base global.
- Derivar `carpeta_cliente` del path relativo ya resuelto (`ruta_resuelta.relative_to(base).parts[0]`).
- Normalizar `_Eliminadas` con `normcase` y bloquearla antes de resolver.
- Añadir tests de traversal para `/archivos` (tenant propio, `..` a otro cliente, `_Eliminadas`, `_huerfanas`, symlinks).
- Servir solo extensiones de imagen permitidas y con `Content-Type` fijo + `X-Content-Type-Options: nosniff`.

#### C-04 — Rutas del manifiesto sin validar: lectura y borrado arbitrario de archivos

**Evidencia**

- `upload-paquete` inserta `huerfanas[].ruta_foto` tal cual viene del `manifest.json` (`wms_backend/app/routes/importacion.py:166-172`) y `facturas[].foto_factura_url`/`items[].foto_articulo_url` sin validar.
- `asignar_foto_huerfana` mueve `ruta_foto` con `shutil.move` a `static/images/<cliente>/<factura>/` (`wms_backend/app/routes/facturas.py:529-620`).
- `eliminar_factura`, `eliminar_contenedor` y `eliminar_huerfana` hacen `os.remove` sobre rutas guardadas en base (`facturas.py:254-285`, `contenedores.py:192-255`, `facturas.py:623`).
- Verificado: se creó una fila huérfana apuntando a `/tmp/.../privado/.env`, se llamó `asignar_foto_huerfana` y el archivo terminó en `static/images/CLI1/F1/.env` con su contenido intacto. También se verificó que `eliminar_factura` borra un archivo arbitrario apuntado por `foto_factura_url`.

**Impacto**

- Un operador con `crear`/`editar` (o un ZIP manipulado) puede leer `.env` (con `SECRET_KEY`, `DATABASE_URL`), código fuente, backups o claves, moverlos a una carpeta servida por `/archivos` y descargarlos.
- Con `eliminar`, puede borrar archivos arbitrarios accesibles por el usuario del servicio (denegación de servicio / destrucción de evidencia).
- Si un tenant recibe `editar`, la cadena también cruza clientes.

**Remediación**

- **No aceptar rutas en el manifiesto.** Aceptar solo nombres/IDs y generar las rutas en el servidor; el manifiesto debe referenciar entradas del ZIP, no rutas del filesystem.
- Validar cada ruta con una función única `ruta_bajo(base, valor)` que resuelva, rechace `..`/absolutas y verifique `is_relative_to(base)`.
- Nunca usar una ruta de base de datos para `os.remove`/`shutil.move` sin esa validación.
- Guardar archivos con nombres generados (`uuid`) y extensión derivada del contenido (magic bytes).
- Añadir tests con manifiestos maliciosos para foto de factura, ítem y huérfana.

#### C-05 — Escalada de privilegios con `mod_usuarios` (y autopromoción)

**Evidencia**

- `requerir_admin` acepta `rol=="admin"` **o** `mod_usuarios` (`wms_backend/app/security.py:130-133`).
- `crear_usuario` permite `rol="admin"` sin restricción adicional (`auth.py:393`).
- `actualizar_usuario` permite cambiar el rol; la única salvaguarda impide degradar/desactivar al admin actual, pero no impide que un usuario con `mod_usuarios` se asigne `admin` a sí mismo (`auth.py:425-460`).
- Verificado: un usuario `visor` con `{"mod_usuarios": true}` llamó a `actualizar_usuario` sobre su propio id con `rol="admin"` y quedó con todos los permisos.
- La UI expone el checkbox “Usuarios” (`PermisosCheckboxes.vue`) y el rol “Administrador Total” (`UsuarioFormModal.vue`).

**Impacto**

- `mod_usuarios` es, en la práctica, administrador total. Un admin que lo concede pensando en “gestión de usuarios” entrega el sistema completo.
- La autopromoción hace que la brecha no dependa de crear un usuario nuevo.
- No queda auditoría de quién cambió el rol.

**Remediación**

- Exigir `rol=="admin"` real para todo `/api/auth/usuarios` (o crear un permiso separado y no permitir asignar `admin` desde él).
- Solo un admin puede asignar/retirar el rol `admin`; prohibir cambiar el propio rol y el propio estado.
- Registrar cada alta/modificación/borrado de usuario en una tabla de auditoría.
- Añadir tests de autorización para cada endpoint de usuarios.

#### C-06 — XSS almacenado en el visor de firmas y token de visor demasiado amplio

**Evidencia**

- `templates/visor_firmas.html` construye tarjetas con `innerHTML` interpolando `f.contenedor`, `f.codigo_despacho`, `f.fecha`, `f.hora`, `f.responsable`, `data.contenedores.join(', ')` y `f.url_firma` (`visor_firmas.html:391,402-420`).
- Esos valores vienen de texto libre: `Cliente.nombre`, `Contenedor.numero_interno`, `LegacyCliente.nombre`, `fecha_despacho` y rutas. Un nombre con `<img src=x onerror=...>` se ejecuta en el origen del WMS.
- El visor guarda el token en `localStorage` (`visor_firmas.html:212-241`) y lo envía en `Authorization` y en `?token=` de las imágenes (`:397-414`).
- El token del visor no tiene `type`/scope y `get_current_user` lo acepta como bearer global (ver 4.3); se renueva con `/renovar-token-visor` sin rate limit.
- No hay CSP ni `X-Content-Type-Options` en la respuesta HTML (`auth.py:365-373`).

**Impacto**

- Un proveedor puede enviar un Excel con un nombre de cliente malicioso; al importarlo, un admin que abra el visor desde el Excel ejecuta el script. El script lee el token de `localStorage` y lo usa contra toda la API durante 5 minutos, renovables.
- Aun sin Excel, cualquier usuario con permiso para crear/renombrar clientes o contenedores puede almacenar el payload.
- El token también queda en logs del proxy, historial y `Referer`.

**Remediación**

- Construir el DOM con `textContent`/`createElement` o escapar todos los valores; nunca interpolar datos de base en `innerHTML`.
- Añadir CSP (`default-src 'self'; img-src 'self' data:; script-src 'self' 'nonce-...'`) y `X-Frame-Options: DENY`/`frame-ancestors 'none'`.
- Acotar el token: `type="visor"`, `aud="firmas"`, TTL corto, `jti` revocable, límite de renovaciones y rate limit.
- No guardar el token en `localStorage`; usar cookie `HttpOnly` o `fetch` + `blob:` para las imágenes.
- Permitir `?token=` solo en `GET /archivos` y con URLs firmadas de un solo uso.
- `rel="noopener"` en enlaces `target="_blank"`.

### 5.3 Hallazgos altos

#### H-01 — Endpoints de fotos huérfanas sin autenticación

`GET /api/inventario/contenedor/{numero}/fotos-huerfanas`, `GET /api/inventario/contenedor-id/{id}/fotos-huerfanas` y `GET /api/inventario/factura/{id}/fotos-huerfanas` no tienen dependencia de autenticación ni permiso, y el router de facturas se incluye sin dependencia global (`main.py:141`). Verificado: sin cookie ni bearer, los dos primeros devuelven `200` con rutas, `numero_ocr` y `fila_excel`. El tercero devuelve `404` si no existe la factura, pero también es público.

**Impacto:** enumeración de contenedores/facturas y metadatos de fotos; recon para C-03/C-04.

**Fix:** añadir `Depends(get_current_user)` + permiso de módulo y filtro tenant; devolver IDs en lugar de rutas absolutas.

#### H-02 — ZIP bomb, cargas sin límite y event loop bloqueado

- `upload-paquete` lee el ZIP completo en memoria (`importacion.py:27`), itera entradas y hace `z.read(member)` sin comprobar tamaño descomprimido, número de entradas ni total (`:68-79`).
- Es `async def` pero hace ZIP + disco + base de datos de forma síncrona en el event loop (`:18-181`); un ZIP grande bloquea el único worker.
- `MAX_FILE_BYTES = 1000 MB` en el procesador Excel (`excel_processor.py:47`) es demasiado alto y no se aplica al ZIP.
- `legacy.py:117` lee la foto completa antes de comprobar 15 MB.
- `subir-firma-detalle` y `pagos` no limitan tamaño ni validan contenido.

**Impacto:** un usuario con `crear/editar` puede tumbar la API (OOM o bloqueo) con un ZIP comprimido pequeño; también puede llenar el disco.

**Fix:** límites de tamaño comprimido/descomprimido, número de entradas y relación de compresión; streaming a temporal; `run_in_threadpool`; cuotas por usuario; timeouts; validar `Content-Length` antes de `read()`.

#### H-03 — IDOR multi-tenant en mutaciones de facturas/ítems

`PUT/DELETE /factura/{id}`, `PUT/DELETE /item/{id}`, `/factura/{id}/no-recibido`, `/facturas/recepcion-masiva` y `/facturas/revertir-masiva` solo exigen `editar/eliminar`, sin `aplicar_filtro_tenant` (`facturas.py:188,254,289,331,401,642,664`). La UI solo muestra lo propio, pero un tenant al que se le conceda `editar` puede modificar facturas ajenas por ID.

**Fix:** cargar la factura con el filtro tenant en cada mutación; comprobar pertenencia antes de modificar; tests con dos tenants.

#### H-04 — Los permisos `mod_*` no se aplican en las lecturas

`main.py:145-146` incluye clientes y contenedores solo con `get_current_user`; facturas no tiene dependencia global y sus GET solo piden autenticación. Un usuario con únicamente `mod_facturas` puede listar clientes/contenedores por API, y un usuario con `editar` accede a despachos sin `mod_despachos`.

**Fix:** dependencia de módulo en cada router/GET (`mod_facturas`, `mod_clientes`, `mod_contenedores`); separar `ver_despachos` de `editar`; tests de matriz de permisos.

#### H-05 — Ciclo de vida de sesión sin revocación ni rotación

Access 1 h, refresh 7 días, sin `jti`/blacklist/rotación. Logout solo borra cookies; cambiar contraseña, desactivar o renombrar un usuario no invalida JWT. El refresh token robado es válido una semana. No hay timeout de inactividad en el SPA.

**Fix:** refresh rotativo con detección de reuso, `token_version` o `password_changed_at`, revocación en logout/cambio de contraseña, TTL más corto, rate limit en refresh y renovación del visor, timeout de inactividad y advertencia.

#### H-06 — Cargas sin validación de contenido y MIME

`subir_firma_detalle` deriva la extensión del nombre del archivo (`despachos.py:574-611`) y `registrar_pago` hace lo mismo (`pagos.py:159-231`), sin magic bytes ni límite. `guardar_uploadfile` siempre guarda `.jpg` pero no valida el contenido. `/archivos` sirve con el MIME que deduce de la extensión. Un `.html` subido como “firma” o “comprobante” se sirve como `text/html` y ejecuta JavaScript en el origen del WMS.

**Fix:** validar magic bytes (jpg/png/webp/pdf), re-encodear imágenes, límite de tamaño, extensión derivada del tipo, `Content-Type` fijo, `Content-Disposition: attachment` o `nosniff`, y no permitir HTML/SVG.

#### H-07 — Importación: fusión entre clientes, duplicados y commits parciales

- `upload-paquete` busca la factura por `numero_factura + contenedor_id`, sin `cliente_id` (`importacion.py:110-113`). Si dos clientes usan el mismo número en el mismo contenedor, los ítems/montos de B se suman a A.
- Reimportar un Excel editado (hash nuevo) **suma** cantidades/CBM/monto a la factura existente (`excel_processor.py:1575-1586`); no hay confirmación ni versión.
- `procesar_excel_china` hace `commit()` antes de procesar el PDF; si el PDF falla, el Excel ya quedó persistido y el reintento se salta por `import_hash`, dejando las fotos del PDF sin asociar.
- `import_hash` solo se asigna a facturas nuevas; si todas las facturas ya existían, no queda marcador de importación.
- `ws.active` en el servidor vs. `worksheets[0]` en el local: un libro con otra pestaña activa puede procesar 0 filas y devolver “éxito”.
- `.xls` se acepta en la ruta pero `validate_file` solo admite `.xlsx/.xlsm`; el usuario recibe un 500.
- El manifiesto no tiene esquema: un `KeyError` produce 500 con imágenes ya escritas y sin limpieza.

**Impacto:** datos financieros incorrectos, facturas fusionadas entre clientes, pérdida de fotos y reintentos que no reparan.

**Fix:** clave de negocio con cliente; esquema Pydantic/JSON Schema para el manifiesto; staging y transacción por archivo; `ON CONFLICT`/idempotencia explícita; no sumar sin confirmación; validar el libro/pestaña; tests con Excel reales.

#### H-08 — Índices y N+1

Faltan índices en FKs (ver 3.3). Además:

- `GET /contenedores` itera `c.facturas` y `factura.cliente` por contenedor (N+1; `contenedores.py:26-56`).
- `GET /despachos/historial`, `GET /firmas-factura` y los exports cargan relaciones por lazy (`despachos.py:173`, `auth.py:289-312`, `contenedores.py:258`).
- `recalcular_estado_factura` hace una consulta por factura en bucles de recepción/despacho.
- El detalle de despacho en el frontend hace 1 + N peticiones de facturas.
- `GET /facturas` y otros aceptan `limit=0` (sin límite) y devuelven toda la tabla; `skip` sin tope.

**Impacto:** latencia y memoria crecientes; a decenas de miles de facturas/ítems, los listados y reportes se vuelven inutilizables.

**Fix:** índices en FKs y compuestos; `selectinload/joinedload` en todos los listados; límite por defecto y máximo; endpoint bulk de facturas para despachos; medir con `EXPLAIN (ANALYZE)` y pruebas de carga.

#### H-09 — Zona horaria inconsistente

`utcnow()` para modelos, `datetime.now()` para despachos y reportes por fecha. En un servidor UTC, la fecha de un despacho nocturno en Caracas cambia de día. El balance diario, los filtros y las exportaciones pueden asignar cajas al día equivocado.

**Fix:** almacenar UTC (`timestamptz`/aware), convertir a `America/Caracas` en los bordes y en los reportes; inyectar el reloj para tests; documentar la zona del servidor.

#### H-10 — El export “legacy” incluye datos vivos y omite `mod_despachos`

`/api/legacy/excel-firmas-global` llama directamente a `exportar_firmas_jefe_global` (`legacy.py:153-162`), que recorre despachos vivos y montos (`despachos.py:635-648`). Un usuario con `mod_legacy + ver_firmas` puede exportar la operación actual sin `mod_despachos`. Además, el Excel suma legacy y vivo bajo la misma clave `(cliente, factura)`, duplicando montos/envíos cuando una factura existe en ambos.

**Fix:** extraer un servicio de exportación, exigir `mod_despachos` o separar “export legacy” de “export global”, y no sumar fuentes con claves distintas.

#### H-11 — El build de producción apunta a `localhost` por defecto

`wms_frontend/src/config.js:6` usa `http://127.0.0.1:8000` si no se define `VITE_API_URL`. El `dist/` actual contiene esa cadena. Si se despliega sin definir la variable (o se usa `VITE_API_URL=` mal entendido), el navegador del usuario intentará conectarse a su propio `localhost`, fallará por mixed content/CORS y la app quedará inservible.

**Fix:** default `''` (URLs relativas) y fallar el build si en producción no hay `VITE_API_URL` o no es del mismo origen; documentar el build con `VITE_API_URL=` vacío tras Caddy; verificar el bundle en CI.

#### H-12 — Inyección de fórmulas en exportaciones Excel

Las exportaciones escriben descripciones, notas, nombres y rutas en celdas (`despachos.py:854+`, `contenedores.py:257+`). Verificado: openpyxl marca como fórmula (`data_type='f'`) todo string que empieza por `=`; los prefijos `+`, `-`, `@` se guardan como texto en XLSX, pero son vectores conocidos al reimportar/convertir el archivo en Excel/CSV. Los datos provienen de Excel de proveedores y de campos libres, así que un valor `=HYPERLINK(...)` se exporta como fórmula ejecutable al abrir el archivo.

**Fix:** neutralizar todo valor que empiece por `=`, `+`, `-` o `@` (prefijo `'` o `cell.data_type='s'`), validar y testear con cadenas maliciosas.

### 5.4 Hallazgos medios y bajos (resumen)

- **Pagos incompletos:** los 3 endpoints de `/api/pagos` no se usan en el frontend; `estado_pago` no se muestra ni se recalcula si no se llama al resumen. La funcionalidad de “cobranzas” del README no existe en la UI.
- **`GET /api/pagos/factura/{n}` escribe en base:** `_marcar_estado` + `commit()` en un GET (`pagos.py:115-155`). Viola la semántica de GET y puede fallar en réplicas de solo lectura.
- **Dinero en `float`** y tolerancia absoluta de 0.1; redondeos acumulativos.
- **Estados libres** en despachos/contenedores; borrados dejan `DetalleDespacho` huérfanos o pagos sin factura.
- **Validación laxa:** cantidades negativas, códigos vacíos, contenedores con mayúsculas inconsistentes, `estado` arbitrario, `monto` sin límite.
- **Borrado de archivos antes del commit**, sin papelera ni auditoría; `except OSError: pass` oculta fallos.
- **Migración legacy no incremental**, con lock por proceso, un commit gigante, sin borrados ni auditoría; `forzar=true` puede sobrescribir historia.
- **Legacy identidad por nombre**, no por código; un admin con `codigo_cliente_asignado` queda degradado a tenant; el visor mezcla facturas homónimas de varios clientes.
- **Fallback de `Facturas_Firmadas` inútil:** `main.py:71-72` crea la carpeta en mayúsculas antes de que `obtener_dir_firmas_legacy` evalúe la minúscula.
- **Dependencias opcionales no declaradas:** `pytesseract`, `Pillow`, `argostranslate`, `deep-translator` no están en `requirements.txt`; el OCR/la traducción del servidor se desactivan silenciosamente. El procesador local necesita `PySide6`, `requests` y `python-dotenv`, sin `requirements-local.txt`.
- **Rate limiting solo en login**, en memoria, 5/min por IP; sin límite en refresh, renovación de visor, importación, exportación ni pagos. Multi-worker multiplica el límite.
- **Cookies/headers:** sin `Secure`/`SameSite` por defecto seguros; sin HSTS, CSP, `X-Content-Type-Options`, `X-Frame-Options` ni `Referrer-Policy`; `/docs` y `/openapi.json` expuestos si no se eliminan de Caddy.
- **CORS de ejemplo incluye `http://localhost:5173`**; copiar `.env.example` a producción sin cambiarlo permite peticiones desde un origen local.
- **Sin observabilidad:** no hay healthcheck, métricas, trazas, logs estructurados ni alertas; los errores se imprimen en stderr o se silencian.
- **Backups manuales:** Neon + `static/images` documentados, sin automatización ni restauración probada.
- **Sin CI/CD, lint, tipado ni tests de frontend.** `npm audit --omit=dev` reporta 3 vulnerabilidades altas: `xlsx` (prototype pollution/ReDoS, sin fix) y `follow-redirects` vía `axios`; `xlsx` y `@supabase/supabase-js` no se importan, igual que Tailwind/PostCSS.
- **Deuda de frontend:** 68 `alert/confirm`, 81 `<label>` sin `for`, `lang="en"`, contraste AA insuficiente, modales sin foco atrapado, carreras en detalles, edición pegajosa, N+1 de facturas en despachos, listas sin paginar, `facturaCache` sin límite, código muerto.
- **Código muerto/duplicado:** `app/schemas.py` no se importa; `Pago` legado sin uso; `procesarlocal` duplica ~57% del procesador; listas de estados/permisos duplicadas; `App.vue` y `DespachosModulo` concentran demasiadas responsabilidades.

---

## 6. Importación Excel/ZIP y Legacy

### 6.1 Dos caminos de importación

| Camino | Endpoint | Qué hace | Riesgo principal |
|---|---|---|---|
| ZIP preprocesado | `POST /api/inventario/upload-paquete/` | Lee `manifest.json`, extrae imágenes, inserta clientes/facturas/ítems/huérfanas | Confía en el manifiesto; ZIP bomb; event loop |
| Excel directo | `POST /api/inventario/upload-excel/` | Parsea Excel/PDF, OCR, traduce y persiste | Parsers frágiles; commit parcial; CPU/RAM |

El flujo recomendado por la UI es el ZIP generado por la GUI `procesadorlocal/excel_processor_local.py`, pero el texto de la UI menciona `preprocesar_local.py`, un archivo que no existe. El servidor también conserva el camino Excel directo, con dependencias opcionales de OCR que no están instaladas por defecto.

### 6.2 Evaluación

- **Fortalezas:** hash SHA-256 para idempotencia, validación de magic bytes en el Excel, extracción con `realpath/commonpath` para el ZIP, límites `MAX_ROWS`, manejo de columnas chinas/inglesas, notas y traducción, y un diseño de “paquete” que evita cargar Excel gigantes en el servidor.
- **Debilidades:** el manifiesto es un contrato implícito sin versión ni esquema; el ZIP se procesa entero en memoria; la búsqueda de factura ignora el cliente; los commits son parciales; el parser tiene heurísticas frágiles (columnas, montos, números alfanuméricos, decimales con coma); no hay tests del parser; la GUI local tiene credenciales por defecto `admin/admin123` y URL `http://127.0.0.1:8000`.
- **Duplicación:** `app/services/excel_processor.py` (1.805 líneas) y `procesadorlocal/excel_processor_local.py` (2.584) comparten ~1.030 líneas idénticas; las divergencias ya causan comportamientos distintos (pestaña activa, `cantidad_esperada`, `CBM_MAX`, detección de descripciones). Mantener dos motores es el mayor coste de mantenimiento del proyecto.

**Recomendación:** extraer un núcleo único (`excel_core.py`) con adaptadores servidor/GUI, un `manifest` versionado (`schema_version`) y *golden tests* con Excels reales anonimizados. Mientras tanto, declarar el ZIP como único camino soportado y marcar el Excel directo como experimental.

### 6.3 Legacy

- **Diseño:** migración única desde `gestor_despachos.db` a `legacy_clientes/facturas/despachos`, lectura posterior desde PostgreSQL, firma en `static/Facturas_Firmadas`, visor HTML y exportación global. El SQLite se abre en `mode=ro`; el tenant se filtra de forma fail-closed.
- **Riesgos:** identidad por nombre; migración no incremental; lock solo por proceso; `lifespan` bloqueante; reescritura de fotos no atómica; `tiene_firma` calculado de dos fuentes; export que incluye datos vivos; dependencia de rutas relativas al CWD.
- **Fortalezas:** migración idempotente por PK, lecturas parametrizadas, validación por magic bytes en la subida, endpoint `/panel` que reduce llamadas, buen comportamiento con 1.365 facturas/1.070 firmas.

---

## 7. Frontend

### 7.1 Lo que funciona

- Sesión por cookie HttpOnly + CSRF, con refresco single-flight y reintento por CSRF.
- Guardas de ruta y render por permisos; los módulos se mantienen vivos con `v-show`.
- Debounce de búsquedas, contadores `seq`, paginación server-side en facturas/clientes/contenedores/despachos/legacy.
- Sin `v-html` en el SPA; el riesgo XSS está concentrado en el visor legacy.
- Diseño responsive, visor de imágenes con zoom/rotación/gestos y toasts globales.

### 7.2 Hallazgos destacados

| Severidad | Hallazgo | Evidencia |
|---|---|---|
| Alto | `esAdmin` recibe `crear` y se usa para editar/eliminar | `App.vue:82`, `FacturasModulo.vue:53-54` |
| Alto | Inventario pinta los ítems de todas las facturas siempre | `InventarioModulo.vue:167-230` |
| Alto | N+1 de facturas en el detalle de despacho | `DespachosModulo.vue:676-685` |
| Medio | Resultado de importación invisible al cerrar el modal | `ImportarExcel.vue:165`, `ContenedoresModulo.vue:430` |
| Medio | Carreras sin `seq` en detalles/perfiles | `ContenedoresModulo.vue:446`, `ClientesModulo.vue:238` |
| Medio | Edición pegajosa / estado tautológico | `InventarioModulo.vue:242,288-290` |
| Medio | Errores de carga se muestran como “sin resultados” | `data.js:108-114` |
| Medio | Sin permisos, `/facturas` queda vacía sin mensaje | `auth.js:32`, `router/index.js:36-39` |
| Medio | 68 `alert/confirm`; 81 labels sin `for`; `lang="en"`; contraste AA bajo | `App.vue`, `global.css:20-25` |
| Bajo | `xlsx`, `@supabase`, Tailwind/PostCSS sin uso | `package.json:12,17,20-24` |

### 7.3 Rendimiento

- Bundle único de 319 KB JS (99 KB gzip) + 18 KB CSS; sin lazy routes. Es aceptable para una app interna, pero los siete módulos se importan siempre.
- El detalle de despacho hace 1 + N peticiones (una por factura) y fuerza `forzar: true`.
- Perfil de cliente/contenedor e inventario traen colecciones completas sin paginación; `facturaCache` no tiene límite.
- La galería de huérfanas carga imágenes completas sin `loading="lazy"`.

---

## 8. Calidad, tests y documentación

### 8.1 Tests

`pytest -q`: **47 passed** en 8,15 s. Distribución:

| Archivo | Tests | Cubre |
|---|---:|---|
| `test_paginacion_busqueda.py` | 13 | Paginación, búsqueda, tenant en lecturas |
| `test_auth_cookies.py` | 10 | Cookies, CSRF, refresh, logout, visor, `/archivos` |
| `test_recalcular.py` | 8 | Máquina de estados |
| `test_legacy.py` | 6 | Migración, panel, firmas, tenant legacy |
| `test_setup_token.py` | 5 | Setup inicial y comparación constante |
| `test_importacion.py` | 2 | Idempotencia ZIP y path traversal básico |
| `test_facturas_recepcion.py` | 2 | Recepción por ítem y masiva |
| `test_tenant.py` | 1 | Aislamiento de facturas |

**No cubierto:** parser Excel (1.805 líneas), mayoría de rutas HTTP (clientes, contenedores, usuarios, choferes, despachos, pagos, exportaciones), escrituras tenant, XSS, traversal de `/archivos`, borrado arbitrario, escalada de privilegios, ZIP bomb, concurrencia, PostgreSQL real, frontend completo. Los tests llaman funciones de ruta directamente, saltándose dependencias HTTP y CSRF. No hay medición de cobertura.

### 8.2 Duplicación y tamaño

- `excel_processor.py` y `excel_processor_local.py`: ~57% de líneas idénticas; 23 de 35 funciones homónimas iguales; divergencias funcionales ya visibles.
- `legacy_db.py` mezcla SQL, filesystem, archivado y proyección Excel; funciones de 100-161 líneas.
- Listas de estados/permisos duplicadas en backend/frontend y entre componentes.
- `App.vue` (780) y `DespachosModulo.vue` (874) concentran demasiadas responsabilidades.

### 8.3 Documentación: desfases peligrosos

| Documento dice | Realidad |
|---|---|
| `alembic upgrade head` crea el esquema | No hay `alembic/versions/`; no crea nada |
| UI menciona `preprocesar_local.py` | El archivo es `procesadorlocal/excel_processor_local.py` (GUI) |
| README de pagos sugiere funcionalidad de cobranza | No hay UI de pagos; `estado_pago` no se muestra |
| Excel acepta `.xls` | `validate_file` solo acepta `.xlsx/.xlsm`; `.xls` da 500 |
| Tests cubren importación | Solo cubren el ZIP, no el parser Excel |
| `SameSite=Lax` y cookies seguras | Defaults del código: `none` + `secure=false` si faltan variables |
| README de frontend lista rutas | Omite `/legacy` |
| `.env.example` de CORS | Incluye `http://localhost:5173`; no debe copiarse tal cual a producción |

---

## 9. Operación y despliegue

### 9.1 Bloqueantes

1. **Alembic ausente** (C-01).
2. **Build con `localhost`** (H-11).
3. **Secretos versionados** (C-02).
4. **Sin healthcheck ni fail-fast de esquema.** systemd solo verifica que el proceso esté vivo; si la base no tiene tablas, el servicio queda “activo” pero inutilizable.
5. **Sin backups automatizados ni restauración probada.** La documentación pide backups manuales de Neon y `static/images`.

### 9.2 Configuración

- **Un solo worker** documentado por el rate limit en memoria; correcto para el estado actual, pero limita la capacidad y hace que cualquier bloqueo del event loop afecte a todos.
- **Caddy** no añade headers de seguridad; `/docs` y `/openapi.json` se proxyfican por defecto.
- **`--proxy-headers` + `forwarded-allow-ips=127.0.0.1`** está bien configurado; sin ello el rate limit y los enlaces del Excel verían IP/host incorrectos.
- **`WorkingDirectory`** es obligatorio por las rutas relativas (`static/images`, `load_dotenv`); el código debería usar `Path(__file__)` en lugar de depender del CWD.
- **Dependencias Python sin lockfile**; `>=` permite que una instalación futura rompa la app. Node sí tiene `package-lock.json`.
- **Sin CI/CD**: los despliegues son manuales y no hay verificación automática de migraciones, tests, build ni auditoría.

### 9.3 Recomendaciones operativas

- Healthcheck `/health` que compruebe base, esquema y directorio de imágenes; `ExecStartPre` con `alembic upgrade head` y fallo explícito.
- Backups automáticos de PostgreSQL + `static/images`, con prueba de restauración trimestral.
- Logs estructurados (JSON) con `request_id`, usuario y duración; métricas de latencia/errores; alertas de 5xx y disco.
- Mover rate limiting a Redis cuando haya más de un worker.
- Contenedor o al menos un `requirements.lock`/`pip-tools` para builds reproducibles.
- Escaneo de dependencias y secretos en CI; `npm ci --omit=dev` y purga de paquetes sin uso.

---

## 10. Hallazgos priorizados

Severidad: **C** crítico, **A** alto, **M** medio, **B** bajo. Esfuerzo: **S** <½ día, **M** ½-2 días, **L** >2 días.

| ID | Sev. | Área | Hallazgo | Esf. | Recomendación |
|---|---|---|---|---|---|
| C-01 | C | Despliegue | Sin baseline Alembic; `upgrade head` no crea tablas | M | Generar/commitear baseline; fail-fast y CI |
| C-02 | C | Secretos | Clave DeepSeek en `.env.example` y 9 commits | S | Rotar, purgar historial, escaneo de secretos |
| C-03 | C | Archivos | Traversal en `/archivos` (tenant y `_Eliminadas`) | S | Resolver ruta antes de autorizar; tests |
| C-04 | C | Archivos | Rutas de manifiesto permiten mover/borrar archivos | S | No aceptar rutas; validar contención; tests |
| C-05 | C | AuthZ | `mod_usuarios` permite crear/autoascender a admin | M | Exigir admin real; auditar; tests |
| C-06 | C | XSS/Token | XSS almacenado en visor + token bearer global | M | DOM seguro, CSP, token con scope, no localStorage |
| H-01 | A | AuthZ | Endpoints de huérfanas sin autenticación | S | Añadir auth + permiso + tenant |
| H-02 | A | DoS | ZIP bomb, cargas sin límite, event loop bloqueado | M | Límites, streaming, threadpool, cuotas |
| H-03 | A | AuthZ | IDOR tenant en mutaciones de facturas/ítems | M | Aplicar filtro tenant en cada escritura |
| H-04 | A | AuthZ | `mod_*` no se exige en lecturas | M | Dependencias de módulo en routers/GET |
| H-05 | A | Sesión | Sin revocación/rotación; refresh 7 días | M | Rotación, `jti`/versión, revocación, TTL |
| H-06 | A | Uploads | Extensiones/MIME sin validar; HTML servido | S | Magic bytes, re-encode, MIME fijo, nosniff |
| H-07 | A | Importación | Fusión cross-cliente, duplicados, commits parciales | L | Clave con cliente; staging; esquema; tests |
| H-08 | A | Rendimiento | FKs sin índice, N+1, listados sin tope | M | Índices, eager loading, límites, carga |
| H-09 | A | Datos | Zona horaria inconsistente | M | UTC + conversión en bordes; tests |
| H-10 | A | AuthZ | Export legacy incluye datos vivos | M | Servicio separado; permisos |
| H-11 | A | Build | Default `localhost` en producción | S | Default relativo; fallo de build |
| H-12 | A | Export | Inyección de fórmulas en Excel | S | Escapar `= + - @`; tests |
| M-01 | M | Producto | Pagos sin UI; `estado_pago` obsoleto | M | Implementar UI o retirar del alcance |
| M-02 | M | Dinero | `float` y tolerancia absoluta | M | `Numeric`/`Decimal` |
| M-03 | M | Datos | Estados libres, borrados con huérfanos | M | Enum/CHECK; cascadas/soft delete |
| M-04 | M | Datos | Desincronización factura/ítems; negativos | S | Recalcular en una sola vía; validar `ge=0` |
| M-05 | M | Auditoría | Sin log de cambios; archivos borrados antes de commit | M | Auditoría, papelera, transacción |
| M-06 | M | Legacy | Migración no incremental, startup bloqueante | L | Staging, advisory lock, job único |
| M-07 | M | Legacy | Identidad por nombre; fallback de carpeta | M | Añadir código; resolver base antes de crear |
| M-08 | M | Dependencias | OCR/traducción opcionales no declarados | S | `requirements-ocr.txt`/local y aviso |
| M-09 | M | Docs | Desfases Alembic/scripts/pagos/`.xls` | S | Actualizar y probar en limpio |
| M-10 | M | Seguridad | Headers, CORS localhost, `/docs`, rate limit | M | Endurecer Caddy/config; Redis |
| M-11 | M | Frontend | Alertas, a11y, carreras, N+1, listas | L | Toasts, a11y, `seq`, lazy/paginación |
| M-12 | M | Dependencias | `xlsx`/axios con vulnerabilidades; paquetes sin uso | S | Purgar, actualizar, `npm audit` |
| M-13 | M | API | GET de pagos escribe; permisos de lectura de pagos | S | Separar comando/consulta; permiso `ver_pagos` |
| M-14 | M | Operación | Sin healthcheck, métricas, backups automáticos | M | Health, métricas, backups y restore test |
| B-01 | B | Calidad | `schemas.py`/`Pago`/ramas muertas; duplicación | M | Eliminar y centralizar |
| B-02 | B | Frontend | `xlsx`, Supabase, Tailwind sin uso | S | Purgar |
| B-03 | B | Tests | Sin tests de frontend, parser Excel, seguridad | L | Vitest/Playwright, golden tests, tests de abuso |
| B-04 | B | UX | `lang="en"`, 81 labels sin `for`, contraste | L | Accesibilidad AA |
| B-05 | B | Docs | PDFs binarios versionados; READMEs desfasados | S | Regenerar o enlazar; revisar |

---

## 11. Plan de remediación

### 11.1 Primeras 72 horas (contención)

1. **Rotar la clave DeepSeek** y purgar el historial; verificar que ningún artefacto/CI la conserve.
2. **Generar y commitear el baseline de Alembic**; probar `upgrade head` en una base vacía y añadir fail-fast de esquema.
3. **Corregir `/archivos`**: canonicalizar, rechazar `..`, derivar la carpeta del path resuelto, bloquear `_Eliminadas` de forma robusta; tests de traversal.
4. **Cerrar C-04**: no aceptar rutas del manifiesto; validar todas las rutas de base antes de mover/borrar; tests.
5. **Cerrar C-05**: exigir admin real en `/usuarios`, impedir autopromoción y asignación de admin; test.
6. **Cerrar H-01** con autenticación/permiso/tenant en los tres endpoints de huérfanas.
7. **Mitigar C-06**: escapar el visor (`textContent`), CSP, token con `type/scope`, quitar `localStorage` y `?token=` fuera de `/archivos` (o firmar URLs).
8. **H-11**: cambiar el default de `API_URL` a `''` y reconstruir `dist/`.

### 11.2 Semanas 1-2 (alta prioridad)

- Límites de tamaño/entradas/compresión en ZIP y uploads; `run_in_threadpool`; validación de imágenes por magic bytes y MIME fijo.
- Rotación/revocación de refresh, `token_version`, rate limit en refresh/renovar/import/pagos, timeout de inactividad.
- `aplicar_filtro_tenant` en todas las mutaciones; dependencias `mod_*` en lecturas; separar `ver_despachos` de `editar`.
- Índices de FKs; eager loading en listados; límites por defecto; endpoint bulk de facturas.
- Timezone UTC + conversión; tests de fechas.
- Escapado de fórmulas en exportaciones.
- Corrección de docs (Alembic, `preprocesar_local.py`, `.xls`, pagos, `.env.example`).
- Endurecer Caddy (headers, `/docs`), cookies por defecto seguras, CORS sin localhost.

### 11.3 Mes 1-2 (consolidación)

- Refactor del motor Excel a un núcleo único + manifiesto versionado + staging/transacciones + golden tests.
- Migración legacy incremental con advisory lock, staging, checksums y auditoría.
- Auditoría de cambios, soft delete/papelera, borrados transaccionales.
- `Numeric` para dinero, validaciones `ge=0`, enums/CHECK, estados de despacho.
- UI de pagos o retiro de la funcionalidad del alcance; recalcular `estado_pago`.
- Frontend: toasts unificados, accesibilidad, `seq` en detalles, lazy routes, límites de caché, tests Vitest + Playwright.
- CI/CD con tests, lint, `alembic check`, `npm audit`, escaneo de secretos y build reproducible.
- Healthcheck, métricas, logs estructurados, backups automáticos y prueba de restauración.

### 11.4 Mes 3-6 (madurez)

- Separar routers/servicios por dominio; `response_model`/OpenAPI estable; versión de API.
- Almacenamiento de archivos en object storage con URLs firmadas, antivirus y lifecycle.
- Multi-tenant real: tabla de usuarios-clientes, claves por código, aislamiento probado con tests de integración.
- Endurecimiento: MFA opcional, política de contraseñas, bloqueo por intentos, rotación de secretos.
- Pruebas de carga y caos; presupuesto de rendimiento; Redis para rate limit y caché.
- Plan de continuidad: backups, RTO/RPO, runbooks, restauración ensayada.

### 11.5 Quick wins (menos de un día cada uno)

- `API_URL` relativo por defecto.
- Autenticación en los tres endpoints de huérfanas.
- `rel="noopener"` en `target="_blank"`.
- `lang="es"` y `for/id` en formularios principales.
- Purgar `xlsx`, `@supabase`, Tailwind/PostCSS.
- Corregir `SameSite`/`Secure` por defecto.
- Añadir `Cache-Control: no-store` a `/archivos` (las respuestas de auth ya lo tienen) y a cualquier JSON con datos de clientes.
- Añadir `X-Content-Type-Options: nosniff` y CSP básica en Caddy.
- Sustituir `alert/confirm` de los flujos críticos por toasts.
- Añadir índices de FK en una migración.

---

## 12. Aspectos positivos

Es importante no perder de vista lo que ya está bien:

- **Cookies HttpOnly + CSRF double-submit** con comparación constante y exención razonada para Bearer; el SPA envía el header y reintenta una vez.
- **Bcrypt** para contraseñas, JWT con `exp`, rechazo explícito de refresh tokens en `get_current_user`, `setup-inicial` comparado con `hmac.compare_digest` y respuesta 404 para ocultar la ruta.
- **Aislamiento tenant fail-closed** en lecturas de facturas, clientes, contenedores, despachos, legado, pagos y archivos; tests que lo cubren.
- **SQLAlchemy parametrizado** en toda la aplicación; el único SQL crudo usa nombres de tabla constantes.
- **Validación de path traversal en la extracción del ZIP** y contención de base en `/archivos` (aunque la autorización por cliente esté mal derivada).
- **Magic bytes y límite de 15 MB** en la subida de firmas legacy.
- **Máquina de estados** centralizada y testeada; `recalcular` evita duplicar reglas en cada ruta.
- **Idempotencia del paquete ZIP** mediante hash+contenedor; migración legacy idempotente por PK.
- **Paginación y búsqueda en SQL** con `limit` acotado a 100 y escape de `%`/`_`.
- **Frontend sin `v-html`**, con debounce, `seq`, refresh single-flight, `withCredentials` y diseño responsive.
- **Documentación operativa extensa** (DEPLOY, REINICIO, READMEs) y una suite de 47 tests que pasa.
- **Separación de entornos** (`.env.example`, `.gitignore` de imágenes y bases) y despliegue con Caddy/systemd bien explicado.
- **Uso de un solo worker** documentado junto al rate limit en memoria; decisión consciente y coherente.

---

## Anexos

### A. Verificaciones ejecutadas

| Verificación | Resultado |
|---|---|
| `pytest -q` en `wms_backend` | 47 passed, 8,15 s |
| `npm run build` en `wms_frontend` | 319,57 KB JS (99,12 KB gzip), 18,11 KB CSS, 908 ms |
| `npm audit --omit=dev` | 3 high (`xlsx`, `follow-redirects` vía axios), sin fix |
| `alembic heads` / `upgrade head` | Sin revisiones; no crea tablas |
| Grep de clave DeepSeek en Git | Presente en 9 commits |
| PoC `/archivos` traversal | `200` con archivo de otro cliente y `_Eliminadas` |
| PoC ruta de huérfana | `.env` movido a `static/images` y legible |
| PoC borrado por `foto_factura_url` | Archivo arbitrario eliminado |
| PoC `mod_usuarios` | Usuario visor autopromovido a admin |
| PoC lectura sin `mod_facturas` | Factura devuelta |
| PoC endpoints huérfanas | `200` sin autenticación |

### B. Endpoints por módulo

- `/api/auth`: 12 (login, refresh, me, logout, renovar visor, firmas, visor, usuarios ×4, setup).
- `/api/inventario` facturas: 19 (listado, opciones, detalle, CRUD factura/ítem/fotos, recepción, notas, huérfanas).
- `/api/inventario` clientes: 5.
- `/api/inventario` contenedores: 7.
- `/api/inventario` importación: 3.
- `/api/despachos`: 19 (choferes, historial, detalle, estados, carga, firmas, PDF/Excel, balance).
- `/api/pagos`: 3.
- `/api/legacy`: 7.
- `/` y `/archivos`: 2.

### C. Cobertura de tests (cualitativa)

| Área | Cobertura |
|---|---|
| Máquina de estados | Alta |
| Cookies/CSRF/refresh | Alta |
| Tenant en lecturas | Media |
| Legacy | Media |
| Importación ZIP | Baja |
| Parser Excel/PDF/OCR | Nula |
| Rutas de escritura y permisos | Baja |
| Pagos | Nula |
| Exportaciones | Nula |
| Frontend | Nula |
| Seguridad ofensiva | Nula |

### D. Glosario

- **Tenant:** usuario restringido a uno o varios códigos de cliente.
- **Huérfana:** foto-comprobante que el OCR no pudo asignar a una factura.
- **Legacy:** histórico del sistema anterior en SQLite, migrado a `legacy_*`.
- **Visor:** página HTML independiente para ver firmas desde enlaces de Excel.
- **Manifiesto:** `manifest.json` dentro del ZIP con facturas, ítems, fotos y huérfanas.

---

*Fin del informe. Los hallazgos C-01 a C-06 y H-01 a H-04 deberían tratarse como bloqueantes antes de una nueva puesta en producción o de abrir el sistema a clientes externos.*
