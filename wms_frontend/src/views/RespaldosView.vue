<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { respaldosService } from '../services/respaldosService'
import { useToast } from '../composables/useToast'
import {
  badgeEstadoRespaldo,
  formatearBytes,
  formatearDuracion,
  formatearFechaHora,
} from '../utils/respaldos'
import AppButton from '../components/ui/AppButton.vue'
import AppIcon from '../components/ui/AppIcon.vue'
import StatusBadge from '../components/ui/StatusBadge.vue'
import RespaldoGDriveCard from '../components/respaldos/RespaldoGDriveCard.vue'
import RespaldoProgramacionCard from '../components/respaldos/RespaldoProgramacionCard.vue'
import RespaldoHistorialCard from '../components/respaldos/RespaldoHistorialCard.vue'
import RespaldoManualModal from '../components/respaldos/RespaldoManualModal.vue'

const route = useRoute()
const router = useRouter()
const { toastSuccess, toastError, toastWarning, toastCatch } = useToast()

const cargando = ref(false)
const cargandoHistorial = ref(false)
const lanzando = ref(false)
const cancelando = ref(false)
const modalManualAbierto = ref(false)
const mostrarRestauracion = ref(false)

const config = ref(null)
const almacenamiento = ref(null)
const estadoEjecucion = ref({ en_curso: false, cancelando: false, respaldo_actual: null })
const ultimoRespaldo = ref(null)
const gdriveCuota = ref(null)
const redirectUriSugerido = ref('')
const historial = ref([])

let pollTimer = null
let desmontado = false
let consultandoEstado = false

const enCurso = computed(() => Boolean(estadoEjecucion.value?.en_curso))
const respaldoActivo = computed(() => estadoEjecucion.value?.respaldo_actual || null)

const discoUsadoPct = computed(() => {
  const tot = Number(almacenamiento.value?.disco_total_bytes || 0)
  const usado = Number(almacenamiento.value?.disco_usado_bytes || 0)
  if (!tot) return 0
  return Math.min(100, Math.round((usado / tot) * 100))
})

const comandoRestaurar =
  'cd /opt/wms/app/wms_backend && sudo -u wms .venv/bin/python scripts/restaurar_respaldo.py /opt/wms/backups/<archivo>.sql.gz --verificar'

function detenerPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function iniciarPolling() {
  if (pollTimer || desmontado) return
  pollTimer = setInterval(async () => {
    if (desmontado || consultandoEstado) return
    consultandoEstado = true
    try {
      const estado = await respaldosService.obtenerEstado()
      if (desmontado) return
      const estabaEnCurso = enCurso.value
      estadoEjecucion.value = estado
      if (!estado?.en_curso) {
        detenerPolling()
        cancelando.value = false
        if (estabaEnCurso) {
          await cargarTodo(false)
          if (desmontado) return
          const fin = estado?.respaldo_actual || ultimoRespaldo.value
          if (fin?.estado === 'completado') {
            toastSuccess('Respaldo completado exitosamente.')
          } else if (fin?.estado === 'parcial') {
            toastWarning(fin.detalle || 'Respaldo completado con avisos.')
          } else if (fin?.estado === 'cancelado') {
            toastWarning('Respaldo cancelado.')
          } else if (fin?.estado === 'error') {
            toastError(fin.detalle || 'El respaldo finalizó con error.')
          }
        }
      }
    } catch {
      // Ignorar fallos momentáneos de red durante polling
    } finally {
      consultandoEstado = false
    }
  }, 2500)
}

async function cargarResumen(forzarEscaneo = false) {
  cargando.value = true
  try {
    const data = await respaldosService.obtenerResumen(forzarEscaneo)
    if (desmontado) return
    config.value = data.config
    almacenamiento.value = data.almacenamiento
    estadoEjecucion.value = data.estado_ejecucion || { en_curso: false, cancelando: false, respaldo_actual: null }
    ultimoRespaldo.value = data.ultimo_respaldo
    gdriveCuota.value = data.gdrive_cuota || null
    if (data.redirect_uri_sugerido) redirectUriSugerido.value = data.redirect_uri_sugerido
    if (estadoEjecucion.value?.en_curso) {
      iniciarPolling()
    } else {
      detenerPolling()
    }
  } catch (err) {
    if (!desmontado) {
      toastCatch(err, 'No se pudo cargar el panel de respaldos.')
    }
  } finally {
    cargando.value = false
  }
}

async function cargarHistorial() {
  cargandoHistorial.value = true
  try {
    const data = await respaldosService.listarHistorial(25, 0)
    if (desmontado) return
    historial.value = Array.isArray(data?.items) ? data.items : []
  } catch (err) {
    if (!desmontado) {
      toastCatch(err, 'No se pudo cargar el historial de respaldos.')
    }
  } finally {
    cargandoHistorial.value = false
  }
}

async function cargarTodo(forzarEscaneo = false) {
  await Promise.all([cargarResumen(forzarEscaneo), cargarHistorial()])
}

async function ejecutarManual(opciones) {
  lanzando.value = true
  try {
    const iniciado = await respaldosService.ejecutarRespaldo(opciones)
    if (desmontado) return
    modalManualAbierto.value = false
    estadoEjecucion.value = {
      en_curso: true,
      cancelando: false,
      respaldo_actual: iniciado,
    }
    toastSuccess('Respaldo iniciado en segundo plano.')
    iniciarPolling()
    await cargarHistorial()
  } catch (err) {
    if (!desmontado) {
      toastCatch(err, 'No se pudo iniciar el respaldo.')
    }
  } finally {
    lanzando.value = false
  }
}

async function cancelarEnCurso() {
  cancelando.value = true
  try {
    await respaldosService.cancelarRespaldo()
    if (desmontado) return
    estadoEjecucion.value = { ...estadoEjecucion.value, cancelando: true }
    toastWarning('Cancelación solicitada. Deteniendo al terminar la operación actual...')
  } catch (err) {
    if (!desmontado) {
      toastCatch(err, 'No se pudo solicitar la cancelación.')
    }
    cancelando.value = false
  }
}

async function copiarComandoRestaurar() {
  try {
    await navigator.clipboard.writeText(comandoRestaurar)
    toastSuccess('Comando copiado al portapapeles.')
  } catch {
    toastWarning('No se pudo copiar automáticamente.')
  }
}

function alActualizarConfigGDrive(nuevaConfig) {
  const previa = config.value
  config.value = nuevaConfig
  if (!nuevaConfig?.gdrive_conectado) {
    gdriveCuota.value = null
    if (almacenamiento.value) {
      almacenamiento.value = {
        ...almacenamiento.value,
        archivos_sincronizados_drive: 0,
        bytes_sincronizados_drive: 0,
      }
    }
  }
  const cambioConexion =
    Boolean(previa?.gdrive_conectado) !== Boolean(nuevaConfig?.gdrive_conectado)
  const cambioCarpeta =
    (previa?.gdrive_folder_name || '') !== (nuevaConfig?.gdrive_folder_name || '')
  if (cambioConexion || cambioCarpeta) {
    cargarResumen(true)
  }
}

onMounted(async () => {
  desmontado = false
  const gdriveStatus = route.query?.gdrive
  const gdriveDetalle = route.query?.detalle
  if (gdriveStatus === 'conectado') {
    toastSuccess('Cuenta de Google Drive conectada exitosamente.')
    router.replace({ name: 'respaldos' })
  } else if (gdriveStatus === 'error') {
    toastError(String(gdriveDetalle || 'No se pudo completar la conexión con Google Drive.'))
    router.replace({ name: 'respaldos' })
  }
  await cargarTodo(false)
})

onBeforeUnmount(() => {
  desmontado = true
  detenerPolling()
})
</script>

<template>
  <div class="space-y-4">
    <!-- Top action header -->
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div>
        <h2 class="text-lg sm:text-xl font-extrabold wms-text tracking-tight">
          Respaldos y Google Drive
        </h2>
        <p class="text-xs sm:text-sm wms-text-muted">
          Snapshots versionados de PostgreSQL, sincronización incremental de fotos y programación automática
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2 shrink-0">
        <AppButton
          variant="secondary"
          size="sm"
          icon="refresh"
          :loading="cargando"
          @click="cargarTodo(true)"
        >
          Recalcular espacio
        </AppButton>
        <AppButton
          variant="primary"
          size="sm"
          icon="play"
          :disabled="enCurso"
          @click="modalManualAbierto = true"
        >
          {{ enCurso ? 'Respaldo en curso...' : 'Respaldar ahora' }}
        </AppButton>
      </div>
    </div>

    <!-- Live Progress Banner -->
    <div
      v-if="enCurso && respaldoActivo"
      class="wms-card p-4 sm:p-5 border-sky-300 dark:border-sky-500/45 bg-sky-50/60 dark:bg-sky-500/8 space-y-3"
    >
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div class="flex items-start gap-3 min-w-0">
          <div class="w-10 h-10 rounded-xl bg-sky-100 text-sky-700 border border-sky-200 dark:bg-sky-500/20 dark:text-sky-300 dark:border-sky-500/35 flex items-center justify-center shrink-0">
            <AppIcon name="refresh" :size="19" class="animate-spin" />
          </div>
          <div class="min-w-0">
            <p class="text-sm font-extrabold wms-text">
              Respaldo #{{ respaldoActivo.id }} en curso
            </p>
            <p class="text-xs font-semibold text-sky-800 dark:text-sky-300">
              {{ respaldoActivo.fase_actual || 'Procesando...' }}
            </p>
          </div>
        </div>
        <AppButton
          variant="danger-soft"
          size="xs"
          icon="stop"
          :loading="cancelando || estadoEjecucion.cancelando"
          @click="cancelarEnCurso"
        >
          {{ estadoEjecucion.cancelando ? 'Cancelando...' : 'Cancelar respaldo' }}
        </AppButton>
      </div>

      <div class="space-y-1.5">
        <div class="h-2 rounded-full bg-sky-200/70 dark:bg-sky-950/60 overflow-hidden">
          <div
            v-if="respaldoActivo.porcentaje_archivos !== null && respaldoActivo.archivos_totales > 0"
            class="h-full rounded-full bg-sky-600 dark:bg-sky-400 transition-all duration-300"
            :style="{ width: `${respaldoActivo.porcentaje_archivos}%` }"
          />
          <div v-else class="h-full w-1/3 rounded-full bg-sky-600 dark:bg-sky-400 animate-pulse" />
        </div>
        <div class="flex flex-wrap items-center justify-between gap-2 text-[11px] wms-text-muted tabular-nums">
          <span>
            <template v-if="respaldoActivo.archivos_totales > 0">
              {{ respaldoActivo.archivos_procesados }} / {{ respaldoActivo.archivos_totales }} archivos
              ({{ respaldoActivo.archivos_subidos }} subidos · {{ respaldoActivo.archivos_omitidos }} sin cambios
              <template v-if="respaldoActivo.archivos_error > 0"> · {{ respaldoActivo.archivos_error }} errores</template>)
            </template>
            <template v-else>
              Preparando volcado consistente de base de datos...
            </template>
          </span>
          <span v-if="respaldoActivo.bytes_subidos > 0" class="font-bold wms-text-secondary">
            {{ formatearBytes(respaldoActivo.bytes_subidos) }} transferidos
          </span>
        </div>
      </div>
    </div>

    <!-- 4 KPI Cards -->
    <div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
      <!-- KPI 1: Último respaldo -->
      <div class="wms-card p-4 space-y-1.5">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-bold uppercase tracking-wider wms-text-muted">Último respaldo</span>
          <StatusBadge
            v-if="ultimoRespaldo"
            :tone="badgeEstadoRespaldo(ultimoRespaldo.estado).tone"
            size="xs"
          >
            {{ badgeEstadoRespaldo(ultimoRespaldo.estado).label }}
          </StatusBadge>
        </div>
        <p class="text-sm font-extrabold wms-text tabular-nums">
          {{ ultimoRespaldo ? formatearFechaHora(ultimoRespaldo.iniciado_en) : 'Sin ejecuciones' }}
        </p>
        <p class="text-xs wms-text-muted tabular-nums">
          <template v-if="ultimoRespaldo?.tamano_bd_bytes">
            BD {{ formatearBytes(ultimoRespaldo.tamano_bd_bytes) }}
            <span v-if="ultimoRespaldo.duracion_segundos"> · {{ formatearDuracion(ultimoRespaldo.duracion_segundos) }}</span>
          </template>
          <template v-else>Ejecuta un respaldo manual o programa uno.</template>
        </p>
      </div>

      <!-- KPI 2: Próximo respaldo -->
      <div class="wms-card p-4 space-y-1.5">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-bold uppercase tracking-wider wms-text-muted">Próximo automático</span>
          <AppIcon name="clock" :size="15" class="wms-text-subtle" />
        </div>
        <p class="text-sm font-extrabold wms-text">
          {{
            config?.programacion_habilitada
              ? config.proxima_ejecucion_local || `${config.dias_texto} · ${config.hora_programada_12h}`
              : 'Desactivado'
          }}
        </p>
        <p class="text-xs wms-text-muted">
          {{
            config?.programacion_habilitada
              ? `${config.dias_texto} · ${config.hora_programada_12h}`
              : 'Solo ejecución manual activa'
          }}
        </p>
      </div>

      <!-- KPI 3: Google Drive -->
      <div class="wms-card p-4 space-y-1.5">
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-bold uppercase tracking-wider wms-text-muted">Google Drive</span>
          <StatusBadge :tone="config?.gdrive_conectado ? 'success' : 'neutral'" size="xs">
            {{ config?.gdrive_conectado ? 'Conectado' : 'Offline' }}
          </StatusBadge>
        </div>
        <p class="text-sm font-extrabold wms-text truncate">
          {{ config?.gdrive_conectado ? config.gdrive_email || config.gdrive_folder_name : 'No conectado' }}
        </p>
        <p class="text-xs wms-text-muted tabular-nums">
          <template v-if="almacenamiento?.archivos_sincronizados_drive">
            {{ almacenamiento.archivos_sincronizados_drive.toLocaleString() }} fotos sincronizadas
            ({{ formatearBytes(almacenamiento.bytes_sincronizados_drive) }})
          </template>
          <template v-else-if="config?.gdrive_conectado">
            Listo para subir BD y fotos incrementales
          </template>
          <template v-else>
            Configura OAuth 2.0 abajo para activar la nube
          </template>
        </p>
      </div>

      <!-- KPI 4: Disco y datos del servidor -->
      <div
        :class="[
          'wms-card p-4 space-y-1.5',
          almacenamiento?.disco_bajo ? 'border-rose-300 dark:border-rose-500/45' : '',
        ]"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="text-xs font-bold uppercase tracking-wider wms-text-muted">Disco del servidor</span>
          <AppIcon name="hard-drive" :size="15" :class="almacenamiento?.disco_bajo ? 'text-rose-500' : 'wms-text-subtle'" />
        </div>
        <p class="text-sm font-extrabold wms-text tabular-nums">
          {{ formatearBytes(almacenamiento?.disco_libre_bytes) }} libres
          <span class="text-xs font-normal wms-text-muted">
            ({{ discoUsadoPct }}% usado)
          </span>
        </p>
        <p class="text-xs wms-text-muted tabular-nums">
          BD {{ formatearBytes(almacenamiento?.bd_bytes) }} · Fotos {{ formatearBytes(almacenamiento?.imagenes_bytes) }} ·
          Legacy {{ formatearBytes(almacenamiento?.firmas_legacy_bytes) }}
        </p>
      </div>
    </div>

    <!-- Configuration Grid -->
    <div class="grid grid-cols-1 xl:grid-cols-2 gap-4 items-start">
      <RespaldoGDriveCard
        :config="config"
        :cuota="gdriveCuota"
        :redirect-uri="redirectUriSugerido"
        @config-actualizada="alActualizarConfigGDrive"
        @cuota-actualizada="gdriveCuota = $event"
      />
      <RespaldoProgramacionCard
        :config="config"
        :almacenamiento="almacenamiento"
        @config-actualizada="config = $event"
        @indice-reiniciado="cargarResumen(true)"
      />
    </div>

    <!-- Backup History -->
    <RespaldoHistorialCard
      :items="historial"
      :cargando="cargandoHistorial"
      @refrescar="cargarTodo(false)"
    />

    <!-- Safe Restore Guide (collapsible) -->
    <section class="wms-card p-4 sm:p-5 space-y-3">
      <div class="flex items-center justify-between gap-3">
        <div class="flex items-center gap-2.5 min-w-0">
          <AppIcon name="shield" :size="18" class="text-[var(--wms-accent-text)] shrink-0" />
          <div class="min-w-0">
            <h3 class="text-sm font-extrabold wms-text">Procedimiento seguro de restauración</h3>
            <p class="text-xs wms-text-muted">
              Por seguridad, la restauración destructiva se realiza únicamente desde el servidor con verificación previa.
            </p>
          </div>
        </div>
        <AppButton
          variant="ghost"
          size="xs"
          :icon="mostrarRestauracion ? 'chevron-up' : 'chevron-down'"
          @click="mostrarRestauracion = !mostrarRestauracion"
        >
          {{ mostrarRestauracion ? 'Ocultar' : 'Ver comandos' }}
        </AppButton>
      </div>

      <div v-if="mostrarRestauracion" class="wms-subcard p-3.5 space-y-2.5 text-xs wms-text-secondary">
        <p>
          1. Verifica la integridad y el manifiesto del snapshot <code>.sql.gz</code> sin modificar la base de datos:
        </p>
        <div class="flex items-center gap-2 p-2.5 rounded-xl bg-[var(--wms-surface)] border border-[var(--wms-border-strong)]">
          <code class="font-mono text-[11px] wms-text break-all flex-1">{{ comandoRestaurar }}</code>
          <AppButton variant="secondary" size="xs" icon="copy" @click="copiarComandoRestaurar">
            Copiar
          </AppButton>
        </div>
        <p>
          2. Para restaurar en una base limpia o reemplazar los datos actuales (dentro de una única transacción con rollback automático ante error), ejecuta el mismo comando reemplazando <code>--verificar</code> por <code>--confirmar-restauracion</code>.
        </p>
      </div>
    </section>

    <!-- Manual Run Modal -->
    <RespaldoManualModal
      v-model="modalManualAbierto"
      :config="config"
      :almacenamiento="almacenamiento"
      :ejecutando="lanzando"
      @ejecutar="ejecutarManual"
    />
  </div>
</template>
