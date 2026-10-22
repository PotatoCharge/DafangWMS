from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.models import Cliente, Contenedor, DespachoCamion, DetalleDespacho, FacturaInventario


def nueva_sesion():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def cerrar_sesion(db):
    engine = db.get_bind()
    db.close()
    engine.dispose()


def crear_factura(db, numero, esperada=10, recibida=0):
    cliente = Cliente(codigo_cliente=f"CLI-{numero}", nombre=f"Cliente {numero}")
    contenedor = Contenedor(numero_interno=f"C-{numero}")
    db.add_all([cliente, contenedor])
    db.flush()

    factura = FacturaInventario(
        cliente_id=cliente.id,
        contenedor_id=contenedor.id,
        numero_factura=numero,
        cantidad_esperada=esperada,
        cantidad_recibida=recibida,
    )
    db.add(factura)
    db.flush()
    return factura, contenedor, cliente


def crear_despacho(db, factura, cajas, estado="En Carga"):
    despacho = DespachoCamion(
        codigo_despacho=f"D-{factura.id}-{estado}",
        estado=estado,
    )
    db.add(despacho)
    db.flush()
    db.add(DetalleDespacho(
        despacho_id=despacho.id,
        factura_id=factura.id,
        cajas_enviadas=cajas,
    ))
    db.flush()
    return despacho
