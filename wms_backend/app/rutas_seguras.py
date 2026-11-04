"""Resolución segura de rutas de archivos (C-03/C-04).

Concentra la validación que deben compartir `/archivos`, la importación y
cualquier operación que mueva o borre un archivo cuya ruta venga de la base de
datos o de un manifiesto.
"""

from pathlib import Path
from typing import Union

RutaValor = Union[str, Path]


class RutaNoPermitida(ValueError):
    """La ruta no es relativa, no está normalizada o se sale de la base."""


def validar_ruta_relativa(valor: RutaValor) -> str:
    """Devuelve la ruta relativa normalizada o lanza ``RutaNoPermitida``.

    Rechaza rutas absolutas, unidades de Windows, barras invertidas, byte nulo
    y segmentos vacíos, ``.`` o ``..``. No toca el sistema de archivos.
    """
    texto = str(valor or "").strip()
    if not texto:
        raise RutaNoPermitida("Ruta vacía.")
    if "\x00" in texto:
        raise RutaNoPermitida("Ruta con byte nulo.")
    if "\\" in texto:
        raise RutaNoPermitida("Ruta con separador invertido.")
    if texto.startswith("/") or texto.startswith("~"):
        raise RutaNoPermitida("Ruta absoluta no permitida.")
    if len(texto) >= 2 and texto[1] == ":":
        raise RutaNoPermitida("Ruta absoluta no permitida.")

    partes = texto.split("/")
    if any(parte in {"", ".", ".."} for parte in partes):
        raise RutaNoPermitida("Ruta no normalizada.")
    return texto


def ruta_bajo(base: RutaValor, valor: RutaValor, *, debe_existir: bool = False) -> Path:
    """Resuelve ``valor`` dentro de ``base`` y garantiza que no se sale de ella.

    Sigue los enlaces simbólicos antes de comprobar la contención, de modo que
    un symlink dentro de la base que apunte fuera también se rechaza.
    """
    base_resuelta = Path(base).resolve()
    relativo = validar_ruta_relativa(valor)
    try:
        destino = (base_resuelta / relativo).resolve()
    except (OSError, RuntimeError) as exc:
        raise RutaNoPermitida("Ruta no resoluble.") from exc

    if not destino.is_relative_to(base_resuelta):
        raise RutaNoPermitida("Ruta fuera de la base permitida.")
    if debe_existir and not destino.is_file():
        raise RutaNoPermitida("Archivo no encontrado.")
    return destino


def ruta_bajo_prefijo(
    base: RutaValor,
    valor: RutaValor,
    prefijo: str,
    *,
    debe_existir: bool = False,
) -> Path:
    """Como ``ruta_bajo`` pero la ruta incluye un prefijo conocido.

    Se usa con las rutas que guarda la base de datos:
    ``static/images/<cliente>/<factura>/foto.jpg``. El prefijo se elimina y el
    resto se resuelve y valida contra ``base``.
    """
    texto = str(valor or "").strip().lstrip("/")
    partes_prefijo = [p for p in str(prefijo or "").strip().strip("/").split("/") if p]
    if not texto or not partes_prefijo:
        raise RutaNoPermitida("Ruta vacía.")
    if "\\" in texto:
        raise RutaNoPermitida("Ruta con separador invertido.")

    partes = texto.split("/")
    if len(partes) <= len(partes_prefijo):
        raise RutaNoPermitida("Ruta fuera de la base permitida.")
    if [p.casefold() for p in partes[:len(partes_prefijo)]] != [
        p.casefold() for p in partes_prefijo
    ]:
        raise RutaNoPermitida("Ruta fuera de la base permitida.")

    relativo = "/".join(partes[len(partes_prefijo):])
    return ruta_bajo(base, relativo, debe_existir=debe_existir)


def _raices_fotos():
    """Raíces donde el sistema guarda fotos y firmas (se leen en cada llamada)."""
    # Import diferido para no acoplar este módulo genérico a legacy_db.
    from app.services.legacy_db import obtener_dir_firmas_legacy

    return (
        (Path("static", "images"), "static/images"),
        (Path(obtener_dir_firmas_legacy()), "static/Facturas_Firmadas"),
    )


def ruta_de_imagen(valor: RutaValor, *, debe_existir: bool = False) -> Path:
    """Valida una ruta guardada que debe estar bajo ``static/images``."""
    return ruta_bajo_prefijo(
        Path("static", "images"), valor, "static/images", debe_existir=debe_existir
    )


def ruta_de_foto(valor: RutaValor, *, debe_existir: bool = False) -> Path:
    """Valida una ruta bajo ``static/images`` o ``static/Facturas_Firmadas``."""
    ultimo_error = None
    for base, prefijo in _raices_fotos():
        try:
            return ruta_bajo_prefijo(base, valor, prefijo, debe_existir=debe_existir)
        except RutaNoPermitida as exc:
            ultimo_error = exc
    raise RutaNoPermitida(
        "Ruta fuera de las carpetas de fotos permitidas."
    ) from ultimo_error


def ruta_de_huerfana(valor: RutaValor, *, debe_existir: bool = False) -> Path:
    """Valida una ruta de foto huérfana (solo ``static/images/_huerfanas``)."""
    return ruta_bajo_prefijo(
        Path("static", "images", "_huerfanas"),
        valor,
        "static/images/_huerfanas",
        debe_existir=debe_existir,
    )


def _borrar_si_es_seguro(destino: Path) -> bool:
    if not destino.is_file():
        return False
    try:
        destino.unlink()
        return True
    except OSError:
        return False


def borrar_imagen_segura(valor: RutaValor) -> bool:
    """Borra una imagen solo si está bajo ``static/images``. Nunca lanza."""
    try:
        return _borrar_si_es_seguro(ruta_de_imagen(valor))
    except RutaNoPermitida:
        return False


def borrar_foto_segura(valor: RutaValor) -> bool:
    """Borra una foto/firma bajo las raíces permitidas. Nunca lanza."""
    try:
        return _borrar_si_es_seguro(ruta_de_foto(valor))
    except RutaNoPermitida:
        return False


def borrar_huerfana_segura(valor: RutaValor) -> bool:
    """Borra una huérfana solo si está bajo ``static/images/_huerfanas``."""
    try:
        return _borrar_si_es_seguro(ruta_de_huerfana(valor))
    except RutaNoPermitida:
        return False
