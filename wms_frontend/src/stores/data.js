import { defineStore } from 'pinia'
import { facturasService } from '../services/facturasService'
import { clientesService } from '../services/clientesService'
import { contenedoresService } from '../services/contenedoresService'
import { despachosService } from '../services/despachosService'

const MAX_FACTURA_CACHE = 150

function crearEstadoGrupoContenedor() {
  return {
    items: [],
    total: 0,
    skip: 0,
    limit: 30,
    loaded: false,
    loading: false,
    q: '',
  }
}

export const useDataStore = defineStore('data', {
  state: () => ({
    facturas: [],
    facturasTotal: 0,
    facturasSkip: 0,
    facturasLimit: 40,
    facturasLoaded: false,
    facturasLoading: false,
    facturasFiltros: {
      q: '',
      estado: '',
      contenedor: '',
      cliente: '',
      agrupar: true,
    },

    clientes: [],
    clientesTotal: 0,
    clientesSkip: 0,
    clientesLimit: 50,
    clientesLoaded: false,
    clientesLoading: false,
    clientesQ: '',

    contenedores: {
      1: crearEstadoGrupoContenedor(),
      2: crearEstadoGrupoContenedor(),
      otros: crearEstadoGrupoContenedor(),
    },

    historial: [],
    historialTotal: 0,
    historialSkip: 0,
    historialLimit: 30,
    historialLoaded: false,
    historialLoading: false,
    historialQ: '',
    historialFecha: '',

    choferes: [],
    choferesLoaded: false,
    choferesLoading: false,

    opcionesFacturas: {
      contenedores: [],
      clientes: [],
      loaded: false,
    },
    opcionesContenedores: [],
    opcionesContenedoresLoaded: false,

    facturaCache: {},
    facturaCacheOrder: [],

    _seqFacturas: 0,
    _seqClientes: 0,
    _seqContenedores: { 1: 0, 2: 0, otros: 0 },
    _seqHistorial: 0,
  }),

  actions: {
    async cargarFacturas(opciones = {}) {
      const skip = opciones.skip ?? this.facturasSkip
      const limit = opciones.limit ?? this.facturasLimit
      const q = opciones.q !== undefined ? opciones.q : this.facturasFiltros.q
      const estado = opciones.estado !== undefined ? opciones.estado : this.facturasFiltros.estado
      const contenedor = opciones.contenedor !== undefined ? opciones.contenedor : this.facturasFiltros.contenedor
      const cliente = opciones.cliente !== undefined ? opciones.cliente : this.facturasFiltros.cliente
      const agrupar = opciones.agrupar !== undefined ? Boolean(opciones.agrupar) : Boolean(this.facturasFiltros.agrupar)

      this.facturasFiltros = { q, estado, contenedor, cliente, agrupar }
      this.facturasSkip = skip
      this.facturasLimit = limit
      this.facturasLoading = true
      const seq = ++this._seqFacturas

      try {
        const params = { skip, limit, agrupar }
        if (q?.trim()) params.q = q.trim()
        if (estado) params.estado = estado
        if (contenedor) params.contenedor = contenedor
        if (cliente) params.cliente = cliente

        const res = await facturasService.listar(params)
        if (seq !== this._seqFacturas) return null

        this.facturas = res?.items || []
        this.facturasTotal = res?.total ?? this.facturas.length
        this.facturasSkip = res?.skip ?? skip
        this.facturasLimit = res?.limit ?? limit
        this.facturasLoaded = true
        return res
      } finally {
        if (seq === this._seqFacturas) {
          this.facturasLoading = false
        }
      }
    },

    async cargarClientes(opciones = {}) {
      const skip = opciones.skip ?? this.clientesSkip
      const limit = opciones.limit ?? this.clientesLimit
      const q = opciones.q !== undefined ? opciones.q : this.clientesQ

      this.clientesQ = q
      this.clientesSkip = skip
      this.clientesLimit = limit
      this.clientesLoading = true
      const seq = ++this._seqClientes

      try {
        const params = { skip, limit }
        if (q?.trim()) params.q = q.trim()

        const res = await clientesService.listar(params)
        if (seq !== this._seqClientes) return null

        this.clientes = res?.items || []
        this.clientesTotal = res?.total ?? this.clientes.length
        this.clientesSkip = res?.skip ?? skip
        this.clientesLimit = res?.limit ?? limit
        this.clientesLoaded = true
        return res
      } finally {
        if (seq === this._seqClientes) {
          this.clientesLoading = false
        }
      }
    },

    async cargarContenedores(grupo = '1', opciones = {}) {
      const claveGrupo = ['1', '2', 'otros'].includes(String(grupo)) ? String(grupo) : 'otros'
      const estadoGrupo = this.contenedores[claveGrupo]
      const skip = opciones.skip ?? estadoGrupo.skip
      const limit = opciones.limit ?? estadoGrupo.limit
      const q = opciones.q !== undefined ? opciones.q : estadoGrupo.q

      estadoGrupo.q = q
      estadoGrupo.skip = skip
      estadoGrupo.limit = limit
      estadoGrupo.loading = true
      const seq = ++this._seqContenedores[claveGrupo]

      try {
        const params = { grupo: claveGrupo, skip, limit }
        if (q?.trim()) params.q = q.trim()

        const res = await contenedoresService.listar(params)
        if (seq !== this._seqContenedores[claveGrupo]) return null

        estadoGrupo.items = res?.items || []
        estadoGrupo.total = res?.total ?? estadoGrupo.items.length
        estadoGrupo.skip = res?.skip ?? skip
        estadoGrupo.limit = res?.limit ?? limit
        estadoGrupo.loaded = true
        return res
      } finally {
        if (seq === this._seqContenedores[claveGrupo]) {
          estadoGrupo.loading = false
        }
      }
    },

    async cargarHistorial(opciones = {}) {
      const skip = opciones.skip ?? this.historialSkip
      const limit = opciones.limit ?? this.historialLimit
      const q = opciones.q !== undefined ? opciones.q : this.historialQ
      const fecha = opciones.fecha !== undefined ? opciones.fecha : this.historialFecha

      this.historialQ = q
      this.historialFecha = fecha
      this.historialSkip = skip
      this.historialLimit = limit
      this.historialLoading = true
      const seq = ++this._seqHistorial

      try {
        const params = { skip, limit }
        if (q?.trim()) params.q = q.trim()
        if (fecha) params.fecha = fecha

        const res = await despachosService.listarHistorial(params)
        if (seq !== this._seqHistorial) return null

        this.historial = res?.items || []
        this.historialTotal = res?.total ?? this.historial.length
        this.historialSkip = res?.skip ?? skip
        this.historialLimit = res?.limit ?? limit
        this.historialLoaded = true
        return res
      } finally {
        if (seq === this._seqHistorial) {
          this.historialLoading = false
        }
      }
    },

    actualizarFechaHistorial(codigo, nuevaFecha) {
      if (!codigo || !nuevaFecha) return
      const item = this.historial.find(
        (d) => d.codigo === codigo || d.codigo_despacho === codigo,
      )
      if (item) {
        item.fecha = nuevaFecha
      }
    },

    async cargarChoferes(forzar = false) {
      if (this.choferesLoaded && !forzar) return this.choferes
      this.choferesLoading = true
      try {
        const data = await despachosService.listarChoferes()
        this.choferes = Array.isArray(data) ? data : []
        this.choferesLoaded = true
        return this.choferes
      } finally {
        this.choferesLoading = false
      }
    },

    async cargarDespachos(forzar = false) {
      await Promise.all([
        this.cargarChoferes(forzar),
        this.cargarHistorial(forzar ? { skip: 0 } : {}),
      ])
    },

    async cargarOpcionesFacturas(forzar = false) {
      if (this.opcionesFacturas.loaded && !forzar) return this.opcionesFacturas
      const data = await facturasService.obtenerOpciones()
      this.opcionesFacturas = {
        contenedores: data?.contenedores || [],
        clientes: data?.clientes || [],
        loaded: true,
      }
      return this.opcionesFacturas
    },

    async cargarOpcionesContenedores(forzar = false) {
      if (this.opcionesContenedoresLoaded && !forzar) return this.opcionesContenedores
      const data = await contenedoresService.obtenerOpciones()
      this.opcionesContenedores = Array.isArray(data) ? data : []
      this.opcionesContenedoresLoaded = true
      return this.opcionesContenedores
    },

    async buscarClientes(q = '', limit = 30) {
      const params = { skip: 0, limit }
      if (q?.trim()) params.q = q.trim()
      const res = await clientesService.listar(params)
      return res?.items || []
    },

    async buscarFacturasDisponibles(q = '', limit = 50, extra = {}) {
      const params = { skip: 0, limit, solo_disponibles: true, ...extra }
      if (q?.trim()) params.q = q.trim()
      const res = await facturasService.listar(params)
      return res?.items || []
    },

    async buscarFacturasParaDespacho(q = '', limit = 50) {
      const params = { skip: 0, limit, para_despacho: true }
      if (q?.trim()) params.q = q.trim()
      const res = await facturasService.listar(params)
      return res?.items || []
    },

    async obtenerFactura(id, forzar = false) {
      if (!forzar && this.facturaCache[id]) {
        return this.facturaCache[id]
      }
      const data = await facturasService.obtenerDetalle(id)
      this._guardarEnCache(id, data)
      return data
    },

    _guardarEnCache(id, data) {
      if (!id || !data) return
      this.facturaCache[id] = data
      this.facturaCacheOrder = this.facturaCacheOrder.filter((k) => k !== id)
      this.facturaCacheOrder.push(id)
      if (this.facturaCacheOrder.length > MAX_FACTURA_CACHE) {
        const oldest = this.facturaCacheOrder.shift()
        if (oldest !== undefined) {
          delete this.facturaCache[oldest]
        }
      }
    },

    invalidarFactura(id) {
      if (id === undefined || id === null) return
      delete this.facturaCache[id]
      this.facturaCacheOrder = this.facturaCacheOrder.filter((k) => k !== id)
    },

    limpiar() {
      this._seqFacturas += 1
      this._seqClientes += 1
      this._seqHistorial += 1
      this._seqContenedores['1'] = (this._seqContenedores['1'] || 0) + 1
      this._seqContenedores['2'] = (this._seqContenedores['2'] || 0) + 1
      this._seqContenedores.otros = (this._seqContenedores.otros || 0) + 1

      this.facturas = []
      this.facturasTotal = 0
      this.facturasSkip = 0
      this.facturasLoaded = false
      this.facturasLoading = false
      this.facturasFiltros = { q: '', estado: '', contenedor: '', cliente: '', agrupar: true }

      this.clientes = []
      this.clientesTotal = 0
      this.clientesSkip = 0
      this.clientesLoaded = false
      this.clientesLoading = false
      this.clientesQ = ''

      this.contenedores = {
        1: crearEstadoGrupoContenedor(),
        2: crearEstadoGrupoContenedor(),
        otros: crearEstadoGrupoContenedor(),
      }

      this.historial = []
      this.historialTotal = 0
      this.historialSkip = 0
      this.historialLoaded = false
      this.historialLoading = false
      this.historialQ = ''
      this.historialFecha = ''

      this.choferes = []
      this.choferesLoaded = false
      this.choferesLoading = false

      this.opcionesFacturas = { contenedores: [], clientes: [], loaded: false }
      this.opcionesContenedores = []
      this.opcionesContenedoresLoaded = false
      this.facturaCache = {}
      this.facturaCacheOrder = []
    },
  },
})
