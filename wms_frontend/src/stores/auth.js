import { defineStore } from 'pinia'
import { VISTAS } from '../config'
import { authService } from '../services/authService'
import { crearPermisosDefault } from '../composables/permisos'

let refreshPromise = null
let bootstrapPromise = null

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
  }),

  getters: {
    esAdmin: (state) => state.rol === 'admin',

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
      return 'facturas'
    },
  },

  actions: {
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
      this.listo = true
    },

    setSession(data) {
      this.aplicarSesion(data)
    },

    limpiar() {
      this.autenticado = false
      this.username = ''
      this.rol = ''
      this.codigoCliente = ''
      this.puedeVerFirmas = false
      this.permisos = crearPermisosDefault()
      this.csrfToken = ''
      this.listo = true
    },

    async cargarSesion() {
      try {
        const data = await authService.me({ silencioso: true })
        this.aplicarSesion(data)
        return true
      } catch (err) {
        if (err?.response?.status === 401) {
          const renovado = await this.refrescar()
          if (renovado) {
            try {
              const data = await authService.me({ silencioso: true })
              this.aplicarSesion(data)
              return true
            } catch (retryErr) {
              if (retryErr?.response?.status === 401 || !this.autenticado) {
                this.limpiar()
              }
              return false
            }
          }
          this.limpiar()
          return false
        }
        if (!this.autenticado) {
          this.limpiar()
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
        if (err?.response?.status === 401) {
          const renovado = await this.refrescar()
          if (renovado) {
            const data = await authService.me({ silencioso: true })
            this.aplicarSesion(data)
            return true
          }
          this.limpiar()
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
          this.autenticado = true
          this.listo = true
          return true
        } catch (err) {
          if (err?.response?.status === 401) {
            this.limpiar()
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
        this.limpiar()
      }
    },
  },
})
