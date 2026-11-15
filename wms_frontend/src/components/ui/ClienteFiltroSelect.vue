<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'

const props = defineProps({
  modelValue: {
    type: String,
    default: '',
  },
  clientes: {
    type: Array,
    default: () => [],
  },
  placeholder: {
    type: String,
    default: 'Todos los clientes...',
  },
})

const emit = defineEmits(['update:modelValue'])

const raiz = ref(null)
const abierto = ref(false)
const texto = ref('')
const indiceActivo = ref(0)

function formatoCliente(c) {
  if (!c) return ''
  return c.nombre ? `${c.codigo} — ${c.nombre}` : c.codigo
}

watch(
  () => [props.modelValue, props.clientes],
  () => {
    if (!props.modelValue) {
      if (!abierto.value) texto.value = ''
      return
    }
    const encontrado = props.clientes.find((c) => c.codigo === props.modelValue)
    texto.value = encontrado ? formatoCliente(encontrado) : props.modelValue
  },
  { immediate: true },
)

const filtrados = computed(() => {
  const q = texto.value.trim().toLowerCase()
  const lista = props.clientes || []
  if (!q || (props.modelValue && formatoCliente(lista.find((c) => c.codigo === props.modelValue)).toLowerCase() === q)) {
    return lista.slice(0, 60)
  }
  return lista
    .filter(
      (c) =>
        String(c.codigo || '').toLowerCase().includes(q) ||
        String(c.nombre || '').toLowerCase().includes(q),
    )
    .slice(0, 60)
})

function abrir() {
  abierto.value = true
  indiceActivo.value = 0
}

function cerrar() {
  abierto.value = false
  if (props.modelValue) {
    const encontrado = props.clientes.find((c) => c.codigo === props.modelValue)
    texto.value = encontrado ? formatoCliente(encontrado) : props.modelValue
  } else {
    texto.value = ''
  }
}

function alEscribir() {
  abierto.value = true
  indiceActivo.value = 0
  if (!texto.value.trim() && props.modelValue) {
    emit('update:modelValue', '')
  }
}

function seleccionar(cliente) {
  emit('update:modelValue', cliente.codigo)
  texto.value = formatoCliente(cliente)
  abierto.value = false
}

function limpiar() {
  texto.value = ''
  emit('update:modelValue', '')
  abierto.value = false
}

function mover(delta) {
  if (!abierto.value) {
    abrir()
    return
  }
  const max = filtrados.value.length - 1
  if (max < 0) return
  indiceActivo.value = Math.min(max, Math.max(0, indiceActivo.value + delta))
}

function elegirActual() {
  if (!abierto.value) return
  const item = filtrados.value[indiceActivo.value]
  if (item) seleccionar(item)
}

function onClickOutside(e) {
  if (abierto.value && raiz.value && !raiz.value.contains(e.target)) {
    cerrar()
  }
}

onMounted(() => document.addEventListener('mousedown', onClickOutside))
onBeforeUnmount(() => document.removeEventListener('mousedown', onClickOutside))
</script>

<template>
  <div ref="raiz" class="relative w-full">
    <div class="relative flex items-center">
      <AppIcon name="users" :size="16" class="absolute left-3 text-[var(--wms-text-muted)] pointer-events-none" />
      <input
        v-model="texto"
        type="text"
        autocomplete="off"
        :placeholder="placeholder"
        class="wms-input pl-9 pr-9"
        @focus="abrir"
        @input="alEscribir"
        @keydown.down.prevent="mover(1)"
        @keydown.up.prevent="mover(-1)"
        @keydown.enter.prevent="elegirActual"
        @keydown.esc.prevent="cerrar"
        @keydown.tab="cerrar"
      />
      <button
        v-if="modelValue || texto"
        type="button"
        @click="limpiar"
        class="absolute right-2 p-1.5 rounded-lg text-[var(--wms-text-muted)] hover:text-[var(--wms-text)] hover:bg-[var(--wms-surface-3)] cursor-pointer"
        title="Limpiar filtro"
      >
        <AppIcon name="x" :size="14" />
      </button>
    </div>

    <div
      v-if="abierto"
      class="absolute z-40 left-0 right-0 mt-1.5 max-h-64 overflow-y-auto wms-popover wms-divide-y"
    >
      <div v-if="filtrados.length === 0" class="px-3.5 py-3 text-xs wms-text-subtle">
        Sin clientes coincidentes
      </div>
      <button
        v-for="(cliente, idx) in filtrados"
        :key="cliente.codigo"
        type="button"
        @mouseenter="indiceActivo = idx"
        @click="seleccionar(cliente)"
        :class="[
          'w-full text-left px-3.5 py-2.5 text-xs sm:text-sm flex items-center justify-between gap-2 cursor-pointer transition',
          idx === indiceActivo ? 'bg-[var(--wms-accent-soft)] text-[var(--wms-text)]' : 'text-[var(--wms-text-secondary)] hover:bg-[var(--wms-surface-3)]',
        ]"
      >
        <span class="truncate">
          <span class="font-bold text-[var(--wms-accent-text)]">{{ cliente.codigo }}</span>
          <span v-if="cliente.nombre" class="text-[var(--wms-text-secondary)]"> — {{ cliente.nombre }}</span>
        </span>
        <AppIcon v-if="cliente.codigo === modelValue" name="check" :size="15" class="text-[var(--wms-accent-text)] shrink-0" />
      </button>
    </div>
  </div>
</template>
