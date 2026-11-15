import { createApp } from 'vue'
import { createPinia } from 'pinia'
import './assets/styles/global.css'
import App from './App.vue'
import router from './router'
import { configurarInterceptores } from './services/http'
import { useAuthStore } from './stores/auth'
import { useUiStore } from './stores/ui'

/**
 * Desactiva gestos nativos de zoom del navegador móvil sobre la interfaz general,
 * conservando intacto el gesto de pellizco dentro del visor de fotos.
 */
function configurarProteccionZoomTactil() {
  if (typeof document === 'undefined') return

  const evitarZoomSafari = (e) => {
    e.preventDefault()
  }
  document.addEventListener('gesturestart', evitarZoomSafari, { passive: false })
  document.addEventListener('gesturechange', evitarZoomSafari, { passive: false })
  document.addEventListener('gestureend', evitarZoomSafari, { passive: false })

  document.addEventListener(
    'touchmove',
    (e) => {
      if (e.touches.length <= 1) return
      if (e.target instanceof Element && e.target.closest('[data-visor-fotos-canvas]')) {
        return
      }
      if (e.cancelable) e.preventDefault()
    },
    { passive: false },
  )
}

async function iniciarAplicacion() {
  configurarProteccionZoomTactil()
  const app = createApp(App)
  const pinia = createPinia()
  app.use(pinia)

  configurarInterceptores({
    getAuth: () => useAuthStore(pinia),
    onErrorToast: (mensaje) => {
      useUiStore(pinia).agregarToast(mensaje, 'error', 'Error', 5000)
    },
  })

  const auth = useAuthStore(pinia)
  await auth.bootstrap()

  app.use(router)
  await router.isReady()
  app.mount('#app')
}

iniciarAplicacion()
