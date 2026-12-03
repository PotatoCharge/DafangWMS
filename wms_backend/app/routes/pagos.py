import os
import shutil
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import FacturaInventario, PagoFactura, Usuario, Cliente
from app.security import get_current_user, requerir_permiso
from app.security_tenant import aplicar_filtro_tenant, es_usuario_tenant

router = APIRouter(
    prefix="/api/pagos",
    tags=["Finanzas y Cobranzas"]
)

TOLERANCIA = 0.1


def _grupo_factura(db: Session, current_user: Usuario, numero_factura: str, codigo_cliente: str = None):
    """Devuelve las filas (una por contenedor) y el cliente de la factura comercial."""
    query = aplicar_filtro_tenant(
        db.query(FacturaInventario).filter(FacturaInventario.numero_factura == numero_factura),
        current_user,
        join_model=FacturaInventario
    )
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
    """Total de la factura = suma de las partes de cada contenedor."""
    total = round(sum((f.monto_mercancia or 0.0) for f in filas), 2)

    pagado = 0.0
    if cliente:
        pagado = db.query(func.coalesce(func.sum(PagoFactura.monto), 0.0)).filter(
            PagoFactura.cliente_id == cliente.id,
            PagoFactura.numero_factura == filas[0].numero_factura,
        ).scalar()

    return total, round(float(pagado or 0.0), 2)


def _estado(total: float, pagado: float) -> str:
    if total <= 0:
        return "Pendiente"
    if pagado >= total - TOLERANCIA:
        return "Pagada"
    if pagado > 0:
        return "Parcial"
    return "Pendiente"


def _recalcular_estado_grupo(db: Session, cliente_id: int, numero_factura: str):
    """Recalcula total/pagado/estado de la factura y lo escribe en todas sus filas."""
    filas = db.query(FacturaInventario).filter(
        FacturaInventario.cliente_id == cliente_id,
        FacturaInventario.numero_factura == numero_factura
    ).all()
    if not filas:
        return None, 0.0, 0.0

    total = round(sum((f.monto_mercancia or 0.0) for f in filas), 2)
    pagado = db.query(func.coalesce(func.sum(PagoFactura.monto), 0.0)).filter(
        PagoFactura.cliente_id == cliente_id,
        PagoFactura.numero_factura == numero_factura
    ).scalar()
    pagado = round(float(pagado or 0.0), 2)
    estado = _estado(total, pagado)
    _marcar_estado(filas, estado)
    return estado, total, pagado


def _marcar_estado(filas, estado: str):
    for f in filas:
        f.estado_pago = estado


def _contenedores(filas):
    return sorted({f.contenedor.numero_interno for f in filas if f.contenedor})


@router.get("/factura/{numero_factura}")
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
    _marcar_estado(filas, estado)
    db.commit()

    pagos = []
    if cliente:
        registros = db.query(PagoFactura).filter(
            PagoFactura.cliente_id == cliente.id,
            PagoFactura.numero_factura == filas[0].numero_factura,
        ).order_by(PagoFactura.fecha.asc(), PagoFactura.id.asc()).all()
        pagos = [{
            "id": p.id,
            "monto": p.monto,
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
        "monto_total": total,
        "pagado": pagado,
        "deuda": round(max(0.0, total - pagado), 2),
        "estado": estado,
        "pagos": pagos,
    }


@router.post("/registrar/{numero_factura}")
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
    filas, cliente = _grupo_factura(db, current_user, numero_factura, codigo_cliente)
    if not cliente:
        raise HTTPException(status_code=400, detail="La factura no tiene un cliente asignado.")

    total, pagado_previo = _totales(db, filas, cliente)
    deuda = round(total - pagado_previo, 2)

    if monto <= 0:
        raise HTTPException(status_code=400, detail="El monto debe ser mayor a 0.")
    if monto > deuda + TOLERANCIA:
        raise HTTPException(
            status_code=400,
            detail=f"El pago ({monto}) excede la deuda actual de la factura ({deuda})."
        )

    ruta_web = None
    ruta_fisica = None
    if comprobante and getattr(comprobante, "filename", None):
        from pathlib import Path
        from app.rutas_seguras import (
            EXTENSIONES_IMAGEN_PERMITIDAS,
            validar_bytes_imagen,
        )

        ext = Path(comprobante.filename).suffix.lower()
        if ext not in EXTENSIONES_IMAGEN_PERMITIDAS:
            raise HTTPException(
                status_code=415,
                detail="Formato de comprobante no permitido: sube una imagen JPG, PNG o WEBP.",
            )

        max_bytes = 15 * 1024 * 1024
        contenido = bytearray()
        while True:
            trozo = await comprobante.read(1024 * 1024)
            if not trozo:
                break
            contenido.extend(trozo)
            if len(contenido) > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail="El comprobante supera el tamaño máximo permitido (15 MB).",
                )
        datos_img = bytes(contenido)
        if not validar_bytes_imagen(datos_img, ext):
            raise HTTPException(
                status_code=415,
                detail="El archivo adjunto no es una imagen válida (JPG, PNG o WEBP).",
            )

        cliente_limpio = "".join(c for c in str(cliente.codigo_cliente) if c.isalnum() or c in " -_").strip()
        if not cliente_limpio or cliente_limpio.casefold() == "_huerfanas":
            cliente_limpio = "cliente"
        factura_limpia = "".join(c for c in str(filas[0].numero_factura) if c.isalnum() or c in " -_").strip() or "factura"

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
        monto=monto,
        metodo_pago=metodo_pago,
        referencia=referencia,
        comprobante_url=ruta_web,
    ))

    pagado_nuevo = round(pagado_previo + monto, 2)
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
        "monto_total": total,
        "monto_abonado": monto,
        "pagado_total": pagado_nuevo,
        "deuda_restante": round(max(0.0, total - pagado_nuevo), 2),
        "estado_actual": estado,
    }


@router.delete("/{pago_id}", dependencies=[Depends(requerir_permiso("eliminar"))])
def eliminar_pago(
    pago_id: int,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    """Elimina un pago del grupo y recalcula el estado de la factura completa."""
    pago = db.query(PagoFactura).filter(PagoFactura.id == pago_id).first()
    if not pago:
        raise HTTPException(status_code=404, detail="Pago no encontrado.")

    cliente = aplicar_filtro_tenant(
        db.query(Cliente).filter(Cliente.id == pago.cliente_id),
        current_user,
        join_model=Cliente
    ).first()
    if not cliente and es_usuario_tenant(current_user):
        raise HTTPException(status_code=403, detail="No tienes permiso sobre este pago.")

    cliente_id = pago.cliente_id
    numero_factura = pago.numero_factura

    db.delete(pago)
    db.flush()

    estado, total, pagado = _recalcular_estado_grupo(db, cliente_id, numero_factura)
    db.commit()

    return {
        "mensaje": "Pago eliminado correctamente.",
        "factura": numero_factura,
        "monto_total": total,
        "pagado": pagado,
        "deuda": round(max(0.0, total - pagado), 2),
        "estado_actual": estado,
    }
