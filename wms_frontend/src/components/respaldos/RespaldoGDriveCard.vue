<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { respaldosService } from '../../services/respaldosService'
import { useToast } from '../../composables/useToast'
import { useConfirm } from '../../composables/useConfirm'
import { formatearBytes } from '../../utils/respaldos'
import AppButton from '../ui/AppButton.vue'
import AppIcon from '../ui/AppIcon.vue'
import StatusBadge from '../ui/StatusBadge.vue'

const props = defineProps({
  config: { type: Object, default: null },
  cuota: { type: Object, default: null },
  redirectUri: { type: String, default: '' },
})

const emit = defineEmits(['config-actualizada', 'cuota-actualizada'])

const { toastSuccess, toastWarning, toastCatch } = useToast()
const { confirm } = useConfirm()

const form = ref({
  client_id: '',
  client_secret: '',
  gdrive_folder_name: 'DafangWMS_Backups',
})

const mostrarSecreto = ref(false)
const mostrarGuia = ref(false)
const guardando = ref(false)
const conectando = ref(false)
const probando = ref(false)
const desconectando = ref(false)
const fileInputRef = ref(null)

function sincronizar(cfg) {
  if (!cfg) return
  form.value.client_id = cfg.gdrive_client_id || ''
  form.value.client_secret = ''
  form.value.gdrive_folder_name = cfg.gdrive_folder_name || 'DafangWMS_Backups'
}

watch(
  () => props.config,
  (val) => {
    if (val) sincronizar(val)
  },
  { immediate: true },
)

const conectado = computed(() => Boolean(props.config?.gdrive_conectado))
const tieneCredenciales = computed(
  () => Boolean(props.config?.gdrive_client_id && props.config?.tiene_gdrive_client_secret),
)

const redirectUriEfectivo = computed(() => {
  if (props.redirectUri) {
    return props.redirectUri
  }
  if (typeof window !== 'undefined' && window.location?.origin) {
    return `${window.location.origin}/api/respaldos/gdrive/oauth/callback`
  }
  return 'https://dafang.felgve.com/api/respaldos/gdrive/oauth/callback'
})

function resetearConectandoEnBfcache() {
  conectando.value = false
}

onMounted(() => window.addEventListener('pageshow', resetearConectandoEnBfcache))
onBeforeUnmount(() => window.removeEventListener('pageshow', resetearConectandoEnBfcache))

const badgeEstado = computed(() => {
  if (conectado.value) return { tone: 'success', label: 'Conectado' }
  if (tieneCredenciales.value) return { tone: 'warning', label: 'Pendiente autorizar' }
  return { tone: 'neutral', label: 'Sin configurar' }
})

const porcentajeCuota = computed(() => {
  const lim = Number(props.cuota?.cuota_limite_bytes || 0)
  const uso = Number(props.cuota?.cuota_usada_bytes || 0)
  if (!lim) return null
  return Math.min(100, Math.round((uso / lim) * 100))
})

const credencialesModificadas = computed(() => {
  const cfg = props.config
  if (!cfg) return Boolean(form.value.client_id || form.value.client_secret)
  return (
    form.value.client_id.trim() !== (cfg.gdrive_client_id || '') ||
    Boolean(form.value.client_secret.trim()) ||
    form.value.gdrive_folder_name.trim() !== (cfg.gdrive_folder_name || 'DafangWMS_Backups')
  )
})

async function copiarRedirectUri() {
  try {
    await navigator.clipboard.writeText(redirectUriEfectivo.value)
    toastSuccess('URI de redirección copiado al portapapeles.')
  } catch {
    toastWarning('No se pudo copiar automáticamente; selecciona y copia el texto.')
  }
}

function abrirSelectorJson() {
  fileInputRef.value?.click()
}

async function onImportarJson(event) {
  const archivo = event.target?.files?.[0]
  if (event.target) event.target.value = ''
  if (!archivo) return
  try {
    const texto = await archivo.text()
    const json = JSON.parse(texto)
    const bloque = json.web || json.installed || json
    if (!bloque?.client_id || !bloque?.client_secret) {
      toastWarning('El archivo JSON no contiene client_id y client_secret de OAuth 2.0.')
      return
    }
    form.value.client_id = String(bloque.client_id).trim()
    form.value.client_secret = String(bloque.client_secret).trim()
    toastSuccess('Credenciales cargadas desde credentials.json. Pulsa Guardar o Conectar.')
  } catch {
    toastWarning('No se pudo leer el archivo JSON. Verifica que sea el credentials.json de Google Cloud.')
  }
}

async function guardarCredenciales() {
  if (!form.value.client_id.trim()) {
    toastWarning('Ingresa el Client ID de OAuth 2.0.')
    return false
  }
  if (!form.value.client_secret.trim() && !props.config?.tiene_gdrive_client_secret) {
    toastWarning('Ingresa el Client Secret de OAuth 2.0.')
    return false
  }
  guardando.value = true
  try {
    const actualizada = await respaldosService.guardarCredencialesGDrive({
      client_id: form.value.client_id.trim(),
      client_secret: form.value.client_secret.trim() || null,
      gdrive_folder_name: form.value.gdrive_folder_name.trim() || 'DafangWMS_Backups',
    })
    emit('config-actualizada', actualizada)
    form.value.client_secret = ''
    toastSuccess('Credenciales de Google Drive guardadas (cifradas en el servidor).')
    return true
  } catch (err) {
    toastCatch(err, 'No se pudieron guardar las credenciales de Google Drive.')
    return false
  } finally {
    guardando.value = false
  }
}

async function conectarConGoogle() {
  if (credencialesModificadas.value) {
    const ok = await guardarCredenciales()
    if (!ok) return
  } else if (!tieneCredenciales.value) {
    toastWarning('Primero ingresa tu Client ID y Client Secret (o importa credentials.json).')
    return
  }

  conectando.value = true
  try {
    const origin = typeof window !== 'undefined' ? window.location.origin : null
    const res = await respaldosService.iniciarOAuthGDrive(origin)
    if (res?.auth_url) {
      window.location.assign(res.auth_url)
    } else {
      toastWarning('El servidor no devolvió una URL de autorización válida.')
      conectando.value = false
    }
  } catch (err) {
    toastCatch(err, 'No se pudo iniciar la conexión OAuth con Google Drive.')
    conectando.value = false
  }
}

async function probarConexion() {
  probando.value = true
  try {
    const res = await respaldosService.probarGDrive()
    if (res?.cuenta) {
      emit('cuota-actualizada', res.cuenta)
    }
    if (res?.gdrive_folder_id && props.config) {
      emit('config-actualizada', {
        ...props.config,
        gdrive_email: res.cuenta?.email || props.config.gdrive_email,
        gdrive_folder_id: res.gdrive_folder_id,
        gdrive_folder_url: res.gdrive_folder_url,
      })
    }
    toastSuccess(`Conexión verificada correctamente (${res?.cuenta?.email || 'Google Drive'}).`)
  } catch (err) {
    toastCatch(err, 'La prueba de conexión con Google Drive falló.')
  } finally {
    probando.value = false
  }
}

async function desconectar() {
  const ok = await confirm({
    titulo: 'Desconectar Google Drive',
    mensaje:
      'Se revocará el token guardado en el servidor y se limpiará el índice local de archivos sincronizados. Los archivos que ya subiste a tu Drive NO se borrarán.',
    confirmarTexto: 'Sí, desconectar',
    cancelarTexto: 'Cancelar',
    variante: 'danger',
  })
  if (!ok) return

  desconectando.value = true
  try {
    const res = await respaldosService.desconectarGDrive()
    if (res?.config) emit('config-actualizada', res.config)
    emit('cuota-actualizada', null)
    toastSuccess('Cuenta de Google Drive desconectada.')
  } catch (err) {
    toastCatch(err, 'No se pudo desconectar Google Drive.')
  } finally {
    desconectando.value = false
  }
}
</script>

<template>
  <section class="wms-card p-4 sm:p-5 space-y-4">
    <!-- Header -->
    <div class="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
      <div class="flex items-start gap-3 min-w-0">
        <div
          :class="[
            'w-10 h-10 rounded-xl flex items-center justify-center shrink-0 border',
            conectado
              ? 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-500/12 dark:text-emerald-300 dark:border-emerald-500/35'
              : 'wms-pill-accent',
          ]"
        >
          <AppIcon name="cloud" :size="19" />
        </div>
        <div class="min-w-0 space-y-1">
          <div class="flex flex-wrap items-center gap-2">
            <h3 class="text-sm sm:text-base font-extrabold wms-text tracking-tight">
              Google Drive (OAuth 2.0)
            </h3>
            <StatusBadge :tone="badgeEstado.tone" size="xs">
              {{ badgeEstado.label }}
            </StatusBadge>
          </div>
          <p class="text-xs wms-text-muted">
            Compatible con Gmail personal, Google One y Google Workspace. Las credenciales se guardan cifradas.
          </p>
        </div>
      </div>

      <AppButton
        variant="ghost"
        size="xs"
        icon="info"
        class="shrink-0 whitespace-nowrap"
        @click="mostrarGuia = !mostrarGuia"
      >
        {{ mostrarGuia ? 'Ocultar guía' : 'Guía paso a paso' }}
      </AppButton>
    </div>

    <!-- Connected summary box -->
    <div
      v-if="conectado"
      class="wms-subcard p-3.5 space-y-3 border-emerald-200/80 dark:border-emerald-500/30"
    >
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div class="min-w-0">
          <p class="text-xs font-bold uppercase tracking-wider text-emerald-700 dark:text-emerald-300">
            Cuenta vinculada
          </p>
          <p class="text-sm font-extrabold wms-text truncate">
            {{ config?.gdrive_email || 'Cuenta autorizada' }}
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <a
            v-if="config?.gdrive_folder_url"
            :href="config.gdrive_folder_url"
            target="_blank"
            rel="noopener noreferrer"
            class="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-[var(--wms-surface)] border border-[var(--wms-border-strong)] wms-text-secondary hover:border-[var(--wms-accent-border)] transition"
          >
            <AppIcon name="external-link" :size="14" />
            <span>Abrir {{ config.gdrive_folder_name }}</span>
          </a>
          <AppButton
            variant="secondary"
            size="xs"
            icon="refresh"
            :loading="probando"
            @click="probarConexion"
          >
            Probar conexión
          </AppButton>
          <AppButton
            variant="danger-soft"
            size="xs"
            icon="x"
            :loading="desconectando"
            @click="desconectar"
          >
            Desconectar
          </AppButton>
        </div>
      </div>

      <!-- Drive storage quota bar if available -->
      <div v-if="cuota && cuota.cuota_limite_bytes" class="space-y-1.5">
        <div class="flex items-center justify-between text-xs">
          <span class="wms-text-muted font-medium">Espacio en Google Drive</span>
          <span class="font-bold wms-text tabular-nums">
            {{ formatearBytes(cuota.cuota_usada_bytes) }} / {{ formatearBytes(cuota.cuota_limite_bytes) }}
            <span class="wms-text-muted font-normal">({{ formatearBytes(cuota.cuota_libre_bytes) }} libres)</span>
          </span>
        </div>
        <div class="h-2 rounded-full bg-[var(--wms-surface-3)] overflow-hidden">
          <div
            :class="[
              'h-full rounded-full transition-all',
              porcentajeCuota >= 85 ? 'bg-rose-500' : porcentajeCuota >= 70 ? 'bg-amber-500' : 'bg-emerald-500',
            ]"
            :style="{ width: `${porcentajeCuota}%` }"
          />
        </div>
      </div>
      <p v-else class="text-[11px] wms-text-subtle">
        Pulsa <strong>Probar conexión</strong> para consultar la cuota usada/disponible en tu cuenta de Google Drive.
      </p>
    </div>

    <!-- Step-by-step setup guide -->
    <div v-if="mostrarGuia" class="wms-subcard p-3.5 space-y-2.5 text-xs wms-text-secondary">
      <p class="font-extrabold wms-text">Cómo configurar OAuth 2.0 en Google Cloud Console:</p>
      <ol class="list-decimal list-inside space-y-1.5 leading-relaxed">
        <li>
          Crea un proyecto en <strong>console.cloud.google.com</strong> y habilita la API
          <strong>Google Drive API</strong>.
        </li>
        <li>
          En <strong>Google Auth Platform → Público (Audience)</strong>, elige <em>Externo</em> para Gmail personal
          y <strong>publica la aplicación</strong> (<em>In production</em>) para que el token no caduque cada 7 días.
          Solo se solicita el alcance seguro <code>drive.file</code> (únicamente su propia carpeta).
        </li>
        <li>
          En <strong>Clientes → Crear cliente OAuth → Aplicación web</strong>, añade exactamente este
          <strong>URI de redirección autorizado</strong>:
        </li>
      </ol>
      <div class="flex items-center gap-2 p-2 rounded-xl bg-[var(--wms-surface)] border border-[var(--wms-border-strong)]">
        <code class="text-[11px] font-mono wms-text break-all flex-1">{{ redirectUriEfectivo }}</code>
        <AppButton variant="secondary" size="xs" icon="copy" @click="copiarRedirectUri">
          Copiar
        </AppButton>
      </div>
      <p class="text-[11px] wms-text-muted">
        4. Descarga el archivo JSON de credenciales e impórtalo con el botón de abajo (o pega Client ID y Client Secret).
        Luego pulsa <strong>Conectar con Google Drive</strong>.
      </p>
    </div>

    <!-- Always show compact Redirect URI helper if not connected -->
    <div
      v-if="!conectado && !mostrarGuia"
      class="flex flex-col sm:flex-row sm:items-center justify-between gap-2 px-3 py-2 rounded-xl bg-[var(--wms-surface-2)] border border-[var(--wms-border)] text-xs"
    >
      <div class="min-w-0">
        <span class="font-bold wms-text-muted">URI de redirección OAuth: </span>
        <code class="font-mono text-[11px] wms-text break-all">{{ redirectUriEfectivo }}</code>
      </div>
      <AppButton variant="ghost" size="xs" icon="copy" @click="copiarRedirectUri">
        Copiar
      </AppButton>
    </div>

    <!-- Credentials form -->
    <form @submit.prevent="guardarCredenciales" class="space-y-3.5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="text-xs font-bold uppercase tracking-wider wms-text-muted">
          Credenciales OAuth 2.0
        </span>
        <div>
          <input
            ref="fileInputRef"
            type="file"
            accept=".json,application/json"
            class="hidden"
            @change="onImportarJson"
          />
          <AppButton variant="secondary" size="xs" icon="upload" @click="abrirSelectorJson">
            Importar credentials.json
          </AppButton>
        </div>
      </div>

      <div class="grid grid-cols-1 gap-3">
        <div>
          <label for="gdrive-client-id" class="wms-label">Client ID</label>
          <input
            id="gdrive-client-id"
            v-model="form.client_id"
            type="text"
            autocomplete="off"
            placeholder="1234567890-xxxx.apps.googleusercontent.com"
            class="wms-input font-mono text-xs"
          />
        </div>

        <div>
          <div class="flex items-center justify-between">
            <label for="gdrive-client-secret" class="wms-label">Client Secret</label>
            <span
              v-if="config?.tiene_gdrive_client_secret"
              class="text-[11px] font-semibold text-emerald-700 dark:text-emerald-300"
            >
              Guardado cifrado
            </span>
          </div>
          <div class="relative">
            <input
              id="gdrive-client-secret"
              v-model="form.client_secret"
              :type="mostrarSecreto ? 'text' : 'password'"
              autocomplete="new-password"
              :placeholder="
                config?.tiene_gdrive_client_secret
                  ? '•••••••••••• (déjalo vacío para conservar el actual)'
                  : 'GOCSPX-...'
              "
              class="wms-input font-mono text-xs pr-10"
            />
            <button
              type="button"
              @click="mostrarSecreto = !mostrarSecreto"
              class="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 rounded-lg wms-text-muted hover:text-[var(--wms-text)] cursor-pointer"
              :title="mostrarSecreto ? 'Ocultar' : 'Mostrar'"
            >
              <AppIcon :name="mostrarSecreto ? 'eye-off' : 'eye'" :size="16" />
            </button>
          </div>
        </div>

        <div>
          <label for="gdrive-folder-name" class="wms-label">Carpeta destino en Google Drive</label>
          <input
            id="gdrive-folder-name"
            v-model="form.gdrive_folder_name"
            type="text"
            placeholder="DafangWMS_Backups"
            class="wms-input text-sm"
          />
          <p class="text-[11px] wms-text-subtle mt-1">
            Se creará automáticamente con subcarpetas <code>db/</code> y <code>archivos/</code>. Luego puedes moverla donde prefieras dentro de tu Drive.
          </p>
        </div>
      </div>

      <div class="flex flex-col sm:flex-row sm:items-center justify-end gap-2 pt-1">
        <AppButton
          type="submit"
          variant="secondary"
          size="sm"
          :loading="guardando"
        >
          Guardar credenciales
        </AppButton>
        <AppButton
          variant="primary"
          size="sm"
          icon="cloud"
          :loading="conectando"
          @click="conectarConGoogle"
        >
          {{ conectado ? 'Reconectar cuenta de Google' : 'Conectar con Google Drive' }}
        </AppButton>
      </div>
    </form>
  </section>
</template>
