<script setup>
import { computed, ref, watch } from 'vue'
import { facturasService } from '../../services/facturasService'
import { useDataStore } from '../../stores/data'
import { useToast } from '../../composables/useToast'
import BaseModal from '../ui/BaseModal.vue'
import AppButton from '../ui/AppButton.vue'
import StatusBadge from '../ui/StatusBadge.vue'

const props = defineProps({
  modelValue: {
    type: Boolean,
    default: false,
  },
  factura: {
    type: Object,
    default: null,
  },
})

const emit = defineEmits(['update:modelValue', 'recibida'])

const dataStore = useDataStore()
const { toastSuccess, toastWarning, toastCatch } = useToast()

const guardando = ref(false)
const cantidad = ref(1)

const esperada = computed(() => Number(props.factura?.cantidad_esperada) || 0)
const recibidaActual = computed(() => Number(props.factura?.cantidad_recibida) || 0)
const faltantes = computed(() => Math.max(0, esperada.value - recibidaActual.value))
const cantidadNum = computed(() => Number(cantidad.value) || 0)
const nuevoTotal = computed(() => recibidaActual.value + Math.max(0, cantidadNum.value))
const sobrantes = computed(() => Math.max(0, nuevoTotal.value - esperada.value))
const estadoResultante = computed(() =>
  nuevoTotal.value >= esperada.value ? 'Recibida' : 'Llegada Parcial',
)
const esCantidadValida = computed(() => {
  const n = Number(cantidad.value)
  return Number.isInteger(n) && n >= 1
})

watch(
  () => [props.modelValue, props.factura?.id],
  ([abierto]) => {
    if (abierto) {
      cantidad.value = faltantes.value > 0 ? faltantes.value : 1
    }
  },
  { immediate: true },
)

function ajustar(delta) {
  const actual = Number(cantidad.value) || 0
  cantidad.value = Math.max(1, actual + delta)
}

function completarFaltantes() {
  cantidad.value = faltantes.value > 0 ? faltantes.value : 1
}

function cerrar() {
  if (guardando.value) return
  emit('update:modelValue', false)
}

async function confirmar() {
  if (!props.factura?.id || guardando.value) return
  if (!esCantidadValida.value) {
    toastWarning('Ingresa una cantidad entera mayor o igual a 1 caja.')
    return
  }

  const cant = Number(cantidad.value)
  guardando.value = true
  try {
    const res = await facturasService.recibirFactura(props.factura.id, cant)
    dataStore.invalidarFactura(props.factura.id)
    dataStore.facturasLoaded = false
    toastSuccess(res?.mensaje || `Se recibieron ${cant} caja(s) de la factura #${props.factura.numero_factura}`)
    emit('recibida', res)
    emit('update:modelValue', false)
  } catch (err) {
    toastCatch(err, 'No se pudo registrar la recepción de cajas.')
  } finally {
    guardando.value = false
  }
}
</script>

<template>
  <BaseModal
    :model-value="modelValue"
    :title="`Recibir factura #${factura?.numero_factura || '—'}`"
    :subtitle="factura?.cliente ? `${factura.cliente}${factura.contenedor ? ` · Cont. ${factura.contenedor}` : ''}` : ''"
    size="sm"
    :persistent="guardando"
    @update:model-value="(val) => { if (!val) cerrar() }"
  >
    <form id="recibir-factura-form" @submit.prevent="confirmar" class="space-y-4">
      <div class="wms-subcard p-3 grid grid-cols-3 gap-2 text-center text-xs tabular-nums">
        <div>
          <p class="font-bold uppercase tracking-wide wms-text-muted">Esperadas</p>
          <p class="mt-0.5 text-base font-extrabold wms-text">{{ esperada }}</p>
        </div>
        <div>
          <p class="font-bold uppercase tracking-wide wms-text-muted">Recibidas</p>
          <p class="mt-0.5 text-base font-extrabold text-emerald-600 dark:text-emerald-400">{{ recibidaActual }}</p>
        </div>
        <div>
          <p class="font-bold uppercase tracking-wide wms-text-muted">Faltantes</p>
          <p
            :class="[
              'mt-0.5 text-base font-extrabold',
              faltantes > 0 ? 'text-rose-600 dark:text-rose-400' : 'wms-text-muted',
            ]"
          >
            {{ faltantes }}
          </p>
        </div>
      </div>

      <div class="space-y-1.5">
        <div class="flex items-center justify-between gap-2">
          <label class="wms-label mb-0">¿Cuántas cajas llegaron?</label>
          <button
            v-if="faltantes > 0 && cantidadNum !== faltantes"
            type="button"
            @click="completarFaltantes"
            class="text-xs font-bold text-[var(--wms-accent-text)] hover:underline cursor-pointer"
          >
            Completar ({{ faltantes }})
          </button>
        </div>

        <div class="flex items-center gap-2">
          <button
            type="button"
            :disabled="guardando || cantidadNum <= 1"
            @click="ajustar(-1)"
            class="w-10 h-10 rounded-xl border border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100 dark:border-rose-500/35 dark:bg-rose-500/12 dark:hover:bg-rose-500/20 dark:text-rose-300 font-extrabold text-lg disabled:opacity-40 cursor-pointer shrink-0"
            aria-label="Restar caja"
          >
            -
          </button>
          <input
            v-model.number="cantidad"
            type="number"
            min="1"
            step="1"
            required
            class="wms-input text-center text-base font-extrabold tabular-nums"
          />
          <button
            type="button"
            :disabled="guardando"
            @click="ajustar(1)"
            class="w-10 h-10 rounded-xl border border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100 dark:border-emerald-500/35 dark:bg-emerald-500/12 dark:hover:bg-emerald-500/20 dark:text-emerald-300 font-extrabold text-lg disabled:opacity-40 cursor-pointer shrink-0"
            aria-label="Sumar caja"
          >
            +
          </button>
        </div>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 rounded-xl bg-[var(--wms-surface-2)] border border-[var(--wms-border)] text-xs tabular-nums">
        <div>
          <span class="wms-text-muted">Total tras recibir: </span>
          <strong class="wms-text">{{ nuevoTotal }} / {{ esperada }}</strong>
          <span v-if="sobrantes > 0" class="ml-1 font-bold text-amber-600 dark:text-amber-400">
            (+{{ sobrantes }} sobrante{{ sobrantes === 1 ? '' : 's' }})
          </span>
        </div>
        <StatusBadge :status="estadoResultante" size="xs" />
      </div>
    </form>

    <template #footer>
      <AppButton variant="secondary" :disabled="guardando" @click="cerrar">
        Cancelar
      </AppButton>
      <AppButton
        type="submit"
        form="recibir-factura-form"
        variant="success"
        icon="check"
        :loading="guardando"
        :disabled="!esCantidadValida"
      >
        Confirmar recepción
      </AppButton>
    </template>
  </BaseModal>
</template>
