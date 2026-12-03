import axios from 'axios'
import { API_URL } from '../config'

axios.defaults.withCredentials = true

export const api = axios.create({
  baseURL: API_URL || undefined,
  withCredentials: true,
})

const METODOS_MUTACION = new Set(['post', 'put', 'patch', 'delete'])

let interceptoresInstalados = false

function aplicarInterceptoresAInstancia(instancia, { getAuth, onErrorToast }) {
  instancia.interceptors.request.use((config) => {
    const auth = getAuth?.()
    const metodo = (config.method || 'get').toLowerCase()
    if (auth?.csrfToken && METODOS_MUTACION.has(metodo)) {
      config.headers = config.headers || {}
      if (!config.headers['X-CSRF-Token']) {
        config.headers['X-CSRF-Token'] = auth.csrfToken
      }
    }
    return config
  })

  instancia.interceptors.response.use(
    (response) => response,
    async (error) => {
      const config = error?.config || {}
      const status = error?.response?.status
      const url = String(config.url || '')
      const auth = getAuth?.()

      const esEndpointAuth =
        url.includes('/api/auth/refresh') ||
        url.includes('/api/auth/login') ||
        url.includes('/api/auth/me') ||
        url.includes('/api/auth/logout') ||
        url.includes('/api/auth/visor-firmas')

      if (status === 401 && !config._retry && !esEndpointAuth && auth?.autenticado) {
        config._retry = true
        const renovado = await auth.refrescar()
        if (renovado) {
          if (auth.csrfToken && METODOS_MUTACION.has((config.method || '').toLowerCase())) {
            config.headers = config.headers || {}
            config.headers['X-CSRF-Token'] = auth.csrfToken
          }
          return instancia.request(config)
        }
        if (auth.motivoBloqueo) {
          if (!config.silencioso && !error?._toastMostrado) {
            error._toastMostrado = true
            onErrorToast?.(auth.motivoBloqueo)
          }
          return Promise.reject(error)
        }
      }

      const detail = String(error?.response?.data?.detail || '')
      const tokenError = String(error?.response?.headers?.['x-token-error'] || '').toLowerCase()
      if (status === 403 && tokenError === 'fuera_de_horario' && !url.includes('/api/auth/login')) {
        const motivo = detail || 'Tu horario de acceso ha finalizado.'
        auth?.limpiar({ motivo })
        if (!config.silencioso && !error?._toastMostrado) {
          error._toastMostrado = true
          onErrorToast?.(motivo)
        }
        return Promise.reject(error)
      }

      if (
        status === 403 &&
        detail.toLowerCase().includes('csrf') &&
        !config._csrfRetry &&
        !url.includes('/api/auth/refresh') &&
        auth
      ) {
        config._csrfRetry = true
        const renovadoCsrf = await auth.refrescar()
        if (!renovadoCsrf) {
          await auth.cargarSesion()
        }
        if (auth.csrfToken) {
          config.headers = config.headers || {}
          config.headers['X-CSRF-Token'] = auth.csrfToken
          return instancia.request(config)
        }
      }

      const esArchivo = url.includes('/archivos/')
      if (!config.silencioso && !error?._toastMostrado && !esArchivo) {
        if (!error?.response) {
          error._toastMostrado = true
          onErrorToast?.('Sin conexión con el servidor. Verifica tu red e intenta de nuevo.')
        } else if (status >= 500) {
          error._toastMostrado = true
          onErrorToast?.(detail || 'Error interno del servidor. Intenta de nuevo en unos segundos.')
        } else if (status === 403 && !esEndpointAuth && !detail.toLowerCase().includes('csrf')) {
          error._toastMostrado = true
          onErrorToast?.(detail || 'No tienes permiso para realizar esta acción.')
        }
      }

      return Promise.reject(error)
    },
  )
}

export function configurarInterceptores({ getAuth, onErrorToast }) {
  if (interceptoresInstalados) return
  interceptoresInstalados = true
  aplicarInterceptoresAInstancia(api, { getAuth, onErrorToast })
  aplicarInterceptoresAInstancia(axios, { getAuth, onErrorToast })
}
