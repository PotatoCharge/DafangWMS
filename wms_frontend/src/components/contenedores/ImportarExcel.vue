<script setup>
import { ref } from 'vue'
import { importacionService } from '../../services/importacionService'
import { extraerMensajeError, useToast } from '../../composables/useToast'
import AppIcon from '../ui/AppIcon.vue'
import AppButton from '../ui/AppButton.vue'

const emit = defineEmits(['cerrar', 'recargar'])

const { toastSuccess } = useToast()

const MAX_MB = 1000
const archivoZip = ref(null)
const cargando = ref(false)
const resultado = ref(null)
const error = ref('')

function formatoTamano(bytes) {
  if (!bytes) return '0 B'
  const mb = bytes / (1024 * 1024)
  if (mb >= 1) return `${mb.toFixed(1)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}

function onZipChange(e) {
  const file = e.target.files[0]
  if (!file) return
  if (file.size > MAX_MB * 1024 * 1024) {
    error.value = `El paquete ZIP excede el límite de ${MAX_MB} MB.`
    archivoZip.value = null
    return
  }
  if (!file.name.toLowerCase().endsWith('.zip')) {
    error.value = 'El archivo debe tener extensión .zip.'
    archivoZip.value = null
    return
  }
  archivoZip.value = file
  error.value = ''
  resultado.value = null
}

async function subirPaqueteZip() {
  if (!archivoZip.value) return
  cargando.value = true
  error.value = ''
  resultado.value = null
  try {
    const formData = new FormData()
    formData.append('file', archivoZip.value)
    const data = await importacionService.subirPaquete(formData)
    resultado.value = data
    toastSuccess(data.mensaje || 'Paquete importado con éxito')
    emit('recargar')
  } catch (err) {
    error.value = extraerMensajeError(err, 'Error al importar el paquete ZIP.')
  } finally {
    cargando.value = false
  }
}
</script>

<template>
  <div class="wms-card p-4 sm:p-6 space-y-5">
    <div class="flex items-center justify-between gap-3 border-b border-[var(--wms-divider)] pb-4">
      <div>
        <h2 class="text-lg font-extrabold wms-text">Importar Paquete de Manifiesto (.ZIP)</h2>
        <p class="text-xs sm:text-sm wms-text-muted">
          Carga un paquete pre-procesado (.zip) generado con el procesador local
        </p>
      </div>
      <AppButton variant="secondary" size="sm" icon="x" @click="emit('cerrar')">
        Cerrar
      </AppButton>
    </div>

    <div
      v-if="error"
      class="flex items-start gap-2.5 p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 dark:bg-rose-500/12 dark:border-rose-500/40 dark:text-rose-200 text-sm"
    >
      <AppIcon name="alert" :size="18" class="shrink-0 mt-0.5 text-rose-600 dark:text-rose-400" />
      <span>{{ error }}</span>
    </div>

    <!-- ZIP Mode -->
    <div class="space-y-4">
      <div class="rounded-2xl border-2 border-dashed border-[var(--wms-accent-border)] bg-[var(--wms-surface-2)] p-6 text-center space-y-3">
        <AppIcon name="upload" :size="32" class="mx-auto text-[var(--wms-accent-text)]" />
        <div>
          <p class="text-sm font-bold wms-text">Seleccionar paquete (.zip)</p>
          <p class="text-xs wms-text-muted mt-0.5">
            Generado localmente con el procesador local para importación instantánea
          </p>
        </div>
        <input
          type="file"
          accept=".zip"
          @change="onZipChange"
          class="mx-auto block max-w-xs text-xs wms-text-secondary file:mr-3 file:py-2 file:px-4 file:rounded-xl file:border-0 file:text-xs file:font-bold file:bg-[var(--wms-accent)] file:text-[var(--wms-accent-fg)] cursor-pointer"
        />
        <p v-if="archivoZip" class="text-xs font-bold text-[var(--wms-accent-text)]">
          {{ archivoZip.name }} ({{ formatoTamano(archivoZip.size) }})
        </p>
      </div>

      <AppButton
        variant="success"
        size="lg"
        block
        icon="upload"
        :loading="cargando"
        :disabled="!archivoZip"
        @click="subirPaqueteZip"
      >
        {{ cargando ? 'Importando paquete...' : 'Importar paquete ZIP' }}
      </AppButton>
    </div>

    <!-- Import Summary -->
    <div
      v-if="resultado && !cargando"
      class="rounded-2xl bg-emerald-50 border border-emerald-200 text-emerald-900 dark:bg-emerald-500/12 dark:border-emerald-500/35 dark:text-emerald-100 p-4 space-y-3"
    >
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 font-extrabold text-sm sm:text-base text-emerald-700 dark:text-emerald-300">
          <AppIcon name="check-circle" :size="20" />
          <span>{{ resultado.mensaje || 'Importación completada' }}</span>
        </div>
        <AppButton variant="secondary" size="xs" icon="arrow-left" @click="emit('cerrar')">
          Ver contenedores
        </AppButton>
      </div>
      <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
        <div class="bg-[var(--wms-surface)] rounded-xl p-2.5 border border-emerald-200 dark:border-emerald-500/30">
          <p class="text-emerald-700 dark:text-emerald-300">Facturas</p>
          <p class="text-base font-extrabold wms-text tabular-nums">{{ resultado.facturas_procesadas || 0 }}</p>
        </div>
        <div class="bg-[var(--wms-surface)] rounded-xl p-2.5 border border-emerald-200 dark:border-emerald-500/30">
          <p class="text-emerald-700 dark:text-emerald-300">Artículos</p>
          <p class="text-base font-extrabold wms-text tabular-nums">{{ resultado.articulos_procesados || 0 }}</p>
        </div>
        <div class="bg-[var(--wms-surface)] rounded-xl p-2.5 border border-emerald-200 dark:border-emerald-500/30">
          <p class="text-emerald-700 dark:text-emerald-300">Clientes</p>
          <p class="text-base font-extrabold wms-text tabular-nums">{{ resultado.clientes_creados || 0 }}</p>
        </div>
        <div v-if="resultado.duplicados_saltados" class="bg-[var(--wms-surface)] rounded-xl p-2.5 border border-amber-200 dark:border-amber-500/35">
          <p class="text-amber-700 dark:text-amber-300">Duplicados omitidos</p>
          <p class="text-base font-extrabold text-amber-700 dark:text-amber-300 tabular-nums">{{ resultado.duplicados_saltados }}</p>
        </div>
      </div>
    </div>
  </div>
</template>
