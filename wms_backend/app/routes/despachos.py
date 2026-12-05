import os
import re
import io
from urllib.parse import quote
from uuid import uuid4
from datetime import datetime, time, timedelta
from typing import List, Optional
import pandas as pd
import openpyxl
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
from openpyxl.utils import get_column_letter
from fpdf import FPDF
from fpdf.enums import XPos, YPos
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import cast, String, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased, joinedload, selectinload
from app.database import get_db
from app.models import DespachoCamion, DetalleDespacho, FacturaInventario, Chofer, Contenedor, Cliente, Usuario
from app.pagination import (
    LIMITE_SIN_PAGINACION,
    coincide_sin_acentos,
    normalizar_limit,
    patron_like_sin_acentos,
)
from app.rutas_seguras import (
    RutaNoPermitida,
    borrar_archivos_si_huerfanos,
    borrar_foto_si_huerfana,
    ruta_de_foto,
    sanitizar_carpeta_ruta,
    validar_bytes_imagen,
)
from app.security import get_current_user, obtener_permisos_usuario, requerir_permiso
from app.security_tenant import (
    aplicar_filtro_tenant,
    es_usuario_tenant,
    factura_pertenece_a_tenant,
    obtener_codigos_tenant,
    requerir_no_tenant,
)
from app.services.legacy_db import (
    normalizar_numero_factura_excel,
    poblar_datos_excel_global_legacy,
)
from app.services.recalcular import recalcular_estado_factura
from app.utils import (
    formatear_hora_12h,
    header_content_disposition,
    leer_upload_con_limite,
    sanitizar_celda_excel,
    sanitizar_nombre_hoja_excel,
)

router = APIRouter(
    prefix="/api/despachos",
    tags=["Despachos y Salidas"]
)

# Fotografías de guía firmada que llegan desde el celular.
MAX_FIRMA_BYTES = 15 * 1024 * 1024  # 15 MB
EXTENSIONES_FIRMA = {"jpg", "jpeg", "png", "webp"}
ESTADOS_DESPACHO_VALIDOS = frozenset({"En Carga", "Confirmado"})


def _ahora_local_naive() -> datetime:
    """Devuelve la fecha y hora local del servidor sin zona ni microsegundos."""
    return datetime.now().replace(microsecond=0)


def _clave_orden_natural(valor):
    """Clave para ordenar "de menor a mayor" números de factura y códigos.

    Usa el primer bloque numérico del texto, así "1002" va antes que "10010" y
    "NO.1002" se ordena junto a "1002". Lo que no tiene números queda al final,
    en orden alfabético.
    """
    texto = str(valor or "").strip()
    coincidencia = re.search(r"\d+", texto)
    if coincidencia:
        return (0, int(coincidencia.group()), texto.lower())
    return (1, 0, texto.lower())


def _detalles_ordenados_por_factura(detalles):
    """Detalles de un despacho con las facturas de menor a mayor."""
    return sorted(
        detalles or [],
        key=lambda det: _clave_orden_natural(det.factura.numero_factura if det.factura else ""),
    )


def _detalles_agrupados_por_cliente(detalles):
    """Ordena por cliente y, dentro de cada cliente, las facturas de menor a mayor."""
    return sorted(
        detalles or [],
        key=lambda det: (
            _clave_orden_natural(
                det.factura.cliente.codigo_cliente if (det.factura and det.factura.cliente) else ""
            ),
            _clave_orden_natural(det.factura.numero_factura if det.factura else ""),
        ),
    )


def _clientes_unicos_despacho(detalles):
    """Clientes distintos que llevan carga en el camión, en el orden recibido."""
    vistos = set()
    clientes = []
    for detalle in detalles or []:
        cliente = detalle.factura.cliente if (detalle.factura and detalle.factura.cliente) else None
        if not cliente:
            continue
        clave = cliente.id if cliente.id is not None else cliente.codigo_cliente
        if clave in vistos:
            continue
        vistos.add(clave)
        clientes.append(cliente)
    return clientes


def _texto_pdf(valor):
    """Normaliza texto para las fuentes core de PDF (latin-1)."""
    return str(valor or "").encode("latin-1", "replace").decode("latin-1")


# --- PDF: fuentes con chino y reparto de la tabla en la hoja ---
PDF_MARGEN_INFERIOR = 12.0      # mm
PDF_ALTO_FILA_MAX = 10.0        # mm, fila cómoda
PDF_ALTO_FILA_MIN = 5.0         # mm, fila compacta pero legible
PDF_ALTO_TOTALES = 10.0         # fila de total de cajas
PDF_ALTO_FIRMAS = 77.0          # bloque de firmas
PDF_ALTO_ETIQUETA_COPIA = 7.0   # línea extra de la copia del chofer

ETIQUETA_COPIA_DESPACHO = "COPIA PARA EL CHOFER Y LOS CALETEROS (SIN FIRMAS)"

_FUENTE_CJK_CACHE = None


def _es_latin1(valor):
    try:
        str(valor or "").encode("latin-1")
        return True
    except UnicodeEncodeError:
        return False


def _alto_fila_pdf(espacio_disponible, total_filas):
    """Reparte el alto de la hoja entre las filas de la tabla del PDF.

    Devuelve una altura entre PDF_ALTO_FILA_MIN y PDF_ALTO_FILA_MAX para que
    quepa la mayor cantidad de filas posible en la primera página.
    """
    if total_filas <= 0:
        return PDF_ALTO_FILA_MAX
    proporcion = espacio_disponible / total_filas
    return round(max(PDF_ALTO_FILA_MIN, min(PDF_ALTO_FILA_MAX, proporcion)), 1)


def _codigo_cliente_detalle(detalle):
    if detalle and detalle.factura and detalle.factura.cliente:
        return detalle.factura.cliente.codigo_cliente or "N/A"
    return "N/A"


def _cbm_y_peso_factura(factura):
    """CBM y peso (kg) de una factura completa, y las cajas que representan.

    El CBM sale de la factura y, si no está, se calcula desde los artículos.
    El peso se toma del total de cada artículo o de su peso unitario. Las cajas
    se usan para prorratear lo que el camión lleva cuando carga solo una parte.
    """
    items = list(factura.items or [])
    cajas_items = sum((item.cantidad or 0) for item in items)

    cbm = factura.cbm_total or 0.0
    if not cbm:
        cbm = sum((item.cbm_caja or 0.0) * (item.cantidad or 0) for item in items)

    peso = sum(
        (item.peso_total or 0.0) or ((item.peso_unitario or 0.0) * (item.cantidad or 0))
        for item in items
    )

    cajas = max(cajas_items, factura.cantidad_esperada or 0, factura.cantidad_recibida or 0)
    return cbm, peso, cajas


def _totales_carga_despacho(detalles):
    """Cajas, CBM y peso que lleva cargados el camión.

    Las facturas cargadas parcialmente se prorratean por cajas enviadas.
    """
    total_cajas = 0
    total_cbm = 0.0
    total_peso = 0.0
    for det in detalles or []:
        cbm_factura, peso_factura, cajas_factura = _cbm_y_peso_factura(det.factura)
        factor = (det.cajas_enviadas / cajas_factura) if cajas_factura else 1.0
        total_cajas += det.cajas_enviadas or 0
        total_cbm += cbm_factura * factor
        total_peso += peso_factura * factor
    return total_cajas, round(total_cbm, 3), round(total_peso, 2)


def _variante_negrita(ruta):
    candidata = ruta.replace("Regular", "Bold")
    return candidata if candidata != ruta and os.path.isfile(candidata) else None


def _indice_cara_china(ruta):
    """En un TTC (varias caras) elige la variante de chino simplificado."""
    if not ruta.lower().endswith(".ttc"):
        return 0
    try:
        from fontTools.ttLib import TTCollection

        coleccion = TTCollection(ruta, lazy=True)
        for indice, fuente in enumerate(coleccion.fonts):
            nombres = " ".join(
                registro.toUnicode()
                for registro in fuente["name"].names
                if registro.nameID in (1, 4)
            )
            if " SC" in nombres or "Simplified" in nombres:
                return indice
    except Exception:
        pass
    return 0


def _buscar_fuente_cjk():
    """Busca una fuente con ideogramas chinos para el PDF.

    Las fuentes core de fpdf2 solo cubren latin-1, por eso los nombres chinos
    se imprimían como "???". Se usa una fuente del sistema si está instalada
    (paquete fonts-noto-cjk) o la indicada en PDF_FUENTE_CJK.
    Devuelve (ruta, índice_de_cara, ruta_negrita|None) o None.
    """
    global _FUENTE_CJK_CACHE
    if _FUENTE_CJK_CACHE is not None:
        return _FUENTE_CJK_CACHE or None

    candidatos = []
    configurada = (os.getenv("PDF_FUENTE_CJK") or "").strip()
    if configurada:
        candidatos.append(configurada)
    candidatos.extend([
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/arphic/uming.ttc",
    ])

    for ruta in candidatos:
        if not os.path.isfile(ruta):
            continue
        _FUENTE_CJK_CACHE = (ruta, _indice_cara_china(ruta), _variante_negrita(ruta))
        return _FUENTE_CJK_CACHE

    _FUENTE_CJK_CACHE = ()
    return None


def _preparar_fuente_cjk_pdf(pdf, detalles):
    """Registra en el PDF la fuente con ideogramas si algún cliente la necesita.

    Revisa nombre y dirección: la hoja de direcciones también puede tener
    caracteres que las fuentes core no cubren.

    Devuelve la tupla de la fuente, False si no hay ninguna instalada, o None
    si todos los textos son latin-1 (no hace falta fuente especial).
    """
    necesita = False
    for det in detalles:
        cliente = det.factura.cliente if (det.factura and det.factura.cliente) else None
        if not cliente:
            continue
        for texto in (cliente.nombre, cliente.direccion):
            if texto and not _es_latin1(texto):
                necesita = True
                break
        if necesita:
            break
    if not necesita:
        return None

    fuente = _buscar_fuente_cjk()
    if not fuente:
        return False

    pdf.add_font("CJK", "", fuente[0], collection_font_number=fuente[1])
    if fuente[2]:
        pdf.add_font("CJK", "B", fuente[2], collection_font_number=fuente[1])
    return fuente


class ChoferBase(BaseModel):
    nombre: str
    cedula_placa: Optional[str] = None


class DespachoCreate(BaseModel):
    ruta: Optional[str] = None
    retiro_cliente: bool = False
    chofer_id: Optional[int] = None
    fecha: Optional[str] = None  # Formato YYYY-MM-DD


class DespachoUpdate(BaseModel):
    fecha: Optional[str] = None  # Formato YYYY-MM-DD
    hora: Optional[str] = None   # Formato HH:MM (también acepta "hh:mm AM/PM")
    ruta: Optional[str] = None
    retiro_cliente: Optional[bool] = None
    chofer_id: Optional[int] = None


class CambiarEstadoRequest(BaseModel):
    estado: str


class DetalleCarga(BaseModel):
    factura_id: Optional[int] = None
    numero_factura: str
    contenedor_interno: str
    cajas_a_enviar: int


class DespachoCargaRequest(BaseModel):
    detalles: List[DetalleCarga]


class ActualizarCantidadRequest(BaseModel):
    nueva_cantidad: int


def _datos_chofer(despacho: DespachoCamion):
    """
    Devuelve siempre una tupla segura (nombre, placa) aun cuando despacho.chofer
    o sus atributos sean None.
    """
    default_nombre = "__________"
    default_placa = "___________"

    if getattr(despacho, "retiro_cliente", False):
        return ("Retiro Personal (Cliente)", default_placa)

    chofer = getattr(despacho, "chofer", None)
    if not chofer:
        return (default_nombre, default_placa)

    nombre_raw = getattr(chofer, "nombre", None) or ""
    nombre_limpio = nombre_raw.replace("👤", "").strip() or default_nombre
    placa_limpia = (getattr(chofer, "cedula_placa", None) or "").strip() or default_placa
    return (nombre_limpio, placa_limpia)


def _sanear_huerfanos_despacho(db: Session):
    """
    Limpia cualquier DetalleDespacho huérfano (despacho_id IS NULL) que haya quedado
    de eliminaciones previas y restaura el estatus de las facturas afectadas.
    """
    huerfanos = db.query(DetalleDespacho).filter(DetalleDespacho.despacho_id.is_(None)).all()
    if not huerfanos:
        return

    facturas_a_reparar = [h.factura for h in huerfanos if h.factura]
    db.query(DetalleDespacho).filter(DetalleDespacho.despacho_id.is_(None)).delete(synchronize_session=False)
    db.flush()

    for fac in set(facturas_a_reparar):
        recalcular_estado_factura(fac, db)

    db.commit()


# ==========================================
# 1. GESTIÓN DE CHOFERES (CREAR, LISTAR, EDITAR, ELIMINAR)
# ==========================================
@router.post("/choferes", dependencies=[Depends(requerir_permiso("crear", "editar")), Depends(requerir_no_tenant)])
def crear_chofer(chofer: ChoferBase, db: Session = Depends(get_db)):
    nombre_limpio = chofer.nombre.strip()
    if not nombre_limpio:
        raise HTTPException(400, "El nombre del chofer no puede estar vacío.")
    nuevo_chofer = Chofer(nombre=nombre_limpio, cedula_placa=(chofer.cedula_placa or "").strip() or None)
    db.add(nuevo_chofer)
    db.commit()
    db.refresh(nuevo_chofer)
    return {"id": nuevo_chofer.id, "nombre": nuevo_chofer.nombre, "cedula_placa": nuevo_chofer.cedula_placa}


@router.get("/choferes")
def listar_choferes(db: Session = Depends(get_db)):
    choferes = db.query(Chofer).order_by(Chofer.id.asc()).all()
    resultados = [{"id": c.id, "nombre": c.nombre, "cedula_placa": c.cedula_placa} for c in choferes]
    if not any(c["nombre"] == "👤 Retiro Personal (Cliente)" for c in resultados):
        resultados.insert(0, {"id": 0, "nombre": "👤 Retiro Personal (Cliente)", "cedula_placa": "Vehículo Propio"})
    return resultados


@router.put("/choferes/{chofer_id}", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
def actualizar_chofer(chofer_id: int, datos: ChoferBase, db: Session = Depends(get_db)):
    if chofer_id == 0:
        raise HTTPException(400, "No se puede editar la opción de Retiro Personal.")
    chofer = db.query(Chofer).filter(Chofer.id == chofer_id).first()
    if not chofer:
        raise HTTPException(404, "Chofer no encontrado.")

    nombre_limpio = datos.nombre.strip()
    if not nombre_limpio:
        raise HTTPException(400, "El nombre del chofer es obligatorio.")

    chofer.nombre = nombre_limpio
    chofer.cedula_placa = (datos.cedula_placa or "").strip() or None
    db.commit()
    db.refresh(chofer)
    return {"mensaje": "Chofer actualizado correctamente.", "id": chofer.id, "nombre": chofer.nombre, "cedula_placa": chofer.cedula_placa}


@router.delete("/choferes/{chofer_id}", dependencies=[Depends(requerir_permiso("eliminar")), Depends(requerir_no_tenant)])
def eliminar_chofer(chofer_id: int, db: Session = Depends(get_db)):
    if chofer_id == 0:
        raise HTTPException(400, "No se puede eliminar la opción de Retiro Personal.")
    chofer = db.query(Chofer).filter(Chofer.id == chofer_id).first()
    if not chofer:
        raise HTTPException(404, "Chofer no encontrado")
    tiene_despachos = (
        db.query(DespachoCamion.id)
        .filter(DespachoCamion.chofer_id == chofer_id)
        .first()
    )
    if tiene_despachos:
        raise HTTPException(400, "No se puede eliminar este chofer porque tiene camiones en el historial.")
    try:
        db.delete(chofer)
        db.commit()
        return {"mensaje": "Chofer eliminado correctamente."}
    except Exception:
        db.rollback()
        raise HTTPException(400, "No se puede eliminar este chofer porque tiene camiones en el historial.")


# ==========================================
# 2. HISTORIAL, DETALLE, ESTADO, EDICIÓN Y ELIMINACIÓN DE DESPACHOS
# ==========================================
@router.get("/historial")
def historial_despachos(
    skip: int = 0,
    limit: int = 0,
    q: Optional[str] = None,
    fecha: Optional[str] = None,
    estado: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    query = aplicar_filtro_tenant(db.query(DespachoCamion), current_user, join_model=DespachoCamion)

    if estado and estado.strip():
        estado_limpio = estado.strip()
        if estado_limpio == "En Carga":
            query = query.filter(
                or_(
                    DespachoCamion.estado == "En Carga",
                    DespachoCamion.estado.is_(None),
                    DespachoCamion.estado == "",
                )
            )
        else:
            query = query.filter(DespachoCamion.estado == estado_limpio)

    if fecha:
        try:
            dia = datetime.strptime(fecha.strip(), "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(400, "Formato de fecha inválido. Use YYYY-MM-DD.")

        inicio = datetime.combine(dia, time.min)
        query = query.filter(
            DespachoCamion.fecha >= inicio,
            DespachoCamion.fecha < inicio + timedelta(days=1),
        )

    patron = patron_like_sin_acentos(q)
    if patron:
        DetalleBusqueda = aliased(DetalleDespacho)
        FacturaBusqueda = aliased(FacturaInventario)
        ClienteBusqueda = aliased(Cliente)
        sub_facturas = (
            db.query(DetalleBusqueda.id)
            .join(FacturaBusqueda, DetalleBusqueda.factura_id == FacturaBusqueda.id)
            .join(ClienteBusqueda, FacturaBusqueda.cliente_id == ClienteBusqueda.id)
            .filter(
                DetalleBusqueda.despacho_id == DespachoCamion.id,
                or_(
                    coincide_sin_acentos(FacturaBusqueda.numero_factura, patron),
                    coincide_sin_acentos(ClienteBusqueda.codigo_cliente, patron),
                    coincide_sin_acentos(ClienteBusqueda.nombre, patron),
                )
            )
        )
        if es_usuario_tenant(current_user):
            sub_facturas = sub_facturas.filter(
                ClienteBusqueda.codigo_cliente.in_(obtener_codigos_tenant(current_user))
            )
        query = query.filter(or_(
            coincide_sin_acentos(DespachoCamion.codigo_despacho, patron),
            coincide_sin_acentos(DespachoCamion.ruta, patron),
            coincide_sin_acentos(cast(DespachoCamion.fecha, String), patron),
            DespachoCamion.chofer.has(coincide_sin_acentos(Chofer.nombre, patron)),
            sub_facturas.exists(),
        ))

    total = query.count() if limit > 0 else 0
    limite = normalizar_limit(limit)
    skip = max(skip, 0)
    query = query.options(
        joinedload(DespachoCamion.chofer),
        selectinload(DespachoCamion.detalles)
        .joinedload(DetalleDespacho.factura)
        .joinedload(FacturaInventario.cliente),
    ).order_by(DespachoCamion.fecha.desc(), DespachoCamion.id.desc())
    if limite > 0:
        despachos = query.offset(skip).limit(limite).all()
    else:
        despachos = query.offset(skip).limit(LIMITE_SIN_PAGINACION).all()
    resultado = []
    for d in despachos:
        detalles_visibles = [
            det for det in (d.detalles or [])
            if det.factura and factura_pertenece_a_tenant(det.factura, current_user)
        ]
        total_cajas = sum(det.cajas_enviadas for det in detalles_visibles)

        facturas_list = []
        clientes_list = []
        cajas_por_factura: dict[int, int] = {}

        for det in detalles_visibles:
            cajas_por_factura[det.factura_id] = (
                cajas_por_factura.get(det.factura_id, 0) + (det.cajas_enviadas or 0)
            )
            facturas_list.append(str(det.factura.numero_factura))
            if det.factura.cliente:
                clientes_list.append(str(det.factura.cliente.codigo_cliente or ""))
                clientes_list.append(str(det.factura.cliente.nombre or ""))

        facturas_unicas = sorted(set(facturas_list), key=_clave_orden_natural)
        clientes_unicos = sorted(set(filter(None, clientes_list)), key=_clave_orden_natural)

        resultado.append({
            "id": d.id,
            "codigo_despacho": d.codigo_despacho,
            "estado": getattr(d, 'estado', 'En Carga') or 'En Carga',
            "fecha": d.fecha.strftime('%Y-%m-%d') if d.fecha else "N/A",
            "hora": formatear_hora_12h(d.hora),
            "ruta": d.ruta,
            "retiro_cliente": bool(d.retiro_cliente),
            "chofer_id": 0 if d.retiro_cliente else d.chofer_id,
            "responsable": "👤 Retiro Personal" if d.retiro_cliente else (d.chofer.nombre if d.chofer else "N/A"),
            "total_cajas": total_cajas,
            "cajas_por_factura": cajas_por_factura,
            "facturas": facturas_unicas,
            "clientes": clientes_unicos
        })
    if limite > 0:
        return {"items": resultado, "total": total, "skip": skip, "limit": limite}
    return resultado


@router.get("/detalle/{codigo_despacho}")
def obtener_detalle_despacho(
    codigo_despacho: str,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    query = aplicar_filtro_tenant(db.query(DespachoCamion), current_user, join_model=DespachoCamion)
    query = query.options(
        joinedload(DespachoCamion.chofer),
        selectinload(DespachoCamion.detalles)
        .joinedload(DetalleDespacho.factura)
        .joinedload(FacturaInventario.cliente),
        selectinload(DespachoCamion.detalles)
        .joinedload(DetalleDespacho.factura)
        .joinedload(FacturaInventario.contenedor),
        selectinload(DespachoCamion.detalles)
        .joinedload(DetalleDespacho.factura)
        .selectinload(FacturaInventario.items),
    )
    d = query.filter(DespachoCamion.codigo_despacho == codigo_despacho).first()
    if not d:
        if es_usuario_tenant(current_user):
            raise HTTPException(403, "No tienes permiso para consultar este despacho.")
        raise HTTPException(404, "Despacho no encontrado")

    ver_firmas = obtener_permisos_usuario(current_user).get("ver_firmas", False)
    detalles_visibles = _detalles_ordenados_por_factura([
        det for det in d.detalles
        if det.factura and factura_pertenece_a_tenant(det.factura, current_user)
    ])

    # CBM y peso de lo que el camión lleva cargado (prorrateado si es parcial).
    _, total_cbm, total_peso = _totales_carga_despacho(detalles_visibles)

    return {
        "id": d.id,
        "codigo_despacho": d.codigo_despacho,
        "estado": getattr(d, 'estado', 'En Carga') or 'En Carga',
        "fecha": d.fecha.strftime('%Y-%m-%d') if d.fecha else "N/A",
        "hora": formatear_hora_12h(d.hora),
        "ruta": d.ruta,
        "retiro_cliente": bool(d.retiro_cliente),
        "chofer_id": 0 if d.retiro_cliente else d.chofer_id,
        "responsable": "👤 Retiro Personal" if d.retiro_cliente else (d.chofer.nombre if d.chofer else "N/A"),
        "total_cbm": round(total_cbm, 3),
        "total_peso": round(total_peso, 2),
        "detalles": [
            {
                "detalle_id": det.id,
                "factura_id": det.factura.id,
                "numero_factura": det.factura.numero_factura,
                "codigo_cliente": det.factura.cliente.codigo_cliente if det.factura.cliente else "N/A",
                "cliente": det.factura.cliente.nombre if det.factura.cliente else "N/A",
                "contenedor": det.factura.contenedor.numero_interno if det.factura.contenedor else "S/N",
                "cajas_enviadas": det.cajas_enviadas,
                "max_disponible": det.factura.cantidad_recibida - (det.factura.cantidad_despachada or 0) + det.cajas_enviadas,
                "estado_factura": det.factura.estado_llegada,
                # Estado de la firma sin revelar la ruta del archivo: permite a
                # cualquier operador ver qué falta firmar aunque no tenga ver_firmas.
                "tiene_firma": bool(getattr(det, 'foto_firma_url', None)),
                "foto_firma": getattr(det, 'foto_firma_url', None) if ver_firmas else None,
                "notas_faltante": getattr(det.factura, 'notas_faltante', None)
            } for det in detalles_visibles
        ]
    }


@router.put("/{codigo_despacho}/estado", dependencies=[Depends(requerir_permiso("editar", "crear")), Depends(requerir_no_tenant)])
def cambiar_estado_despacho(codigo_despacho: str, datos: CambiarEstadoRequest, db: Session = Depends(get_db)):
    estado_nuevo = (datos.estado or "").strip()
    if estado_nuevo not in ESTADOS_DESPACHO_VALIDOS:
        raise HTTPException(
            400,
            f"Estado de despacho inválido: '{estado_nuevo}'. Valores permitidos: En Carga, Confirmado.",
        )

    d = db.query(DespachoCamion).filter(DespachoCamion.codigo_despacho == codigo_despacho).first()
    if not d:
        raise HTTPException(404, "Despacho no encontrado.")
    
    d.estado = estado_nuevo
    db.flush()

    for det in d.detalles:
        if det.factura:
            recalcular_estado_factura(det.factura, db)

    db.commit()
    return {"mensaje": f"Estado cambiado a {d.estado} y facturas actualizadas."}


@router.put("/{codigo_despacho}", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
def actualizar_despacho(codigo_despacho: str, datos: DespachoUpdate, db: Session = Depends(get_db)):
    d = db.query(DespachoCamion).filter(DespachoCamion.codigo_despacho == codigo_despacho).first()
    if not d:
        raise HTTPException(404, "Despacho no encontrado.")

    if datos.fecha and datos.fecha.strip():
        try:
            nueva_fecha = datetime.strptime(datos.fecha.strip(), "%Y-%m-%d")
            hora_base = d.fecha or _ahora_local_naive()
            d.fecha = nueva_fecha.replace(
                hour=hora_base.hour,
                minute=hora_base.minute,
                second=hora_base.second,
            )
        except ValueError:
            raise HTTPException(400, "Formato de fecha inválido. Use YYYY-MM-DD.")

    if datos.hora is not None:
        hora_limpia = (datos.hora or "").strip()
        if not hora_limpia:
            d.hora = None
        else:
            coincidencia = re.match(
                r"^(\d{1,2}):(\d{2})(?:\s*([AaPp])\.?[Mm]\.?)?$", hora_limpia
            )
            if not coincidencia:
                raise HTTPException(400, "Formato de hora inválido. Use HH:MM.")
            horas = int(coincidencia.group(1))
            minutos = int(coincidencia.group(2))
            sufijo = (coincidencia.group(3) or "").upper()
            if sufijo == "P" and horas < 12:
                horas += 12
            elif sufijo == "A" and horas == 12:
                horas = 0
            if not (0 <= horas <= 23 and 0 <= minutos <= 59):
                raise HTTPException(400, "Hora fuera de rango.")
            d.hora = formatear_hora_12h(f"{horas:02d}:{minutos:02d}")

    if datos.ruta is not None:
        d.ruta = datos.ruta.strip() or None

    if datos.retiro_cliente is not None or datos.chofer_id is not None:
        es_retiro = (
            bool(datos.retiro_cliente)
            if datos.retiro_cliente is not None
            else (datos.chofer_id == 0)
        )
        if es_retiro or datos.chofer_id == 0:
            d.retiro_cliente = True
            d.chofer_id = None
        else:
            cid = datos.chofer_id if datos.chofer_id is not None else d.chofer_id
            if not cid:
                raise HTTPException(400, "Debe seleccionar un chofer válido si no es retiro personal.")
            chofer_db = db.query(Chofer).filter(Chofer.id == cid).first()
            if not chofer_db:
                raise HTTPException(404, "El chofer seleccionado no existe.")
            d.retiro_cliente = False
            d.chofer_id = chofer_db.id

    db.commit()
    return {"mensaje": "Datos del despacho actualizados correctamente."}


@router.delete("/{codigo_despacho}", dependencies=[Depends(requerir_permiso("eliminar")), Depends(requerir_no_tenant)])
def eliminar_despacho_completo(codigo_despacho: str, db: Session = Depends(get_db)):
    d = db.query(DespachoCamion).filter(DespachoCamion.codigo_despacho == codigo_despacho).first()
    if not d:
        raise HTTPException(404, "Despacho no encontrado")

    facturas_afectadas = []
    detalles_a_borrar = list(d.detalles)  # copia explícita
    firmas_a_borrar: list[str] = []

    for det in detalles_a_borrar:
        fac = det.factura
        if fac:
            facturas_afectadas.append(fac)
            if fac.foto_guia_firmada_url and fac.foto_guia_firmada_url == getattr(det, 'foto_firma_url', None):
                fac.foto_guia_firmada_url = None

        if getattr(det, 'foto_firma_url', None):
            firmas_a_borrar.append(det.foto_firma_url)

    # 1. Borrar detalles vía ORM (mantiene Session en sync)
    for det in detalles_a_borrar:
        db.delete(det)
    db.flush()

    # 2. Ahora sí borrar el despacho (la cascada ya no encontrará hijos vivos)
    db.delete(d)
    db.flush()

    # 3. Limpiar huérfanos preexistentes (bulk delete es seguro aquí:
    #    esos objetos no fueron cargados en el Session)
    db.query(DetalleDespacho).filter(DetalleDespacho.despacho_id.is_(None))\
        .delete(synchronize_session=False)
    db.flush()

    # 4. Recalcular facturas afectadas y limpiar foto_guia_firmada_url si el archivo ya no existe
    rutas_borradas_set = set(firmas_a_borrar)
    for fac in {id(f): f for f in facturas_afectadas}.values():
        if getattr(fac, "foto_guia_firmada_url", None):
            if fac.foto_guia_firmada_url in rutas_borradas_set:
                fac.foto_guia_firmada_url = None
            else:
                try:
                    existe_guia = ruta_de_foto(fac.foto_guia_firmada_url).is_file()
                except RutaNoPermitida:
                    existe_guia = False
                if not existe_guia:
                    fac.foto_guia_firmada_url = None
        recalcular_estado_factura(fac, db)

    db.commit()

    # 5. Eliminar firmas físicas únicamente después de confirmar el commit
    borrar_archivos_si_huerfanos(db, fotos=firmas_a_borrar)

    return {"mensaje": "Despacho eliminado, stock devuelto al almacén y estatus de facturas actualizado."}
# ==========================================
# 3. CREAR Y ACTUALIZAR CARGAS DE FACTURAS EN EL CAMIÓN
# ==========================================
@router.post("/crear", dependencies=[Depends(requerir_permiso("crear")), Depends(requerir_no_tenant)])
def crear_camion(datos: DespachoCreate, db: Session = Depends(get_db)):
    chofer_id_final = None
    if not datos.retiro_cliente:
        if not datos.chofer_id or datos.chofer_id == 0:
            raise HTTPException(status_code=400, detail="Debe asignar un chofer si no es retiro personal.")
        chofer_db = db.query(Chofer).filter(Chofer.id == datos.chofer_id).first()
        if not chofer_db:
            raise HTTPException(status_code=404, detail="El chofer seleccionado no existe.")
        chofer_id_final = chofer_db.id

    ahora = _ahora_local_naive()
    if datos.fecha and datos.fecha.strip():
        try:
            fecha_base = datetime.strptime(datos.fecha.strip(), "%Y-%m-%d")
            fecha_final = fecha_base.replace(hour=ahora.hour, minute=ahora.minute, second=ahora.second)
        except ValueError:
            raise HTTPException(status_code=400, detail="Formato de fecha inválido. Use YYYY-MM-DD.")
    else:
        fecha_final = ahora

    ruta_limpia = datos.ruta.strip() or None if isinstance(datos.ruta, str) else datos.ruta
    nuevo_despacho = None
    codigo = ""
    for _ in range(5):
        codigo = f"DESP-{fecha_final.strftime('%Y%m%d')}-{ahora.strftime('%H%M%S')}-{uuid4().hex[:4].upper()}"
        nuevo_despacho = DespachoCamion(
            codigo_despacho=codigo,
            estado="En Carga",
            ruta=ruta_limpia,
            retiro_cliente=datos.retiro_cliente,
            chofer_id=chofer_id_final,
            hora=ahora.strftime("%I:%M %p"),
            fecha=fecha_final,
        )
        db.add(nuevo_despacho)
        try:
            db.commit()
            db.refresh(nuevo_despacho)
            break
        except IntegrityError:
            db.rollback()
            nuevo_despacho = None

    if nuevo_despacho is None:
        raise HTTPException(status_code=409, detail="No se pudo generar un código de despacho único. Intenta nuevamente.")

    return {"id": nuevo_despacho.id, "codigo_despacho": codigo}


@router.post("/{codigo_despacho}/cargar", dependencies=[Depends(requerir_permiso("crear", "editar")), Depends(requerir_no_tenant)])
def cargar_mercancia(codigo_despacho: str, carga: DespachoCargaRequest, db: Session = Depends(get_db)):
    despacho = (
        db.query(DespachoCamion)
        .filter(DespachoCamion.codigo_despacho == codigo_despacho)
        .with_for_update()
        .first()
    )
    if not despacho:
        raise HTTPException(status_code=404, detail="El código de despacho no existe.")

    if getattr(despacho, 'estado', 'En Carga') == 'Confirmado':
        raise HTTPException(status_code=400, detail="No puedes agregar facturas a un camión que ya está Confirmado. Reábrelo primero.")

    try:
        for item in carga.detalles:
            if item.cajas_a_enviar <= 0:
                raise HTTPException(400, detail=f"La cantidad de cajas a enviar para la factura {item.numero_factura} debe ser mayor a 0.")

            if item.factura_id is not None:
                factura_fisica = (
                    db.query(FacturaInventario)
                    .filter(FacturaInventario.id == item.factura_id)
                    .with_for_update()
                    .first()
                )
            else:
                coincidencias_ids = [
                    row[0]
                    for row in db.query(FacturaInventario.id)
                    .join(Contenedor)
                    .filter(
                        FacturaInventario.numero_factura == item.numero_factura,
                        Contenedor.numero_interno == item.contenedor_interno,
                    )
                    .all()
                ]
                if len(coincidencias_ids) > 1:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"La factura {item.numero_factura} en el contenedor {item.contenedor_interno} "
                            "pertenece a varios clientes. Especifica el factura_id exacto."
                        ),
                    )
                factura_fisica = (
                    db.query(FacturaInventario)
                    .filter(FacturaInventario.id == coincidencias_ids[0])
                    .with_for_update()
                    .first()
                    if coincidencias_ids
                    else None
                )

            if not factura_fisica:
                raise HTTPException(404, detail=f"Factura {item.numero_factura} no encontrada.")

            recalcular_estado_factura(factura_fisica, db)
            stock_disponible = (factura_fisica.cantidad_recibida or 0) - (factura_fisica.cantidad_despachada or 0)
            if item.cajas_a_enviar > stock_disponible:
                raise HTTPException(400, detail=f"Factura {item.numero_factura}: Solo hay {stock_disponible} físicas disponibles.")

            detalle_existente = (
                db.query(DetalleDespacho)
                .filter(
                    DetalleDespacho.despacho_id == despacho.id,
                    DetalleDespacho.factura_id == factura_fisica.id,
                )
                .with_for_update()
                .first()
            )

            if detalle_existente:
                detalle_existente.cajas_enviadas += item.cajas_a_enviar
            else:
                detalle = DetalleDespacho(
                    despacho_id=despacho.id,
                    factura_id=factura_fisica.id,
                    cajas_enviadas=item.cajas_a_enviar
                )
                db.add(detalle)

            db.flush()
            recalcular_estado_factura(factura_fisica, db)

        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Conflicto de concurrencia al cargar la factura en el despacho. Intenta nuevamente.",
        )

    return {"mensaje": "Mercancía cargada con éxito"}


@router.put("/detalle/{detalle_id}/cantidad", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
def actualizar_cantidad_detalle(detalle_id: int, datos: ActualizarCantidadRequest, db: Session = Depends(get_db)):
    if datos.nueva_cantidad <= 0:
        raise HTTPException(400, detail="La cantidad debe ser al menos 1 caja (o usa el botón Quitar).")

    detalle = (
        db.query(DetalleDespacho)
        .filter(DetalleDespacho.id == detalle_id)
        .with_for_update()
        .first()
    )
    if not detalle:
        raise HTTPException(404, "Detalle no encontrado")

    if detalle.despacho and getattr(detalle.despacho, "estado", "En Carga") == "Confirmado":
        raise HTTPException(
            400,
            detail="No puedes modificar cantidades de un camión ya Confirmado. Reábrelo primero.",
        )

    if not detalle.factura_id:
        raise HTTPException(404, detail="La factura asociada a este detalle ya no existe.")
    fac = (
        db.query(FacturaInventario)
        .filter(FacturaInventario.id == detalle.factura_id)
        .with_for_update()
        .first()
    )
    if not fac:
        raise HTTPException(404, detail="La factura asociada a este detalle ya no existe.")

    recalcular_estado_factura(fac, db)
    cajas_actuales_en_viaje = detalle.cajas_enviadas
    stock_disponible_global = (fac.cantidad_recibida or 0) - (fac.cantidad_despachada or 0) + cajas_actuales_en_viaje

    if datos.nueva_cantidad > stock_disponible_global:
        raise HTTPException(400, detail=f"No puedes enviar {datos.nueva_cantidad}. Máximo físico: {stock_disponible_global}")

    detalle.cajas_enviadas = datos.nueva_cantidad
    db.flush()
    recalcular_estado_factura(fac, db)

    db.commit()
    return {"mensaje": "Cantidad actualizada correctamente."}


@router.delete("/detalle/{detalle_id}", dependencies=[Depends(requerir_permiso("eliminar", "editar")), Depends(requerir_no_tenant)])
def eliminar_detalle_despacho(detalle_id: int, db: Session = Depends(get_db)):
    detalle = (
        db.query(DetalleDespacho)
        .filter(DetalleDespacho.id == detalle_id)
        .with_for_update()
        .first()
    )
    if not detalle:
        raise HTTPException(404, "Detalle no encontrado")

    if detalle.despacho and getattr(detalle.despacho, "estado", "En Carga") == "Confirmado":
        raise HTTPException(
            400,
            detail="No puedes quitar facturas de un camión ya Confirmado. Reábrelo primero.",
        )

    factura = detalle.factura
    firma_a_borrar = getattr(detalle, 'foto_firma_url', None)
    if factura:
        if factura.foto_guia_firmada_url and factura.foto_guia_firmada_url == firma_a_borrar:
            factura.foto_guia_firmada_url = None

    db.query(DetalleDespacho).filter(DetalleDespacho.id == detalle_id).delete(synchronize_session=False)
    db.flush()

    if factura:
        recalcular_estado_factura(factura, db)

    db.commit()

    if firma_a_borrar:
        borrar_foto_si_huerfana(db, firma_a_borrar)

    return {"mensaje": "Factura removida del camión y firma limpiada en la base de datos."}


# ==========================================
# 4. SUBIR FIRMA
# ==========================================
@router.post("/subir-firma-detalle/{detalle_id}", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
async def subir_firma_guia(detalle_id: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    detalle = db.query(DetalleDespacho).filter(DetalleDespacho.id == detalle_id).first()
    if not detalle:
        raise HTTPException(status_code=404, detail="El registro del camión no existe.")

    factura = detalle.factura
    if not factura:
        raise HTTPException(status_code=404, detail="La factura asociada no existe.")

    cod_cli = factura.cliente.codigo_cliente if (factura.cliente and factura.cliente.codigo_cliente) else "SIN_CLIENTE"
    cliente_limpio = sanitizar_carpeta_ruta(cod_cli, "cliente")
    factura_limpia = sanitizar_carpeta_ruta(factura.numero_factura, "factura")

    # Validación de la foto que llega del celular. Se hace antes de crear
    # carpetas o tocar el archivo anterior: un envío rechazado no deja rastro.
    ext = file.filename.split(".")[-1].lower() if (file.filename and "." in file.filename) else "jpg"
    if ext not in EXTENSIONES_FIRMA:
        raise HTTPException(
            status_code=415,
            detail="Formato no admitido: sube una foto JPG, PNG o WEBP.",
        )

    tamano = getattr(file, "size", None)
    if tamano is not None and tamano <= 0:
        raise HTTPException(status_code=400, detail="El archivo está vacío.")
    if tamano is not None and tamano > MAX_FIRMA_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"El archivo supera el máximo de {MAX_FIRMA_BYTES // (1024 * 1024)} MB.",
        )

    datos_img = await leer_upload_con_limite(file, MAX_FIRMA_BYTES, "El archivo")
    if not datos_img:
        raise HTTPException(status_code=400, detail="El archivo está vacío.")
    if not validar_bytes_imagen(datos_img, f".{ext}"):
        raise HTTPException(
            status_code=415,
            detail="El archivo no corresponde a una imagen válida (JPG, PNG o WEBP).",
        )

    base_path = os.path.join("static", "images", cliente_limpio, factura_limpia, "firmas")
    os.makedirs(base_path, exist_ok=True)

    ruta_anterior = getattr(detalle, "foto_firma_url", None)
    nombre_archivo = f"FIRMA_CAMION_{detalle_id}_{uuid4().hex[:8]}.{ext}"
    ruta_fisica = os.path.join(base_path, nombre_archivo)

    with open(ruta_fisica, "wb") as buffer:
        buffer.write(datos_img)

    ruta_web = ruta_fisica.replace("\\", "/")
    detalle.foto_firma_url = ruta_web
    factura.foto_guia_firmada_url = ruta_web
    try:
        db.commit()
    except Exception:
        db.rollback()
        if os.path.exists(ruta_fisica):
            try:
                os.remove(ruta_fisica)
            except OSError:
                pass
        raise

    if ruta_anterior and ruta_anterior != ruta_web:
        borrar_foto_si_huerfana(db, ruta_anterior)

    return {"mensaje": "Firma guardada con éxito", "ruta_foto": ruta_web}


@router.post("/subir-firma/{numero_factura}", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
async def subir_firma_guia_legacy(numero_factura: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    coincidencias = db.query(FacturaInventario).filter(FacturaInventario.numero_factura == numero_factura).all()
    if not coincidencias:
        raise HTTPException(status_code=404, detail="La factura no existe.")
    if len(coincidencias) > 1:
        raise HTTPException(
            status_code=409,
            detail=(
                f"La factura {numero_factura} existe en {len(coincidencias)} contenedores. "
                "Usa el endpoint /subir-firma-detalle/{detalle_id} para especificar cuál."
            ),
        )
    detalle = db.query(DetalleDespacho).filter(DetalleDespacho.factura_id == coincidencias[0].id).order_by(DetalleDespacho.id.desc()).first()
    if not detalle:
        raise HTTPException(status_code=404, detail="Esta factura aún no tiene un despacho registrado.")
    return await subir_firma_guia(detalle.id, file, db)


# ==========================================
# 5. EXPORTACIÓN: EXCEL FIRMAS GLOBAL, PDF DE GUÍA, EXCEL DE GUÍA Y BALANCE DIARIO
# ==========================================
@router.get("/excel-firmas-global/todos", dependencies=[Depends(requerir_permiso("ver_firmas"))])
def exportar_firmas_jefe_global(
    request: Request,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
    incluir_vivos: bool = True,
    incluir_legacy: Optional[bool] = None,
):
    if incluir_legacy is None:
        incluir_legacy = True

    base_url = str(request.base_url).rstrip("/")
    datos_por_cliente = {}

    if incluir_vivos:
        query = aplicar_filtro_tenant(db.query(DespachoCamion), current_user, join_model=DespachoCamion)
        despachos = (
            query.options(
                selectinload(DespachoCamion.detalles)
                .joinedload(DetalleDespacho.factura)
                .joinedload(FacturaInventario.cliente),
                selectinload(DespachoCamion.detalles)
                .joinedload(DetalleDespacho.factura)
                .joinedload(FacturaInventario.contenedor),
            )
            .order_by(DespachoCamion.fecha.asc())
            .all()
        )
        for despacho in despachos:
            fecha_str = despacho.fecha.strftime('%Y-%m-%d') if despacho.fecha else "N/A"

            for detalle in despacho.detalles:
                if not detalle.factura:
                    continue
                if not factura_pertenece_a_tenant(detalle.factura, current_user):
                    continue
                fac = detalle.factura
                cliente_codigo = (
                    fac.cliente.codigo_cliente.strip()
                    if (fac.cliente and fac.cliente.codigo_cliente)
                    else "S/N"
                )
                num_fac = normalizar_numero_factura_excel(fac.numero_factura)
                if not num_fac:
                    continue
                monto = float(fac.monto_mercancia or 0)
                container = fac.contenedor.numero_interno if fac.contenedor else "S/N"

                if cliente_codigo not in datos_por_cliente:
                    datos_por_cliente[cliente_codigo] = {}

                if num_fac not in datos_por_cliente[cliente_codigo]:
                    datos_por_cliente[cliente_codigo][num_fac] = {
                        'Monto Total': 0.0,
                        'contenedores': [],
                        'facturas_ids': set(),
                        'firmas_urls': set(),
                        'envios': []
                    }

                info_fac = datos_por_cliente[cliente_codigo][num_fac]

                if fac.id not in info_fac['facturas_ids']:
                    info_fac['facturas_ids'].add(fac.id)
                    info_fac['Monto Total'] = round(info_fac['Monto Total'] + monto, 2)
                    if container not in info_fac['contenedores']:
                        info_fac['contenedores'].append(container)

                for firma_url in (
                    getattr(detalle, 'foto_firma_url', None),
                    getattr(fac, 'foto_guia_firmada_url', None),
                ):
                    ruta_norm = str(firma_url or "").strip().replace("\\", "/").lstrip("/")
                    if ruta_norm.lower().startswith("archivos/"):
                        ruta_norm = ruta_norm[len("archivos/"):].lstrip("/")
                    if ruta_norm:
                        info_fac['firmas_urls'].add(ruta_norm)

                info_fac['envios'].append({
                    'fecha': fecha_str,
                    'cantidad': detalle.cajas_enviadas
                })

    if incluir_legacy:
        codigos_tenant = obtener_codigos_tenant(current_user) if es_usuario_tenant(current_user) else None
        poblar_datos_excel_global_legacy(db, datos_por_cliente, codigos_tenant=codigos_tenant)

    if not datos_por_cliente:
        raise HTTPException(status_code=404, detail="No hay despachos registrados.")

    output = io.BytesIO()
    hojas_usadas: set[str] = set()

    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        for cliente, facturas in datos_por_cliente.items():
            filas = []
            metadatos_links = []
            max_envios = max((len(info['envios']) for info in facturas.values()), default=0)

            for num_fac, info in facturas.items():
                cant_firmas = len(info['firmas_urls'])
                texto_link = (
                    f"📷 Ver Firmas ({cant_firmas})"
                    if cant_firmas > 1
                    else ("📷 Ver Firma" if cant_firmas == 1 else "⏳ Sin Firma")
                )
                url_visor = f"{base_url}/api/auth/visor-firmas?cliente={quote(str(cliente))}&factura={quote(str(num_fac))}"
                metadatos_links.append((texto_link, url_visor, cant_firmas > 0))

                fila = {
                    'Enlace Firma': texto_link,
                    'Nº Factura': sanitizar_celda_excel(str(num_fac)),
                    'Monto Total': info['Monto Total'],
                    'Container': sanitizar_celda_excel(" / ".join(info['contenedores']))
                }

                for i in range(max_envios):
                    col_fecha = "Fecha de Despacho" if i == 0 else f"Fecha Despacho {i+1}"
                    col_cant = "Cantidad" if i == 0 else f"Cantidad {i+1}"

                    if i < len(info['envios']):
                        fila[col_fecha] = sanitizar_celda_excel(info['envios'][i]['fecha'])
                        fila[col_cant] = info['envios'][i]['cantidad']
                    else:
                        fila[col_fecha] = ""
                        fila[col_cant] = ""

                filas.append(fila)

            df = pd.DataFrame(filas)
            nombre_hoja = sanitizar_nombre_hoja_excel(str(cliente), hojas_usadas, "Cliente")
            df.to_excel(writer, sheet_name=nombre_hoja, index=False)

            worksheet = writer.sheets[nombre_hoja]

            worksheet.column_dimensions['A'].width = 20
            worksheet.column_dimensions['B'].width = 15
            worksheet.column_dimensions['C'].width = 15
            worksheet.column_dimensions['D'].width = 18

            col_idx = 5
            for i in range(max_envios):
                worksheet.column_dimensions[get_column_letter(col_idx)].width = 18
                worksheet.column_dimensions[get_column_letter(col_idx+1)].width = 12
                col_idx += 2

            for idx_fila, (texto_link, url_visor, tiene_firma) in enumerate(metadatos_links, start=2):
                celda_a = worksheet.cell(row=idx_fila, column=1)
                celda_a.value = texto_link
                celda_a.hyperlink = url_visor
                celda_a.alignment = Alignment(horizontal='center', vertical='center')
                if tiene_firma:
                    celda_a.font = Font(color="0284C7", underline="single", bold=True)
                else:
                    celda_a.font = Font(color="64748B", underline="single")

            fill_naranja = PatternFill(start_color="FF9900", end_color="FF9900", fill_type="solid")
            for row in worksheet.iter_rows(min_row=1, max_row=worksheet.max_row, min_col=2, max_col=2):
                for cell in row:
                    cell.fill = fill_naranja

    output.seek(0)
    fecha_hoy = datetime.now().strftime("%Y%m%d")
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": header_content_disposition(f"Firmas_Cliente_Global_{fecha_hoy}.xlsx")}
    )


def _dibujar_hoja_direcciones_pdf(pdf, despacho, clientes, fuente_cjk):
    """Agrega una hoja con la dirección de cada cliente que va en el camión."""
    NL = {"new_x": XPos.LMARGIN, "new_y": YPos.NEXT}

    pdf.add_page()
    pdf.set_text_color(0, 0, 0)
    pdf.set_font("helvetica", 'B', 16)
    pdf.cell(0, 10, "DIRECCIONES DE LOS CLIENTES EN EL CAMIÓN", align='C', **NL)

    fecha_str = despacho.fecha.strftime('%Y-%m-%d') if despacho.fecha else "N/A"
    texto_cond, texto_placa = _datos_chofer(despacho)
    texto_ruta = despacho.ruta if despacho.ruta else "________________________________________"

    pdf.set_font("helvetica", '', 10)
    pdf.cell(0, 6, _texto_pdf(f"Despacho: {despacho.codigo_despacho}"), **NL)
    pdf.cell(0, 6, _texto_pdf(
        f"Fecha y Hora de Salida: {fecha_str}  {formatear_hora_12h(despacho.hora)}"
    ), **NL)
    pdf.cell(0, 6, _texto_pdf(f"Conductor/Cliente: {texto_cond}   Placa: {texto_placa}"), **NL)
    pdf.cell(0, 6, _texto_pdf(f"Ruta: {texto_ruta}   Clientes: {len(clientes)}"), **NL)
    pdf.ln(4)

    if not clientes:
        pdf.set_font("helvetica", 'I', 11)
        pdf.cell(0, 8, "Sin clientes en el camión.", **NL)
        return

    def escribir(texto, tam=10, negrita=False):
        usa_cjk = bool(texto) and not _es_latin1(texto) and bool(fuente_cjk)
        if usa_cjk:
            pdf.set_font("CJK", 'B' if negrita and fuente_cjk[2] else '', tam)
            return str(texto)
        pdf.set_font("helvetica", 'B' if negrita else '', tam)
        return _texto_pdf(texto)

    for cliente in clientes:
        if pdf.get_y() + 26 > pdf.h - pdf.b_margin:
            pdf.add_page()

        codigo = cliente.codigo_cliente or "N/A"
        nombre = cliente.nombre or ""
        pdf.multi_cell(0, 7, escribir(f"{codigo} - {nombre}".strip(" -"), 11, True), align='L', **NL)

        direccion = (cliente.direccion or "").strip()
        if direccion:
            pdf.multi_cell(0, 6, escribir(f"Dirección: {direccion}", 10), align='L', **NL)
        else:
            pdf.set_text_color(120, 120, 120)
            pdf.set_font("helvetica", 'I', 10)
            pdf.multi_cell(0, 6, "Dirección: Sin dirección registrada", align='L', **NL)
            pdf.set_text_color(0, 0, 0)
        pdf.ln(2)


@router.get("/{codigo_despacho}/pdf")
def exportar_pdf(
    codigo_despacho: str,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    query = aplicar_filtro_tenant(db.query(DespachoCamion), current_user, join_model=DespachoCamion)
    despacho = (
        query.filter(DespachoCamion.codigo_despacho == codigo_despacho)
        .options(
            selectinload(DespachoCamion.detalles)
            .joinedload(DetalleDespacho.factura)
            .selectinload(FacturaInventario.items)
        )
        .first()
    )
    if not despacho:
        if es_usuario_tenant(current_user):
            raise HTTPException(status_code=403, detail="No tienes permiso para exportar este despacho.")
        raise HTTPException(status_code=404, detail="Despacho no encontrado.")

    if getattr(despacho, 'estado', 'En Carga') == 'En Carga':
        raise HTTPException(status_code=400, detail="Debes CONFIRMAR Y CERRAR el camión antes de imprimir la guía.")

    NL = {"new_x": XPos.LMARGIN, "new_y": YPos.NEXT}
    SAME = {"new_x": XPos.RIGHT, "new_y": YPos.TOP}

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=PDF_MARGEN_INFERIOR)

    detalles_pdf = _detalles_agrupados_por_cliente([
        det for det in (despacho.detalles or [])
        if det.factura and factura_pertenece_a_tenant(det.factura, current_user)
    ])
    total_grupos = len({_codigo_cliente_detalle(det) for det in detalles_pdf})
    total_filas = len(detalles_pdf) + total_grupos
    total_cajas, total_cbm, total_peso = _totales_carga_despacho(detalles_pdf)
    fuente_cjk = _preparar_fuente_cjk_pdf(pdf, detalles_pdf)
    clientes_direcciones = _clientes_unicos_despacho(detalles_pdf)
    alto_fila = None

    def _cabecera_tabla():
        pdf.set_font("helvetica", 'B', 10)
        pdf.set_fill_color(211, 211, 211)
        pdf.cell(50, 9, "Cliente", border=1, align='C', fill=True, **SAME)
        pdf.cell(50, 9, "Nº Factura", border=1, align='C', fill=True, **SAME)
        pdf.cell(50, 9, "Container", border=1, align='C', fill=True, **SAME)
        pdf.cell(40, 9, "Cantidad", border=1, align='C', fill=True, **NL)

    def _dibujar_hoja(con_firmas, es_copia):
        """Dibuja una hoja completa; la copia del chofer va sin firmas."""
        nonlocal alto_fila

        pdf.add_page()

        pdf.set_font("helvetica", 'B', 16)
        pdf.cell(0, 10, "CONTROL DE SALIDA DE MERCANCÍA", align='C', **NL)
        if es_copia:
            pdf.set_font("helvetica", 'B', 9)
            pdf.cell(0, 6, ETIQUETA_COPIA_DESPACHO, align='C', **NL)
        pdf.ln(5)

        pdf.set_font("helvetica", 'B', 11)
        fecha_str = despacho.fecha.strftime('%Y-%m-%d') if despacho.fecha else "N/A"
        pdf.cell(0, 8, _texto_pdf(f"Fecha y Hora de Salida: {fecha_str}  {formatear_hora_12h(despacho.hora)}".rstrip()), **NL)

        texto_cond, texto_placa = _datos_chofer(despacho)
        texto_ruta = despacho.ruta if despacho.ruta else "________________________________________"

        pdf.cell(95, 8, _texto_pdf(f"Conductor/Cliente: {texto_cond}"), **SAME)
        pdf.cell(95, 8, _texto_pdf(f"Placa: {texto_placa}"), **NL)
        pdf.cell(0, 8, _texto_pdf(f"Ruta: {texto_ruta}"), **NL)
        pdf.cell(95, 8, f"CBM Total: {total_cbm:.2f} m³", **SAME)
        pdf.cell(95, 8, f"Peso Total: {total_peso:.2f} kg", **NL)
        pdf.ln(5)

        _cabecera_tabla()

        if alto_fila is None:
            # La copia lleva una línea extra de etiqueta: se descuenta también
            # en la primera hoja para que ambas usen la misma altura de fila.
            espacio_disponible = (
                pdf.h - pdf.b_margin - pdf.get_y()
                - PDF_ALTO_TOTALES - PDF_ALTO_FIRMAS - PDF_ALTO_ETIQUETA_COPIA
            )
            alto_fila = _alto_fila_pdf(espacio_disponible, total_filas)

        tam_fuente_fila = 11 if alto_fila >= 8 else 9
        pdf.set_font("helvetica", size=tam_fuente_fila)

        cliente_actual = None
        for detalle in detalles_pdf:
            cliente_val = _codigo_cliente_detalle(detalle)
            es_nuevo_grupo = cliente_val != cliente_actual

            # Un cambio de cliente necesita dos filas: el separador y al menos una factura.
            alto_necesario = alto_fila * (2 if es_nuevo_grupo else 1)
            if pdf.get_y() + alto_necesario > pdf.h - pdf.b_margin:
                pdf.add_page()
                _cabecera_tabla()
                pdf.set_font("helvetica", size=tam_fuente_fila)

            if es_nuevo_grupo:
                cliente_actual = cliente_val
                nombre_cli = (detalle.factura.cliente.nombre if detalle.factura.cliente else "") or ""
                usa_cjk = bool(nombre_cli) and not _es_latin1(nombre_cli)

                texto_grupo = f"CLIENTE {cliente_val}"
                if nombre_cli and (fuente_cjk or not usa_cjk):
                    texto_grupo = f"CLIENTE {cliente_val} - {nombre_cli}"
                texto_grupo = texto_grupo.strip(" -")

                if usa_cjk and fuente_cjk:
                    pdf.set_font("CJK", 'B' if fuente_cjk[2] else '', 10)
                    texto_grupo_render = texto_grupo
                else:
                    pdf.set_font("helvetica", 'B', 10)
                    texto_grupo_render = _texto_pdf(texto_grupo)

                pdf.set_fill_color(226, 240, 250)
                pdf.cell(190, alto_fila, texto_grupo_render, border=1, align='L', fill=True, **NL)
                pdf.set_font("helvetica", size=tam_fuente_fila)

            pdf.cell(50, alto_fila, _texto_pdf(cliente_val), border=1, align='C', **SAME)
            pdf.cell(50, alto_fila, _texto_pdf(detalle.factura.numero_factura), border=1, align='C', **SAME)
            pdf.cell(50, alto_fila, _texto_pdf(detalle.factura.contenedor.numero_interno if detalle.factura.contenedor else "S/N"), border=1, align='C', **SAME)
            pdf.cell(40, alto_fila, str(detalle.cajas_enviadas), border=1, align='C', **NL)

        pdf.set_font("helvetica", 'B', 11)
        pdf.cell(150, 10, "TOTAL CAJAS:", border=0, align='R', **SAME)
        pdf.cell(40, 10, str(total_cajas), border=1, align='C', **NL)

        if not con_firmas:
            return

        # Si las firmas ya no caben, pasan a una hoja nueva en lugar de cortarse.
        if pdf.get_y() + PDF_ALTO_FIRMAS > pdf.h - pdf.b_margin:
            pdf.add_page()
        pdf.ln(15)

        pdf.cell(95, 8, "CONDUCTOR / CLIENTE", align='C', **SAME)
        pdf.cell(95, 8, "EQUIPO DE CALETEROS", align='C', **NL)
        pdf.ln(5)

        start_y = pdf.get_y()

        pdf.set_y(start_y + 15)
        pdf.cell(95, 8, "________________________________", align='C', **NL)
        pdf.cell(95, 8, "Firma", align='C', **NL)

        for i in range(4):
            pdf.set_xy(105, start_y + 5 + (i * 12))
            pdf.cell(95, 8, "- ", align='L')

    # Primera hoja: la que se firma. Segunda: copia del chofer y caleteros.
    _dibujar_hoja(con_firmas=True, es_copia=False)
    _dibujar_hoja(con_firmas=False, es_copia=True)
    # Tercera hoja: direcciones de los clientes que van en el camión.
    _dibujar_hoja_direcciones_pdf(pdf, despacho, clientes_direcciones, fuente_cjk)

    stream = io.BytesIO(bytes(pdf.output()))
    return StreamingResponse(
        stream,
        media_type="application/pdf",
        headers={"Content-Disposition": header_content_disposition(f"Despacho_{codigo_despacho}.pdf").replace("attachment;", "inline;", 1)},
    )


def _escribir_hoja_despacho(ws, despacho, detalles, con_firmas, etiqueta_copia=None):
    """Dibuja la hoja de control del despacho en una worksheet.

    Con ``con_firmas=False`` se omite el bloque de firmas: es la copia que se
    llevan el chofer y los caleteros para saber qué cargan.
    """
    ALINEACION_CENTRO = Alignment(horizontal='center', vertical='center')
    BORDE_FINO = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin'),
    )

    ws.merge_cells('A1:D1')
    ws['A1'] = "CONTROL DE SALIDA DE MERCANCÍA"
    ws['A1'].font = Font(size=16, bold=True)
    ws['A1'].alignment = Alignment(horizontal='center')

    if etiqueta_copia:
        ws.merge_cells('A2:D2')
        ws['A2'] = sanitizar_celda_excel(etiqueta_copia)
        ws['A2'].font = Font(size=10, bold=True, italic=True)
        ws['A2'].alignment = Alignment(horizontal='center')

    fecha_str = despacho.fecha.strftime('%Y-%m-%d') if despacho.fecha else "N/A"
    ws['A3'] = f"Fecha y Hora de Salida: {fecha_str}  {formatear_hora_12h(despacho.hora)}".rstrip()
    ws['A3'].font = Font(bold=True)

    texto_cond, texto_placa = _datos_chofer(despacho)

    ws['A5'] = sanitizar_celda_excel(f"Conductor/Cliente: {texto_cond}")
    ws['A5'].font = Font(bold=True)

    ws['C5'] = sanitizar_celda_excel(f"Placa: {texto_placa}")
    ws['C5'].font = Font(bold=True)

    texto_ruta = despacho.ruta if despacho.ruta else "________________________________________"
    ws.merge_cells('A6:D6')
    ws['A6'] = sanitizar_celda_excel(f"Ruta: {texto_ruta}")
    ws['A6'].font = Font(bold=True)

    total_qty, total_cbm, total_peso = _totales_carga_despacho(detalles)

    ws['A7'] = f"CBM Total: {total_cbm:.2f} m³"
    ws['A7'].font = Font(bold=True)

    ws['C7'] = f"Peso Total: {total_peso:.2f} kg"
    ws['C7'].font = Font(bold=True)

    headers = ["Cliente", "Nº Factura", "Container", "Cantidad"]
    for col_num, header in enumerate(headers, 1):
        celda = ws.cell(row=8, column=col_num, value=header)
        celda.font = Font(bold=True)
        celda.fill = PatternFill(start_color="D3D3D3", end_color="D3D3D3", fill_type="solid")
        celda.alignment = ALINEACION_CENTRO
        celda.border = BORDE_FINO

    row_idx = 9
    relleno_grupo = PatternFill(start_color="E2F0FA", end_color="E2F0FA", fill_type="solid")
    cliente_actual = None
    for detalle in detalles:
        cliente_val = _codigo_cliente_detalle(detalle)

        # Fila separadora por cliente: agrupa visualmente sus facturas.
        if cliente_val != cliente_actual:
            cliente_actual = cliente_val
            nombre_cli = detalle.factura.cliente.nombre if detalle.factura.cliente else ""
            ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=4)
            c_grupo = ws.cell(
                row=row_idx, column=1,
                value=sanitizar_celda_excel(f"CLIENTE {cliente_val} - {nombre_cli}".strip(" -")),
            )
            c_grupo.font = Font(bold=True)
            c_grupo.fill = relleno_grupo
            c_grupo.alignment = Alignment(horizontal='left', vertical='center')
            for col in range(1, 5):
                celda_grupo = ws.cell(row=row_idx, column=col)
                celda_grupo.border = BORDE_FINO
                celda_grupo.fill = relleno_grupo
            row_idx += 1

        c_cliente = ws.cell(row=row_idx, column=1, value=sanitizar_celda_excel(str(cliente_val)))
        c_factura = ws.cell(row=row_idx, column=2, value=sanitizar_celda_excel(detalle.factura.numero_factura))
        c_cont = ws.cell(row=row_idx, column=3, value=sanitizar_celda_excel(detalle.factura.contenedor.numero_interno if detalle.factura.contenedor else "S/N"))
        c_cant = ws.cell(row=row_idx, column=4, value=detalle.cajas_enviadas)

        for c in [c_cliente, c_factura, c_cont, c_cant]:
            c.border = BORDE_FINO
            c.alignment = ALINEACION_CENTRO

        row_idx += 1

    def _fila_total(etiqueta, valor, formato=None):
        nonlocal row_idx
        celda_etiqueta = ws.cell(row=row_idx, column=3, value=etiqueta)
        celda_etiqueta.font = Font(bold=True)
        celda_etiqueta.alignment = Alignment(horizontal='right')
        celda_valor = ws.cell(row=row_idx, column=4, value=valor)
        celda_valor.font = Font(bold=True)
        celda_valor.border = BORDE_FINO
        celda_valor.alignment = ALINEACION_CENTRO
        if formato:
            celda_valor.number_format = formato
        row_idx += 1

    _fila_total("TOTAL CAJAS:", total_qty)

    if con_firmas:
        row_idx += 3

        ws.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=2)
        ws.cell(row=row_idx, column=1, value="CONDUCTOR / CLIENTE").font = Font(bold=True)
        ws.cell(row=row_idx, column=1).alignment = Alignment(horizontal='center')

        ws.merge_cells(start_row=row_idx, start_column=3, end_row=row_idx, end_column=4)
        ws.cell(row=row_idx, column=3, value="EQUIPO DE CALETEROS").font = Font(bold=True)
        ws.cell(row=row_idx, column=3).alignment = Alignment(horizontal='center')

        ws.merge_cells(start_row=row_idx + 3, start_column=1, end_row=row_idx + 3, end_column=2)
        ws.cell(row=row_idx + 3, column=1, value="________________________________")
        ws.cell(row=row_idx + 3, column=1).alignment = Alignment(horizontal='center')

        ws.merge_cells(start_row=row_idx + 4, start_column=1, end_row=row_idx + 4, end_column=2)
        ws.cell(row=row_idx + 4, column=1, value="Firma")
        ws.cell(row=row_idx + 4, column=1).alignment = Alignment(horizontal='center')

        for i in range(4):
            f_actual = row_idx + 2 + (i * 3)
            ws.merge_cells(start_row=f_actual, start_column=3, end_row=f_actual, end_column=4)
            ws.cell(row=f_actual, column=3, value="• ")
            ws.cell(row=f_actual, column=3).alignment = Alignment(horizontal='left')

    ws.column_dimensions['A'].width = 18
    ws.column_dimensions['B'].width = 20
    ws.column_dimensions['C'].width = 18
    ws.column_dimensions['D'].width = 15


def _escribir_hoja_direcciones(ws, despacho, clientes):
    """Escribe la hoja con las direcciones de los clientes que van en el camión."""
    ALINEACION_CENTRO = Alignment(horizontal='center', vertical='center')
    BORDE_FINO = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin'),
    )

    ws.merge_cells('A1:C1')
    ws['A1'] = "DIRECCIONES DE LOS CLIENTES EN EL CAMIÓN"
    ws['A1'].font = Font(size=16, bold=True)
    ws['A1'].alignment = Alignment(horizontal='center')

    fecha_str = despacho.fecha.strftime('%Y-%m-%d') if despacho.fecha else "N/A"
    texto_cond, texto_placa = _datos_chofer(despacho)
    texto_ruta = despacho.ruta if despacho.ruta else "________________________________________"

    metadatos = [
        f"Despacho: {despacho.codigo_despacho}",
        f"Fecha y Hora de Salida: {fecha_str}  {formatear_hora_12h(despacho.hora)}".rstrip(),
        f"Conductor/Cliente: {texto_cond}   Placa: {texto_placa}",
        f"Ruta: {texto_ruta}   Clientes: {len(clientes)}",
    ]
    for indice, texto in enumerate(metadatos, start=2):
        ws.merge_cells(start_row=indice, start_column=1, end_row=indice, end_column=3)
        celda = ws.cell(row=indice, column=1, value=sanitizar_celda_excel(texto))
        celda.font = Font(bold=(indice == 2))

    headers = ["Código", "Cliente", "Dirección"]
    for col_num, header in enumerate(headers, 1):
        celda = ws.cell(row=7, column=col_num, value=header)
        celda.font = Font(bold=True)
        celda.fill = PatternFill(start_color="D3D3D3", end_color="D3D3D3", fill_type="solid")
        celda.alignment = ALINEACION_CENTRO
        celda.border = BORDE_FINO

    if not clientes:
        ws.merge_cells(start_row=8, start_column=1, end_row=8, end_column=3)
        celda = ws.cell(row=8, column=1, value="Sin clientes en el camión.")
        celda.font = Font(italic=True, color="64748B")
        celda.alignment = ALINEACION_CENTRO
    else:
        for row_idx, cliente in enumerate(clientes, start=8):
            codigo = cliente.codigo_cliente or "N/A"
            nombre = cliente.nombre or ""
            direccion = (cliente.direccion or "").strip()

            c_codigo = ws.cell(row=row_idx, column=1, value=sanitizar_celda_excel(codigo))
            c_nombre = ws.cell(row=row_idx, column=2, value=sanitizar_celda_excel(nombre))
            c_direccion = ws.cell(
                row=row_idx,
                column=3,
                value=sanitizar_celda_excel(direccion) if direccion else "Sin dirección registrada",
            )
            c_codigo.alignment = ALINEACION_CENTRO
            c_nombre.alignment = Alignment(horizontal='left', vertical='top', wrap_text=True)
            c_direccion.alignment = Alignment(horizontal='left', vertical='top', wrap_text=True)
            if not direccion:
                c_direccion.font = Font(italic=True, color="64748B")

            for celda in (c_codigo, c_nombre, c_direccion):
                celda.border = BORDE_FINO

            lineas = max(1, (len(direccion) // 70) + 1)
            ws.row_dimensions[row_idx].height = min(409, max(20, 15 * lineas))

    ws.column_dimensions['A'].width = 18
    ws.column_dimensions['B'].width = 35
    ws.column_dimensions['C'].width = 80


@router.get("/{codigo_despacho}/excel")
def exportar_excel(
    codigo_despacho: str,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    query = aplicar_filtro_tenant(db.query(DespachoCamion), current_user, join_model=DespachoCamion)
    despacho = (
        query.filter(DespachoCamion.codigo_despacho == codigo_despacho)
        .options(
            joinedload(DespachoCamion.chofer),
            selectinload(DespachoCamion.detalles)
            .joinedload(DetalleDespacho.factura)
            .joinedload(FacturaInventario.cliente),
            selectinload(DespachoCamion.detalles)
            .joinedload(DetalleDespacho.factura)
            .joinedload(FacturaInventario.contenedor),
            selectinload(DespachoCamion.detalles)
            .joinedload(DetalleDespacho.factura)
            .selectinload(FacturaInventario.items),
        )
        .first()
    )
    if not despacho:
        if es_usuario_tenant(current_user):
            raise HTTPException(status_code=403, detail="No tienes permiso para exportar este despacho.")
        raise HTTPException(status_code=404, detail="Despacho no encontrado.")

    if getattr(despacho, 'estado', 'En Carga') == 'En Carga':
        raise HTTPException(status_code=400, detail="Debes CONFIRMAR Y CERRAR el camión antes de generar el Excel.")

    detalles_excel = _detalles_agrupados_por_cliente([
        det for det in (despacho.detalles or [])
        if det.factura and factura_pertenece_a_tenant(det.factura, current_user)
    ])

    wb = openpyxl.Workbook()

    hoja_control = wb.active
    hoja_control.title = "Hoja de Control"
    _escribir_hoja_despacho(hoja_control, despacho, detalles_excel, con_firmas=True)

    # Copia sin firmas que se llevan el chofer y los caleteros.
    hoja_copia = wb.create_sheet("Copia Chofer")
    _escribir_hoja_despacho(
        hoja_copia, despacho, detalles_excel,
        con_firmas=False, etiqueta_copia=ETIQUETA_COPIA_DESPACHO,
    )

    # Direcciones de los clientes que van en el camión.
    hoja_direcciones = wb.create_sheet("Direcciones")
    _escribir_hoja_direcciones(
        hoja_direcciones, despacho, _clientes_unicos_despacho(detalles_excel),
    )

    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": header_content_disposition(f"Despacho_{codigo_despacho}.xlsx")},
    )


@router.get("/balance/{fecha_str}/excel")
def exportar_balance_diario(
    fecha_str: str,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    try:
        fecha_obj = datetime.strptime(fecha_str, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, "Formato de fecha inválido.")

    inicio_dia = datetime.combine(fecha_obj, time.min)
    fin_dia = inicio_dia + timedelta(days=1)

    query = aplicar_filtro_tenant(db.query(DespachoCamion), current_user, join_model=DespachoCamion)
    despachos_del_dia = (
        query.options(
            joinedload(DespachoCamion.chofer),
            selectinload(DespachoCamion.detalles)
            .joinedload(DetalleDespacho.factura)
            .joinedload(FacturaInventario.cliente),
            selectinload(DespachoCamion.detalles)
            .joinedload(DetalleDespacho.factura)
            .joinedload(FacturaInventario.contenedor),
        )
        .filter(DespachoCamion.fecha >= inicio_dia, DespachoCamion.fecha < fin_dia)
        .all()
    )

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Balance Diario"
    fuente_titulo = Font(name='Arial', size=14, bold=True)
    fuente_negrita = Font(name='Arial', bold=True)
    centrado = Alignment(horizontal="center", vertical="center")
    fondo_gris = PatternFill(start_color="D3D3D3", end_color="D3D3D3", fill_type="solid")
    borde_delgado = Border(left=Side(style='thin'), right=Side(style='thin'), top=Side(style='thin'), bottom=Side(style='thin'))

    ws.merge_cells('A1:F1')
    ws["A1"] = f"BALANCE GENERAL DE DESPACHOS - {fecha_obj.strftime('%d/%m/%Y')}"
    ws["A1"].font = fuente_titulo
    ws["A1"].alignment = centrado
    ws.column_dimensions['A'].width = 25
    ws.column_dimensions['B'].width = 20
    ws.column_dimensions['C'].width = 20
    ws.column_dimensions['D'].width = 15
    ws.column_dimensions['E'].width = 30
    ws.column_dimensions['F'].width = 15

    cabeceras = ["CLIENTE", "Nº FACTURA", "CONTENEDOR", "CAJAS", "CHOFER / RETIRO", "HORA"]
    for col_idx, texto in enumerate(cabeceras, start=1):
        celda = ws.cell(row=3, column=col_idx, value=texto)
        celda.font = fuente_negrita
        celda.alignment = centrado
        celda.fill = fondo_gris
        celda.border = borde_delgado

    fila_actual = 4
    total_cajas_dia = 0
    for despacho in despachos_del_dia:
        nombre_chofer, _ = _datos_chofer(despacho)
        responsable = "RETIRO PERSONAL" if despacho.retiro_cliente else (
            "N/A" if nombre_chofer == "__________" else nombre_chofer
        )
        for detalle in despacho.detalles:
            if not detalle.factura:
                continue
            if not factura_pertenece_a_tenant(detalle.factura, current_user):
                continue
            cliente_nombre = detalle.factura.cliente.nombre if (detalle.factura.cliente and hasattr(detalle.factura.cliente, 'nombre')) else "S/N"
            datos = [
                sanitizar_celda_excel(cliente_nombre),
                sanitizar_celda_excel(detalle.factura.numero_factura),
                sanitizar_celda_excel(detalle.factura.contenedor.numero_interno if detalle.factura.contenedor else "S/N"),
                detalle.cajas_enviadas,
                sanitizar_celda_excel(responsable),
                formatear_hora_12h(despacho.hora)
            ]
            for col_idx, valor in enumerate(datos, start=1):
                celda = ws.cell(row=fila_actual, column=col_idx, value=valor)
                celda.alignment = centrado
                celda.border = borde_delgado
            total_cajas_dia += detalle.cajas_enviadas
            fila_actual += 1

    ws.merge_cells(start_row=fila_actual, start_column=1, end_row=fila_actual, end_column=3)
    ws.cell(row=fila_actual, column=1, value="TOTAL CAJAS MOVIDAS:").font = fuente_negrita
    ws.cell(row=fila_actual, column=1).alignment = Alignment(horizontal="right", vertical="center")
    ws.cell(row=fila_actual, column=4, value=total_cajas_dia).font = fuente_negrita
    ws.cell(row=fila_actual, column=4).alignment = centrado
    ws.cell(row=fila_actual, column=4).border = borde_delgado

    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    return StreamingResponse(
        stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": header_content_disposition(f"Balance_Despachos_{fecha_str}.xlsx")},
    )