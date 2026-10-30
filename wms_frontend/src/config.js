const envUrl = import.meta.env.VITE_API_URL;

// En desarrollo se usan URLs relativas para que el proxy de Vite mantenga
// frontend y API en el mismo origen (necesario para cookies SameSite=Lax).
// En build se conserva el default histórico salvo que VITE_API_URL lo cambie.
export const API_URL = envUrl ?? (import.meta.env.DEV ? '' : 'http://127.0.0.1:8000');

export const VISTAS = ['facturas', 'inventario', 'clientes', 'contenedores', 'despachos', 'legacy', 'usuarios'];
