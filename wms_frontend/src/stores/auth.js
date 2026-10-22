import { defineStore } from 'pinia';
import axios from 'axios';
import { API_URL, VISTAS } from '../config';

const LEGACY_KEYS = [
  'wms_token',
  'wms_refresh_token',
  'wms_rol',
  'wms_user',
  'wms_codigo_cliente',
  'wms_permisos'
];

const limpiarLegacy = () => {
  LEGACY_KEYS.forEach((key) => localStorage.removeItem(key));
};

export const useAuthStore = defineStore('auth', {
  state: () => ({
    autenticado: false,
    listo: false,
    username: '',
    rol: '',
    codigoCliente: '',
    permisos: {},
    csrfToken: ''
  }),

  getters: {
    esAdmin: (state) => state.rol === 'admin',
    tienePermiso: (state) => (clave) => state.rol === 'admin' || Boolean(state.permisos?.[clave]),
    primeraVista: (state) => VISTAS.find(vista => state.rol === 'admin' || state.permisos?.[`mod_${vista}`]) || 'facturas'
  },

  actions: {
    aplicarSesion(data) {
      this.username = data.username || '';
      this.rol = data.rol || '';
      this.codigoCliente = data.codigo_cliente_asignado || '';
      this.permisos = data.permisos || {};
      this.csrfToken = data.csrf_token || this.csrfToken || '';
      this.autenticado = true;
      this.listo = true;
      limpiarLegacy();
    },

    limpiar() {
      this.autenticado = false;
      this.username = '';
      this.rol = '';
      this.codigoCliente = '';
      this.permisos = {};
      this.csrfToken = '';
    },

    setSession(data) {
      this.aplicarSesion(data);
    },

    async cargarSesion() {
      const { data } = await axios.get(`${API_URL}/api/auth/me`, { timeout: 10000 });
      this.aplicarSesion(data);
      return data;
    },

    async refrescar() {
      await axios.post(`${API_URL}/api/auth/refresh`, null, { timeout: 10000 });
      return this.cargarSesion();
    },

    async bootstrap() {
      try {
        await this.cargarSesion();
      } catch (error) {
        if (error.response?.status === 401) {
          try {
            await this.refrescar();
          } catch {
            this.limpiar();
          }
        } else {
          this.limpiar();
        }
      } finally {
        this.listo = true;
        limpiarLegacy();
      }
    },

    async logout() {
      try {
        await axios.post(`${API_URL}/api/auth/logout`, null, {
          headers: this.csrfToken ? { 'X-CSRF-Token': this.csrfToken } : {}
        });
      } catch {
        // Aunque falle la red, la sesión local se limpia.
      }
      this.limpiar();
      localStorage.removeItem('wms_vista');
      limpiarLegacy();
    }
  }
});
