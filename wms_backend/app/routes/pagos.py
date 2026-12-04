from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import math
import os
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import FacturaInventario, PagoFactura, Usuario, Cliente
from app.rutas_seguras import (
    EXTENSIONES_IMAGEN_PERMITIDAS,
    borrar_imagen_si_huerfana,
    sanitizar_carpeta_ruta,
    validar_bytes_imagen,
)
from app.security import get_current_user, requerir_permiso
from app.security_tenant import aplicar_filtro_tenant, es_usuario_tenant, requerir_no_tenant
from app.utils import MAX_UPLOAD_IMAGE_BYTES, leer_upload_con_limite

router = APIRouter(
    prefix="/api/pagos",
    tags=["Finanzas y Cobranzas"]
)

CENTAVO = Decimal("0.01")
CERO_DEC = Decimal("0.00")
TOLERANCIA = Decimal("0.00")


def _a_decimal(valor) -> Decimal:
    """Convierte valores numéricos o Decimal a Decimal cuantizado a centavos."""
    if valor is None or isinstance(valor, bool):
        return CERO_DEC
    try:
        if isinstance(valor, Decimal):
            dec = valor
        elif isinstance(valor, float):
            if not math.isfinite(valor):
                return CERO_DEC
            dec = Decimal(str(valor))
        elif isinstance(valor, int):
            dec = Decimal(valor)
        else:
            texto = str(valor).strip()
            if not texto:
                return CERO_DEC
            dec = Decimal(texto)
        if not dec.is_finite():
            return CERO_DEC
        return dec.quantize(CENTAVO, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return CERO_DEC


def _grupo_factura(
    db: Session,
    current_user: Usuario,
    numero_factura: str,
    codigo_cliente: str = None,
    *,
    for_update: bool = False,
):
    """Devuelve las filas (una por contenedor) y el cliente de la factura comercial."""
    query = aplicar_filtro_tenant(
        db.query(FacturaInventario).filter(
            FacturaInventario.numero_factura == numero_factura,
            FacturaInventario.cliente_id.isnot(None),
        ),
        current_user,
        join_model=FacturaInventario
    ).order_by(FacturaInventario.id.asc())
    if for_update:
        query = query.with_for_update()
    filas = query.all()
    if not filas:
        if es_usuario_tenant(current_user):
            raise HTTPException(status_code=403, detail="No tienes permiso sobre esta factura.")
        raise HTTPException(status_code=404, detail="Factura no encontrada.")

    if codigo_cliente and codigo_cliente.strip():
        cod = codigo_cliente.strip()
        filas = [f for f in filas if f.cliente and f.cliente.codigo_cliente == cod]
        if not filas:
            raise HTTPException(
                status_code=404,
                detail=f"La factura {numero_factura} no existe para el cliente {cod}."
            )

    clientes = {}
    for f in filas:
        if f.cliente:
            clientes[f.cliente_id] = f.cliente

    if len(clientes) > 1:
        codigos = ", ".join(sorted(c.codigo_cliente for c in clientes.values()))
        raise HTTPException(
            status_code=409,
            detail=(
                f"La factura {numero_factura} existe para varios clientes: {codigos}. "
                "Indica cuál con ?codigo_cliente=CODIGO."
            )
        )

    return filas, next(iter(clientes.values()), None)


def _totales(db: Session, filas, cliente):
    """Total de la factura = suma exacta de las partes de cada contenedor."""
    total = sum((_a_decimal(f.monto_mercancia) for f in filas), CERO_DEC).quantize(
        CENTAVO, rounding=ROUND_HALF_UP
    )

    pagado = CERO_DEC
    if cliente:
        pagado_raw = db.query(func.coalesce(func.sum(PagoFactura.monto), 0)).filter(
            PagoFactura.cliente_id == cliente.id,
            PagoFactura.numero_factura == filas[0].numero_factura,
        ).scalar()
        pagado = _a_decimal(pagado_raw)

    return total, pagado


def _estado(total, pagado) -> str:
    total_d = _a_decimal(total)
    pagado_d = _a_decimal(pagado)
    if total_d <= CERO_DEC:
        return "Pendiente"
    if pagado_d >= total_d - TOLERANCIA:
        return "Pagada"
    if pagado_d > CERO_DEC:
        return "Parcial"
    return "Pendiente"


def _recalcular_estado_grupo(db: Session, cliente_id: int, numero_factura: str):
    """Recalcula total/pagado/estado de la factura y lo escribe en todas sus filas."""
    filas = db.query(FacturaInventario).filter(
        FacturaInventario.cliente_id == cliente_id,
        FacturaInventario.numero_factura == numero_factura
    ).order_by(FacturaInventario.id.asc()).all()
    if not filas:
        return None, CERO_DEC, CERO_DEC

    total = sum((_a_decimal(f.monto_mercancia) for f in filas), CERO_DEC).quantize(
        CENTAVO, rounding=ROUND_HALF_UP
    )
    pagado_raw = db.query(func.coalesce(func.sum(PagoFactura.monto), 0)).filter(
        PagoFactura.cliente_id == cliente_id,
        PagoFactura.numero_factura == numero_factura
    ).scalar()
    pagado = _a_decimal(pagado_raw)
    estado = _estado(total, pagado)
    _marcar_estado(filas, estado)
    return estado, total, pagado


def _marcar_estado(filas, estado: str):
    for f in filas:
        f.estado_pago = estado


def _contenedores(filas):
    return sorted({f.contenedor.numero_interno for f in filas if f.contenedor})


@router.get(
    "/factura/{numero_factura}",
    dependencies=[Depends(requerir_permiso("mod_facturas", "editar", "eliminar"))],
)
def resumen_pago_factura(
    numero_factura: str,
    codigo_cliente: str = None,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    """Resumen de cobro de la factura completa, aunque esté en varios contenedores."""
    filas, cliente = _grupo_factura(db, current_user, numero_factura, codigo_cliente)
    total, pagado = _totales(db, filas, cliente)
    estado = _estado(total, pagado)

    pagos = []
    if cliente:
        registros = db.query(PagoFactura).filter(
            PagoFactura.cliente_id == cliente.id,
            PagoFactura.numero_factura == filas[0].numero_factura,
        ).order_by(PagoFactura.fecha.asc(), PagoFactura.id.asc()).all()
        pagos = [{
            "id": p.id,
            "monto": float(_a_decimal(p.monto)),
            "fecha": p.fecha.strftime("%Y-%m-%d %H:%M") if p.fecha else None,
            "metodo_pago": p.metodo_pago,
            "referencia": p.referencia,
            "comprobante_url": p.comprobante_url,
        } for p in registros]

    return {
        "numero_factura": filas[0].numero_factura,
        "cliente": {
            "codigo": cliente.codigo_cliente,
            "nombre": cliente.nombre,
        } if cliente else None,
        "contenedores": _contenedores(filas),
        "monto_total": float(total),
        "pagado": float(pagado),
        "deuda": float(max(CERO_DEC, total - pagado).quantize(CENTAVO, rounding=ROUND_HALF_UP)),
        "estado": estado,
        "pagos": pagos,
    }


@router.post(
    "/registrar/{numero_factura}",
    dependencies=[Depends(requerir_permiso("editar")), Depends(requerir_no_tenant)],
)
async def registrar_pago(
    numero_factura: str,
    monto: float = Form(...),
    metodo_pago: str = Form(...),
    referencia: str = Form(None),
    comprobante: UploadFile = File(None),
    codigo_cliente: str = None,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    """Registra un pago único para la factura comercial.

    Si el mismo número existe para varios clientes, indica ?codigo_cliente=CODIGO.
    """
    if not math.isfinite(monto) or monto <= 0:
        raise HTTPException(status_code=400, detail="El monto debe ser un número válido mayor a 0.")
    monto_dec = _a_decimal(monto)
    if monto_dec <= CERO_DEC:
        raise HTTPException(status_code=400, detail="El monto debe ser un número válido mayor a 0.")

    metodo_limpio = (metodo_pago or "").strip()
    if not metodo_limpio:
        raise HTTPException(status_code=400, detail="El método de pago es obligatorio.")

    # Leer y validar el comprobante ANTES de abrir bloqueos FOR UPDATE en BD.
    datos_img = None
    ext = None
    if comprobante and getattr(comprobante, "filename", None):
        ext = Path(comprobante.filename).suffix.lower()
        if ext not in EXTENSIONES_IMAGEN_PERMITIDAS:
            raise HTTPException(
                status_code=415,
                detail="Formato de comprobante no permitido: sube una imagen JPG, PNG o WEBP.",
            )
        datos_img = await leer_upload_con_limite(
            comprobante, MAX_UPLOAD_IMAGE_BYTES, "El comprobante"
        )
        if not validar_bytes_imagen(datos_img, ext):
            raise HTTPException(
                status_code=415,
                detail="El archivo adjunto no es una imagen válida (JPG, PNG o WEBP).",
            )

    filas, cliente = _grupo_factura(
        db, current_user, numero_factura, codigo_cliente, for_update=True
    )
    if not cliente:
        raise HTTPException(status_code=400, detail="La factura no tiene un cliente asignado.")

    total, pagado_previo = _totales(db, filas, cliente)
    deuda = (total - pagado_previo).quantize(CENTAVO, rounding=ROUND_HALF_UP)

    if total <= CERO_DEC or deuda <= CERO_DEC:
        raise HTTPException(
            status_code=400,
            detail="La factura no tiene deuda pendiente para registrar pagos.",
        )
    if monto_dec > deuda + TOLERANCIA:
        raise HTTPException(
            status_code=400,
            detail=f"El pago ({monto_dec}) excede la deuda actual de la factura ({deuda})."
        )

    ruta_web = None
    ruta_fisica = None
    if datos_img is not None and ext is not None:
        cliente_limpio = sanitizar_carpeta_ruta(cliente.codigo_cliente, "cliente")
        factura_limpia = sanitizar_carpeta_ruta(filas[0].numero_factura, "factura")

        base_path = os.path.join("static", "images", cliente_limpio, factura_limpia)
        os.makedirs(base_path, exist_ok=True)

        nombre_archivo = f"PAGO_{uuid4().hex[:8]}{ext}"
        ruta_fisica = os.path.join(base_path, nombre_archivo)

        with open(ruta_fisica, "wb") as buffer:
            buffer.write(datos_img)

        ruta_web = ruta_fisica.replace("\\", "/")

    db.add(PagoFactura(
        cliente_id=cliente.id,
        numero_factura=filas[0].numero_factura,
        monto=monto_dec,
        metodo_pago=metodo_limpio,
        referencia=(referencia.strip() if isinstance(referencia, str) and referencia.strip() else None),
        comprobante_url=ruta_web,
    ))

    pagado_nuevo = (pagado_previo + monto_dec).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    estado = _estado(total, pagado_nuevo)
    _marcar_estado(filas, estado)
    try:
        db.commit()
    except Exception:
        db.rollback()
        if ruta_fisica and os.path.exists(ruta_fisica):
            try:
                os.remove(ruta_fisica)
            except OSError:
                pass
        raise

    return {
        "mensaje": "Pago registrado con éxito.",
        "factura": filas[0].numero_factura,
        "cliente": cliente.codigo_cliente,
        "contenedores": _contenedores(filas),
        "monto_total": float(total),
        "monto_abonado": float(monto_dec),
        "pagado_total": float(pagado_nuevo),
        "deuda_restante": float(max(CERO_DEC, total - pagado_nuevo).quantize(CENTAVO, rounding=ROUND_HALF_UP)),
        "estado_actual": estado,
    }


@router.delete(
    "/{pago_id}",
    dependencies=[Depends(requerir_permiso("eliminar")), Depends(requerir_no_tenant)],
)
def eliminar_pago(
    pago_id: int,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    """Elimina un pago del grupo y recalcula el estado de la factura completa."""
    if es_usuario_tenant(current_user):
        raise HTTPException(status_code=403, detail="No tienes permiso sobre este pago.")

    pago = db.query(PagoFactura).filter(PagoFactura.id == pago_id).first()
    if not pago:
        raise HTTPException(status_code=404, detail="Pago no encontrado.")

    cliente_id = pago.cliente_id
    numero_factura = pago.numero_factura
    comprobante_a_borrar = pago.comprobante_url

    db.delete(pago)
    db.flush()

    estado, total, pagado = _recalcular_estado_grupo(db, cliente_id, numero_factura)
    db.commit()

    if comprobante_a_borrar:
        borrar_imagen_si_huerfana(db, comprobante_a_borrar)

    return {
        "mensaje": "Pago eliminado correctamente.",
        "factura": numero_factura,
        "monto_total": float(total),
        "pagado": float(pagado),
        "deuda": float(max(CERO_DEC, total - pagado).quantize(CENTAVO, rounding=ROUND_HALF_UP)),
        "estado_actual": estado,
    }
