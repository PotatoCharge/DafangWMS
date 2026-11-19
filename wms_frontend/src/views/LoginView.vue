<script setup>
import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { authService } from '../services/authService'
import { extraerMensajeError } from '../composables/useToast'
import AppIcon from '../components/ui/AppIcon.vue'
import AppButton from '../components/ui/AppButton.vue'
import ThemeToggle from '../components/ui/ThemeToggle.vue'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const username = ref('')
const password = ref('')
const mostrarPassword = ref(false)
const cargando = ref(false)
const errorMensaje = ref(auth.motivoBloqueo || '')

watch(
  () => auth.motivoBloqueo,
  (motivo) => {
    if (motivo) {
      errorMensaje.value = motivo
    }
  },
)

async function iniciarSesion() {
  if (!username.value.trim() || !password.value) {
    errorMensaje.value = 'Ingresa tu usuario y contraseña.'
    return
  }

  cargando.value = true
  errorMensaje.value = ''
  auth.motivoBloqueo = ''

  try {
    const data = await authService.login(username.value.trim(), password.value)
    auth.aplicarSesion(data)

    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : ''
    if (redirect && redirect.startsWith('/') && !redirect.startsWith('//') && redirect !== '/login') {
      await router.replace(redirect)
    } else {
      await router.replace(`/${auth.primeraVista}`)
    }
  } catch (err) {
    if (err?.response?.status === 429) {
      errorMensaje.value = 'Demasiados intentos de acceso seguidos. Espera un minuto e intenta de nuevo.'
    } else {
      errorMensaje.value = extraerMensajeError(err, 'Usuario o contraseña incorrectos.')
    }
  } finally {
    cargando.value = false
  }
}
</script>

<template>
  <div class="min-h-screen bg-[var(--wms-bg)] flex items-center justify-center p-4 sm:p-6 relative overflow-hidden">
    <!-- Subtle Warm Backdrop -->
    <div class="absolute -top-36 -left-36 w-96 h-96 rounded-full bg-[#e5a95e]/10 dark:bg-[#e5a95e]/10 blur-3xl pointer-events-none" />
    <div class="absolute -bottom-36 -right-36 w-96 h-96 rounded-full bg-stone-500/10 dark:bg-stone-400/8 blur-3xl pointer-events-none" />

    <div class="relative w-full max-w-4xl grid grid-cols-1 md:grid-cols-12 rounded-3xl overflow-hidden shadow-2xl shadow-stone-900/10 dark:shadow-black/50 border border-[var(--wms-border)] bg-[var(--wms-surface)]">
      <!-- Left Corporate Panel -->
      <div class="md:col-span-5 bg-gradient-to-br from-[#1C1917] via-[#24201C] to-[#2D2620] text-[#F5F3EF] p-7 sm:p-9 flex flex-col justify-between border-b md:border-b-0 md:border-r border-[var(--wms-border)]">
        <div>
          <div class="inline-flex items-center gap-3 mb-6">
            <div class="w-11 h-11 rounded-2xl bg-[#E5A95E] text-[#1C1917] flex items-center justify-center shadow-lg shadow-black/35">
              <AppIcon name="ship" :size="23" />
            </div>
            <div>
              <p class="text-lg font-extrabold tracking-tight leading-none text-[#F5F3EF]">Dafang WMS</p>
              <p class="text-xs text-[#F1C384] font-semibold mt-1">Logística China – Venezuela</p>
            </div>
          </div>

          <h2 class="text-xl sm:text-2xl font-extrabold leading-snug tracking-tight text-[#F5F3EF]">
            Control total de carga, inventario y entregas.
          </h2>
          <p class="mt-3 text-sm text-stone-300 leading-relaxed">
            Supervisa contenedores, recepción en almacén, despachos y firmas digitales desde PC o teléfono.
          </p>
        </div>

        <div class="hidden md:grid grid-cols-2 gap-3 pt-8 mt-8 border-t border-white/10 text-xs text-stone-200">
          <div class="rounded-xl bg-white/5 p-3 border border-white/10">
            <p class="font-bold text-[#F1C384]">Recepción móvil</p>
            <p class="mt-0.5 text-stone-300">Conteo rápido de cajas</p>
          </div>
          <div class="rounded-xl bg-white/5 p-3 border border-white/10">
            <p class="font-bold text-emerald-300">Firmas en ruta</p>
            <p class="mt-0.5 text-stone-300">Captura directa de recibos</p>
          </div>
        </div>
      </div>

      <!-- Right Form -->
      <div class="md:col-span-7 p-6 sm:p-10 flex flex-col justify-center bg-[var(--wms-surface)]">
        <div class="flex items-start justify-between gap-3 mb-6">
          <div>
            <h1 class="text-2xl font-extrabold wms-text tracking-tight">Iniciar sesión</h1>
            <p class="mt-1 text-sm wms-text-muted">
              Ingresa con tus credenciales asignadas para acceder al sistema.
            </p>
          </div>
          <ThemeToggle compact />
        </div>

        <form @submit.prevent="iniciarSesion" class="space-y-4">
          <div
            v-if="errorMensaje"
            class="flex items-start gap-2.5 p-3.5 rounded-xl bg-rose-50 text-rose-700 border border-rose-200 dark:bg-rose-500/12 dark:border-rose-500/40 dark:text-rose-200 text-sm"
            role="alert"
          >
            <AppIcon name="alert" :size="18" class="shrink-0 mt-0.5 text-rose-600 dark:text-rose-400" />
            <span>{{ errorMensaje }}</span>
          </div>

          <div>
            <label for="login-username" class="wms-label">Usuario</label>
            <input
              id="login-username"
              v-model="username"
              type="text"
              autocomplete="username"
              autocapitalize="none"
              spellcheck="false"
              placeholder="Ej: admin"
              class="wms-input"
              :disabled="cargando"
            />
          </div>

          <div>
            <label for="login-password" class="wms-label">Contraseña</label>
            <div class="relative">
              <input
                id="login-password"
                v-model="password"
                :type="mostrarPassword ? 'text' : 'password'"
                autocomplete="current-password"
                placeholder="Ingresa tu contraseña"
                class="wms-input pr-11"
                :disabled="cargando"
              />
              <button
                type="button"
                @click="mostrarPassword = !mostrarPassword"
                class="absolute right-2.5 top-1/2 -translate-y-1/2 p-1.5 rounded-lg wms-text-muted hover:text-[var(--wms-text)] cursor-pointer"
                :aria-label="mostrarPassword ? 'Ocultar contraseña' : 'Ver contraseña'"
              >
                <AppIcon :name="mostrarPassword ? 'eye-off' : 'eye'" :size="18" />
              </button>
            </div>
          </div>

          <div class="pt-2">
            <AppButton
              type="submit"
              variant="primary"
              size="lg"
              block
              :loading="cargando"
            >
              {{ cargando ? 'Validando acceso...' : 'Entrar al sistema' }}
            </AppButton>
          </div>
        </form>
      </div>
    </div>
  </div>
</template>
