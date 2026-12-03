import { defineStore } from 'pinia'
import { VISTAS } from '../config'
import { authService } from '../services/authService'
import { crearPermisosDefault } from '../composables/permisos'

let refreshPromise = null
let bootstrapPromise = null

const esErrorFueraDeHorario = (err) =>
  String(err?.response?.headers?.['x-token-error'] || '').toLowerCase() === 'fuera_de_horario'

export const useAuthStore = defineStore('auth', {
  state: () => ({
    autenticado: false,
    listo: false,
    username: '',
    rol: '',
    codigoCliente: '',
    puedeVerFirmas: false,
    permisos: crearPermisosDefault(),
    csrfToken: '',
    motivoBloqueo: '',
    horarioRestringido: false,
    exceptuadoHorario: false,
    horarioFinTimestamp: 0,
    horarioResumen: null,
  }),

  getters: {
    esAdmin: (state) => state.rol === 'admin',
    esVisorControlado: (state) =>
      Boolean(state.autenticado && state.rol === 'visor' && !state.exceptuadoHorario),

    tienePermiso: (state) => (permiso) => {
      if (!state.autenticado) return false
      if (state.rol === 'admin') return true
      if (permiso === 'ver_firmas') {
        return Boolean(state.puedeVerFirmas || state.permisos?.ver_firmas)
      }
      return Boolean(state.permisos?.[permiso])
    },

    primeraVista() {
      for (const vista of VISTAS) {
        if (vista === 'contenedores') {
          if (this.tienePermiso('mod_contenedores') || this.tienePermiso('mod_inventario')) {
            return 'contenedores'
          }
          continue
        }
        if (this.tienePermiso(`mod_${vista}`)) {
          return vista
        }
      }
      return null
    },

    rutaInicial() {
      return this.primeraVista ? `/${this.primeraVista}` : '/sin-acceso'
    },
  },

  actions: {
    aplicarHorario(horario) {
      this.exceptuadoHorario = Boolean(horario?.exceptuado)
      if (horario && horario.restringido && Number(horario.segundos_restantes) > 0) {
        this.horarioRestringido = true
        this.horarioFinTimestamp = Date.now() + Number(horario.segundos_restantes) * 1000
        this.horarioResumen = horario
      } else {
        this.horarioRestringido = false
        this.horarioFinTimestamp = 0
        this.horarioResumen = horario || null
      }
    },

    aplicarSesion(data) {
      if (!data) return
      this.autenticado = true
      this.username = data.username || ''
      this.rol = data.rol || ''
      this.codigoCliente = data.codigo_cliente_asignado || ''
      this.puedeVerFirmas = Boolean(data.puede_ver_firmas || data.permisos?.ver_firmas)
      this.permisos = {
        ...crearPermisosDefault(),
        ...(data.permisos || {}),
      }
      if (data.csrf_token) {
        this.csrfToken = data.csrf_token
      }
      this.motivoBloqueo = ''
      this.aplicarHorario(data.horario_acceso)
      this.listo = true
    },

    setSession(data) {
      this.aplicarSesion(data)
    },

    limpiar(opciones = {}) {
      this.autenticado = false
      this.username = ''
      this.rol = ''
      this.codigoCliente = ''
      this.puedeVerFirmas = false
      this.permisos = crearPermisosDefault()
      this.csrfToken = ''
      this.horarioRestringido = false
      this.exceptuadoHorario = false
      this.horarioFinTimestamp = 0
      this.horarioResumen = null
      if (opciones && Object.prototype.hasOwnProperty.call(opciones, 'motivo')) {
        this.motivoBloqueo = String(opciones.motivo || '')
      }
      this.listo = true
    },

    async cargarSesion() {
      try {
        const data = await authService.me({ silencioso: true })
        this.aplicarSesion(data)
        return true
      } catch (err) {
        if (esErrorFueraDeHorario(err)) {
          this.limpiar({
            motivo: err?.response?.data?.detail || 'Tu horario de acceso ha finalizado.',
          })
          return false
        }
        if (err?.response?.status === 401) {
          const renovado = await this.refrescar()
          if (renovado) {
            try {
              const data = await authService.me({ silencioso: true })
              this.aplicarSesion(data)
              return true
            } catch (retryErr) {
              if (esErrorFueraDeHorario(retryErr)) {
                this.limpiar({
                  motivo: retryErr?.response?.data?.detail || 'Tu horario de acceso ha finalizado.',
                })
              } else if (retryErr?.response?.status === 401 || !this.autenticado) {
                this.limpiar({ motivo: '' })
              }
              return false
            }
          }
          if (!this.motivoBloqueo) {
            this.limpiar({ motivo: '' })
          }
          return false
        }
        if (!this.autenticado && !this.motivoBloqueo) {
          this.limpiar({ motivo: '' })
        }
        return this.autenticado
      }
    },

    async comprobarSesion() {
      try {
        const data = await authService.me({ silencioso: true })
        this.aplicarSesion(data)
        return true
      } catch (err) {
        if (esErrorFueraDeHorario(err)) {
          this.limpiar({
            motivo: err?.response?.data?.detail || 'Tu horario de acceso ha finalizado.',
          })
          return false
        }
        if (err?.response?.status === 401) {
          const renovado = await this.refrescar()
          if (renovado) {
            try {
              const data = await authService.me({ silencioso: true })
              this.aplicarSesion(data)
              return true
            } catch (retryErr) {
              if (esErrorFueraDeHorario(retryErr)) {
                this.limpiar({
                  motivo: retryErr?.response?.data?.detail || 'Tu horario de acceso ha finalizado.',
                })
                return false
              }
              throw retryErr
            }
          }
          if (this.motivoBloqueo) {
            return false
          }
          this.limpiar({ motivo: '' })
        }
        throw err
      }
    },

    async bootstrap() {
      if (this.listo) return this.autenticado
      if (bootstrapPromise) return bootstrapPromise
      bootstrapPromise = (async () => {
        try {
          return await this.cargarSesion()
        } finally {
          bootstrapPromise = null
        }
      })()
      return bootstrapPromise
    },

    async refrescar() {
      if (refreshPromise) return refreshPromise
      refreshPromise = (async () => {
        try {
          const data = await authService.refresh({ silencioso: true })
          if (data?.csrf_token) {
            this.csrfToken = data.csrf_token
          }
          if (data?.permisos) {
            this.permisos = {
              ...crearPermisosDefault(),
              ...data.permisos,
            }
            this.puedeVerFirmas = Boolean(data.permisos.ver_firmas ?? this.puedeVerFirmas)
          }
          if (data?.horario_acceso !== undefined) {
            this.aplicarHorario(data.horario_acceso)
          }
          this.autenticado = true
          this.listo = true
          return true
        } catch (err) {
          if (esErrorFueraDeHorario(err)) {
            this.limpiar({
              motivo: err?.response?.data?.detail || 'Tu horario de acceso ha finalizado.',
            })
          } else if (err?.response?.status === 401) {
            this.limpiar({ motivo: '' })
          }
          return false
        } finally {
          refreshPromise = null
        }
      })()
      return refreshPromise
    },

    async logout() {
      try {
        await authService.logout()
      } catch {
        // Limpiar estado local incluso si el token ya expiró en servidor
      } finally {
        this.limpiar({ motivo: '' })
      }
    },
  },
})
