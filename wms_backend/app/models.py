from sqlalchemy import Column, Integer, String, Float, ForeignKey, DateTime, Text, Boolean, UniqueConstraint, Index
from sqlalchemy.sql import func, false
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
from app.database import Base


def utcnow():
    """UTC naive para columnas DateTime sin zona horaria (reemplaza datetime.utcnow)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Cliente(Base):
    __tablename__ = "clientes"
    id = Column(Integer, primary_key=True, index=True)
    codigo_cliente = Column(String, unique=True, index=True, nullable=False)
    nombre = Column(String, nullable=False)
    telefono = Column(String, nullable=True) 
    direccion = Column(Text, nullable=True)
    fecha_registro = Column(DateTime, default=utcnow)
    facturas = relationship("FacturaInventario", back_populates="cliente")

class Contenedor(Base):
    __tablename__ = "contenedores"
    id = Column(Integer, primary_key=True, index=True)
    numero_interno = Column(String, unique=True, index=True, nullable=False) 
    serial = Column(String, nullable=True) 
    estado = Column(String, default="En Tránsito")
    fecha_carga_sistema = Column(DateTime, default=utcnow)
    fecha_llegada_fisica = Column(DateTime, nullable=True)

    # ✅ LAS TRES RELACIONES QUE FALTABAN
    facturas = relationship("FacturaInventario", back_populates="contenedor")
    paquetes = relationship("PaqueteImportado", back_populates="contenedor", cascade="all, delete-orphan")
    fotos_huerfanas = relationship("FotoComprobanteHuerfana", back_populates="contenedor")

class FacturaInventario(Base):
    __tablename__ = "facturas_inventario"
    __table_args__ = (
        UniqueConstraint("numero_factura", "contenedor_id", name="uq_factura_contenedor"),
        # Sin constraint en import_hash: el hash es por archivo Excel y un mismo
        # archivo puede generar varias facturas en el mismo contenedor.
    )
    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("clientes.id"))
    contenedor_id = Column(Integer, ForeignKey("contenedores.id"))
    
    numero_factura = Column(String, index=True, nullable=False)
    monto_mercancia = Column(Float, nullable=True)
    cbm_total = Column(Float, nullable=True)
    
    cantidad_esperada = Column(Integer, nullable=False, default=0)
    cantidad_recibida = Column(Integer, nullable=False, default=0)
    cantidad_despachada = Column(Integer, nullable=False, default=0)
    estado_llegada = Column(String, default="En Tránsito")
    estado_despacho = Column(String, default="Pendiente")
    notas_faltante = Column(Text, nullable=True)
    foto_factura_url = Column(String, nullable=True) 
    foto_guia_firmada_url = Column(String, nullable=True)
    estado_pago = Column(String, default="Pendiente") 

    # Se conserva por compatibilidad con excel_processor; el ZIP lo registra en paquetes_importados
    import_hash = Column(String(64), index=True, nullable=True)
    
    cliente = relationship("Cliente", back_populates="facturas")
    fotos_huerfanas = relationship(
        "FotoComprobanteHuerfana",
        foreign_keys="FotoComprobanteHuerfana.factura_asignada_id",
        back_populates="factura"
    )
    contenedor = relationship("Contenedor", back_populates="facturas")
    detalles_despacho = relationship("DetalleDespacho", back_populates="factura")
    items = relationship("ItemFactura", back_populates="factura", cascade="all, delete-orphan")
    pagos = relationship("Pago", back_populates="factura", cascade="all, delete-orphan")

class Pago(Base):
    """Legacy: pago atado a una fila de factura (un contenedor). Se conserva por
    compatibilidad; los pagos nuevos se registran en PagoFactura."""
    __tablename__ = "pagos"
    id = Column(Integer, primary_key=True, index=True)
    factura_id = Column(Integer, ForeignKey("facturas_inventario.id"))
    monto = Column(Float, nullable=False)
    fecha = Column(DateTime, default=utcnow)
    metodo_pago = Column(String, nullable=False) 
    referencia = Column(String, nullable=True)
    comprobante_url = Column(String, nullable=True)
    factura = relationship("FacturaInventario", back_populates="pagos")


class PagoFactura(Base):
    """Pago a nivel de factura comercial (cliente + número). Una factura puede
    estar dividida en varias filas, una por contenedor, y se cobra una sola vez."""
    __tablename__ = "pagos_factura"
    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("clientes.id"), nullable=False, index=True)
    numero_factura = Column(String, nullable=False, index=True)
    monto = Column(Float, nullable=False)
    fecha = Column(DateTime, default=utcnow)
    metodo_pago = Column(String, nullable=False)
    referencia = Column(String, nullable=True)
    comprobante_url = Column(String, nullable=True)

    cliente = relationship("Cliente")

    __table_args__ = (
        Index("ix_pagos_factura_grupo", "cliente_id", "numero_factura"),
    )

class ItemFactura(Base):
    __tablename__ = "items_factura"
    id = Column(Integer, primary_key=True, index=True)
    factura_id = Column(Integer, ForeignKey("facturas_inventario.id"))
    descripcion_original = Column(String)
    descripcion_traducida = Column(String)
    cantidad = Column(Integer, default=1)
    cantidad_recibida = Column(Integer, default=0)
    medidas_caja = Column(String, nullable=True)
    cbm_caja = Column(Float, default=0.0)
    peso_unitario = Column(Float, default=0.0)
    peso_total = Column(Float, default=0.0)
    foto_articulo_url = Column(String, nullable=True)
    factura = relationship("FacturaInventario", back_populates="items")

class Chofer(Base):
    __tablename__ = "choferes"
    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String, nullable=False)
    cedula_placa = Column(String, nullable=True)
    despachos = relationship("DespachoCamion", back_populates="chofer")

class DespachoCamion(Base):
    __tablename__ = "despachos_camion"
    id = Column(Integer, primary_key=True, index=True)
    codigo_despacho = Column(String, unique=True, index=True, nullable=False)
    estado = Column(String, default="En Carga")
    fecha = Column(DateTime, default=utcnow)
    hora = Column(String, nullable=True)
    ruta = Column(String, nullable=True)
    retiro_cliente = Column(Boolean, default=False)
    chofer_id = Column(Integer, ForeignKey("choferes.id"), nullable=True)
    chofer = relationship("Chofer", back_populates="despachos")
    detalles = relationship("DetalleDespacho", back_populates="despacho")

class DetalleDespacho(Base):
    __tablename__ = "detalles_despacho"
    id = Column(Integer, primary_key=True, index=True)
    despacho_id = Column(Integer, ForeignKey("despachos_camion.id"))
    factura_id = Column(Integer, ForeignKey("facturas_inventario.id"))
    cajas_enviadas = Column(Integer, nullable=False)
    foto_firma_url = Column(String, nullable=True) 
    despacho = relationship("DespachoCamion", back_populates="detalles")
    factura = relationship("FacturaInventario", back_populates="detalles_despacho")

class FotoComprobanteHuerfana(Base):
    __tablename__ = "fotos_comprobante_huerfanas"
    id = Column(Integer, primary_key=True, index=True)
    contenedor_id = Column(Integer, ForeignKey("contenedores.id"), index=True, nullable=False)
    ruta_foto = Column(String, nullable=False)
    numero_ocr = Column(String, nullable=True)
    fila_excel = Column(Integer, nullable=True)
    factura_asignada_id = Column(Integer, ForeignKey("facturas_inventario.id"), nullable=True, index=True)
    fecha_registro = Column(DateTime, default=utcnow)

    contenedor = relationship("Contenedor", back_populates="fotos_huerfanas")
    factura = relationship("FacturaInventario", foreign_keys=[factura_asignada_id], back_populates="fotos_huerfanas")

class Usuario(Base):
    __tablename__ = "usuarios"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    rol = Column(String, default="visor")
    codigo_cliente_asignado = Column(String, nullable=True, index=True)
    puede_ver_firmas = Column(Boolean, default=False)
    permisos = Column(Text, nullable=True, default="{}")
    activo = Column(Boolean, default=True)
    exceptuar_horario = Column(Boolean, default=False, nullable=False, server_default=false())


class ConfiguracionHorarioVisores(Base):
    """Configuración global del horario de acceso permitido para usuarios con rol visor."""
    __tablename__ = "configuracion_horario_visores"
    id = Column(Integer, primary_key=True, default=1)
    habilitado = Column(Boolean, default=False, nullable=False, server_default=false())
    bloqueo_total = Column(Boolean, default=False, nullable=False, server_default=false())
    hora_inicio = Column(String(5), default="08:00", nullable=False, server_default="08:00")
    hora_fin = Column(String(5), default="18:00", nullable=False, server_default="18:00")
    dias_semana = Column(String, default="[0, 1, 2, 3, 4]", nullable=False, server_default="[0, 1, 2, 3, 4]")
    actualizado_en = Column(DateTime, default=utcnow, onupdate=utcnow)

class PaqueteImportado(Base):
    __tablename__ = "paquetes_importados"

    id = Column(Integer, primary_key=True, index=True)
    import_hash = Column(String, nullable=False, index=True)
    contenedor_id = Column(Integer, ForeignKey("contenedores.id", ondelete="CASCADE"), nullable=False)
    fecha_importacion = Column(DateTime, default=utcnow)

    contenedor = relationship("Contenedor", back_populates="paquetes")

    # Un mismo hash puede reutilizarse en otro contenedor distinto (raro pero posible),
    # así que hacemos la unicidad por la pareja hash+contenedor
    __table_args__ = (
        UniqueConstraint("import_hash", "contenedor_id", name="uq_paquete_hash_contenedor"),
    )

class LegacyCliente(Base):
    """Tabla histórica migrada desde gestor_despachos.db (clientes)."""
    __tablename__ = "legacy_clientes"
    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String, unique=True, index=True, nullable=False)
    creado_en = Column(String, nullable=True, default="")
    facturas = relationship("LegacyFactura", back_populates="cliente", cascade="all, delete-orphan")


class LegacyFactura(Base):
    """Tabla histórica migrada desde gestor_despachos.db (facturas)."""
    __tablename__ = "legacy_facturas"
    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("legacy_clientes.id", ondelete="CASCADE"), nullable=False, index=True)
    numero_factura = Column(String, index=True, nullable=False)
    monto_total = Column(Float, nullable=True)
    container = Column(Integer, nullable=True, index=True)
    hora_registro = Column(String, nullable=True, default="")
    creado_en = Column(String, nullable=True, default="")
    foto_firma_url = Column(String, nullable=True)

    cliente = relationship("LegacyCliente", back_populates="facturas")
    despachos = relationship("LegacyDespacho", back_populates="factura", cascade="all, delete-orphan", order_by="LegacyDespacho.id.asc()")


class LegacyDespacho(Base):
    """Tabla histórica migrada desde gestor_despachos.db (despachos)."""
    __tablename__ = "legacy_despachos"
    id = Column(Integer, primary_key=True, index=True)
    factura_id = Column(Integer, ForeignKey("legacy_facturas.id", ondelete="CASCADE"), nullable=False, index=True)
    fecha_despacho = Column(String, nullable=True, default="")
    cantidad = Column(Integer, nullable=True, default=0)
    container = Column(Integer, nullable=True)
    creado_en = Column(String, nullable=True, default="")
    foto_firma_url = Column(String, nullable=True)

    factura = relationship("LegacyFactura", back_populates="despachos")
