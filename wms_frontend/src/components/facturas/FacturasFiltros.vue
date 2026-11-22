<script setup>
import { computed, ref } from 'vue'
import { ESTADOS_FACTURA } from '../../config'
import AppIcon from '../ui/AppIcon.vue'
import ClienteFiltroSelect from '../ui/ClienteFiltroSelect.vue'

const props = defineProps({
  q: { type: String, default: '' },
  cliente: { type: String, default: '' },
  contenedor: { type: String, default: '' },
  estado: { type: String, default: '' },
  clientes: { type: Array, default: () => [] },
  contenedores: { type: Array, default: () => [] },
})

const emit = defineEmits([
  'update:q',
  'update:cliente',
  'update:contenedor',
  'update:estado',
  'limpiar',
])

const filtrosMovilAbiertos = ref(false)

const filtrosExtraCount = computed(() => {
  let n = 0
  if (props.cliente) n++
  if (props.contenedor) n++
  return n
})

const etiquetaClienteActivo = computed(() => {
  if (!props.cliente) return ''
  const found = (props.clientes || []).find((c) => c.codigo === props.cliente)
  return found?.nombre ? `${found.codigo} · ${found.nombre}` : props.cliente
})

const etiquetasActivas = computed(() => {
  const lista = []
  if (props.q.trim()) {
    lista.push({
      key: 'q',
      label: `Búsqueda: "${props.q.trim()}"`,
      quitar: () => emit('update:q', ''),
    })
  }
  if (props.cliente) {
    lista.push({
      key: 'cliente',
      label: `Cliente: ${etiquetaClienteActivo.value}`,
      quitar: () => emit('update:cliente', ''),
    })
  }
  if (props.contenedor) {
    lista.push({
      key: 'contenedor',
      label: `Contenedor: ${props.contenedor}`,
      quitar: () => emit('update:contenedor', ''),
    })
  }
  if (props.estado) {
    lista.push({
      key: 'estado',
      label: `Estado: ${props.estado}`,
      quitar: () => emit('update:estado', ''),
    })
  }
  return lista
})

function alternarEstado(valor) {
  emit('update:estado', props.estado === valor ? '' : valor)
}
</script>

<template>
  <section class="wms-card p-3.5 sm:p-4 space-y-3">
    <!-- Fila 1: Buscador + Cliente (escribible) + Contenedor -->
    <div class="grid grid-cols-1 lg:grid-cols-12 gap-2.5 items-center">
      <div class="lg:col-span-5 flex items-center gap-2">
        <div class="relative flex-1">
          <AppIcon
            name="search"
            :size="16"
            class="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--wms-text-muted)] pointer-events-none"
          />
          <input
            :value="q"
            type="text"
            class="wms-input pl-10 pr-9"
            placeholder="Buscar N° factura, cliente, código o mercancía..."
            @input="emit('update:q', $event.target.value)"
          />
          <button
            v-if="q"
            type="button"
            @click="emit('update:q', '')"
            class="absolute right-2 top-1/2 -translate-y-1/2 p-1.5 rounded-lg text-[var(--wms-text-muted)] hover:text-[var(--wms-text)] hover:bg-[var(--wms-surface-3)] cursor-pointer"
            title="Limpiar búsqueda"
            aria-label="Limpiar búsqueda"
          >
            <AppIcon name="x" :size="14" />
          </button>
        </div>

        <button
          type="button"
          @click="filtrosMovilAbiertos = !filtrosMovilAbiertos"
          class="lg:hidden inline-flex items-center gap-1.5 min-h-[42px] px-3 rounded-xl border text-xs font-bold cursor-pointer transition shrink-0"
          :class="
            filtrosMovilAbiertos || filtrosExtraCount > 0
              ? 'wms-pill-accent'
              : 'bg-[var(--wms-surface-2)] border-[var(--wms-border-strong)] wms-text-secondary'
          "
        >
          <AppIcon name="filter" :size="15" />
          <span>Filtros</span>
          <span
            v-if="filtrosExtraCount > 0"
            class="w-5 h-5 rounded-full bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] text-[11px] flex items-center justify-center tabular-nums"
          >
            {{ filtrosExtraCount }}
          </span>
        </button>
      </div>

      <div
        :class="[
          'grid-cols-1 sm:grid-cols-2 gap-2.5',
          filtrosMovilAbiertos ? 'grid lg:contents' : 'hidden lg:contents',
        ]"
      >
        <div class="lg:col-span-4">
          <ClienteFiltroSelect
            :model-value="cliente"
            :clientes="clientes"
            placeholder="Filtrar cliente (código o nombre)..."
            @update:model-value="emit('update:cliente', $event)"
          />
        </div>

        <div class="lg:col-span-3">
          <select
            :value="contenedor"
            class="wms-input"
            aria-label="Filtrar por contenedor"
            @change="emit('update:contenedor', $event.target.value)"
          >
            <option value="">Contenedor: Todos</option>
            <option v-for="cont in contenedores" :key="cont" :value="cont">
              Contenedor: {{ cont }}
            </option>
          </select>
        </div>
      </div>
    </div>

    <!-- Fila 2: Chips rápidos por estado -->
    <div class="flex items-center gap-1.5 overflow-x-auto no-scrollbar pb-0.5">
      <button
        type="button"
        @click="emit('update:estado', '')"
        :class="[
          'shrink-0 inline-flex items-center px-3 py-1 rounded-full text-xs font-semibold border cursor-pointer transition',
          !estado
            ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] border-[var(--wms-accent)]'
            : 'bg-[var(--wms-surface-2)] wms-text-secondary border-[var(--wms-border)] hover:border-[var(--wms-border-strong)]',
        ]"
      >
        Todos
      </button>

      <button
        v-for="est in ESTADOS_FACTURA"
        :key="est"
        type="button"
        @click="alternarEstado(est)"
        :class="[
          'shrink-0 inline-flex items-center px-3 py-1 rounded-full text-xs font-semibold border cursor-pointer transition',
          estado === est
            ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] border-[var(--wms-accent)]'
            : 'bg-[var(--wms-surface-2)] wms-text-secondary border-[var(--wms-border)] hover:border-[var(--wms-border-strong)]',
        ]"
      >
        {{ est }}
      </button>
    </div>

    <!-- Fila 3: Etiquetas removibles de filtros activos -->
    <div
      v-if="etiquetasActivas.length > 0"
      class="flex flex-wrap items-center gap-1.5 pt-2.5 border-t border-[var(--wms-divider)]"
    >
      <span
        v-for="tag in etiquetasActivas"
        :key="tag.key"
        class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-semibold wms-pill-accent max-w-full"
      >
        <span class="truncate">{{ tag.label }}</span>
        <button
          type="button"
          @click="tag.quitar()"
          class="shrink-0 opacity-75 hover:opacity-100 cursor-pointer leading-none"
          :aria-label="`Quitar filtro ${tag.label}`"
        >
          <AppIcon name="x" :size="12" />
        </button>
      </span>

      <button
        type="button"
        @click="emit('limpiar')"
        class="ml-auto text-xs font-bold wms-text-muted hover:text-[var(--wms-text)] hover:underline cursor-pointer px-1 py-0.5"
      >
        Limpiar todo
      </button>
    </div>
  </section>
</template>
