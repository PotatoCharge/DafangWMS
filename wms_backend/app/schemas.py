from datetime import datetime
from pydantic import BaseModel
from typing import Optional, List

class UploadResponse(BaseModel):
    mensaje: str
    n_interno_contenedor: str
    contenedor: str
    facturas_procesadas: int
    clientes_creados: int
    articulos_procesados: int
    errores: Optional[List[str]] = []

class FacturaBase(BaseModel):
    numero_factura: str
    cantidad_esperada: int
    monto_mercancia: Optional[float] = None
    estado_llegada: str

    class Config:
        from_attributes = True

class RecepcionFactura(BaseModel):
    cantidad_recibida: int
    notas_faltante: Optional[str] = None

# --- NUEVO: Esquema para mostrar cada caja/artículo ---

class ItemFacturaResponse(BaseModel):
    id: int
    descripcion_original: Optional[str] = None
    descripcion_traducida: Optional[str] = None
    cantidad: int
    foto_articulo_url: Optional[str] = None

    class Config:
        from_attributes = True

# --- NUEVO: Esquema para mostrar los datos del contenedor ---
class ContenedorBase(BaseModel):
    numero_interno: str
    serial: Optional[str] = None

    class Config:
        from_attributes = True

# --- MODIFICADO: Agregamos el contenedor a la respuesta ---
class FacturaResponse(FacturaBase):
    id: int
    cantidad_recibida: int
    cantidad_despachada: int = 0
    notas_faltante: Optional[str] = None
    foto_guia_firmada_url: Optional[str] = None
    
    # Pydantic buscará automáticamente la relación "contenedor" en SQLAlchemy
    contenedor: Optional[ContenedorBase] = None 
    items: List[ItemFacturaResponse] = [] 

# --- SCHEMAS PARA DESPACHOS Y CHOFERES ---
class ChoferBase(BaseModel):
    nombre: str
    cedula_placa: Optional[str] = None

class ChoferResponse(ChoferBase):
    id: int
    class Config:
        from_attributes = True

class DespachoCreate(BaseModel):
    chofer_id: Optional[int] = None
    ruta: Optional[str] = None
    retiro_cliente: bool = False

class DetalleDespachoCreate(BaseModel):
    factura_id: Optional[int] = None
    numero_factura: str
    contenedor_interno: str # <-- REGLA ESTRICTA: Especificar de qué contenedor sale
    cajas_a_enviar: int

class DespachoCargaRequest(BaseModel):
    detalles: List[DetalleDespachoCreate]

class DespachoResponse(BaseModel):
    codigo_despacho: str
    fecha: datetime
    ruta: Optional[str]
    retiro_cliente: bool
    chofer: Optional[ChoferResponse] = None

    class Config:
        from_attributes = True