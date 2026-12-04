const envUrl = import.meta.env.VITE_API_URL;

// Por defecto se usan URLs relativas ('') para que funcionen tanto detrás del
// proxy de Vite en desarrollo como tras Caddy en producción.
export const API_URL = envUrl ?? '';

export const VISTAS = [
  'facturas',
  'faltantes',
  'contenedores',
  'clientes',
  'despachos',
  'legacy',
  'usuarios'
];

export const ESTADOS_FACTURA = [
  'En Tránsito',
  'Por Confirmar',
  'Llegada Parcial',
  'No Recibido',
  'Recibida',
  'En Carga',
  'Despacho Parcial',
  'Entregado'
];
