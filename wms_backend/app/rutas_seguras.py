"""Resolución segura de rutas de archivos (C-03/C-04).

Concentra la validación que deben compartir `/archivos`, la importación y
cualquier operación que mueva o borre un archivo cuya ruta venga de la base de
datos o de un manifiesto.
"""

import os
import shutil
from pathlib import Path
from typing import Optional, Union

RutaValor = Union[str, Path]

EXTENSIONES_IMAGEN_PERMITIDAS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
MEDIA_TYPES_IMAGEN = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


def validar_bytes_imagen(contenido: bytes, extension: str) -> bool:
    """Comprueba extensión permitida y firma binaria real (JPEG, PNG o WEBP).

    Evita que archivos HTML, SVG, scripts u otros payloads se almacenen
    renombrados como imagen.
    """
    ext = str(extension or "").strip().lower()
    if ext and not ext.startswith("."):
        ext = f".{ext}"
    if ext not in EXTENSIONES_IMAGEN_PERMITIDAS or not contenido:
        return False
    if contenido.startswith(b"\xff\xd8\xff"):
        return True
    if contenido.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if len(contenido) >= 12 and contenido[:4] == b"RIFF" and contenido[8:12] == b"WEBP":
        return True
    return False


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


def sanitizar_carpeta_ruta(valor: object, fallback: str) -> str:
    """Normaliza un segmento de carpeta con la misma regla que /archivos."""
    limpio = "".join(c for c in str(valor or "") if c.isalnum() or c in " -_").strip()
    limpio = limpio.strip(".")
    if not limpio or limpio.casefold() == "_huerfanas":
        return fallback
    return limpio


def sanitizar_prefijo_archivo(prefijo: object, fallback: str = "IMG") -> str:
    """Normaliza un prefijo de archivo eliminando separadores de ruta y caracteres inseguros."""
    texto = str(prefijo or "").strip().replace("\\", "_").replace("/", "_")
    limpio = "".join(c if (c.isalnum() or c in "-_") else "_" for c in texto).strip("._")
    return limpio or fallback


def mover_archivo_bajo_imagenes(
    origen: Path,
    carpeta_destino: Path,
    nombre_destino: Optional[str] = None,
) -> Optional[tuple[Path, str]]:
    """Mueve ``origen`` a ``carpeta_destino`` (bajo ``static/images``) evitando colisiones.

    Si se indica ``nombre_destino``, debe ser un único nombre de archivo válido
    (sin separadores de ruta) y se usa en lugar de ``origen.name``.
    Devuelve ``(destino_resuelto, ruta_relativa_pos_unix)`` o ``None`` si no se
    pudo mover.
    """
    base_dst = carpeta_destino.as_posix().lstrip("/")
    try:
        ruta_bajo_prefijo("static/images", base_dst, "static/images")
    except RutaNoPermitida as exc:
        raise RutaNoPermitida("La carpeta de destino no es segura.") from exc

    os.makedirs(base_dst, exist_ok=True)
    if nombre_destino is not None:
        nombre = validar_ruta_relativa(nombre_destino)
        if "/" in nombre:
            raise RutaNoPermitida("El nombre de archivo destino no puede incluir subcarpetas.")
    else:
        nombre = origen.name
    ruta_dst = os.path.join(base_dst, nombre)

    if os.path.exists(ruta_dst) and os.path.realpath(ruta_dst) != str(origen):
        raiz, ext = os.path.splitext(nombre)
        i = 1
        while os.path.exists(ruta_dst):
            ruta_dst = os.path.join(base_dst, f"{raiz}_{i}{ext}")
            i += 1

    try:
        destino = ruta_bajo_prefijo("static/images", ruta_dst, "static/images")
    except RutaNoPermitida as exc:
        raise RutaNoPermitida("La ruta de destino no es segura.") from exc

    try:
        shutil.move(str(origen), str(destino))
    except OSError:
        try:
            shutil.copy2(str(origen), str(destino))
            origen.unlink()
        except OSError:
            return None

    return destino, ruta_dst.replace("\\", "/")


def _limpiar_directorios_vacios(carpetas: set[Path], base_resuelta: Path) -> None:
    """Elimina carpetas vacías dejadas tras mover archivos, sin salir de ``base_resuelta``."""
    for carpeta in sorted(carpetas, key=lambda p: len(p.parts), reverse=True):
        actual = carpeta
        while actual != base_resuelta and actual.is_relative_to(base_resuelta):
            try:
                actual.rmdir()
            except OSError:
                break
            actual = actual.parent


def reubicar_archivos_factura(
    factura,
    codigo_cliente: Optional[str],
    numero_factura: Optional[str],
    *,
    pagos_factura: Optional[list] = None,
    rutas_mapeadas: Optional[dict[str, str]] = None,
) -> list[tuple[Path, Path]]:
    """Mueve las fotos y comprobantes de una factura bajo ``static/images`` a la carpeta actual del cliente.

    Se usa al cambiar el cliente o número de una factura (o el código de un cliente)
    para que ``/archivos`` siga autorizando al tenant propietario sin dejar rutas
    huérfanas en la carpeta del cliente anterior.
    """
    base_imagenes = Path("static", "images").resolve()
    cli_seg = sanitizar_carpeta_ruta(codigo_cliente, "N_A")
    fac_seg = sanitizar_carpeta_ruta(
        numero_factura, f"factura_{getattr(factura, 'id', 'sin_id')}"
    )

    objetivos: list[tuple[object, str]] = [
        (factura, "foto_factura_url"),
        (factura, "foto_guia_firmada_url"),
    ]
    for item in getattr(factura, "items", None) or []:
        objetivos.append((item, "foto_articulo_url"))
    for det in getattr(factura, "detalles_despacho", None) or []:
        objetivos.append((det, "foto_firma_url"))
    for pago in getattr(factura, "pagos", None) or []:
        objetivos.append((pago, "comprobante_url"))
    for pago_fac in pagos_factura or []:
        objetivos.append((pago_fac, "comprobante_url"))

    if rutas_mapeadas is None:
        rutas_mapeadas = {}
    movidos: list[tuple[Path, Path]] = []
    carpetas_origen: set[Path] = set()

    for obj, attr in objetivos:
        ruta_actual = getattr(obj, attr, None)
        if not ruta_actual:
            continue

        ruta_norm = str(ruta_actual).strip().lstrip("/")
        if ruta_norm in rutas_mapeadas:
            setattr(obj, attr, rutas_mapeadas[ruta_norm])
            continue

        try:
            origen = ruta_de_imagen(ruta_actual, debe_existir=True)
        except RutaNoPermitida:
            continue

        try:
            rel = origen.relative_to(base_imagenes)
        except ValueError:
            continue
        if len(rel.parts) < 2 or rel.parts[0].casefold() == "_huerfanas":
            continue

        tiene_firmas = any(parte.casefold() == "firmas" for parte in rel.parts[1:-1])
        carpeta_rel = Path("static", "images", cli_seg, fac_seg)
        if tiene_firmas:
            carpeta_rel = carpeta_rel / "firmas"

        destino_dir = (base_imagenes / cli_seg / fac_seg / "firmas").resolve() if tiene_firmas else (base_imagenes / cli_seg / fac_seg).resolve()
        if origen.parent == destino_dir:
            continue

        resultado = mover_archivo_bajo_imagenes(origen, carpeta_rel)
        if resultado is None:
            continue

        destino_resuelto, nueva_ruta = resultado
        rutas_mapeadas[ruta_norm] = nueva_ruta
        movidos.append((origen, destino_resuelto))
        carpetas_origen.add(origen.parent)
        setattr(obj, attr, nueva_ruta)

    if carpetas_origen:
        _limpiar_directorios_vacios(carpetas_origen, base_imagenes)

    return movidos


def revertir_archivos_movidos(movidos: list[tuple[Path, Path]]) -> None:
    """Revierte movimientos de archivos si falla la transacción en BD."""
    for origen, destino in reversed(movidos):
        if destino.is_file() and not origen.exists():
            try:
                origen.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(destino), str(origen))
            except OSError:
                pass
