<script setup>
import { computed, ref, watch } from 'vue'
import { authService } from '../../services/authService'
import { useToast } from '../../composables/useToast'
import { useConfirm } from '../../composables/useConfirm'
import AppButton from '../ui/AppButton.vue'
import AppIcon from '../ui/AppIcon.vue'
import StatusBadge from '../ui/StatusBadge.vue'

const props = defineProps({
  horario: { type: Object, default: null },
  cargando: { type: Boolean, default: false },
})

const emit = defineEmits(['actualizado'])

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

const editando = ref(false)
const guardando = ref(false)
const cambiandoBloqueo = ref(false)

const form = ref({
  habilitado: false,
  hora_inicio: '08:00',
  hora_fin: '18:00',
  dias_semana: [0, 1, 2, 3, 4],
})

function sincronizarFormulario(origen) {
  if (!origen) return
  form.value = {
    habilitado: Boolean(origen.habilitado),
    hora_inicio: origen.hora_inicio || '08:00',
    hora_fin: origen.hora_fin || '18:00',
    dias_semana: Array.isArray(origen.dias_semana) ? [...origen.dias_semana] : [0, 1, 2, 3, 4],
  }
}

watch(
  () => props.horario,
  (val) => {
    if (val && !editando.value) {
      sincronizarFormulario(val)
    }
  },
  { immediate: true },
)

function formatearHora12(hhmm) {
  if (!hhmm || !hhmm.includes(':')) return hhmm || '—'
  const [hStr, mStr] = hhmm.split(':')
  const h = Number(hStr)
  const m = Number(mStr)
  if (Number.isNaN(h) || Number.isNaN(m)) return hhmm
  const periodo = h < 12 ? 'AM' : 'PM'
  const h12 = h % 12 || 12
  return `${String(h12).padStart(2, '0')}:${String(m).padStart(2, '0')} ${periodo}`
}

const bloqueoTotalActivo = computed(() => Boolean(props.horario?.bloqueo_total))

const resumenTexto = computed(() => {
  if (!props.horario) return 'Cargando configuración...'
  if (props.horario.bloqueo_total) {
    const detalleHorario = props.horario.habilitado
      ? `Horario guardado: ${props.horario.dias_texto || ''} · ${formatearHora12(props.horario.hora_inicio)} a ${formatearHora12(props.horario.hora_fin)}`
      : 'Al reabrir volverá al acceso sin horario.'
    return `Cierre total activo: ningún visor (salvo exceptuados) puede iniciar sesión ni operar. ${detalleHorario}`
  }
  if (!props.horario.habilitado) {
    return 'Restricción desactivada · Los usuarios visores pueden ingresar a cualquier hora'
  }
  const dias = props.horario.dias_texto || 'Días configurados'
  return `${dias} · ${formatearHora12(props.horario.hora_inicio)} a ${formatearHora12(props.horario.hora_fin)}`
})

const badgeEstado = computed(() => {
  if (!props.horario) return null
  if (props.horario.bloqueo_total) {
    return { status: 'Cancelado', tone: 'danger', label: 'Cierre total activo' }
  }
  if (props.horario.habilitado) {
    return { status: 'Activo', tone: 'success', label: 'Horario activo' }
  }
  return { status: 'Inactivo', tone: 'neutral', label: 'Sin restricción' }
})

const rangoInvalido = computed(() => {
  if (!form.value.hora_inicio || !form.value.hora_fin) return true
  return form.value.hora_inicio >= form.value.hora_fin
})

function toggleDia(diaId) {
  const actual = new Set(form.value.dias_semana)
  if (actual.has(diaId)) {
    actual.delete(diaId)
  } else {
    actual.add(diaId)
  }
  form.value.dias_semana = Array.from(actual).sort((a, b) => a - b)
}

function abrirEdicion() {
  sincronizarFormulario(props.horario)
  editando.value = true
}

function cancelarEdicion() {
  sincronizarFormulario(props.horario)
  editando.value = false
}

async function alternarBloqueoTotal() {
  const activar = !bloqueoTotalActivo.value
  if (activar) {
    const ok = await confirm({
      titulo: 'Cerrar acceso a usuarios visores',
      mensaje:
        'Se restringirá por completo el inicio de sesión y se cerrarán las sesiones activas de todos los visores (excepto los que tengan marcada la excepción individual), sin importar el horario configurado.',
      confirmarTexto: 'Sí, cerrar acceso',
      cancelarTexto: 'Cancelar',
      variante: 'danger',
    })
    if (!ok) return
  }

  cambiandoBloqueo.value = true
  try {
    const actualizado = await authService.actualizarBloqueoTotalVisores(activar)
    emit('actualizado', actualizado)
    toastSuccess(
      activar
        ? 'Acceso cerrado para visores (almacén cerrado).'
        : 'Acceso reabierto según la configuración de horario.',
    )
  } catch (err) {
    toastCatch(err, 'No se pudo cambiar el estado de cierre total.')
  } finally {
    cambiandoBloqueo.value = false
  }
}

async function guardar() {
  if (rangoInvalido.value) {
    toastWarning('La hora de inicio debe ser menor que la hora de cierre.')
    return
  }
  if (form.value.habilitado && form.value.dias_semana.length === 0) {
    toastWarning('Selecciona al menos un día de la semana.')
    return
  }

  guardando.value = true
  try {
    const actualizado = await authService.actualizarHorarioVisores({
      habilitado: form.value.habilitado,
      hora_inicio: form.value.hora_inicio,
      hora_fin: form.value.hora_fin,
      dias_semana: form.value.dias_semana,
    })
    emit('actualizado', actualizado)
    editando.value = false
    toastSuccess(
      actualizado.habilitado
        ? 'Horario para visores guardado y activado.'
        : 'Restricción horaria para visores desactivada.',
    )
  } catch (err) {
    toastCatch(err, 'No se pudo guardar el horario de visores.')
  } finally {
    guardando.value = false
  }
}
</script>

<template>
  <div
    :class="[
      'wms-card p-4 sm:p-5 space-y-4 transition-colors',
      bloqueoTotalActivo ? 'border-rose-300 dark:border-rose-500/45' : '',
    ]"
  >
    <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
      <div class="flex items-start gap-3 min-w-0">
        <div
          :class="[
            'w-10 h-10 rounded-xl flex items-center justify-center shrink-0 border',
            bloqueoTotalActivo
              ? 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/35'
              : 'wms-pill-accent',
          ]"
        >
          <AppIcon :name="bloqueoTotalActivo ? 'lock' : 'clock'" :size="19" />
        </div>
        <div class="min-w-0 space-y-1">
          <div class="flex flex-wrap items-center gap-2">
            <h3 class="text-sm sm:text-base font-extrabold wms-text tracking-tight">
              Horario de Acceso — Usuarios Visores
            </h3>
            <StatusBadge
              v-if="badgeEstado"
              :status="badgeEstado.status"
              :tone="badgeEstado.tone"
              size="xs"
            >
              {{ badgeEstado.label }}
            </StatusBadge>
          </div>
          <p
            :class="[
              'text-xs sm:text-sm',
              bloqueoTotalActivo ? 'text-rose-700 dark:text-rose-300 font-semibold' : 'wms-text-muted',
            ]"
          >
            {{ cargando && !horario ? 'Cargando horario...' : resumenTexto }}
          </p>
          <p v-if="horario?.hora_servidor_12h" class="text-[11px] wms-text-subtle">
            Reloj actual del servidor: <strong class="wms-text-secondary">{{ horario.hora_servidor_12h }}</strong>
            <span v-if="horario.zona_horaria_servidor"> · {{ horario.zona_horaria_servidor }}</span>
          </p>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2 shrink-0">
        <AppButton
          :variant="bloqueoTotalActivo ? 'success-soft' : 'danger-soft'"
          size="sm"
          :icon="bloqueoTotalActivo ? 'unlock' : 'lock'"
          :loading="cambiandoBloqueo"
          :disabled="cargando && !horario"
          @click="alternarBloqueoTotal"
        >
          {{ bloqueoTotalActivo ? 'Reabrir acceso visores' : 'Cerrar acceso (Sin almacén)' }}
        </AppButton>

        <AppButton
          v-if="!editando"
          variant="secondary"
          size="sm"
          icon="edit"
          :disabled="cargando && !horario"
          @click="abrirEdicion"
        >
          Configurar horario
        </AppButton>
        <AppButton
          v-else
          variant="ghost"
          size="sm"
          icon="x"
          @click="cancelarEdicion"
        >
          Cerrar
        </AppButton>
      </div>
    </div>

    <form v-if="editando" @submit.prevent="guardar" class="wms-subcard p-4 space-y-4">
      <label class="flex items-start gap-2.5 cursor-pointer select-none">
        <input
          v-model="form.habilitado"
          type="checkbox"
          class="mt-0.5 w-4 h-4 rounded border-[var(--wms-border-strong)] bg-[var(--wms-input-bg)] text-[var(--wms-accent)]"
        />
        <span>
          <span class="block text-sm font-bold wms-text">
            Activar horario permitido para usuarios con rol Visor
          </span>
          <span class="block text-xs wms-text-muted mt-0.5">
            Fuera de este horario se bloqueará el inicio de sesión y se cerrarán automáticamente las sesiones activas de visores no exceptuados. No afecta a Administradores ni Clientes/Brokers.
          </span>
        </span>
      </label>

      <div class="space-y-2">
        <span class="wms-label">Días permitidos</span>
        <div class="flex flex-wrap gap-1.5">
          <button
            v-for="dia in DIAS"
            :key="dia.id"
            type="button"
            :title="dia.largo"
            @click="toggleDia(dia.id)"
            :class="[
              'px-3 py-1.5 rounded-xl border text-xs font-bold transition cursor-pointer',
              form.dias_semana.includes(dia.id)
                ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] border-transparent shadow-xs'
                : 'bg-[var(--wms-surface)] text-[var(--wms-text-muted)] border-[var(--wms-border-strong)] hover:text-[var(--wms-text)]',
            ]"
          >
            {{ dia.corto }}
          </button>
        </div>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
        <div>
          <label for="horario-inicio" class="wms-label">Hora de inicio (servidor)</label>
          <input
            id="horario-inicio"
            v-model="form.hora_inicio"
            type="time"
            required
            class="wms-input tabular-nums"
          />
        </div>
        <div>
          <label for="horario-fin" class="wms-label">Hora de cierre (servidor)</label>
          <input
            id="horario-fin"
            v-model="form.hora_fin"
            type="time"
            required
            class="wms-input tabular-nums"
          />
        </div>
      </div>

      <p
        v-if="rangoInvalido"
        class="text-xs font-semibold text-rose-600 dark:text-rose-400"
      >
        La hora de inicio debe ser menor que la hora de cierre (rango dentro del mismo día).
      </p>

      <div class="flex flex-col-reverse sm:flex-row sm:items-center justify-end gap-2 pt-1">
        <AppButton variant="secondary" size="sm" @click="cancelarEdicion">
          Cancelar
        </AppButton>
        <AppButton
          type="submit"
          variant="primary"
          size="sm"
          :loading="guardando"
          :disabled="rangoInvalido"
        >
          {{ guardando ? 'Guardando...' : 'Guardar horario' }}
        </AppButton>
      </div>
    </form>
  </div>
</template>
