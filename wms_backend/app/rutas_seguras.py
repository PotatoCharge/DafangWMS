"""Resolución segura de rutas de archivos (C-03/C-04).

Concentra la validación que deben compartir `/archivos`, la importación y
cualquier operación que mueva o borre un archivo cuya ruta venga de la base de
datos o de un manifiesto.
"""

import os
import shutil
from pathlib import Path
from typing import Iterable, Optional, Union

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


def _normalizar_ruta_bd(valor: RutaValor) -> str:
    """Normaliza una ruta almacenada en BD para comparaciones consistentes."""
    return str(valor or "").strip().replace("\\", "/").lstrip("/")


def rutas_en_uso_en_bd(
    db,
    rutas: Iterable[RutaValor],
    *,
    excluir_factura_ids: Optional[set[int]] = None,
    excluir_pago_factura_ids: Optional[set[int]] = None,
) -> set[str]:
    """Devuelve el subconjunto de ``rutas`` que sigue referenciado en la BD.

    Se usa antes de borrar o mover archivos físicos para evitar eliminar imágenes
    que siguen siendo apuntadas por otra factura, ítem, pago, firma o huérfana.
    """
    if db is None:
        return set()

    objetivo = {_normalizar_ruta_bd(r) for r in (rutas or ()) if _normalizar_ruta_bd(r)}
    if not objetivo:
        return set()

    from sqlalchemy import or_
    from app.models import (
        DetalleDespacho,
        FacturaInventario,
        FotoComprobanteHuerfana,
        ItemFactura,
        LegacyDespacho,
        LegacyFactura,
        Pago,
        PagoFactura,
    )

    excl_fac = {int(fid) for fid in (excluir_factura_ids or ()) if fid is not None}
    excl_pf = {int(pid) for pid in (excluir_pago_factura_ids or ()) if pid is not None}

    en_uso: set[str] = set()
    pendientes = sorted(objetivo)
    tam_lote = 200

    for inicio in range(0, len(pendientes), tam_lote):
        lote = [r for r in pendientes[inicio:inicio + tam_lote] if r not in en_uso]
        if not lote:
            continue
        variantes = sorted({r for r in lote} | {f"/{r}" for r in lote})

        consultas = []

        q_fac_img = db.query(FacturaInventario.foto_factura_url).filter(
            FacturaInventario.foto_factura_url.in_(variantes)
        )
        q_fac_firma = db.query(FacturaInventario.foto_guia_firmada_url).filter(
            FacturaInventario.foto_guia_firmada_url.in_(variantes)
        )
        q_item = db.query(ItemFactura.foto_articulo_url).filter(
            ItemFactura.foto_articulo_url.in_(variantes)
        )
        q_det = db.query(DetalleDespacho.foto_firma_url).filter(
            DetalleDespacho.foto_firma_url.in_(variantes)
        )
        q_pago = db.query(Pago.comprobante_url).filter(
            Pago.comprobante_url.in_(variantes)
        )
        if excl_fac:
            q_fac_img = q_fac_img.filter(FacturaInventario.id.notin_(excl_fac))
            q_fac_firma = q_fac_firma.filter(FacturaInventario.id.notin_(excl_fac))
            q_item = q_item.filter(
                or_(ItemFactura.factura_id.is_(None), ItemFactura.factura_id.notin_(excl_fac))
            )
            q_det = q_det.filter(
                or_(
                    DetalleDespacho.factura_id.is_(None),
                    DetalleDespacho.factura_id.notin_(excl_fac),
                )
            )
            q_pago = q_pago.filter(
                or_(Pago.factura_id.is_(None), Pago.factura_id.notin_(excl_fac))
            )

        q_pf = db.query(PagoFactura.comprobante_url).filter(
            PagoFactura.comprobante_url.in_(variantes)
        )
        if excl_pf:
            q_pf = q_pf.filter(PagoFactura.id.notin_(excl_pf))

        q_huerf = db.query(FotoComprobanteHuerfana.ruta_foto).filter(
            FotoComprobanteHuerfana.ruta_foto.in_(variantes)
        )
        q_leg_fac = db.query(LegacyFactura.foto_firma_url).filter(
            LegacyFactura.foto_firma_url.in_(variantes)
        )
        q_leg_desp = db.query(LegacyDespacho.foto_firma_url).filter(
            LegacyDespacho.foto_firma_url.in_(variantes)
        )

        consultas.extend([
            q_fac_img,
            q_fac_firma,
            q_item,
            q_det,
            q_pago,
            q_pf,
            q_huerf,
            q_leg_fac,
            q_leg_desp,
        ])

        for consulta in consultas:
            for (ruta_raw,) in consulta.all():
                norm = _normalizar_ruta_bd(ruta_raw)
                if norm in objetivo:
                    en_uso.add(norm)
            if en_uso == objetivo:
                return en_uso

    return en_uso


def ruta_en_uso_en_bd(
    db,
    valor: RutaValor,
    *,
    excluir_factura_ids: Optional[set[int]] = None,
    excluir_pago_factura_ids: Optional[set[int]] = None,
) -> bool:
    """Indica si ``valor`` sigue referenciado en la BD."""
    norm = _normalizar_ruta_bd(valor)
    if not norm:
        return False
    return bool(
        rutas_en_uso_en_bd(
            db,
            [norm],
            excluir_factura_ids=excluir_factura_ids,
            excluir_pago_factura_ids=excluir_pago_factura_ids,
        )
    )


def borrar_imagen_si_huerfana(db, valor: RutaValor) -> bool:
    """Borra una imagen bajo ``static/images`` solo si nadie más la referencia en BD."""
    if not _normalizar_ruta_bd(valor) or ruta_en_uso_en_bd(db, valor):
        return False
    return borrar_imagen_segura(valor)


def borrar_foto_si_huerfana(db, valor: RutaValor) -> bool:
    """Borra una foto/firma permitida solo si nadie más la referencia en BD."""
    if not _normalizar_ruta_bd(valor) or ruta_en_uso_en_bd(db, valor):
        return False
    return borrar_foto_segura(valor)


def borrar_huerfana_si_no_usada(db, valor: RutaValor) -> bool:
    """Borra una foto huérfana solo si no está referenciada en BD."""
    if not _normalizar_ruta_bd(valor) or ruta_en_uso_en_bd(db, valor):
        return False
    return borrar_huerfana_segura(valor)


def borrar_archivos_si_huerfanos(
    db,
    *,
    imagenes: Iterable[RutaValor] = (),
    fotos: Iterable[RutaValor] = (),
    huerfanas: Iterable[RutaValor] = (),
) -> None:
    """Elimina físicamente en lote solo las rutas que ya no tienen referencias en BD."""
    lista_img = [r for r in (imagenes or ()) if _normalizar_ruta_bd(r)]
    lista_fotos = [r for r in (fotos or ()) if _normalizar_ruta_bd(r)]
    lista_huerf = [r for r in (huerfanas or ()) if _normalizar_ruta_bd(r)]

    todas = [*lista_img, *lista_fotos, *lista_huerf]
    if not todas:
        return

    en_uso = rutas_en_uso_en_bd(db, todas)

    vistos: set[str] = set()
    for ruta in lista_huerf:
        norm = _normalizar_ruta_bd(ruta)
        if norm in vistos or norm in en_uso:
            continue
        vistos.add(norm)
        borrar_huerfana_segura(ruta)

    for ruta in lista_img:
        norm = _normalizar_ruta_bd(ruta)
        if norm in vistos or norm in en_uso:
            continue
        vistos.add(norm)
        borrar_imagen_segura(ruta)

    for ruta in lista_fotos:
        norm = _normalizar_ruta_bd(ruta)
        if norm in vistos or norm in en_uso:
            continue
        vistos.add(norm)
        borrar_foto_segura(ruta)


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
    *,
    copiar: bool = False,
) -> Optional[tuple[Path, str]]:
    """Mueve (o copia si ``copiar=True``) ``origen`` a ``carpeta_destino`` evitando colisiones.

    Si se indica ``nombre_destino``, debe ser un único nombre de archivo válido
    (sin separadores de ruta) y se usa en lugar de ``origen.name``.
    Devuelve ``(destino_resuelto, ruta_relativa_pos_unix)`` o ``None`` si no se
    pudo completar la operación.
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

    if copiar:
        if destino.resolve() != origen.resolve():
            try:
                shutil.copy2(str(origen), str(destino))
            except OSError:
                return None
        return destino, ruta_dst.replace("\\", "/")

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
    db=None,
    excluir_factura_ids: Optional[set[int]] = None,
    excluir_pago_factura_ids: Optional[set[int]] = None,
) -> list[tuple[Path, Path]]:
    """Mueve las fotos y comprobantes de una factura bajo ``static/images`` a la carpeta actual del cliente.

    Se usa al cambiar el cliente o número de una factura (o el código de un cliente)
    para que ``/archivos`` siga autorizando al tenant propietario sin dejar rutas
    huérfanas en la carpeta del cliente anterior. Si ``db`` se proporciona, copia en
    lugar de mover los archivos que sigan referenciados por otras entidades en BD.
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

    rutas_compartidas: set[str] = set()
    if db is not None:
        candidatas = []
        for obj, attr in objetivos:
            ruta_raw = getattr(obj, attr, None)
            if not ruta_raw:
                continue
            ruta_norm = _normalizar_ruta_bd(ruta_raw)
            if ruta_norm and ruta_norm not in rutas_mapeadas:
                candidatas.append(ruta_norm)
        if candidatas:
            excl_fac = (
                excluir_factura_ids
                if excluir_factura_ids is not None
                else ({factura.id} if getattr(factura, "id", None) is not None else set())
            )
            excl_pf = (
                excluir_pago_factura_ids
                if excluir_pago_factura_ids is not None
                else {
                    pf.id
                    for pf in (pagos_factura or [])
                    if getattr(pf, "id", None) is not None
                }
            )
            rutas_compartidas = rutas_en_uso_en_bd(
                db,
                candidatas,
                excluir_factura_ids=excl_fac,
                excluir_pago_factura_ids=excl_pf,
            )

    movidos: list[tuple[Path, Path]] = []
    carpetas_origen: set[Path] = set()

    for obj, attr in objetivos:
        ruta_actual = getattr(obj, attr, None)
        if not ruta_actual:
            continue

        ruta_norm = _normalizar_ruta_bd(ruta_actual)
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

        es_compartida = ruta_norm in rutas_compartidas
        resultado = mover_archivo_bajo_imagenes(origen, carpeta_rel, copiar=es_compartida)
        if resultado is None:
            continue

        destino_resuelto, nueva_ruta = resultado
        rutas_mapeadas[ruta_norm] = nueva_ruta
        movidos.append((origen, destino_resuelto))
        if not es_compartida:
            carpetas_origen.add(origen.parent)
        setattr(obj, attr, nueva_ruta)

    if carpetas_origen:
        _limpiar_directorios_vacios(carpetas_origen, base_imagenes)

    return movidos


def revertir_archivos_movidos(movidos: list[tuple[Path, Path]]) -> None:
    """Revierte movimientos o copias de archivos si falla la transacción en BD."""
    for origen, destino in reversed(movidos):
        if not destino.is_file():
            continue
        try:
            if origen.exists():
                if destino.resolve() != origen.resolve():
                    destino.unlink()
            else:
                origen.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(destino), str(origen))
        except OSError:
            pass
