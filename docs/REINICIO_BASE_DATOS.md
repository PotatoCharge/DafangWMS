# Reinicio de base de datos y baseline de Alembic

Guía para **reiniciar el historial de Alembic** y dejar un único baseline, partiendo de una base vacía. En una actualización normal no se usa: el repositorio ya tiene un baseline y migraciones posteriores, y basta `alembic upgrade head`.

> **Procedimiento destructivo.** Elimina tablas y datos de la base que se vacíe. Haz un backup antes y confirma dos veces contra qué `DATABASE_URL` estás trabajando.
>
> Si la base ya tiene datos que quieres conservar, **no uses esta guía**. Usa `alembic upgrade head` para aplicar solo las migraciones pendientes. Si la base tiene las tablas pero no historial de Alembic, marca el baseline `5d2af1271821` y después ejecuta `alembic upgrade head`; no uses `stamp --purge head` mientras haya migraciones pendientes.

## Cuándo usar esta guía

- Instalación nueva sin datos.
- Necesitas reconstruir el esquema desde cero.
- Se decidió reiniciar el historial de Alembic y conservar un solo baseline generado desde `app/models.py`.

> **Si el repositorio ya tiene migraciones**, no borres `alembic/versions/` ni generes otro baseline. Comprueba con `alembic heads`: si devuelve una revisión, solo tienes que crear/vaciar la base, apuntar `DATABASE_URL`, ejecutar `alembic upgrade head` y verificar. Los pasos 3, 4 y 5 son únicamente para reiniciar el historial.

## Requisitos

- `DATABASE_URL` configurada en `wms_backend/.env`.
- Entorno virtual con `requirements.txt` instalado.
- Acceso para crear/eliminar la base o el schema (`DROP SCHEMA`).
- Trabajar desde `wms_backend/`, porque `alembic.ini` usa `prepend_sys_path = .`.

En producción, los comandos se ejecutan como el usuario `wms`:

```bash
cd /opt/wms/app/wms_backend
sudo -u wms .venv/bin/python -m alembic <comando>
```

En desarrollo, activa el entorno virtual y usa `python -m alembic` o el ejecutable de tu `.venv`.

---

## 1. Backup y parada del servicio

### Producción

```bash
cd /opt/wms/app/wms_backend

# Backup de la base (con DATABASE_URL cargada en el entorno)
pg_dump "$DATABASE_URL" > /opt/wms/backup_antes_del_reinicio.sql

# Evita escrituras durante el reinicio
sudo systemctl stop wms-api
```

En Neon, además del `pg_dump`, puedes crear un branch o snapshot desde el panel antes de tocar nada.

### Desarrollo local

Detén `uvicorn` (`Ctrl+C`) y, si la base es SQLite, guarda una copia del archivo `.db`:

```bash
cp wms_dev.db wms_dev.db.bak
```

## 2. Crear o vaciar la base

### Opción recomendada: base nueva

Crea una base PostgreSQL/Neon nueva y vacía, y apunta `DATABASE_URL` a ella. Así la base anterior queda intacta hasta que verifiques la nueva.

```env
DATABASE_URL="postgresql://usuario:password@host:5432/nombre_db_nueva?sslmode=require"
```

En Neon, crea un branch o database nuevo desde el panel y copia su cadena de conexión.

### Opción destructiva: vaciar la base actual

Con la base actual:

```bash
psql "$DATABASE_URL" -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
```

Esto elimina **todas** las tablas, incluida `alembic_version`.

Si prefieres borrar tabla por tabla en lugar de recrear el schema, elimina también `alembic_version`; si queda esa tabla con una revisión vieja, `alembic revision --autogenerate` fallará.

En SQLite local, borra el archivo de la base:

```bash
rm wms_dev.db
```

Comprueba que quedó vacía:

```bash
psql "$DATABASE_URL" -c "\dt"
# Debe responder: Did not find any relations.
```

## 3. Borrar las migraciones viejas

Conserva `alembic.ini`, `alembic/env.py`, `alembic/script.py.mako` y la carpeta `alembic/versions/`. Solo elimina los archivos `.py` de versiones anteriores. Los archivos viejos siguen en el historial de Git, así que puedes recuperarlos si algo sale mal:

```bash
cd /opt/wms/app/wms_backend
sudo -u wms rm -f alembic/versions/*.py
```

En PowerShell:

```powershell
cd wms_backend
Remove-Item alembic\versions\*.py
```

## 4. Generar el baseline

Con la base **vacía** y `DATABASE_URL` apuntando a ella:

```bash
cd /opt/wms/app/wms_backend
sudo -u wms .venv/bin/python -m alembic revision --autogenerate -m "initial_schema"
```

Se crea un archivo similar a `alembic/versions/<id>_initial_schema.py` con `down_revision = None` y todas las operaciones `create_table`.

> Si el archivo sale vacío o aparece `No changes detected`, la base no estaba vacía o `DATABASE_URL` apunta a otra base. Vacíala y vuelve a generar. No generes dos baselines seguidos sobre la misma carpeta.

## 5. Revisar el baseline

Abre el archivo generado y verifica que estén todas las tablas de `app/models.py`:

```text
clientes
contenedores
facturas_inventario
pagos
pagos_factura
items_factura
choferes
despachos_camion
detalles_despacho
fotos_comprobante_huerfanas
usuarios
paquetes_importados
legacy_clientes
legacy_facturas
legacy_despachos
```

Comprueba también los índices, las claves foráneas y los `UniqueConstraint` importantes:

- `facturas_inventario`: unicidad `numero_factura + contenedor_id`.
- `paquetes_importados`: unicidad `import_hash + contenedor_id` y el índice **no único** de `import_hash`.
- `pagos_factura`: índice `ix_pagos_factura_grupo`.

Autogenerate no crea datos, triggers, vistas ni CHECK constraints que no estén declarados en los modelos. Revisa cualquier operación que falte antes de aplicar.

## 6. Crear las tablas

```bash
cd /opt/wms/app/wms_backend
sudo -u wms .venv/bin/python -m alembic upgrade head
```

`upgrade` es correcto aquí porque la base está vacía. `stamp` no crea tablas.

## 7. Verificar

```bash
cd /opt/wms/app/wms_backend

sudo -u wms .venv/bin/python -m alembic current
sudo -u wms .venv/bin/python -m alembic check

psql "$DATABASE_URL" -c "\dt"
```

Resultado esperado:

- `alembic current` muestra el ID nuevo como `(head)`.
- `alembic check` responde `No new upgrade operations detected`.
- `\dt` lista las 15 tablas de la aplicación más `alembic_version`.

## 8. Arrancar y crear el admin

```bash
sudo systemctl start wms-api
sudo systemctl status wms-api --no-pager
```

Con `SETUP_TOKEN` configurado:

```bash
cd /opt/wms/app/wms_backend
TOKEN=$(sudo -u wms grep '^SETUP_TOKEN=' .env | cut -d= -f2- | tr -d '"')
curl -sS -X POST http://127.0.0.1:8001/api/auth/setup-inicial \
  -H "setup_token: ${TOKEN}"
```

Crea `admin / admin`. Cambia la contraseña al entrar. Después puedes dejar `SETUP_TOKEN` vacío.

## 9. Opcional: recuperar los datos legacy

Si necesitas volver a importar el histórico de `gestor_despachos.db`:

```bash
cd /opt/wms/app/wms_backend
sudo -u wms .venv/bin/python scripts/migrar_legacy_sqlite.py
```

Requiere que exista `static/gestor_despachos.db` y que las tablas `legacy_*` ya estén creadas por el baseline. Si no necesitas el histórico, omite este paso.

## 10. Commitear el baseline

El archivo generado debe quedar en el repositorio; si no, una instalación nueva no podrá crear el esquema:

```bash
cd /opt/wms/app
git add wms_backend/alembic/versions/
git status
git commit -m "Reinicia historial de Alembic con baseline unico"
```

No dejes el baseline solo en el servidor.

### Checklist antes del commit

- [ ] `alembic/versions/` contiene el baseline (y, si no reiniciaste el historial, las migraciones posteriores).
- [ ] El baseline incluye las 15 tablas y los índices/constraints revisados.
- [ ] `alembic upgrade head` funcionó sobre una base vacía.
- [ ] `alembic current` y `alembic check` pasan.
- [ ] No hay `.env`, dumps `.sql`, bases `.db` ni `static/images` en el commit.
- [ ] El archivo del baseline está agregado con `git add`.

> No hagas el commit final con `alembic/versions/` vacío: el repositorio quedaría sin forma de crear el esquema en una instalación nueva. Si necesitas commitear antes de generar el baseline, hazlo como un commit intermedio y no despliegues desde él.

---

## Adoptar el baseline en una base existente (sin borrar datos)

Si la base ya tiene las tablas correctas pero `alembic_version` apunta a una revisión que borraste, no ejecutes `upgrade` a ciegas. Marca el baseline (no el head) y después aplica las migraciones pendientes:

```bash
cd /opt/wms/app/wms_backend
sudo -u wms .venv/bin/python -m alembic stamp --purge 5d2af1271821
sudo -u wms .venv/bin/python -m alembic upgrade head
sudo -u wms .venv/bin/python -m alembic current
sudo -u wms .venv/bin/python -m alembic check
```

- `stamp --purge` borra las etiquetas anteriores y escribe la nueva, sin tocar las tablas.
- Úsalo solo si el esquema real ya coincide con el baseline `5d2af1271821`.
- Si reiniciaste el historial y generaste otro baseline, usa el ID de ese archivo en lugar de `5d2af1271821`.
- No marques `head` si hay migraciones pendientes: quedarían registradas como aplicadas sin ejecutarse.
- Si `alembic check` detecta diferencias después de `upgrade head`, no las ignores: genera una migración para corregirlas o vuelve a crear la base desde cero.

## Errores frecuentes

| Error | Causa | Solución |
|---|---|---|
| `Can't locate revision identified by '...'` | `alembic_version` apunta a una revisión borrada | `alembic stamp --purge 5d2af1271821` y luego `alembic upgrade head`, o vaciar la base |
| `relation "..." already exists` | Se ejecutó `upgrade head` sobre una base que ya tenía tablas | Marcar el baseline y aplicar solo las migraciones pendientes, o vaciar la base |
| `No changes detected` al generar | La base ya tiene las tablas o el `DATABASE_URL` es incorrecto | Vaciar la base correcta y regenerar |
| `No such revision or branch 'head'` | No hay archivos en `alembic/versions/` | Generar el baseline |
| `alembic check` muestra operaciones pendientes | Baseline incompleto o modelos cambiados | Revisar el diff y generar una migración |
| La API arranca pero falla el login | Las tablas no se crearon | Revisar `alembic current` y `psql "$DATABASE_URL" -c "\dt"` |

## Secuencia rápida (base nueva y vacía)

```bash
cd /opt/wms/app/wms_backend

# 1. Backup de la base anterior y parada del servicio
pg_dump "$DATABASE_URL" > /opt/wms/backup_antes_del_reinicio.sql
sudo systemctl stop wms-api

# 2. Apuntar .env a la base nueva y vacía
#    DATABASE_URL="postgresql://.../nombre_db_nueva?sslmode=require"

# 3. Borrar versiones viejas y generar el baseline
sudo -u wms rm -f alembic/versions/*.py
sudo -u wms .venv/bin/python -m alembic revision --autogenerate -m "initial_schema"

# 4. Revisar el archivo generado y aplicar
sudo -u wms .venv/bin/python -m alembic upgrade head

# 5. Verificar
sudo -u wms .venv/bin/python -m alembic current
sudo -u wms .venv/bin/python -m alembic check
psql "$DATABASE_URL" -c "\dt"

# 6. Arrancar y crear el admin
sudo systemctl start wms-api
```

## Referencias

- Despliegue completo: [../DEPLOY.md](../DEPLOY.md)
- Backend y desarrollo local: [../wms_backend/README.md](../wms_backend/README.md)
- Módulo legacy y datos históricos: [DAFANG-WMS-Modulo-Legacy.pdf](DAFANG-WMS-Modulo-Legacy.pdf)
