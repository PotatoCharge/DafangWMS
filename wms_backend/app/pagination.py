"""Helpers compartidos de paginación y búsqueda (PERF-01)."""

from typing import Optional
import unicodedata

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.expression import FunctionElement
from sqlalchemy.types import String

MAX_LIMIT = 100

_ACENTOS_ORIGEN_PG = "áàäâãéèëêíìïîóòöôõúùüûñç"
_ACENTOS_DESTINO_PG = "aaaaaeeeeiiiiooooouuuunc"

_REEMPLAZOS_ES = (
    ("Á", "a"), ("á", "a"),
    ("É", "e"), ("é", "e"),
    ("Í", "i"), ("í", "i"),
    ("Ó", "o"), ("ó", "o"),
    ("Ú", "u"), ("ú", "u"),
    ("Ü", "u"), ("ü", "u"),
    ("Ñ", "n"), ("ñ", "n"),
)


def normalizar_busqueda(texto: Optional[str]) -> str:
    """Elimina tildes/diacríticos y convierte a minúsculas para búsquedas."""
    limpio = (texto or "").strip()
    if not limpio:
        return ""
    descompuesto = unicodedata.normalize("NFD", limpio)
    sin_marcas = "".join(ch for ch in descompuesto if unicodedata.category(ch) != "Mn")
    return sin_marcas.lower()


def _normalizar_sqlite(valor) -> str:
    if valor is None:
        return ""
    descompuesto = unicodedata.normalize("NFD", str(valor))
    sin_marcas = "".join(ch for ch in descompuesto if unicodedata.category(ch) != "Mn")
    return sin_marcas.lower()


@event.listens_for(Engine, "connect")
def _registrar_sin_acentos_sqlite(dbapi_connection, _connection_record):
    if dbapi_connection.__class__.__module__.startswith("sqlite3"):
        dbapi_connection.create_function("sin_acentos", 1, _normalizar_sqlite)


class sin_acentos(FunctionElement):
    """Normaliza una columna de texto a minúsculas sin tildes ni diacríticos."""

    type = String()
    name = "sin_acentos"
    inherit_cache = True


@compiles(sin_acentos, "postgresql")
def _compile_sin_acentos_pg(element, compiler, **kw):
    arg = compiler.process(element.clauses, **kw)
    return (
        f"translate(lower(coalesce({arg}, '')), "
        f"'{_ACENTOS_ORIGEN_PG}', '{_ACENTOS_DESTINO_PG}')"
    )


@compiles(sin_acentos, "sqlite")
def _compile_sin_acentos_sqlite(element, compiler, **kw):
    arg = compiler.process(element.clauses, **kw)
    return f"sin_acentos({arg})"


@compiles(sin_acentos)
def _compile_sin_acentos_default(element, compiler, **kw):
    arg = compiler.process(element.clauses, **kw)
    expr = f"lower(coalesce({arg}, ''))"
    for origen, destino in _REEMPLAZOS_ES:
        expr = f"replace({expr}, '{origen}', '{destino}')"
    return expr


LIMITE_SIN_PAGINACION = MAX_LIMIT


def normalizar_limit(limit: int) -> int:
    """0 mantiene formato de lista por compatibilidad (acotado por LIMITE_SIN_PAGINACION); el resto se acota a MAX_LIMIT."""
    if limit is None or limit <= 0:
        return 0
    return min(limit, MAX_LIMIT)


def patron_like(q: Optional[str]) -> Optional[str]:
    """Devuelve un patrón LIKE escapado o None si no hay búsqueda."""
    texto = (q or "").strip()
    if not texto:
        return None
    escapado = texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escapado}%"


def patron_like_sin_acentos(q: Optional[str]) -> Optional[str]:
    """Devuelve un patrón LIKE normalizado (minúsculas sin acentos) escapado."""
    texto = normalizar_busqueda(q)
    if not texto:
        return None
    escapado = texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escapado}%"


def coincide_sin_acentos(columna, patron: str):
    """Compara una columna contra un patrón LIKE ya normalizado sin acentos."""
    return sin_acentos(columna).like(patron, escape="\\")

