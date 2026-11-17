<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'

const props = defineProps({
  modelValue: {
    type: String,
    default: '',
  },
  placeholder: {
    type: String,
    default: 'Todas las fechas',
  },
  allowClear: {
    type: Boolean,
    default: true,
  },
  align: {
    type: String,
    default: 'left',
  },
})

const emit = defineEmits(['update:modelValue'])

const root = ref(null)
const abierto = ref(false)

const MESES = [
  'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
  'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre',
]
const DIAS = ['Lu', 'Ma', 'Mi', 'Ju', 'Vi', 'Sá', 'Do']

function hoyISO() {
  const d = new Date()
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function parseISO(iso) {
  if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return null
  const [y, m, d] = iso.split('-').map(Number)
  return { y, m: m - 1, d }
}

const inicial = parseISO(props.modelValue)
const now = new Date()
const vistaAnio = ref(inicial ? inicial.y : now.getFullYear())
const vistaMes = ref(inicial ? inicial.m : now.getMonth())

watch(
  () => props.modelValue,
  (val) => {
    const p = parseISO(val)
    if (p) {
      vistaAnio.value = p.y
      vistaMes.value = p.m
    }
  },
)

const textoBoton = computed(() => {
  if (!props.modelValue) return props.placeholder
  const p = parseISO(props.modelValue)
  if (!p) return props.modelValue
  return `${String(p.d).padStart(2, '0')}/${String(p.m + 1).padStart(2, '0')}/${p.y}`
})

const celdas = computed(() => {
  const y = vistaAnio.value
  const m = vistaMes.value
  const primerDiaSemana = (new Date(y, m, 1).getDay() + 6) % 7
  const diasEnMes = new Date(y, m + 1, 0).getDate()

  const items = []
  for (let i = 0; i < primerDiaSemana; i++) {
    items.push({ key: `empty-${i}`, vacia: true, dia: '', iso: '' })
  }
  for (let d = 1; d <= diasEnMes; d++) {
    const iso = `${y}-${String(m + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`
    items.push({ key: iso, vacia: false, dia: d, iso })
  }
  return items
})

function cambiarMes(delta) {
  let nuevoMes = vistaMes.value + delta
  let nuevoAnio = vistaAnio.value
  if (nuevoMes < 0) {
    nuevoMes = 11
    nuevoAnio -= 1
  } else if (nuevoMes > 11) {
    nuevoMes = 0
    nuevoAnio += 1
  }
  vistaMes.value = nuevoMes
  vistaAnio.value = nuevoAnio
}

function seleccionar(celda) {
  if (celda.vacia) return
  emit('update:modelValue', celda.iso)
  abierto.value = false
}

function seleccionarHoy() {
  const hoy = hoyISO()
  emit('update:modelValue', hoy)
  abierto.value = false
}

function limpiar() {
  emit('update:modelValue', '')
  abierto.value = false
}

function onClickOutside(e) {
  if (abierto.value && root.value && !root.value.contains(e.target)) {
    abierto.value = false
  }
}

onMounted(() => document.addEventListener('mousedown', onClickOutside))
onBeforeUnmount(() => document.removeEventListener('mousedown', onClickOutside))
</script>

<template>
  <div ref="root" class="relative inline-block">
    <div class="flex items-center gap-1">
      <button
        type="button"
        @click="abierto = !abierto"
        :aria-expanded="abierto"
        class="inline-flex items-center gap-2 min-h-[40px] px-3 py-2 rounded-xl border text-xs sm:text-sm font-semibold transition cursor-pointer"
        :class="
          abierto || modelValue
            ? 'border-[var(--wms-accent-border)] text-[var(--wms-accent-text)] bg-[var(--wms-accent-soft)]'
            : 'border-[var(--wms-border-strong)] bg-[var(--wms-surface-2)] text-[var(--wms-text-secondary)] hover:bg-[var(--wms-surface-3)]'
        "
      >
        <AppIcon name="calendar" :size="16" class="text-[var(--wms-accent-text)]" />
        <span class="tabular-nums whitespace-nowrap">{{ textoBoton }}</span>
      </button>

      <button
        v-if="allowClear && modelValue"
        type="button"
        @click="limpiar"
        class="min-h-[40px] w-9 rounded-xl border border-[var(--wms-border-strong)] bg-[var(--wms-surface-2)] text-[var(--wms-text-muted)] hover:text-[var(--wms-text)] hover:bg-[var(--wms-surface-3)] flex items-center justify-center cursor-pointer transition"
        title="Quitar filtro de fecha"
        aria-label="Limpiar fecha"
      >
        <AppIcon name="x" :size="15" />
      </button>
    </div>

    <Transition name="fade">
      <div
        v-if="abierto"
        :class="[
          'absolute z-40 mt-2 w-[min(19rem,calc(100vw-2rem))] wms-popover p-3.5',
          align === 'right' ? 'right-0' : 'left-0',
        ]"
        role="dialog"
        aria-label="Seleccionar fecha"
      >
        <div class="flex items-center justify-between mb-3">
          <button
            type="button"
            @click="cambiarMes(-1)"
            class="w-8 h-8 rounded-lg hover:bg-[var(--wms-surface-3)] text-[var(--wms-text-secondary)] flex items-center justify-center cursor-pointer"
            aria-label="Mes anterior"
          >
            <AppIcon name="chevron-left" :size="17" />
          </button>
          <span class="text-sm font-bold text-[var(--wms-text)]">
            {{ MESES[vistaMes] }} {{ vistaAnio }}
          </span>
          <button
            type="button"
            @click="cambiarMes(1)"
            class="w-8 h-8 rounded-lg hover:bg-[var(--wms-surface-3)] text-[var(--wms-text-secondary)] flex items-center justify-center cursor-pointer"
            aria-label="Mes siguiente"
          >
            <AppIcon name="chevron-right" :size="17" />
          </button>
        </div>

        <div class="grid grid-cols-7 gap-1 text-center text-[11px] font-semibold text-[var(--wms-text-subtle)] mb-1.5">
          <span v-for="d in DIAS" :key="d">{{ d }}</span>
        </div>

        <div class="grid grid-cols-7 gap-1">
          <button
            v-for="celda in celdas"
            :key="celda.key"
            type="button"
            :disabled="celda.vacia"
            @click="seleccionar(celda)"
            :class="[
              'h-9 rounded-lg text-xs font-semibold tabular-nums transition',
              celda.vacia
                ? 'pointer-events-none opacity-0'
                : celda.iso === modelValue
                  ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] shadow-xs cursor-pointer'
                  : celda.iso === hoyISO()
                    ? 'wms-pill-accent hover:opacity-90 cursor-pointer'
                    : 'text-[var(--wms-text-secondary)] hover:bg-[var(--wms-surface-3)] cursor-pointer',
            ]"
          >
            {{ celda.dia }}
          </button>
        </div>

        <div class="flex items-center justify-between pt-3 mt-3 border-t border-[var(--wms-divider)] text-xs">
          <button
            type="button"
            @click="seleccionarHoy"
            class="font-bold wms-link cursor-pointer"
          >
            Hoy
          </button>
          <button
            v-if="allowClear && modelValue"
            type="button"
            @click="limpiar"
            class="font-semibold text-[var(--wms-text-muted)] hover:text-[var(--wms-text)] cursor-pointer"
          >
            Ver todas
          </button>
        </div>
      </div>
    </Transition>
  </div>
</template>
