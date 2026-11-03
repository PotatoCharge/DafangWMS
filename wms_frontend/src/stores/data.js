import { defineStore } from 'pinia';
import axios from 'axios';
import { API_URL } from '../config';

const POR_PAGINA = 20;

const fechaHoyISO = () => {
  const hoy = new Date();
  return `${hoy.getFullYear()}-${String(hoy.getMonth() + 1).padStart(2, '0')}-${String(hoy.getDate()).padStart(2, '0')}`;
};

const respuestaPaginada = (data, limite) => {
  if (Array.isArray(data)) {
    return { items: data, total: data.length, skip: 0, limit: data.length || limite };
  }
  return {
    items: data.items || [],
    total: Number(data.total) || 0,
    skip: Number(data.skip) || 0,
    limit: Number(data.limit) || limite
  };
};

const paramsBusqueda = (filtros) => ({
  q: filtros.q || undefined,
  estado: filtros.estado || undefined,
  contenedor: filtros.contenedor || undefined
});

export const useDataStore = defineStore('data', {
  state: () => ({
    facturas: [],
    facturasTotal: 0,
    facturasPagina: 1,
    facturasPorPagina: POR_PAGINA,
    facturasFiltros: { q: '', estado: '', contenedor: '' },
    facturasOpciones: [],
    cargandoFacturas: false,
    facturasCargadas: false,
    facturasSeq: 0,

    clientes: [],
    clientesTotal: 0,
    clientesPagina: 1,
    clientesPorPagina: POR_PAGINA,
    clientesFiltros: { q: '' },
    cargandoClientes: false,
    clientesCargadas: false,
    clientesSeq: 0,

    contenedores: [],
    contenedoresTotal: 0,
    contenedoresPagina: 1,
    contenedoresPorPagina: POR_PAGINA,
    contenedoresFiltros: { q: '' },
    contenedoresOpciones: [],
    cargandoContenedores: false,
    contenedoresCargados: false,
    contenedoresSeq: 0,

    historial: [],
    historialTotal: 0,
    historialPagina: 1,
    historialPorPagina: POR_PAGINA,
    historialFiltros: { q: '', fecha: fechaHoyISO() },
    cargandoHistorial: false,
    historialCargado: false,
    historialSeq: 0,

    choferes: [],
    facturaCache: {}
  }),

  actions: {
    async cargarFacturas({ page, limit, q, estado, contenedor } = {}) {
      const pagina = page ?? this.facturasPagina;
      const tamano = limit ?? this.facturasPorPagina;
      const filtros = {
        q: q ?? this.facturasFiltros.q,
        estado: estado ?? this.facturasFiltros.estado,
        contenedor: contenedor ?? this.facturasFiltros.contenedor
      };
      const seq = ++this.facturasSeq;
      this.cargandoFacturas = true;
      try {
        const { data } = await axios.get(`${API_URL}/api/inventario/facturas`, {
          params: {
            skip: (pagina - 1) * tamano,
            limit: tamano,
            ...paramsBusqueda(filtros)
          }
        });
        if (seq !== this.facturasSeq) return null;

        const { items, total, limit: limite } = respuestaPaginada(data, tamano);
        this.facturas = items;
        this.facturasTotal = total;
        this.facturasPagina = pagina;
        this.facturasPorPagina = limite;
        this.facturasFiltros = filtros;
        this.facturasCargadas = true;
        items.forEach((factura) => { this.facturaCache[factura.id] = factura; });

        if (items.length === 0 && total > 0 && pagina > 1) {
          return await this.cargarFacturas({ page: pagina - 1, limit: tamano, ...filtros });
        }
        return items;
      } catch (error) {
        if (seq === this.facturasSeq) {
          this.facturas = [];
          this.facturasTotal = 0;
          this.facturasCargadas = false;
        }
        throw error;
      } finally {
        if (seq === this.facturasSeq) this.cargandoFacturas = false;
      }
    },

    async cargarClientes({ page, limit, q } = {}) {
      const pagina = page ?? this.clientesPagina;
      const tamano = limit ?? this.clientesPorPagina;
      const filtros = { q: q ?? this.clientesFiltros.q };
      const seq = ++this.clientesSeq;
      this.cargandoClientes = true;
      try {
        const { data } = await axios.get(`${API_URL}/api/inventario/clientes`, {
          params: { skip: (pagina - 1) * tamano, limit: tamano, q: filtros.q || undefined }
        });
        if (seq !== this.clientesSeq) return null;

        const { items, total, limit: limite } = respuestaPaginada(data, tamano);
        this.clientes = items;
        this.clientesTotal = total;
        this.clientesPagina = pagina;
        this.clientesPorPagina = limite;
        this.clientesFiltros = filtros;
        this.clientesCargadas = true;

        if (items.length === 0 && total > 0 && pagina > 1) {
          return await this.cargarClientes({ page: pagina - 1, limit: tamano, ...filtros });
        }
        return items;
      } catch (error) {
        if (seq === this.clientesSeq) {
          this.clientes = [];
          this.clientesTotal = 0;
          this.clientesCargadas = false;
        }
        throw error;
      } finally {
        if (seq === this.clientesSeq) this.cargandoClientes = false;
      }
    },

    async cargarContenedores({ page, limit, q } = {}) {
      const pagina = page ?? this.contenedoresPagina;
      const tamano = limit ?? this.contenedoresPorPagina;
      const filtros = { q: q ?? this.contenedoresFiltros.q };
      const seq = ++this.contenedoresSeq;
      this.cargandoContenedores = true;
      try {
        const { data } = await axios.get(`${API_URL}/api/inventario/contenedores`, {
          params: { skip: (pagina - 1) * tamano, limit: tamano, q: filtros.q || undefined }
        });
        if (seq !== this.contenedoresSeq) return null;

        const { items, total, limit: limite } = respuestaPaginada(data, tamano);
        this.contenedores = items;
        this.contenedoresTotal = total;
        this.contenedoresPagina = pagina;
        this.contenedoresPorPagina = limite;
        this.contenedoresFiltros = filtros;
        this.contenedoresCargados = true;

        if (items.length === 0 && total > 0 && pagina > 1) {
          return await this.cargarContenedores({ page: pagina - 1, limit: tamano, ...filtros });
        }
        return items;
      } catch (error) {
        if (seq === this.contenedoresSeq) {
          this.contenedores = [];
          this.contenedoresTotal = 0;
          this.contenedoresCargados = false;
        }
        throw error;
      } finally {
        if (seq === this.contenedoresSeq) this.cargandoContenedores = false;
      }
    },

    actualizarFechaHistorial(fecha) {
      this.historialFiltros = { ...this.historialFiltros, fecha };
    },

    async cargarHistorial({ page, limit, q, fecha } = {}) {
      const pagina = page ?? this.historialPagina;
      const tamano = limit ?? this.historialPorPagina;
      const filtros = {
        q: q ?? this.historialFiltros.q,
        fecha: fecha ?? this.historialFiltros.fecha
      };
      const seq = ++this.historialSeq;
      // Sincroniza los filtros antes de la petición: si otro consumidor
      // recarga el historial sin parámetros mientras esta carga está en
      // vuelo, debe usar el filtro nuevo y no el anterior.
      this.historialFiltros = filtros;
      this.cargandoHistorial = true;
      try {
        const { data } = await axios.get(`${API_URL}/api/despachos/historial`, {
          params: {
            skip: (pagina - 1) * tamano,
            limit: tamano,
            q: filtros.q || undefined,
            fecha: filtros.fecha || undefined
          }
        });
        if (seq !== this.historialSeq) return null;

        const { items, total, limit: limite } = respuestaPaginada(data, tamano);
        this.historial = items;
        this.historialTotal = total;
        this.historialPagina = pagina;
        this.historialPorPagina = limite;
        this.historialCargado = true;

        if (items.length === 0 && total > 0 && pagina > 1) {
          return await this.cargarHistorial({ page: pagina - 1, limit: tamano, ...filtros });
        }
        return items;
      } catch (error) {
        if (seq === this.historialSeq) {
          this.historial = [];
          this.historialTotal = 0;
          this.historialCargado = false;
        }
        throw error;
      } finally {
        if (seq === this.historialSeq) this.cargandoHistorial = false;
      }
    },

    async cargarChoferes() {
      const { data } = await axios.get(`${API_URL}/api/despachos/choferes`);
      this.choferes = data;
      return data;
    },

    async cargarDespachos(params = {}) {
      const [choferes, historial] = await Promise.all([
        this.cargarChoferes(),
        this.cargarHistorial(params)
      ]);
      return { choferes, historial };
    },

    async cargarOpcionesFacturas() {
      const { data } = await axios.get(`${API_URL}/api/inventario/facturas/opciones`);
      this.facturasOpciones = data.contenedores || [];
      return this.facturasOpciones;
    },

    async cargarOpcionesContenedores() {
      const { data } = await axios.get(`${API_URL}/api/inventario/contenedores/opciones`);
      this.contenedoresOpciones = data;
      return data;
    },

    async buscarClientes(q, limit = 10) {
      const { data } = await axios.get(`${API_URL}/api/inventario/clientes`, {
        params: { q: (q || '').trim() || undefined, skip: 0, limit }
      });
      const { items } = respuestaPaginada(data, limit);
      return items;
    },

    async buscarFacturasDisponibles(q, limit = 20) {
      const { data } = await axios.get(`${API_URL}/api/inventario/facturas`, {
        params: { q: (q || '').trim() || undefined, skip: 0, limit, solo_disponibles: true }
      });
      const { items } = respuestaPaginada(data, limit);
      return items;
    },

    async obtenerFactura(id, { forzar = false } = {}) {
      if (!forzar && this.facturaCache[id]) return this.facturaCache[id];
      const { data } = await axios.get(`${API_URL}/api/inventario/factura/${id}`);
      this.facturaCache[id] = data;
      return data;
    },

    invalidarFactura(id) {
      delete this.facturaCache[id];
    },

    limpiar() {
      this.$reset();
    }
  }
});
