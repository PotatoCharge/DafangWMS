<script setup>
import { ref } from 'vue'
import { importacionService } from '../../services/importacionService'
import { extraerMensajeError, useToast } from '../../composables/useToast'
import AppIcon from '../ui/AppIcon.vue'
import AppButton from '../ui/AppButton.vue'

const emit = defineEmits(['cerrar', 'recargar'])

const { toastSuccess } = useToast()

const MAX_MB = 1000
const modoImportacion = ref('zip')
const contenedorManual = ref('')
const archivo = ref(null)
const archivoPdf = ref(null)
const archivoZip = ref(null)
const procesarFotosComprobantes = ref(true)
const cargando = ref(false)
const resultado = ref(null)
const error = ref('')

function formatoTamano(bytes) {
  if (!bytes) return '0 B'
  const mb = bytes / (1024 * 1024)
  if (mb >= 1) return `${mb.toFixed(1)} MB`
  return `${Math.max(1, Math.round(bytes / 1024))} KB`
}

function cambiarModo(nuevoModo) {
  modoImportacion.value = nuevoModo
  error.value = ''
  resultado.value = null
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

function onExcelChange(e) {
  const file = e.target.files[0]
  if (!file) return
  if (file.size > MAX_MB * 1024 * 1024) {
    error.value = `El Excel excede el límite de ${MAX_MB} MB.`
    archivo.value = null
    return
  }
  const ext = file.name.toLowerCase().split('.').pop()
  if (!['xlsx', 'xlsm'].includes(ext)) {
    error.value = `Extensión '${ext}' no permitida. Usa .xlsx o .xlsm.`
    archivo.value = null
    return
  }
  archivo.value = file
  error.value = ''
  resultado.value = null
}

function onPdfChange(e) {
  const file = e.target.files[0]
  if (!file) {
    archivoPdf.value = null
    procesarFotosComprobantes.value = true
    return
  }
  if (!file.name.toLowerCase().endsWith('.pdf')) {
    error.value = 'El archivo de comprobantes debe ser un PDF.'
    e.target.value = ''
    return
  }
  archivoPdf.value = file
  procesarFotosComprobantes.value = false
  error.value = ''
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

async function subirExcel() {
  if (!archivo.value || !contenedorManual.value.trim()) {
    error.value = 'Ingresa el N° de contenedor y selecciona un archivo Excel.'
    return
  }
  cargando.value = true
  error.value = ''
  resultado.value = null
  try {
    const formData = new FormData()
    formData.append('file', archivo.value)
    formData.append('contenedor_manual', contenedorManual.value.trim())
    formData.append('col_desc', 5)
    formData.append('col_qty', 6)
    formData.append('procesar_fotos_comprobantes', String(procesarFotosComprobantes.value))
    if (archivoPdf.value) {
      formData.append('pdf_file', archivoPdf.value)
    }
    const data = await importacionService.subirExcel(formData)
    resultado.value = data
    toastSuccess(data.mensaje || 'Manifiesto procesado correctamente')
    emit('recargar')
  } catch (err) {
    error.value = extraerMensajeError(err, 'Error al procesar el archivo Excel.')
  } finally {
    cargando.value = false
  }
}
</script>

<template>
  <div class="wms-card p-4 sm:p-6 space-y-5">
    <div class="flex items-center justify-between gap-3 border-b border-[var(--wms-divider)] pb-4">
      <div>
        <h2 class="text-lg font-extrabold wms-text">Importar Manifiesto de China</h2>
        <p class="text-xs sm:text-sm wms-text-muted">
          Carga un paquete pre-procesado (.zip) o un libro Excel directo con comprobantes
        </p>
      </div>
      <AppButton variant="secondary" size="sm" icon="x" @click="emit('cerrar')">
        Cerrar
      </AppButton>
    </div>

    <!-- Mode Switch -->
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-2 bg-[var(--wms-surface-2)] border border-[var(--wms-border)] p-1.5 rounded-2xl">
      <button
        type="button"
        @click="cambiarModo('zip')"
          :class="[
            'px-4 py-2.5 rounded-xl text-xs sm:text-sm font-bold transition cursor-pointer',
            modoImportacion === 'zip'
              ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] shadow-xs'
              : 'wms-text-muted hover:text-[var(--wms-text)]',
          ]"
        >
          Paquete Pre-procesado (.ZIP)
        </button>
        <button
          type="button"
          @click="cambiarModo('excel')"
          :class="[
            'px-4 py-2.5 rounded-xl text-xs sm:text-sm font-bold transition cursor-pointer',
            modoImportacion === 'excel'
              ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] shadow-xs'
              : 'wms-text-muted hover:text-[var(--wms-text)]',
          ]"
        >
          Excel Directo (.XLSX / .XLSM)
        </button>
      </div>

    <div
      v-if="error"
      class="flex items-start gap-2.5 p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 dark:bg-rose-500/12 dark:border-rose-500/40 dark:text-rose-200 text-sm"
    >
      <AppIcon name="alert" :size="18" class="shrink-0 mt-0.5 text-rose-600 dark:text-rose-400" />
      <span>{{ error }}</span>
    </div>

    <!-- ZIP Mode -->
    <div v-if="modoImportacion === 'zip'" class="space-y-4">
      <div class="rounded-2xl border-2 border-dashed border-[var(--wms-accent-border)] bg-[var(--wms-surface-2)] p-6 text-center space-y-3">
        <AppIcon name="upload" :size="32" class="mx-auto text-[var(--wms-accent-text)]" />
        <div>
          <p class="text-sm font-bold wms-text">Seleccionar paquete (.zip)</p>
          <p class="text-xs wms-text-muted mt-0.5">
            Generado localmente con preprocesar_local.py para importación instantánea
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

    <!-- Excel Mode -->
    <div v-else class="space-y-4">
      <div>
        <label class="wms-label">N° Contenedor Interno *</label>
        <input
          v-model="contenedorManual"
          type="text"
          class="wms-input"
          placeholder="Ej: 105, 208..."
        />
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <div class="rounded-2xl border-2 border-dashed border-[var(--wms-accent-border)] bg-[var(--wms-surface-2)] p-5 text-center space-y-2.5">
          <p class="text-sm font-bold wms-text">Archivo Excel (.xlsx / .xlsm) *</p>
          <input
            type="file"
            accept=".xlsx,.xlsm"
            @change="onExcelChange"
            class="mx-auto block w-full text-xs wms-text-secondary file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-bold file:bg-[var(--wms-accent)] file:text-[var(--wms-accent-fg)] cursor-pointer"
          />
          <p v-if="archivo" class="text-xs font-bold text-[var(--wms-accent-text)]">
            {{ archivo.name }} ({{ formatoTamano(archivo.size) }})
          </p>
        </div>

        <div class="rounded-2xl border-2 border-dashed border-[var(--wms-border-strong)] bg-[var(--wms-surface-2)] p-5 text-center space-y-2.5">
          <p class="text-sm font-bold wms-text">(Opcional) PDF de comprobantes</p>
          <input
            type="file"
            accept=".pdf"
            @change="onPdfChange"
            class="mx-auto block w-full text-xs wms-text-secondary file:mr-3 file:py-1.5 file:px-3 file:rounded-lg file:border file:border-[var(--wms-border-strong)] file:text-xs file:font-bold file:bg-[var(--wms-surface)] file:text-[var(--wms-text-secondary)] cursor-pointer"
          />
          <p v-if="archivoPdf" class="text-xs font-bold text-amber-700 dark:text-amber-300">
            {{ archivoPdf.name }} ({{ formatoTamano(archivoPdf.size) }})
          </p>
        </div>
      </div>

      <label class="flex items-center gap-2.5 text-sm wms-text-secondary cursor-pointer select-none">
        <input
          v-model="procesarFotosComprobantes"
          type="checkbox"
          class="w-4 h-4 rounded border-[var(--wms-border-strong)] bg-[var(--wms-input-bg)] text-[var(--wms-accent)]"
        />
        <span>Extraer fotos-comprobante incrustadas en el Excel mediante OCR</span>
      </label>

      <AppButton
        variant="primary"
        size="lg"
        block
        icon="upload"
        :loading="cargando"
        :disabled="!archivo || !contenedorManual.trim()"
        @click="subirExcel"
      >
        {{ cargando ? 'Procesando manifiesto...' : 'Subir y procesar Excel' }}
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
