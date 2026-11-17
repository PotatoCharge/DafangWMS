import { defineStore } from 'pinia'

const SIDEBAR_STORAGE_KEY = 'wms_sidebar_collapsed'
const THEME_STORAGE_KEY = 'wms_theme'

function leerSidebarColapsado() {
  try {
    return window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === 'true'
  } catch {
    return false
  }
}

function leerTemaInicial() {
  try {
    const val = window.localStorage.getItem(THEME_STORAGE_KEY)
    return val === 'light' ? 'light' : 'dark'
  } catch {
    return 'dark'
  }
}

function aplicarTemaDocumento(tema) {
  if (typeof document === 'undefined') return
  const normalizado = tema === 'light' ? 'light' : 'dark'
  document.documentElement.setAttribute('data-theme', normalizado)
  const metaColor = document.querySelector('meta[name="theme-color"]')
  if (metaColor) {
    metaColor.setAttribute('content', normalizado === 'light' ? '#FBFAF7' : '#171513')
  }
  const appleMeta = document.querySelector('meta[name="apple-mobile-web-app-status-bar-style"]')
  if (appleMeta) {
    appleMeta.setAttribute('content', normalizado === 'light' ? 'default' : 'black-translucent')
  }
}

const temaInicial = leerTemaInicial()
aplicarTemaDocumento(temaInicial)

export const useUiStore = defineStore('ui', {
  state: () => ({
    toasts: [],
    nextToastId: 1,
    confirmState: {
      visible: false,
      titulo: 'Confirmar acción',
      mensaje: '',
      confirmarTexto: 'Confirmar',
      cancelarTexto: 'Cancelar',
      variante: 'primary',
      resolve: null,
    },
    visor: {
      visible: false,
      src: '',
      titulo: '',
    },
    drawerMasAbierto: false,
    sidebarColapsado: leerSidebarColapsado(),
    tema: temaInicial,
    resetNavegacionKey: 0,
  }),

  actions: {
    agregarToast(mensaje, tipo = 'info', titulo = '', duracion = 4000) {
      if (!mensaje) return null
      const id = this.nextToastId++
      const toast = { id, tipo, titulo, mensaje }
      this.toasts.push(toast)
      if (this.toasts.length > 5) {
        this.toasts.shift()
      }
      if (duracion > 0) {
        window.setTimeout(() => {
          this.cerrarToast(id)
        }, duracion)
      }
      return id
    },

    cerrarToast(id) {
      this.toasts = this.toasts.filter((t) => t.id !== id)
    },

    pedirConfirmacion(opciones = {}) {
      if (typeof opciones === 'string') {
        opciones = { mensaje: opciones }
      }

      if (this.confirmState.visible && typeof this.confirmState.resolve === 'function') {
        this.confirmState.resolve(false)
      }

      return new Promise((resolve) => {
        this.confirmState = {
          visible: true,
          titulo: opciones.titulo || 'Confirmar acción',
          mensaje: opciones.mensaje || '¿Deseas continuar con esta operación?',
          confirmarTexto: opciones.confirmarTexto || 'Confirmar',
          cancelarTexto: opciones.cancelarTexto || 'Cancelar',
          variante: opciones.variante || 'primary',
          resolve,
        }
      })
    },

    resolverConfirmacion(resultado) {
      const resolver = this.confirmState.resolve
      this.confirmState = {
        visible: false,
        titulo: 'Confirmar acción',
        mensaje: '',
        confirmarTexto: 'Confirmar',
        cancelarTexto: 'Cancelar',
        variante: 'primary',
        resolve: null,
      }
      if (typeof resolver === 'function') {
        resolver(Boolean(resultado))
      }
    },

    abrirVisor(url, titulo = '') {
      if (!url) return
      this.visor = {
        visible: true,
        src: url,
        titulo: titulo || '',
      }
    },

    cerrarVisor() {
      this.visor.visible = false
    },

    abrirDrawerMas() {
      this.drawerMasAbierto = true
    },

    cerrarDrawerMas() {
      this.drawerMasAbierto = false
    },

    toggleDrawerMas() {
      this.drawerMasAbierto = !this.drawerMasAbierto
    },

    toggleSidebar() {
      this.sidebarColapsado = !this.sidebarColapsado
      try {
        window.localStorage.setItem(SIDEBAR_STORAGE_KEY, String(this.sidebarColapsado))
      } catch {
        // Ignorar errores de almacenamiento en navegación privada estricta
      }
    },

    setTema(nuevoTema) {
      const normalizado = nuevoTema === 'light' ? 'light' : 'dark'
      this.tema = normalizado
      aplicarTemaDocumento(normalizado)
      try {
        window.localStorage.setItem(THEME_STORAGE_KEY, normalizado)
      } catch {
        // Ignorar errores de almacenamiento en navegación privada estricta
      }
    },

    toggleTema() {
      this.setTema(this.tema === 'light' ? 'dark' : 'light')
    },

    notificarResetNavegacion() {
      this.resetNavegacionKey += 1
    },
  },
})
