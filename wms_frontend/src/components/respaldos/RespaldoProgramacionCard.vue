<script setup>
import { computed, ref, watch } from 'vue'
import { respaldosService } from '../../services/respaldosService'
import { useToast } from '../../composables/useToast'
import { useConfirm } from '../../composables/useConfirm'
import { formatearBytes } from '../../utils/respaldos'
import AppButton from '../ui/AppButton.vue'
import AppIcon from '../ui/AppIcon.vue'
import StatusBadge from '../ui/StatusBadge.vue'

const props = defineProps({
  config: { type: Object, default: null },
  almacenamiento: { type: Object, default: null },
})

const emit = defineEmits(['config-actualizada', 'indice-reiniciado'])

const { toastSuccess, toastWarning, toastCatch } = useToast()
const { confirm } = useConfirm()

const DIAS = [
  { id: 0, corto: 'Lun', largo: 'Lunes' },
  { id: 1, corto: 'Mar', largo: 'Martes' },
  { id: 2, corto: 'Mié', largo: 'Miércoles' },
  { id: 3, corto: 'Jue', largo: 'Jueves' },
  { id: 4, corto: 'Vie', largo: 'Viernes' },
  { id: 5, corto: 'Sáb', largo: 'Sábado' },
  { id: 6, corto: 'Dom', largo: 'Domingo' },
]

const guardando = ref(false)
const reiniciando = ref(false)

const form = ref({
  programacion_habilitada: false,
  dias_semana: [0, 1, 2, 3, 4, 5, 6],
  hora_programada: '03:00',
  subir_a_gdrive: true,
  sincronizar_imagenes: true,
  sincronizar_firmas_legacy: false,
  retencion_local: 14,
  retencion_gdrive: 30,
})

function sincronizar(cfg) {
  if (!cfg) return
  form.value = {
    programacion_habilitada: Boolean(cfg.programacion_habilitada),
    dias_semana: Array.isArray(cfg.dias_semana) ? [...cfg.dias_semana] : [0, 1, 2, 3, 4, 5, 6],
    hora_programada: cfg.hora_programada || '03:00',
    subir_a_gdrive: Boolean(cfg.subir_a_gdrive),
    sincronizar_imagenes: Boolean(cfg.sincronizar_imagenes),
    sincronizar_firmas_legacy: Boolean(cfg.sincronizar_firmas_legacy),
    retencion_local: Number(cfg.retencion_local || 14),
    retencion_gdrive: Number(cfg.retencion_gdrive || 30),
  }
}

watch(
  () => props.config,
  (val) => {
    if (val) sincronizar(val)
  },
  { immediate: true },
)

const driveConectado = computed(() => Boolean(props.config?.gdrive_conectado))

function toggleDia(diaId) {
  const actual = new Set(form.value.dias_semana)
  if (actual.has(diaId)) {
    actual.delete(diaId)
  } else {
    actual.add(diaId)
  }
  form.value.dias_semana = Array.from(actual).sort((a, b) => a - b)
}

async function guardar() {
  if (form.value.programacion_habilitada && form.value.dias_semana.length === 0) {
    toastWarning('Selecciona al menos un día de la semana para la programación automática.')
    return
  }
  guardando.value = true
  try {
    const actualizada = await respaldosService.guardarConfig({
      programacion_habilitada: form.value.programacion_habilitada,
      dias_semana: form.value.dias_semana,
      hora_programada: form.value.hora_programada,
      subir_a_gdrive: form.value.subir_a_gdrive,
      sincronizar_imagenes: form.value.sincronizar_imagenes,
      sincronizar_firmas_legacy: form.value.sincronizar_firmas_legacy,
      retencion_local: Number(form.value.retencion_local),
      retencion_gdrive: Number(form.value.retencion_gdrive),
    })
    emit('config-actualizada', actualizada)
    toastSuccess('Configuración de programación y retención guardada.')
  } catch (err) {
    toastCatch(err, 'No se pudo guardar la configuración de respaldos.')
  } finally {
    guardando.value = false
  }
}

async function reiniciarIndice() {
  const ok = await confirm({
    titulo: 'Reiniciar índice de sincronización incremental',
    mensaje:
      'El sistema olvidará el registro de fotos ya subidas a Google Drive. En el próximo respaldo volverá a subir todas las fotos seleccionadas (útil si borraste o recreaste la carpeta en Drive).',
    confirmarTexto: 'Reiniciar índice',
    cancelarTexto: 'Cancelar',
    variante: 'warning',
  })
  if (!ok) return

  reiniciando.value = true
  try {
    const res = await respaldosService.reiniciarIndiceSync()
    emit('indice-reiniciado')
    toastSuccess(
      `Índice reiniciado (${res?.archivos_reiniciados ?? 0} registro(s) limpiados).`,
    )
  } catch (err) {
    toastCatch(err, 'No se pudo reiniciar el índice de sincronización.')
  } finally {
    reiniciando.value = false
  }
}
</script>

<template>
  <section class="wms-card p-4 sm:p-5 space-y-4">
    <div class="flex items-start justify-between gap-3">
      <div class="flex items-start gap-3 min-w-0">
        <div class="w-10 h-10 rounded-xl wms-pill-accent flex items-center justify-center shrink-0 border">
          <AppIcon name="clock" :size="19" />
        </div>
        <div class="min-w-0 space-y-1">
          <div class="flex flex-wrap items-center gap-2">
            <h3 class="text-sm sm:text-base font-extrabold wms-text tracking-tight">
              Programación, Alcance y Retención
            </h3>
            <StatusBadge
              :tone="config?.programacion_habilitada ? 'success' : 'neutral'"
              size="xs"
            >
              {{ config?.programacion_habilitada ? 'Automático activo' : 'Solo manual' }}
            </StatusBadge>
          </div>
          <p v-if="config?.hora_servidor_12h" class="text-xs wms-text-muted">
            Hora del servidor: <strong class="wms-text-secondary">{{ config.hora_servidor_12h }}</strong>
            <span v-if="config.zona_horaria_servidor"> · {{ config.zona_horaria_servidor }}</span>
          </p>
        </div>
      </div>
    </div>

    <form @submit.prevent="guardar" class="space-y-4">
      <!-- Schedule toggle -->
      <label class="flex items-start gap-2.5 p-3 rounded-xl bg-[var(--wms-surface-2)] border border-[var(--wms-border)] cursor-pointer select-none">
        <input
          v-model="form.programacion_habilitada"
          type="checkbox"
          class="mt-0.5 w-4 h-4 rounded border-[var(--wms-border-strong)] bg-[var(--wms-input-bg)] text-[var(--wms-accent)]"
        />
        <span>
          <span class="block text-sm font-bold wms-text">
            Activar respaldos automáticos programados
          </span>
          <span class="block text-xs wms-text-muted mt-0.5">
            Se recomienda programarlo en la madrugada (p. ej. 03:00 AM) fuera del horario de operación del almacén.
          </span>
        </span>
      </label>

      <!-- Days & Time -->
      <div class="grid grid-cols-1 sm:grid-cols-12 gap-3.5 items-start">
        <div class="sm:col-span-8 space-y-1.5">
          <span class="wms-label">Días de ejecución</span>
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="dia in DIAS"
              :key="dia.id"
              type="button"
              :title="dia.largo"
              @click="toggleDia(dia.id)"
              :class="[
                'px-2.5 py-1.5 rounded-xl border text-xs font-bold transition cursor-pointer',
                form.dias_semana.includes(dia.id)
                  ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] border-transparent shadow-xs'
                  : 'bg-[var(--wms-surface)] text-[var(--wms-text-muted)] border-[var(--wms-border-strong)] hover:text-[var(--wms-text)]',
              ]"
            >
              {{ dia.corto }}
            </button>
          </div>
        </div>

        <div class="sm:col-span-4">
          <label for="respaldo-hora" class="wms-label">Hora (servidor)</label>
          <input
            id="respaldo-hora"
            v-model="form.hora_programada"
            type="time"
            required
            class="wms-input tabular-nums"
          />
        </div>
      </div>

      <!-- Scope checkboxes -->
      <div class="space-y-2">
        <span class="wms-label">Qué incluir en cada respaldo</span>
        <div class="space-y-2">
          <div class="flex items-start gap-2.5 p-2.5 rounded-xl bg-[var(--wms-surface-2)]/60 border border-[var(--wms-border)]">
            <input type="checkbox" checked disabled class="mt-0.5 w-4 h-4 rounded opacity-70" />
            <div class="min-w-0 flex-1">
              <p class="text-xs sm:text-sm font-bold wms-text">
                Base de datos PostgreSQL (snapshot <code>.sql.gz</code>)
              </p>
              <p class="text-[11px] wms-text-muted">
                Siempre incluido · Tamaño actual de BD: {{ formatearBytes(almacenamiento?.bd_bytes) }} (~2 MB comprimido)
              </p>
            </div>
          </div>

          <label class="flex items-start gap-2.5 p-2.5 rounded-xl bg-[var(--wms-surface)] border border-[var(--wms-border-strong)] cursor-pointer hover:border-[var(--wms-accent-border)] transition">
            <input
              v-model="form.subir_a_gdrive"
              type="checkbox"
              class="mt-0.5 w-4 h-4 rounded border-[var(--wms-border-strong)] text-[var(--wms-accent)]"
            />
            <div class="min-w-0 flex-1">
              <p class="text-xs sm:text-sm font-bold wms-text">
                Subir snapshot de BD a Google Drive
              </p>
              <p class="text-[11px] wms-text-muted">
                Guarda copia versionada en <code>{{ config?.gdrive_folder_name || 'DafangWMS_Backups' }}/db/</code>
                <span v-if="!driveConectado" class="text-amber-700 dark:text-amber-300 font-semibold">
                  · Requiere conectar Google Drive
                </span>
              </p>
            </div>
          </label>

          <label class="flex items-start gap-2.5 p-2.5 rounded-xl bg-[var(--wms-surface)] border border-[var(--wms-border-strong)] cursor-pointer hover:border-[var(--wms-accent-border)] transition">
            <input
              v-model="form.sincronizar_imagenes"
              type="checkbox"
              class="mt-0.5 w-4 h-4 rounded border-[var(--wms-border-strong)] text-[var(--wms-accent)]"
            />
            <div class="min-w-0 flex-1">
              <p class="text-xs sm:text-sm font-bold wms-text">
                Sincronizar fotos <code>static/images</code> en Google Drive (incremental)
              </p>
              <p class="text-[11px] wms-text-muted">
                {{ almacenamiento?.imagenes_archivos ?? 0 }} archivos ({{ formatearBytes(almacenamiento?.imagenes_bytes) }}) ·
                Solo sube archivos nuevos o modificados sin duplicar espacio ni llenar el disco del servidor.
              </p>
            </div>
          </label>

          <label class="flex items-start gap-2.5 p-2.5 rounded-xl bg-[var(--wms-surface)] border border-[var(--wms-border-strong)] cursor-pointer hover:border-[var(--wms-accent-border)] transition">
            <input
              v-model="form.sincronizar_firmas_legacy"
              type="checkbox"
              class="mt-0.5 w-4 h-4 rounded border-[var(--wms-border-strong)] text-[var(--wms-accent)]"
            />
            <div class="min-w-0 flex-1">
              <p class="text-xs sm:text-sm font-bold wms-text">
                Sincronizar firmas históricas <code>Facturas_Firmadas</code> en Google Drive (incremental)
              </p>
              <p class="text-[11px] wms-text-muted">
                {{ almacenamiento?.firmas_legacy_archivos ?? 0 }} archivos ({{ formatearBytes(almacenamiento?.firmas_legacy_bytes) }}) ·
                Archivo histórico (casi no cambia tras la primera sincronización).
              </p>
            </div>
          </label>
        </div>
      </div>

      <!-- Retention -->
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div>
          <label for="retencion-local" class="wms-label">Retención local (copias de BD)</label>
          <input
            id="retencion-local"
            v-model.number="form.retencion_local"
            type="number"
            min="1"
            max="90"
            required
            class="wms-input tabular-nums"
          />
          <p class="text-[11px] wms-text-subtle mt-1">
            Conserva los últimos N archivos <code>dafang_db_*.sql.gz</code> en el VPS.
          </p>
        </div>
        <div>
          <label for="retencion-gdrive" class="wms-label">Retención en Drive (copias de BD)</label>
          <input
            id="retencion-gdrive"
            v-model.number="form.retencion_gdrive"
            type="number"
            min="1"
            max="365"
            required
            class="wms-input tabular-nums"
          />
          <p class="text-[11px] wms-text-subtle mt-1">
            Las fotos sincronizadas en <code>archivos/</code> nunca se borran automáticamente por seguridad.
          </p>
        </div>
      </div>

      <div class="flex flex-col-reverse sm:flex-row sm:items-center justify-between gap-2 pt-2 border-t border-[var(--wms-divider)]">
        <AppButton
          v-if="(almacenamiento?.archivos_sincronizados_drive || 0) > 0"
          variant="ghost"
          size="xs"
          icon="refresh"
          :loading="reiniciando"
          @click="reiniciarIndice"
        >
          Reiniciar índice incremental ({{ almacenamiento.archivos_sincronizados_drive }} fotos)
        </AppButton>
        <div v-else />

        <AppButton
          type="submit"
          variant="primary"
          size="sm"
          icon="check"
          :loading="guardando"
        >
          Guardar configuración
        </AppButton>
      </div>
    </form>
  </section>
</template>
