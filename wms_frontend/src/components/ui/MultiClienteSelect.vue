<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useDataStore } from '../../stores/data'
import AppIcon from './AppIcon.vue'

const props = defineProps({
  modelValue: {
    type: Array,
    default: () => [],
  },
})

const emit = defineEmits(['update:modelValue'])

const dataStore = useDataStore()
const raiz = ref(null)
const buscador = ref('')
const sugeridos = ref([])
const abierto = ref(false)
const buscando = ref(false)
let timer = null
let seqSugerencias = 0

async function cargarSugerencias(q) {
  const seq = ++seqSugerencias
  buscando.value = true
  try {
    const items = await dataStore.buscarClientes(q, 25)
    if (seq !== seqSugerencias) return
    sugeridos.value = items.filter((c) => !props.modelValue.includes(c.codigo))
  } catch {
    if (seq === seqSugerencias) sugeridos.value = []
  } finally {
    if (seq === seqSugerencias) buscando.value = false
  }
}

watch(buscador, (val) => {
  if (!abierto.value) return
  if (timer) window.clearTimeout(timer)
  timer = window.setTimeout(() => {
    cargarSugerencias(val)
  }, 220)
})

function alEnfocar() {
  abierto.value = true
  cargarSugerencias(buscador.value)
}

function agregarCliente(codigo) {
  if (!codigo || props.modelValue.includes(codigo)) return
  emit('update:modelValue', [...props.modelValue, codigo])
  buscador.value = ''
  abierto.value = false
}

function removerCliente(idx) {
  const copia = [...props.modelValue]
  copia.splice(idx, 1)
  emit('update:modelValue', copia)
}

function onClickOutside(e) {
  if (abierto.value && raiz.value && !raiz.value.contains(e.target)) {
    abierto.value = false
  }
}

onMounted(() => document.addEventListener('mousedown', onClickOutside))
onBeforeUnmount(() => {
  document.removeEventListener('mousedown', onClickOutside)
  if (timer) window.clearTimeout(timer)
})
</script>

<template>
  <div ref="raiz" class="rounded-2xl bg-[var(--wms-surface-2)] border border-[var(--wms-border-strong)] p-3.5 space-y-2.5">
    <label class="block text-xs font-bold uppercase tracking-wider text-[var(--wms-accent-text)]">
      Clientes / Brokers Asociados *
    </label>

    <div v-if="modelValue.length > 0" class="flex flex-wrap gap-2">
      <span
        v-for="(cod, idx) in modelValue"
        :key="cod"
        class="inline-flex items-center gap-1.5 bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] px-3 py-1 rounded-full text-xs font-bold shadow-xs"
      >
        <span>Cód: {{ cod }}</span>
        <button
          type="button"
          @click="removerCliente(idx)"
          class="p-0.5 rounded-full hover:bg-black/15 cursor-pointer"
          title="Quitar cliente"
        >
          <AppIcon name="x" :size="12" />
        </button>
      </span>
    </div>

    <div class="relative">
      <AppIcon name="search" :size="16" class="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--wms-text-muted)] pointer-events-none" />
      <input
        v-model="buscador"
        type="text"
        class="wms-input pl-9"
        placeholder="Buscar y agregar código o nombre (Ej: 32608)..."
        @focus="alEnfocar"
      />

      <div
        v-if="abierto && (buscando || sugeridos.length > 0)"
        class="absolute z-40 left-0 right-0 mt-1.5 max-h-48 overflow-y-auto wms-popover wms-divide-y"
      >
        <div v-if="buscando" class="px-3.5 py-2.5 text-xs wms-text-muted">
          Buscando clientes...
        </div>
        <button
          v-for="c in sugeridos"
          :key="c.id || c.codigo"
          type="button"
          @click="agregarCliente(c.codigo)"
          class="w-full text-left px-3.5 py-2.5 text-xs sm:text-sm hover:bg-[var(--wms-accent-soft)] flex items-center justify-between gap-2 cursor-pointer"
        >
          <span>
            <strong class="text-[var(--wms-accent-text)]">{{ c.codigo }}</strong>
            <span class="text-[var(--wms-text-secondary)]"> — {{ c.nombre }}</span>
          </span>
          <AppIcon name="plus" :size="15" class="text-[var(--wms-accent-text)]" />
        </button>
      </div>
    </div>

    <p class="text-xs wms-text-muted leading-snug">
      Puedes asignar múltiples códigos a este usuario. Solo verá las facturas de sus códigos asociados.
    </p>
  </div>
</template>
