<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { normalizarTextoBusqueda } from '../../utils/facturas'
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
const inputEl = ref(null)
const abierto = ref(false)
const editando = ref(false)
const texto = ref('')
const indiceActivo = ref(0)

function formatoCliente(c) {
  if (!c) return ''
  return c.nombre ? `${c.codigo} — ${c.nombre}` : c.codigo
}

function sincronizarTextoDesdeModel() {
  if (!props.modelValue) {
    texto.value = ''
    return
  }
  const encontrado = (props.clientes || []).find((c) => c.codigo === props.modelValue)
  texto.value = encontrado ? formatoCliente(encontrado) : props.modelValue
}

watch(
  () => props.modelValue,
  () => {
    if (!editando.value) {
      sincronizarTextoDesdeModel()
    }
  },
  { immediate: true },
)

watch(
  () => props.clientes,
  () => {
    if (!editando.value && props.modelValue) {
      sincronizarTextoDesdeModel()
    }
  },
)

const filtrados = computed(() => {
  const q = normalizarTextoBusqueda(texto.value)
  const lista = props.clientes || []
  const seleccionado = props.modelValue
    ? lista.find((c) => c.codigo === props.modelValue)
    : null

  if (!q || (seleccionado && normalizarTextoBusqueda(formatoCliente(seleccionado)) === q)) {
    return lista.slice(0, 60)
  }

  const tokens = q.split(/\s+/).filter(Boolean)
  return lista
    .filter((c) => {
      const combinado = normalizarTextoBusqueda(`${c.codigo || ''} ${c.nombre || ''}`)
      return tokens.every((t) => combinado.includes(t))
    })
    .slice(0, 60)
})

watch(filtrados, (nuevaLista) => {
  if (indiceActivo.value >= nuevaLista.length) {
    indiceActivo.value = 0
  }
})

function abrir(e) {
  abierto.value = true
  indiceActivo.value = 0
  if (props.modelValue && e?.target && typeof e.target.select === 'function') {
    // Permite escribir otro cliente encima de inmediato sin tener que borrar carácter por carácter
    e.target.select()
  }
}

function cerrar() {
  abierto.value = false
  editando.value = false
  sincronizarTextoDesdeModel()
}

function alEscribir(e) {
  const nuevoValor = e.target.value
  texto.value = nuevoValor
  editando.value = true
  abierto.value = true
  indiceActivo.value = 0
  if (!nuevoValor.trim() && props.modelValue) {
    emit('update:modelValue', '')
  }
}

function seleccionar(cliente) {
  editando.value = false
  abierto.value = false
  texto.value = formatoCliente(cliente)
  emit('update:modelValue', cliente.codigo)
  inputEl.value?.blur()
}

function limpiar() {
  editando.value = false
  abierto.value = false
  texto.value = ''
  emit('update:modelValue', '')
}

function mover(delta) {
  if (!abierto.value) {
    abierto.value = true
    indiceActivo.value = 0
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

function onPointerDownOutside(e) {
  if (abierto.value && raiz.value && !raiz.value.contains(e.target)) {
    cerrar()
  }
}

onMounted(() => document.addEventListener('pointerdown', onPointerDownOutside))
onBeforeUnmount(() => document.removeEventListener('pointerdown', onPointerDownOutside))
</script>

<template>
  <div ref="raiz" class="relative w-full">
    <div class="relative flex items-center">
      <AppIcon name="users" :size="16" class="absolute left-3 text-[var(--wms-text-muted)] pointer-events-none" />
      <input
        ref="inputEl"
        :value="texto"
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
        @mousedown.prevent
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
        @mousedown.prevent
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
