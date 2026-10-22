"""Helpers compartidos de paginación y búsqueda (PERF-01)."""

from typing import Optional

MAX_LIMIT = 100


def normalizar_limit(limit: int) -> int:
    """0 significa 'sin límite' por compatibilidad; el resto se acota a MAX_LIMIT."""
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
