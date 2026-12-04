import math
import os
import re
import shutil
from pathlib import Path
from uuid import uuid4
from app.security import get_current_user, requerir_admin, obtener_permisos_usuario, requerir_permiso, tiene_permiso
from app.models import Usuario
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy import and_, case, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload
from pydantic import BaseModel
from typing import Optional, List
from app.pagination import (
    LIMITE_SIN_PAGINACION,
    coincide_sin_acentos,
    normalizar_limit,
    patron_like_sin_acentos,
)
from app.security_tenant import aplicar_filtro_tenant, es_usuario_tenant, requerir_no_tenant
from app.services.recalcular import recalcular_estado_factura, recalcular_estado_factura_por_items
from app.database import get_db
from app.models import (
    Cliente,
    Contenedor,
    DetalleDespacho,
    FacturaInventario,
    ItemFactura,
    PagoFactura,
)
try:
    from app.models import FotoComprobanteHuerfana
except ImportError:
    FotoComprobanteHuerfana = None
from app.rutas_seguras import (
    RutaNoPermitida,
    borrar_archivos_si_huerfanos,
    borrar_huerfana_si_no_usada,
    borrar_imagen_segura,
    borrar_imagen_si_huerfana,
    mover_archivo_bajo_imagenes,
    reubicar_archivos_factura,
    revertir_archivos_movidos,
    ruta_bajo_prefijo,
    ruta_de_huerfana,
    ruta_de_imagen,
    ruta_en_uso_en_bd,
    sanitizar_carpeta_ruta,
    sanitizar_prefijo_archivo,
)
from app.utils import guardar_uploadfile

router = APIRouter(prefix="/api/inventario", tags=["Facturas e Ítems"])

ESTADOS_FACTURA_VALIDOS = frozenset({
    "En Tránsito",
    "Por Confirmar",
    "Recibida",
    "Incompleta",
    "No Recibido",
    "En Carga",
    "Despacho Parcial",
    "Entregado",
})

class NotaRequest(BaseModel):
    nota: Optional[str] = None

class ItemRecepcionRequest(BaseModel):
    cantidad_recibida: int

class RecepcionMasivaRequest(BaseModel):
    factura_ids: List[int]

class FacturaRecepcionRequest(BaseModel):
    cantidad_a_recibir: int

ESTADOS_DISPONIBLES_DESPACHO = ("Recibida", "Despacho Parcial", "Llegada Parcial", "En Carga")

_PREFIJO_NUMERO_FACTURA = re.compile(r"^(?:NO\.?|N[°º]\.?)\s*", re.IGNORECASE)


def _normalizar_numero_factura(q: Optional[str]) -> str:
    """Normaliza '487', '0487', 'NO.487' y 'N° 0487' a '487'."""
    texto = " ".join(str(q or "").strip().split())
    if not texto:
        return ""
    sin_prefijo = _PREFIJO_NUMERO_FACTURA.sub("", texto, count=1).strip()
    if sin_prefijo.isdigit():
        return sin_prefijo.lstrip("0") or "0"
    return sin_prefijo.upper()


def _variantes_numero_factura(q_norm: str) -> tuple[str, ...]:
    """Variantes exactas para números guardados con prefijo textual."""
    if not q_norm.isdigit():
        return ()
    return (
        q_norm,
        f"NO.{q_norm}",
        f"NO {q_norm}",
        f"N°.{q_norm}",
        f"N° {q_norm}",
        f"Nº.{q_norm}",
        f"Nº {q_norm}",
    )


def _prioridad_busqueda_facturas(q: Optional[str]):
    q_norm = _normalizar_numero_factura(q)
    if not q_norm.isdigit():
        return None

    numero_limpio = func.trim(FacturaInventario.numero_factura)
    numero_norm = func.ltrim(numero_limpio, "0")
    return case(
        (
            or_(
                numero_norm == q_norm,
                func.upper(numero_limpio).in_(_variantes_numero_factura(q_norm)),
            ),
            0,
        ),
        (numero_limpio.ilike(f"{q_norm}%", escape="\\"), 1),
        (numero_limpio.ilike(f"%{q_norm}%", escape="\\"), 2),
        else_=3,
    )


def _orden_busqueda_facturas(q: Optional[str]):
    """Prioriza número exacto, luego prefijo, luego 'contiene' y al final el resto.

    Sin esto, buscar '487' devuelve primero todas las facturas del cliente 48793
    (su código contiene '487') y la factura 487 queda fuera del límite del modal.
    """
    prioridad = _prioridad_busqueda_facturas(q)
    if prioridad is None:
        return (FacturaInventario.id.desc(),)
    return (prioridad, FacturaInventario.id.desc())



def _carga_factura_completa():
    """Evita el N+1 al serializar listados y facturas individuales."""
    return (
        joinedload(FacturaInventario.cliente),
        joinedload(FacturaInventario.contenedor),
        selectinload(FacturaInventario.items),
        selectinload(FacturaInventario.detalles_despacho),
    )


def _serializar_factura(fac: FacturaInventario, permisos: dict) -> dict:
    ver_foto_fac = permisos.get("ver_foto_factura", False)
    ver_foto_it = permisos.get("ver_foto_item", False)
    ver_firmas = permisos.get("ver_firmas", False)
    return {
        "id": fac.id,
        "numero_factura": fac.numero_factura,
        "estado_llegada": fac.estado_llegada,
        "estado_pago": fac.estado_pago or "Pendiente",
        "codigo_cliente": fac.cliente.codigo_cliente if fac.cliente else "N/A",
        "cliente": fac.cliente.nombre if fac.cliente else "Desconocido",
        "contenedor": fac.contenedor.numero_interno if fac.contenedor else "S/N",
        "estado_contenedor": fac.contenedor.estado if fac.contenedor else None,
        "cantidad_esperada": fac.cantidad_esperada,
        "cantidad_recibida": fac.cantidad_recibida,
        "cantidad_despachada": fac.cantidad_despachada,
        "monto_mercancia": float(fac.monto_mercancia or 0),
        "cbm_total": fac.cbm_total or 0.0,
        "foto_factura_url": fac.foto_factura_url if ver_foto_fac else None,
        "foto_guia_firmada_url": getattr(fac, "foto_guia_firmada_url", None) if ver_firmas else None,
        "firmas": [det.foto_firma_url for det in fac.detalles_despacho if det.foto_firma_url] if ver_firmas else [],
        "notas_faltante": getattr(fac, "notas_faltante", None),
        "items": [{
            "id": item.id,
            "cantidad": item.cantidad,
            "cantidad_recibida": getattr(item, "cantidad_recibida", 0) or 0,
            "descripcion_traducida": item.descripcion_traducida,
            "descripcion_original": item.descripcion_original,
            "medidas_caja": item.medidas_caja,
            "cbm_caja": item.cbm_caja,
            "peso_unitario": getattr(item, "peso_unitario", 0.0) or 0.0,
            "peso_total": getattr(item, "peso_total", 0.0) or 0.0,
            "foto_articulo_url": item.foto_articulo_url if ver_foto_it else None
        } for item in fac.items]
    }


def _clave_orden_contenedor(numero: str):
    texto = str(numero or "").strip()
    m = re.search(r"\d+", texto)
    if m:
        return (0, int(m.group()), texto.lower())
    return (1, 0, texto.lower())


def _filtro_pares_grupo(pares):
    condiciones = []
    for cid, num in pares:
        if cid is None:
            condiciones.append(and_(
                FacturaInventario.cliente_id.is_(None),
                FacturaInventario.numero_factura == num,
            ))
        else:
            condiciones.append(and_(
                FacturaInventario.cliente_id == cid,
                FacturaInventario.numero_factura == num,
            ))
    return or_(*condiciones)


def _serializar_grupo_factura(
    cliente_id: Optional[int],
    numero_factura: str,
    partes_orm: List[FacturaInventario],
    permisos: dict,
    total_partes_factura: Optional[int] = None,
) -> dict:
    partes = [_serializar_factura(f, permisos) for f in partes_orm]
    partes.sort(key=lambda p: (_clave_orden_contenedor(p["contenedor"]), p["id"]))

    estados = [p["estado_llegada"] or "En Tránsito" for p in partes]
    estados_resumen = {}
    for est in estados:
        estados_resumen[est] = estados_resumen.get(est, 0) + 1
    estado_consolidado = next(iter(estados_resumen)) if len(estados_resumen) == 1 else "Mixto"

    estados_pago = {p.get("estado_pago") or "Pendiente" for p in partes}
    if estados_pago == {"Pagada"}:
        estado_pago_consolidado = "Pagada"
    elif "Parcial" in estados_pago or len(estados_pago) > 1:
        estado_pago_consolidado = "Parcial"
    else:
        estado_pago_consolidado = next(iter(estados_pago), "Pendiente")

    contenedores = [p["contenedor"] for p in partes]
    firmas = [f for p in partes for f in (p.get("firmas") or [])]

    return {
        "clave_grupo": f"{cliente_id or 0}::{numero_factura}",
        "id": partes[0]["id"],
        "numero_factura": numero_factura,
        "cliente": partes[0]["cliente"],
        "codigo_cliente": partes[0]["codigo_cliente"],
        "contenedor": contenedores[0] if len(contenedores) == 1 else ", ".join(contenedores),
        "contenedores": contenedores,
        "estado_contenedor": partes[0]["estado_contenedor"] if len(partes) == 1 else None,
        "cantidad_partes": len(partes),
        "total_partes_factura": total_partes_factura or len(partes),
        "es_unificada": len(partes) > 1,
        "estado_llegada": estado_consolidado,
        "estados_resumen": estados_resumen,
        "estado_pago": estado_pago_consolidado,
        "cantidad_esperada": sum((p.get("cantidad_esperada") or 0) for p in partes),
        "cantidad_recibida": sum((p.get("cantidad_recibida") or 0) for p in partes),
        "cantidad_despachada": sum((p.get("cantidad_despachada") or 0) for p in partes),
        "monto_mercancia": round(sum((p.get("monto_mercancia") or 0.0) for p in partes), 2),
        "cbm_total": round(sum((p.get("cbm_total") or 0.0) for p in partes), 4),
        "total_items": sum(len(p.get("items") or []) for p in partes),
        "tiene_foto_factura": any(bool(p.get("foto_factura_url")) for p in partes),
        "tiene_firma": any(bool(p.get("foto_guia_firmada_url") or p.get("firmas")) for p in partes),
        "tiene_notas": any(bool((p.get("notas_faltante") or "").strip()) for p in partes),
        "foto_factura_url": (
            partes[0]["foto_factura_url"]
            if len(partes) == 1
            else next((p["foto_factura_url"] for p in partes if p.get("foto_factura_url")), None)
        ),
        "foto_guia_firmada_url": partes[0]["foto_guia_firmada_url"] if len(partes) == 1 else None,
        "firmas": firmas,
        "notas_faltante": partes[0]["notas_faltante"] if len(partes) == 1 else None,
        "items": partes[0]["items"] if len(partes) == 1 else [],
        "partes": partes,
    }


FALTANTES_FILTROS_VALIDOS = frozenset({"todos", "no_recibido", "incompleta", "por_confirmar"})


def _condicion_no_recibido():
    return FacturaInventario.estado_llegada == "No Recibido"


def _condicion_incompleta():
    esperada = func.coalesce(FacturaInventario.cantidad_esperada, 0)
    recibida = func.coalesce(FacturaInventario.cantidad_recibida, 0)
    return and_(
        FacturaInventario.estado_llegada != "No Recibido",
        or_(
            FacturaInventario.estado_llegada.in_(("Llegada Parcial", "Incompleta")),
            and_(
                FacturaInventario.estado_llegada != "En Tránsito",
                ~FacturaInventario.contenedor.has(Contenedor.estado == "En Tránsito"),
                recibida > 0,
                recibida < esperada,
            ),
        ),
    )


def _condicion_por_confirmar_recibido():
    esperada = func.coalesce(FacturaInventario.cantidad_esperada, 0)
    recibida = func.coalesce(FacturaInventario.cantidad_recibida, 0)
    return and_(
        FacturaInventario.estado_llegada == "Por Confirmar",
        FacturaInventario.contenedor.has(Contenedor.estado == "Recibida"),
        recibida == 0,
        esperada > 0,
    )


def _aplicar_busqueda_facturas(query, q, estado, contenedor, solo_disponibles, cliente=None, para_despacho=False, faltantes=None):
    patron = patron_like_sin_acentos(q)
    if patron:
        condiciones = [
            coincide_sin_acentos(FacturaInventario.numero_factura, patron),
            FacturaInventario.cliente.has(or_(
                coincide_sin_acentos(Cliente.nombre, patron),
                coincide_sin_acentos(Cliente.codigo_cliente, patron),
            )),
            FacturaInventario.contenedor.has(
                coincide_sin_acentos(Contenedor.numero_interno, patron)
            ),
            # NUEVA CONDICIÓN: Buscar dentro de la lista de ítems de la factura
            FacturaInventario.items.any(or_(
                coincide_sin_acentos(ItemFactura.descripcion_traducida, patron),
                coincide_sin_acentos(ItemFactura.descripcion_original, patron),
            )),
        ]

        # '0487', 'NO.487' y '487' deben encontrar la misma factura. No se
        # reemplaza la búsqueda amplia: solo se añade la variante normalizada.
        q_norm = _normalizar_numero_factura(q)
        if q_norm.isdigit():
            numero_limpio = func.trim(FacturaInventario.numero_factura)
            condiciones.append(FacturaInventario.numero_factura == q_norm)
            condiciones.append(func.ltrim(numero_limpio, "0") == q_norm)
            condiciones.append(
                func.upper(numero_limpio).in_(_variantes_numero_factura(q_norm))
            )

        query = query.filter(or_(*condiciones))
    if estado and estado.strip():
        query = query.filter(FacturaInventario.estado_llegada == estado.strip())
    if contenedor and contenedor.strip():
        query = query.filter(FacturaInventario.contenedor.has(
            Contenedor.numero_interno == contenedor.strip()
        ))
    if cliente and cliente.strip():
        query = query.filter(FacturaInventario.cliente.has(
            Cliente.codigo_cliente == cliente.strip()
        ))
    if solo_disponibles:
        query = query.filter(
            FacturaInventario.estado_llegada.in_(ESTADOS_DISPONIBLES_DESPACHO),
            (FacturaInventario.cantidad_recibida - func.coalesce(FacturaInventario.cantidad_despachada, 0)) > 0,
        )
    elif para_despacho:
        cajas_disponibles = (
            func.coalesce(FacturaInventario.cantidad_recibida, 0)
            - func.coalesce(FacturaInventario.cantidad_despachada, 0)
        )
        falta_por_recibir = (
            func.coalesce(FacturaInventario.cantidad_recibida, 0)
            < func.coalesce(FacturaInventario.cantidad_esperada, 0)
        )
        query = query.filter(
            FacturaInventario.estado_llegada != "En Tránsito",
            ~FacturaInventario.contenedor.has(Contenedor.estado == "En Tránsito"),
            or_(
                and_(
                    FacturaInventario.estado_llegada.in_(ESTADOS_DISPONIBLES_DESPACHO),
                    cajas_disponibles > 0,
                ),
                FacturaInventario.estado_llegada.in_(
                    ("Por Confirmar", "Llegada Parcial", "No Recibido")
                ),
                falta_por_recibir,
            ),
        )
    if faltantes and faltantes.strip():
        modo_faltantes = faltantes.strip().lower()
        if modo_faltantes not in FALTANTES_FILTROS_VALIDOS:
            raise HTTPException(status_code=400, detail="Filtro de faltantes inválido.")
        if modo_faltantes == "todos":
            query = query.filter(or_(_condicion_no_recibido(), _condicion_incompleta()))
        elif modo_faltantes == "no_recibido":
            query = query.filter(_condicion_no_recibido())
        elif modo_faltantes == "incompleta":
            query = query.filter(_condicion_incompleta())
        elif modo_faltantes == "por_confirmar":
            query = query.filter(_condicion_por_confirmar_recibido())
    return query


@router.get("/facturas")
def obtener_todas_las_facturas(
    skip: int = 0,
    limit: int = 0,
    q: Optional[str] = None,
    estado: Optional[str] = None,
    contenedor: Optional[str] = None,
    solo_disponibles: bool = False,
    para_despacho: bool = False,
    cliente: Optional[str] = None,
    agrupar: bool = False,
    faltantes: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    if faltantes and faltantes.strip() and not tiene_permiso(current_user, "mod_faltantes"):
        raise HTTPException(
            status_code=403,
            detail="No tienes permiso para consultar el módulo de Faltantes.",
        )

    query = aplicar_filtro_tenant(
        db.query(FacturaInventario),
        current_user,
        join_model=FacturaInventario
    )
    query = _aplicar_busqueda_facturas(
        query, q, estado, contenedor, solo_disponibles, cliente=cliente, para_despacho=para_despacho, faltantes=faltantes
    )

    limite = normalizar_limit(limit)
    skip = max(skip, 0)
    permisos = obtener_permisos_usuario(current_user)

    if agrupar:
        prioridad_expr = _prioridad_busqueda_facturas(q)
        columnas_grupo = [
            FacturaInventario.cliente_id.label("cliente_id"),
            FacturaInventario.numero_factura.label("numero_factura"),
            func.max(FacturaInventario.id).label("max_id"),
        ]
        if prioridad_expr is not None:
            columnas_grupo.append(func.min(prioridad_expr).label("prio"))

        grupos_q = query.with_entities(*columnas_grupo).group_by(
            FacturaInventario.cliente_id,
            FacturaInventario.numero_factura,
        )
        total = db.query(func.count()).select_from(grupos_q.subquery()).scalar() or 0 if limit > 0 else 0

        if prioridad_expr is not None:
            grupos_q = grupos_q.order_by(
                func.min(prioridad_expr).asc(),
                func.max(FacturaInventario.id).desc(),
            )
        else:
            grupos_q = grupos_q.order_by(func.max(FacturaInventario.id).desc())

        if limite > 0:
            grupos_pagina = grupos_q.offset(skip).limit(limite).all()
        else:
            grupos_pagina = grupos_q.offset(skip).limit(LIMITE_SIN_PAGINACION).all()

        pares = [(g.cliente_id, g.numero_factura) for g in grupos_pagina]
        if not pares:
            if limite > 0:
                return {"items": [], "total": total, "skip": skip, "limit": limite}
            return []

        hay_filtro_parte = bool(
            (contenedor and contenedor.strip())
            or (estado and estado.strip())
            or solo_disponibles
            or para_despacho
            or (faltantes and faltantes.strip())
        )

        base_tenant_q = aplicar_filtro_tenant(
            db.query(FacturaInventario),
            current_user,
            join_model=FacturaInventario,
        )
        filas_detalle = []
        totales_por_grupo = {}
        tamano_lote = 80
        for idx in range(0, len(pares), tamano_lote):
            lote = pares[idx:idx + tamano_lote]
            filtro_lote = _filtro_pares_grupo(lote)
            if hay_filtro_parte:
                filas_detalle.extend(
                    query.filter(filtro_lote)
                    .options(*_carga_factura_completa())
                    .all()
                )
                conteos_lote = (
                    base_tenant_q
                    .filter(filtro_lote)
                    .with_entities(
                        FacturaInventario.cliente_id,
                        FacturaInventario.numero_factura,
                        func.count(FacturaInventario.id),
                    )
                    .group_by(FacturaInventario.cliente_id, FacturaInventario.numero_factura)
                    .all()
                )
                for cid, num, cnt in conteos_lote:
                    totales_por_grupo[(cid, num)] = cnt
            else:
                filas_detalle.extend(
                    base_tenant_q
                    .filter(filtro_lote)
                    .options(*_carga_factura_completa())
                    .all()
                )

        partes_por_grupo = {par: [] for par in pares}
        for fac in filas_detalle:
            clave = (fac.cliente_id, fac.numero_factura)
            if clave in partes_por_grupo:
                partes_por_grupo[clave].append(fac)

        data = [
            _serializar_grupo_factura(
                cid,
                num,
                partes_por_grupo[(cid, num)],
                permisos,
                total_partes_factura=totales_por_grupo.get((cid, num)),
            )
            for cid, num in pares
            if partes_por_grupo[(cid, num)]
        ]
        if limite > 0:
            return {"items": data, "total": total, "skip": skip, "limit": limite}
        return data

    total = query.count() if limit > 0 else 0
    query = query.order_by(*_orden_busqueda_facturas(q)).options(*_carga_factura_completa())
    if limite > 0:
        facturas = query.offset(skip).limit(limite).all()
    else:
        facturas = query.offset(skip).limit(LIMITE_SIN_PAGINACION).all()

    data = [_serializar_factura(fac, permisos) for fac in facturas]

    if limite > 0:
        return {"items": data, "total": total, "skip": skip, "limit": limite}
    return data


@router.get("/facturas/opciones")
def opciones_facturas(
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    """Contenedores y clientes distintos con facturas visibles, para los filtros."""
    query_contenedores = (
        db.query(Contenedor.numero_interno)
        .join(FacturaInventario, FacturaInventario.contenedor_id == Contenedor.id)
    )
    query_contenedores = aplicar_filtro_tenant(
        query_contenedores, current_user, join_model=FacturaInventario
    )
    valores = (
        query_contenedores.filter(Contenedor.numero_interno.isnot(None))
        .distinct()
        .order_by(Contenedor.numero_interno)
        .all()
    )

    query_clientes = (
        db.query(Cliente.codigo_cliente, Cliente.nombre)
        .join(FacturaInventario, FacturaInventario.cliente_id == Cliente.id)
    )
    query_clientes = aplicar_filtro_tenant(query_clientes, current_user, join_model=Cliente)
    clientes = (
        query_clientes
        .distinct()
        .order_by(Cliente.nombre, Cliente.codigo_cliente)
        .all()
    )

    return {
        "contenedores": [v[0] for v in valores if v[0] and v[0] != "S/N"],
        "clientes": [
            {"codigo": codigo, "nombre": nombre}
            for codigo, nombre in clientes
            if codigo
        ],
    }


@router.get("/facturas/faltantes/resumen", dependencies=[Depends(requerir_permiso("mod_faltantes"))])
def resumen_faltantes(
    q: Optional[str] = None,
    contenedor: Optional[str] = None,
    cliente: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    """Conteos globales y cajas faltantes por categoría de incidencia."""
    query = aplicar_filtro_tenant(
        db.query(FacturaInventario),
        current_user,
        join_model=FacturaInventario,
    )
    query = _aplicar_busqueda_facturas(
        query,
        q,
        None,
        contenedor,
        False,
        cliente=cliente,
        para_despacho=False,
        faltantes=None,
    )

    cond_no_rec = _condicion_no_recibido()
    cond_inc = _condicion_incompleta()
    cond_conf = _condicion_por_confirmar_recibido()

    esperada = func.coalesce(FacturaInventario.cantidad_esperada, 0)
    recibida = func.coalesce(FacturaInventario.cantidad_recibida, 0)
    faltante_expr = case((esperada > recibida, esperada - recibida), else_=0)

    fila = query.with_entities(
        func.coalesce(func.sum(case((cond_no_rec, 1), else_=0)), 0),
        func.coalesce(func.sum(case((cond_inc, 1), else_=0)), 0),
        func.coalesce(func.sum(case((cond_conf, 1), else_=0)), 0),
        func.coalesce(func.sum(case((cond_no_rec, faltante_expr), else_=0)), 0),
        func.coalesce(func.sum(case((cond_inc, faltante_expr), else_=0)), 0),
        func.coalesce(func.sum(case((cond_conf, faltante_expr), else_=0)), 0),
    ).one()

    no_recibidas = int(fila[0] or 0)
    incompletas = int(fila[1] or 0)
    por_confirmar = int(fila[2] or 0)
    cajas_no_rec = int(fila[3] or 0)
    cajas_inc = int(fila[4] or 0)
    cajas_conf = int(fila[5] or 0)

    return {
        "total_incidencias": no_recibidas + incompletas,
        "no_recibidas": no_recibidas,
        "incompletas": incompletas,
        "por_confirmar": por_confirmar,
        "cajas_faltantes_total": cajas_no_rec + cajas_inc,
        "cajas_faltantes_no_recibidas": cajas_no_rec,
        "cajas_faltantes_incompletas": cajas_inc,
        "cajas_faltantes_por_confirmar": cajas_conf,
    }


@router.get("/factura/{factura_id}")
def obtener_factura_por_id(
    factura_id: int,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    query = aplicar_filtro_tenant(
        db.query(FacturaInventario),
        current_user,
        join_model=FacturaInventario
    )
    fac = query.options(*_carga_factura_completa()).filter(FacturaInventario.id == factura_id).first()
    if not fac:
        if es_usuario_tenant(current_user):
            raise HTTPException(status_code=403, detail="No tienes permiso para consultar esta factura.")
        raise HTTPException(status_code=404, detail="Factura no encontrada.")
    return _serializar_factura(fac, obtener_permisos_usuario(current_user))

@router.put("/factura/{factura_id}", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
async def actualizar_factura(
    factura_id: int,
    numero_factura: str = Form(None),
    contenedor_numero: str = Form(None),
    codigo_cliente: str = Form(None),
    monto_mercancia: float = Form(None),
    cbm_total: float = Form(None),
    cantidad_esperada: int = Form(None),
    cantidad_recibida: int = Form(None),
    estado_llegada: str = Form(None),
    notas_faltante: str = Form(None),
    foto: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db)
):
    factura = db.query(FacturaInventario).filter(FacturaInventario.id == factura_id).first()
    if not factura:
        raise HTTPException(404, "Factura no encontrada")

    if numero_factura is not None and not numero_factura.strip():
        raise HTTPException(400, "El número de factura no puede estar vacío.")
    if monto_mercancia is not None and (not math.isfinite(monto_mercancia) or monto_mercancia < 0):
        raise HTTPException(400, "El monto de mercancía debe ser un número válido mayor o igual a 0.")
    if cbm_total is not None and (not math.isfinite(cbm_total) or cbm_total < 0):
        raise HTTPException(400, "El CBM total debe ser un número válido mayor o igual a 0.")
    if cantidad_esperada is not None and cantidad_esperada < 0:
        raise HTTPException(400, "La cantidad esperada no puede ser negativa.")
    if cantidad_recibida is not None:
        if cantidad_recibida < 0:
            raise HTTPException(400, "La cantidad recibida no puede ser negativa.")
        if cantidad_recibida < (factura.cantidad_despachada or 0):
            raise HTTPException(
                400,
                f"La cantidad recibida ({cantidad_recibida}) no puede ser menor que las cajas ya despachadas ({factura.cantidad_despachada}).",
            )
    if estado_llegada is not None and estado_llegada.strip() not in ESTADOS_FACTURA_VALIDOS:
        raise HTTPException(400, f"Estado de llegada inválido: '{estado_llegada}'.")

    from app.routes.pagos import _a_decimal

    numero_anterior = factura.numero_factura
    cliente_id_anterior = factura.cliente_id
    codigo_cliente_anterior = factura.cliente.codigo_cliente if factura.cliente else None
    codigo_cliente_actual = codigo_cliente_anterior
    monto_anterior = factura.monto_mercancia
    foto_anterior = factura.foto_factura_url
    cambio_conteos = False

    try:
        if numero_factura is not None:
            factura.numero_factura = numero_factura.strip()
        if monto_mercancia is not None:
            factura.monto_mercancia = _a_decimal(monto_mercancia)
        if cbm_total is not None:
            factura.cbm_total = round(cbm_total, 4)
        if cantidad_esperada is not None:
            factura.cantidad_esperada = cantidad_esperada
            cambio_conteos = True
        if cantidad_recibida is not None:
            factura.cantidad_recibida = cantidad_recibida
            cambio_conteos = True
        if estado_llegada is not None:
            factura.estado_llegada = estado_llegada.strip()
        if notas_faltante is not None:
            factura.notas_faltante = notas_faltante

        with db.no_autoflush:
            if contenedor_numero and contenedor_numero.strip():
                num_cont = contenedor_numero.strip().upper()
                if num_cont in {"S/N", "N/A"}:
                    raise HTTPException(400, f"Número de contenedor inválido: '{num_cont}'.")
                cont_db = db.query(Contenedor).filter(Contenedor.numero_interno == num_cont).first()
                if not cont_db:
                    cont_db = Contenedor(numero_interno=num_cont)
                    db.add(cont_db)
                    db.flush()
                factura.contenedor_id = cont_db.id

            if codigo_cliente and codigo_cliente.strip():
                cod_cli = codigo_cliente.strip()
                if (
                    cod_cli.casefold() in {"n/a", "s/n", "_huerfanas"}
                    or "/" in cod_cli
                    or "\\" in cod_cli
                    or "\x00" in cod_cli
                ):
                    raise HTTPException(400, f"Código de cliente inválido: '{cod_cli}'.")
                cli_db = db.query(Cliente).filter(Cliente.codigo_cliente == cod_cli).first()
                if not cli_db:
                    cli_db = Cliente(codigo_cliente=cod_cli, nombre=f"Cliente {cod_cli}")
                    db.add(cli_db)
                    db.flush()
                factura.cliente_id = cli_db.id
                codigo_cliente_actual = cli_db.codigo_cliente

        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ya existe otra factura con ese número en el contenedor seleccionado.")

    if cambio_conteos and estado_llegada is None:
        recalcular_estado_factura(factura, db)

    cambio_clave_pago = (
        factura.cliente_id != cliente_id_anterior
        or factura.numero_factura != numero_anterior
    )
    pagos_a_reubicar = []
    if cambio_clave_pago and cliente_id_anterior is not None:
        otras_partes_viejas = (
            db.query(FacturaInventario.id)
            .filter(
                FacturaInventario.cliente_id == cliente_id_anterior,
                FacturaInventario.numero_factura == numero_anterior,
                FacturaInventario.id != factura.id,
            )
            .first()
        )
        if not otras_partes_viejas:
            pagos_a_reubicar = (
                db.query(PagoFactura)
                .filter(
                    PagoFactura.cliente_id == cliente_id_anterior,
                    PagoFactura.numero_factura == numero_anterior,
                )
                .all()
            )
            for pf in pagos_a_reubicar:
                pf.cliente_id = factura.cliente_id
                pf.numero_factura = factura.numero_factura

    if cambio_clave_pago or _a_decimal(factura.monto_mercancia) != _a_decimal(monto_anterior):
        from app.routes.pagos import _recalcular_estado_grupo

        if cliente_id_anterior is not None:
            _recalcular_estado_grupo(db, cliente_id_anterior, numero_anterior)
        if factura.cliente_id is not None:
            _recalcular_estado_grupo(db, factura.cliente_id, factura.numero_factura)

    movidos = []
    if codigo_cliente_actual != codigo_cliente_anterior or factura.numero_factura != numero_anterior:
        movidos = reubicar_archivos_factura(
            factura,
            codigo_cliente_actual or "N_A",
            factura.numero_factura,
            pagos_factura=pagos_a_reubicar,
            db=db,
            excluir_factura_ids={factura.id},
            excluir_pago_factura_ids={pf.id for pf in pagos_a_reubicar},
        )

    nueva_foto_guardada = None
    if foto and getattr(foto, "filename", None):
        cod_cli_factura = codigo_cliente_actual or "N_A"
        try:
            ruta_foto = await guardar_uploadfile(foto, f"INV_UPD_{factura.numero_factura}", cod_cli_factura, factura.numero_factura)
        except Exception:
            revertir_archivos_movidos(movidos)
            db.rollback()
            raise
        if ruta_foto:
            nueva_foto_guardada = ruta_foto
            factura.foto_factura_url = ruta_foto

    try:
        db.commit()
    except IntegrityError:
        revertir_archivos_movidos(movidos)
        if nueva_foto_guardada:
            borrar_imagen_segura(nueva_foto_guardada)
        db.rollback()
        raise HTTPException(status_code=409, detail="Ya existe otra factura con ese número en el contenedor seleccionado.")
    except Exception:
        revertir_archivos_movidos(movidos)
        if nueva_foto_guardada:
            borrar_imagen_segura(nueva_foto_guardada)
        db.rollback()
        raise

    if nueva_foto_guardada and foto_anterior and foto_anterior != nueva_foto_guardada:
        borrar_imagen_si_huerfana(db, foto_anterior)

    return {"mensaje": "Factura actualizada con éxito"}

@router.delete("/factura/{factura_id}", dependencies=[Depends(requerir_permiso("eliminar")), Depends(requerir_no_tenant)])
def eliminar_factura(factura_id: int, db: Session = Depends(get_db)):
    factura = db.query(FacturaInventario).filter(FacturaInventario.id == factura_id).first()
    if not factura:
        raise HTTPException(404, "Factura no encontrada")

    tiene_despachos = (
        db.query(DetalleDespacho.id)
        .filter(DetalleDespacho.factura_id == factura.id)
        .first()
    )
    if tiene_despachos:
        raise HTTPException(
            status_code=409,
            detail="No se puede eliminar una factura asociada a despachos. Retírala primero del despacho.",
        )

    imagenes_a_borrar: list[str] = []
    fotos_a_borrar: list[str] = []
    if factura.foto_factura_url:
        imagenes_a_borrar.append(factura.foto_factura_url)
    if getattr(factura, "foto_guia_firmada_url", None):
        fotos_a_borrar.append(factura.foto_guia_firmada_url)
    for item in factura.items:
        if item.foto_articulo_url:
            imagenes_a_borrar.append(item.foto_articulo_url)

    cliente_id = factura.cliente_id
    numero_factura = factura.numero_factura

    db.delete(factura)
    db.flush()

    if cliente_id is not None:
        quedan_partes = (
            db.query(FacturaInventario.id)
            .filter(
                FacturaInventario.cliente_id == cliente_id,
                FacturaInventario.numero_factura == numero_factura,
            )
            .first()
        )
        if quedan_partes:
            from app.routes.pagos import _recalcular_estado_grupo

            _recalcular_estado_grupo(db, cliente_id, numero_factura)
        else:
            pagos_huerfanos = (
                db.query(PagoFactura)
                .filter(
                    PagoFactura.cliente_id == cliente_id,
                    PagoFactura.numero_factura == numero_factura,
                )
                .all()
            )
            for pf in pagos_huerfanos:
                if pf.comprobante_url:
                    imagenes_a_borrar.append(pf.comprobante_url)
                db.delete(pf)

    db.commit()

    borrar_archivos_si_huerfanos(db, imagenes=imagenes_a_borrar, fotos=fotos_a_borrar)

    return {"mensaje": "Factura eliminada de forma permanente"}

@router.post("/factura/{factura_id}/item", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
async def crear_item_factura(
    factura_id: int,
    descripcion: str = Form(""),
    cantidad: int = Form(1),
    medidas: str = Form(""),
    cbm: float = Form(0.0),
    peso_unitario: float = Form(0.0),
    peso_total: float = Form(0.0),
    foto: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
):
    factura = db.query(FacturaInventario).filter(FacturaInventario.id == factura_id).first()
    if not factura:
        raise HTTPException(status_code=404, detail="Factura no encontrada")

    desc_limpia = (descripcion or "").strip()
    if not desc_limpia:
        raise HTTPException(status_code=400, detail="La descripción del artículo es obligatoria.")
    if cantidad < 1:
        raise HTTPException(status_code=400, detail="La cantidad del artículo debe ser mayor a 0.")
    for campo, val in (("cbm", cbm), ("peso_unitario", peso_unitario), ("peso_total", peso_total)):
        if not math.isfinite(val) or val < 0:
            raise HTTPException(status_code=400, detail=f"El campo '{campo}' debe ser un número válido mayor o igual a 0.")

    if peso_unitario > 0 and peso_total == 0:
        peso_total = round(peso_unitario * max(1, cantidad), 2)
    elif peso_total > 0 and peso_unitario == 0:
        peso_unitario = round(peso_total / max(1, cantidad), 2)

    nueva_ruta = None
    if foto and getattr(foto, "filename", None):
        cod_cli = factura.cliente.codigo_cliente if factura.cliente else "cliente"
        num_fac = factura.numero_factura or "factura"
        nueva_ruta = await guardar_uploadfile(foto, f"ITEM_{num_fac}", cod_cli, num_fac)

    nuevo_item = ItemFactura(
        factura_id=factura.id,
        descripcion_original=desc_limpia,
        descripcion_traducida=desc_limpia,
        cantidad=cantidad,
        cantidad_recibida=0,
        medidas_caja=(medidas or "").strip(),
        cbm_caja=round(cbm, 4),
        peso_unitario=round(peso_unitario, 2),
        peso_total=round(peso_total, 2),
        foto_articulo_url=nueva_ruta,
    )

    try:
        db.add(nuevo_item)
        factura.cantidad_esperada = max(0, (factura.cantidad_esperada or 0) + cantidad)
        db.flush()
        if factura.estado_llegada not in ("En Tránsito", "Por Confirmar", "No Recibido"):
            recalcular_estado_factura(factura, db)
        db.commit()
    except Exception:
        db.rollback()
        if nueva_ruta:
            borrar_imagen_segura(nueva_ruta)
        raise

    db.refresh(nuevo_item)
    return {
        "mensaje": "Artículo agregado correctamente",
        "item": {
            "id": nuevo_item.id,
            "descripcion_original": nuevo_item.descripcion_original,
            "descripcion_traducida": nuevo_item.descripcion_traducida,
            "cantidad": nuevo_item.cantidad,
            "cantidad_recibida": nuevo_item.cantidad_recibida,
            "medidas_caja": nuevo_item.medidas_caja,
            "cbm_caja": nuevo_item.cbm_caja,
            "peso_unitario": nuevo_item.peso_unitario,
            "peso_total": nuevo_item.peso_total,
            "foto_articulo_url": nuevo_item.foto_articulo_url,
        },
    }


@router.put("/item/{item_id}", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
async def actualizar_item(
    item_id: int,
    descripcion: str = Form(""),
    cantidad: int = Form(...),
    medidas: str = Form(""),
    cbm: float = Form(0.0),
    peso_unitario: float = Form(0.0),
    peso_total: float = Form(0.0),
    foto: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db)
):
    item = db.query(ItemFactura).filter(ItemFactura.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Artículo no encontrado")

    desc_limpia = (descripcion or "").strip()
    if not desc_limpia:
        raise HTTPException(status_code=400, detail="La descripción del artículo es obligatoria.")
    if cantidad < 0:
        raise HTTPException(status_code=400, detail="La cantidad del artículo no puede ser negativa.")
    for campo, val in (("cbm", cbm), ("peso_unitario", peso_unitario), ("peso_total", peso_total)):
        if not math.isfinite(val) or val < 0:
            raise HTTPException(status_code=400, detail=f"El campo '{campo}' debe ser un número válido mayor o igual a 0.")

    diferencia_cajas = cantidad - (item.cantidad or 0)
    item.descripcion_traducida = desc_limpia
    item.cantidad = cantidad
    item.medidas_caja = medidas
    item.cbm_caja = cbm

    if peso_unitario > 0 and peso_total == 0:
        peso_total = round(peso_unitario * max(1, cantidad), 2)
    elif peso_total > 0 and peso_unitario == 0:
        peso_unitario = round(peso_total / max(1, cantidad), 2)

    item.peso_unitario = round(peso_unitario, 2)
    item.peso_total = round(peso_total, 2)

    if item.factura:
        item.factura.cantidad_esperada = max(0, (item.factura.cantidad_esperada or 0) + diferencia_cajas)
        if item.factura.estado_llegada not in ("En Tránsito", "Por Confirmar", "No Recibido"):
            recalcular_estado_factura(item.factura, db)

    foto_anterior = item.foto_articulo_url
    nueva_ruta = None
    if foto and getattr(foto, "filename", None):
        cod_cli = item.factura.cliente.codigo_cliente if (item.factura and item.factura.cliente) else "cliente"
        num_fac = item.factura.numero_factura if item.factura else "factura"
        nueva_ruta = await guardar_uploadfile(foto, f"ITEM_{num_fac}", cod_cli, num_fac)
        if nueva_ruta:
            item.foto_articulo_url = nueva_ruta

    try:
        db.commit()
    except Exception:
        db.rollback()
        if nueva_ruta:
            borrar_imagen_segura(nueva_ruta)
        raise

    if nueva_ruta and foto_anterior and foto_anterior != nueva_ruta:
        borrar_imagen_si_huerfana(db, foto_anterior)

    return {"mensaje": "Artículo actualizado correctamente"}

@router.delete("/item/{item_id}", dependencies=[Depends(requerir_permiso("eliminar")), Depends(requerir_no_tenant)])
def eliminar_item(item_id: int, db: Session = Depends(get_db)):
    item = db.query(ItemFactura).filter(ItemFactura.id == item_id).first()
    if not item:
        raise HTTPException(404, "Artículo no encontrado")

    factura = item.factura
    if factura:
        rec_item = item.cantidad_recibida or 0
        if rec_item > 0 and (factura.cantidad_recibida or 0) - rec_item < (factura.cantidad_despachada or 0):
            raise HTTPException(
                400,
                "No se puede eliminar este artículo porque reduciría las cajas recibidas por debajo de las ya despachadas.",
            )
        factura.cantidad_esperada = max(0, (factura.cantidad_esperada or 0) - (item.cantidad or 0))
        if rec_item > 0:
            factura.cantidad_recibida = max(0, (factura.cantidad_recibida or 0) - rec_item)

    foto_a_borrar = item.foto_articulo_url
    db.delete(item)
    db.flush()

    if factura and factura.estado_llegada not in ("En Tránsito", "Por Confirmar", "No Recibido"):
        recalcular_estado_factura(factura, db)

    db.commit()

    if foto_a_borrar:
        borrar_imagen_si_huerfana(db, foto_a_borrar)

    return {"mensaje": "Artículo eliminado"}

@router.delete("/factura/{factura_id}/foto", dependencies=[Depends(requerir_permiso("eliminar")), Depends(requerir_no_tenant)])
def eliminar_foto_factura(factura_id: int, db: Session = Depends(get_db)):
    factura = db.query(FacturaInventario).filter(FacturaInventario.id == factura_id).first()
    if not factura:
        raise HTTPException(404, "Factura no encontrada")
    if factura.foto_factura_url:
        ruta_anterior = factura.foto_factura_url
        factura.foto_factura_url = None
        db.commit()
        borrar_imagen_si_huerfana(db, ruta_anterior)
        return {"mensaje": "Foto eliminada permanentemente"}
    return {"mensaje": "No hay foto"}

@router.delete("/item/{item_id}/foto", dependencies=[Depends(requerir_permiso("eliminar")), Depends(requerir_no_tenant)])
def eliminar_foto_item(item_id: int, db: Session = Depends(get_db)):
    item = db.query(ItemFactura).filter(ItemFactura.id == item_id).first()
    if not item:
        raise HTTPException(404, "Item no encontrado")
    if item.foto_articulo_url:
        ruta_anterior = item.foto_articulo_url
        item.foto_articulo_url = None
        db.commit()
        borrar_imagen_si_huerfana(db, ruta_anterior)
        return {"mensaje": "Foto eliminada permanentemente"}
    return {"mensaje": "No hay foto"}

@router.put("/item/{item_id}/recibir", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
def recibir_item(item_id: int, datos: ItemRecepcionRequest, db: Session = Depends(get_db)):
    if datos.cantidad_recibida < 0:
        raise HTTPException(400, "La cantidad recibida no puede ser negativa.")

    item = db.query(ItemFactura).filter(ItemFactura.id == item_id).first()
    if not item:
        raise HTTPException(404, "Artículo no encontrado")
    
    factura = item.factura
    if factura and factura.contenedor and factura.contenedor.estado == "En Tránsito":
        raise HTTPException(400, "No se puede hacer inventario de mercancía En Tránsito. Marca el contenedor como Recibido primero.")

    if factura:
        total_otros_items = sum(
            (it.cantidad_recibida or 0) for it in factura.items if it.id != item.id
        )
        total_proyectado = total_otros_items + datos.cantidad_recibida
        despachadas = factura.cantidad_despachada or 0
        if total_proyectado < despachadas:
            raise HTTPException(
                400,
                f"El total recibido ({total_proyectado}) no puede ser menor que las cajas ya despachadas ({despachadas}).",
            )

    # 1. Actualizar las unidades recibidas del ítem específico
    item.cantidad_recibida = datos.cantidad_recibida

    # 2. Sincronizar el total y el estado con los ítems y los despachos activos
    recalcular_estado_factura_por_items(factura, db)

    db.commit()
    return {"mensaje": "Recepción del ítem actualizada correctamente"}

@router.put("/factura/{factura_id}/nota", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
def actualizar_nota_factura(factura_id: int, datos: NotaRequest, db: Session = Depends(get_db)):
    factura = db.query(FacturaInventario).filter(FacturaInventario.id == factura_id).first()
    if not factura: raise HTTPException(404, "Factura no encontrada")
    factura.notas_faltante = datos.nota
    db.commit()
    return {"mensaje": "Nota actualizada correctamente"}

# ==========================================
# NUEVO: MARCAR FACTURA COMO "NO RECIBIDO"
# ==========================================
@router.put("/factura/{factura_id}/no-recibido", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
def marcar_factura_no_recibido(factura_id: int, db: Session = Depends(get_db)):
    factura = db.query(FacturaInventario).filter(FacturaInventario.id == factura_id).first()
    if not factura:
        raise HTTPException(404, "Factura no encontrada")
    
    if factura.contenedor and factura.contenedor.estado == "En Tránsito":
        raise HTTPException(400, "El contenedor aún está En Tránsito. Márcalo como Recibido primero.")

    if (factura.cantidad_despachada or 0) > 0:
        raise HTTPException(400, f"La factura {factura.numero_factura} ya tiene cajas despachadas. Elimina el camión de salida primero.")

    factura.cantidad_recibida = 0
    factura.estado_llegada = "No Recibido"
    
    for item in factura.items:
        item.cantidad_recibida = 0

    db.commit()
    return {"mensaje": f"Factura {factura.numero_factura} marcada como No Recibido."}

# ==========================================
# NUEVO: FOTOS-COMPROBANTE HUÉRFANAS
# ==========================================
def _huerfanas_disponibles(db: Session, contenedor_id: int):
    """Helper: fotos huérfanas de un contenedor que NO están asignadas."""
    q = db.query(FotoComprobanteHuerfana).filter(
        FotoComprobanteHuerfana.contenedor_id == contenedor_id,
        FotoComprobanteHuerfana.factura_asignada_id.is_(None),
    )
    # Ordenar por fila_excel, con NULLs al final
    huerfanas = q.all()
    huerfanas.sort(key=lambda h: (h.fila_excel is None, h.fila_excel or 0, h.id))
    return [{
        "id": h.id,
        "ruta_foto": h.ruta_foto,
        "numero_ocr": h.numero_ocr,
        "fila_excel": h.fila_excel,
    } for h in huerfanas]


@router.get("/contenedor/{numero_interno}/fotos-huerfanas", dependencies=[Depends(requerir_no_tenant)])
def listar_huerfanas_por_contenedor(numero_interno: str, db: Session = Depends(get_db)):
    """
    Lista todas las fotos-comprobante huérfanas del contenedor identificado por
    su `numero_interno` (p.ej. '248'). Para vistas de contenedor donde se
    revisan todas las fotos sin asignar de una vez.
    """
    if FotoComprobanteHuerfana is None:
        return []
    num_limpio = str(numero_interno).strip()
    cont = db.query(Contenedor).filter(
        or_(Contenedor.numero_interno == num_limpio, Contenedor.numero_interno == num_limpio.upper())
    ).first()
    if not cont:
        raise HTTPException(404, f"Contenedor {numero_interno} no encontrado")
    return _huerfanas_disponibles(db, cont.id)


@router.get("/contenedor-id/{contenedor_id}/fotos-huerfanas", dependencies=[Depends(requerir_no_tenant)])
def listar_huerfanas_por_contenedor_id(contenedor_id: int, db: Session = Depends(get_db)):
    """Variante por id (por si el frontend tiene el id numérico)."""
    if FotoComprobanteHuerfana is None:
        return []
    return _huerfanas_disponibles(db, contenedor_id)


@router.get("/factura/{factura_id}/fotos-huerfanas", dependencies=[Depends(requerir_no_tenant)])
def listar_fotos_huerfanas_del_contenedor(factura_id: int, db: Session = Depends(get_db)):
    """
    Lista las fotos-comprobante huérfanas del contenedor al que pertenece esta
    factura, para que el usuario elija cuál asignar.
    """
    if FotoComprobanteHuerfana is None:
        return []
    factura = db.query(FacturaInventario).filter(FacturaInventario.id == factura_id).first()
    if not factura:
        raise HTTPException(404, "Factura no encontrada")
    return _huerfanas_disponibles(db, factura.contenedor_id)


def _slug(raw, fallback="sin_nombre"):
    """Conservado por compatibilidad: delega a la sanitización unificada de rutas_seguras."""
    return sanitizar_carpeta_ruta(raw, fallback)[:80]


def _mover_a_carpeta_cliente(
    ruta_origen: str,
    codigo_cliente: str,
    numero_factura: str,
) -> tuple[Path, Path, str]:
    """
    Mueve un archivo de `static/images/_huerfanas/<contenedor>/...`
    a `static/images/<cliente>/<factura>/INV_<factura>_<hex><ext>` usando la
    misma sanitización que `/archivos`.
    Devuelve ``(origen_resuelto, destino_resuelto, ruta_relativa_posix)``.
    """
    origen = ruta_de_huerfana(ruta_origen)
    if not origen.is_file():
        raise FileNotFoundError("El archivo físico de la foto huérfana no existe en disco.")

    ext = origen.suffix.lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        ext = ".jpg"

    cli_seg = sanitizar_carpeta_ruta(codigo_cliente, "cliente")
    fac_seg = sanitizar_carpeta_ruta(numero_factura, "factura")
    prefijo_fac = sanitizar_prefijo_archivo(numero_factura, "factura")
    nombre_destino = f"INV_{prefijo_fac}_{uuid4().hex[:8]}{ext}"

    base_dst = Path("static", "images", cli_seg, fac_seg)
    resultado = mover_archivo_bajo_imagenes(origen, base_dst, nombre_destino=nombre_destino)
    if resultado is None:
        raise OSError("No se pudo mover la foto huérfana a la carpeta del cliente.")
    destino_resuelto, ruta_posix = resultado
    return origen, destino_resuelto, ruta_posix


@router.put("/factura/{factura_id}/asignar-huerfana/{huerfana_id}", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
def asignar_foto_huerfana(factura_id: int, huerfana_id: int, db: Session = Depends(get_db)):
    """
    Vincula una foto huérfana a una factura como su foto de comprobante:
      1. MUEVE el archivo físico de `_huerfanas/<contenedor>/` a la carpeta
         propia del cliente/factura: `static/images/<cliente>/<factura>/`
         renombrándolo como `INV_<factura>_<hex><ext>`.
      2. Guarda esa nueva ruta en `factura.foto_factura_url`.
      3. ELIMINA el registro de la tabla de huérfanas.

    SWAP: si la factura ya tenía una foto asignada (típicamente puesta por el
    OCR mal) — esa foto anterior se MUEVE DE VUELTA a `_huerfanas/<contenedor>/`
    renombrada como `HUERFANA_SWAP_<hex><ext>` y se inserta como huérfana
    disponible para reasignarla a la factura correcta.
    """
    if FotoComprobanteHuerfana is None:
        raise HTTPException(501, "Modelo de huérfanas no disponible")
    factura = (
        db.query(FacturaInventario)
        .filter(FacturaInventario.id == factura_id)
        .with_for_update()
        .first()
    )
    if not factura:
        raise HTTPException(404, "Factura no encontrada")

    huerfana_nueva = (
        db.query(FotoComprobanteHuerfana)
        .filter(
            FotoComprobanteHuerfana.id == huerfana_id,
            FotoComprobanteHuerfana.contenedor_id == factura.contenedor_id,
            FotoComprobanteHuerfana.factura_asignada_id.is_(None),
        )
        .with_for_update()
        .first()
    )
    if not huerfana_nueva:
        raise HTTPException(404, "Foto huérfana no encontrada o ya asignada en este contenedor")

    ruta_origen_huerfana = huerfana_nueva.ruta_foto

    # La ruta viene de la base de datos (o de un manifiesto): solo se acepta una
    # huérfana real dentro de static/images/_huerfanas y con prefijo generado por
    # el servidor (incluidos los INV_/PDF_INV_ devueltos por un swap previo).
    try:
        origen_huerfana = ruta_de_huerfana(ruta_origen_huerfana)
    except RutaNoPermitida as exc:
        raise HTTPException(
            status_code=400,
            detail="La foto huérfana tiene una ruta no permitida.",
        ) from exc
    nombre_huerfana = str(ruta_origen_huerfana).replace("\\", "/").rsplit("/", 1)[-1].upper()
    if not nombre_huerfana.startswith(("HUERFANA_", "PDF_HUERFANA_PAG_", "INV_", "PDF_INV_")):
        raise HTTPException(
            status_code=400,
            detail="La foto huérfana no tiene un nombre generado por el servidor.",
        )
    if not origen_huerfana.is_file():
        raise HTTPException(
            status_code=404,
            detail="El archivo físico de la foto huérfana no existe en disco.",
        )

    # Datos para la carpeta destino
    codigo_cliente = factura.cliente.codigo_cliente if factura.cliente else "sin_cliente"
    numero_factura = factura.numero_factura or f"factura_{factura.id}"
    contenedor = factura.contenedor
    numero_interno_cont = contenedor.numero_interno if contenedor else str(factura.contenedor_id)

    # ── SWAP: si la factura ya tenía otra foto, moverla de vuelta a _huerfanas ──
    foto_previa = factura.foto_factura_url
    swap_requerido = bool(foto_previa and foto_previa != ruta_origen_huerfana)
    nueva_ruta_previa = None
    movidos_rollback: list[tuple[Path, Path]] = []

    if foto_previa:
        try:
            origen_previa = ruta_de_imagen(foto_previa)
        except RutaNoPermitida as exc:
            raise HTTPException(
                status_code=400,
                detail="La foto actual de la factura tiene una ruta no permitida.",
            ) from exc
    else:
        origen_previa = None

    try:
        if (
            swap_requerido
            and origen_previa is not None
            and origen_previa.is_file()
            and not ruta_en_uso_en_bd(db, foto_previa, excluir_factura_ids={factura.id})
        ):
            base_huerf = os.path.join(
                "static", "images", "_huerfanas", sanitizar_carpeta_ruta(numero_interno_cont, "cont")
            )
            os.makedirs(base_huerf, exist_ok=True)
            ext_previa = origen_previa.suffix.lower()
            if ext_previa not in {".jpg", ".jpeg", ".png", ".webp"}:
                ext_previa = ".jpg"
            nombre = f"HUERFANA_SWAP_{uuid4().hex[:8]}{ext_previa}"
            dst = os.path.join(base_huerf, nombre)
            if os.path.exists(dst) and os.path.realpath(dst) != str(origen_previa):
                raiz, ext = os.path.splitext(nombre)
                i = 1
                while os.path.exists(dst):
                    dst = os.path.join(base_huerf, f"{raiz}_{i}{ext}")
                    i += 1
            destino_previa = ruta_de_huerfana(dst)
            shutil.move(str(origen_previa), str(destino_previa))
            movidos_rollback.append((origen_previa, destino_previa))
            nueva_ruta_previa = dst.replace("\\", "/")

            db.query(FotoComprobanteHuerfana).filter(
                FotoComprobanteHuerfana.contenedor_id == factura.contenedor_id,
                FotoComprobanteHuerfana.ruta_foto == nueva_ruta_previa,
            ).delete(synchronize_session=False)

            db.add(FotoComprobanteHuerfana(
                contenedor_id=factura.contenedor_id,
                ruta_foto=nueva_ruta_previa,
                numero_ocr=None,
                fila_excel=None,
                factura_asignada_id=None,
            ))

        # ── MOVER el archivo huérfano a la carpeta del cliente/factura ──
        origen_mv, destino_mv, ruta_final = _mover_a_carpeta_cliente(
            ruta_origen_huerfana, codigo_cliente, numero_factura
        )
        movidos_rollback.append((origen_mv, destino_mv))

        # ── Asignar a la factura y eliminar registro de huérfana ──
        factura.foto_factura_url = ruta_final
        db.delete(huerfana_nueva)
        db.commit()
    except RutaNoPermitida as exc:
        revertir_archivos_movidos(movidos_rollback)
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail="No se pudo mover la foto: ruta no segura.",
        ) from exc
    except FileNotFoundError as exc:
        revertir_archivos_movidos(movidos_rollback)
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        revertir_archivos_movidos(movidos_rollback)
        db.rollback()
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=500, detail="Error al asignar la foto huérfana.") from exc

    return {
        "mensaje": "Foto asignada correctamente",
        "url": ruta_final,
        "ruta_original": ruta_origen_huerfana,
        "archivo_movido": ruta_final != ruta_origen_huerfana,
        "huerfana_eliminada": True,
        "foto_anterior_devuelta_a_huerfanas": bool(nueva_ruta_previa),
        "ruta_foto_anterior": nueva_ruta_previa,
    }


@router.delete("/factura-huerfana/{huerfana_id}", dependencies=[Depends(requerir_permiso("eliminar")), Depends(requerir_no_tenant)])
def eliminar_huerfana(huerfana_id: int, db: Session = Depends(get_db)):
    """Descarta una foto huérfana: borra el registro y el archivo del disco."""
    if FotoComprobanteHuerfana is None:
        raise HTTPException(501, "Modelo de huérfanas no disponible")
    h = db.query(FotoComprobanteHuerfana).filter(FotoComprobanteHuerfana.id == huerfana_id).first()
    if not h:
        raise HTTPException(404, "Huérfana no encontrada")
    ruta_a_borrar = h.ruta_foto
    db.delete(h)
    db.commit()
    if ruta_a_borrar:
        borrar_huerfana_si_no_usada(db, ruta_a_borrar)
    return {"mensaje": "Foto huérfana eliminada"}


# ==========================================
# RECEPCIÓN PARCIAL / CON CANTIDAD POR FACTURA
# ==========================================
@router.put("/factura/{factura_id}/recibir", dependencies=[Depends(requerir_permiso("editar", "crear")), Depends(requerir_no_tenant)])
def recibir_factura_cantidad(factura_id: int, datos: FacturaRecepcionRequest, db: Session = Depends(get_db)):
    factura = db.query(FacturaInventario).filter(FacturaInventario.id == factura_id).first()
    if not factura:
        raise HTTPException(status_code=404, detail="Factura no encontrada")

    if factura.contenedor and factura.contenedor.estado == "En Tránsito":
        raise HTTPException(
            status_code=400,
            detail=f"El contenedor {factura.contenedor.numero_interno} está En Tránsito. Márcalo como Recibido en Contenedores antes de hacer inventario.",
        )

    if datos.cantidad_a_recibir < 1:
        raise HTTPException(status_code=400, detail="La cantidad de cajas a recibir debe ser mayor a 0.")

    factura.cantidad_recibida = (factura.cantidad_recibida or 0) + datos.cantidad_a_recibir

    restante = datos.cantidad_a_recibir
    items_ordenados = sorted(factura.items or [], key=lambda it: it.id or 0)
    for item in items_ordenados:
        if restante <= 0:
            break
        rec_actual = item.cantidad_recibida or 0
        pendiente = max(0, (item.cantidad or 0) - rec_actual)
        if pendiente > 0:
            sumar = min(pendiente, restante)
            item.cantidad_recibida = rec_actual + sumar
            restante -= sumar

    if restante > 0 and items_ordenados:
        items_ordenados[-1].cantidad_recibida = (items_ordenados[-1].cantidad_recibida or 0) + restante

    recalcular_estado_factura(factura, db)
    db.commit()

    return {
        "mensaje": f"Se recibieron {datos.cantidad_a_recibir} caja(s) de la factura {factura.numero_factura}.",
        "factura_id": factura.id,
        "cantidad_recibida": factura.cantidad_recibida,
        "cantidad_esperada": factura.cantidad_esperada,
        "cantidad_despachada": factura.cantidad_despachada,
        "estado_llegada": factura.estado_llegada,
    }


# ==========================================
# RECEPCIÓN MASIVA DE FACTURAS
# ==========================================
@router.put("/facturas/recepcion-masiva", dependencies=[Depends(requerir_permiso("editar", "crear")), Depends(requerir_no_tenant)])
def recepcion_masiva_facturas(datos: RecepcionMasivaRequest, db: Session = Depends(get_db)):
    facturas = db.query(FacturaInventario).filter(FacturaInventario.id.in_(datos.factura_ids)).all()
    
    for f in facturas:
        if f.contenedor and f.contenedor.estado == "En Tránsito":
            raise HTTPException(400, f"El contenedor {f.contenedor.numero_interno} está En Tránsito. Márcalo como Recibido en Contenedores antes de hacer inventario.")

        # 1. Marcar todas las cajas como recibidas
        f.cantidad_recibida = f.cantidad_esperada
        for item in f.items:
            item.cantidad_recibida = item.cantidad

        # 2. Estado según la recepción y los despachos activos
        recalcular_estado_factura(f, db)

    db.commit()
    return {"mensaje": f"{len(facturas)} facturas y sus cajas marcadas como recibidas exitosamente."}

# ==========================================
# REVERTIR RECEPCIÓN A CERO
# ==========================================
@router.put("/facturas/revertir-masiva", dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)])
def revertir_masiva_facturas(datos: RecepcionMasivaRequest, db: Session = Depends(get_db)):
    facturas = db.query(FacturaInventario).filter(FacturaInventario.id.in_(datos.factura_ids)).all()
    
    for f in facturas:
        # Bloqueo de seguridad: No permitir revertir si la mercancía ya está en un camión de salida
        if (f.cantidad_despachada or 0) > 0:
            raise HTTPException(400, f"La factura {f.numero_factura} ya tiene cajas despachadas. Elimina el camión de salida primero.")
            
        f.cantidad_recibida = 0
        for item in f.items:
            item.cantidad_recibida = 0

        recalcular_estado_factura(f, db)

    db.commit()
    return {"mensaje": f"{len(facturas)} facturas revertidas a 0 exitosamente."}