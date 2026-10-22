import { createApp } from 'vue'
import axios from 'axios'
import './assets/styles/global.css'
import App from './App.vue'
import router from './router'
import { pinia } from './stores'
import { useAuthStore } from './stores/auth'

// Necesario para que el navegador envíe/reciba las cookies HttpOnly.
axios.defaults.withCredentials = true

const app = createApp(App)
app.use(pinia)

const iniciar = async () => {
  // Se reconstruye la sesión antes de instalar el router para no perder deep links.
  await useAuthStore(pinia).bootstrap()
  app.use(router)
  await router.isReady()
  app.mount('#app')
}

iniciar().catch((error) => {
  console.error('No se pudo inicializar la sesión:', error)
  app.use(router)
  app.mount('#app')
})
