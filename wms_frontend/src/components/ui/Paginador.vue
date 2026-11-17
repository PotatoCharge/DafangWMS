<script setup>
import { computed } from 'vue'
import AppIcon from './AppIcon.vue'

const props = defineProps({
  total: { type: Number, default: 0 },
  skip: { type: Number, default: 0 },
  limit: { type: Number, default: 30 },
  loading: { type: Boolean, default: false },
  desplazarArriba: { type: Boolean, default: true },
})

const emit = defineEmits(['change'])

const totalPaginas = computed(() => Math.max(1, Math.ceil((props.total || 0) / Math.max(1, props.limit))))
const paginaActual = computed(() => Math.min(totalPaginas.value, Math.floor((props.skip || 0) / Math.max(1, props.limit)) + 1))

const desde = computed(() => (props.total === 0 ? 0 : props.skip + 1))
const hasta = computed(() => Math.min(props.total, props.skip + props.limit))

const paginasVisibles = computed(() => {
  const totalPags = totalPaginas.value
  const actual = paginaActual.value
  if (totalPags <= 5) {
    return Array.from({ length: totalPags }, (_, idx) => idx + 1)
  }
  const res = [1]
  const inicio = Math.max(2, actual - 1)
  const fin = Math.min(totalPags - 1, actual + 1)
  if (inicio > 2) res.push('...')
  for (let p = inicio; p <= fin; p++) res.push(p)
  if (fin < totalPags - 1) res.push('...')
  res.push(totalPags)
  return res
})

function irAPagina(num) {
  if (props.loading) return
  if (num < 1 || num > totalPaginas.value || num === paginaActual.value) return
  emit('change', (num - 1) * props.limit)
  if (props.desplazarArriba && typeof window !== 'undefined') {
    window.scrollTo({ top: 0, behavior: 'auto' })
  }
}
</script>

<template>
  <div
    v-if="total > 0"
    class="flex flex-col sm:flex-row items-center justify-between gap-3 pt-4 border-t border-[var(--wms-divider)]"
  >
    <p class="text-xs sm:text-sm wms-text-muted tabular-nums">
      Mostrando <span class="font-bold wms-text">{{ desde }}–{{ hasta }}</span>
      de <span class="font-bold wms-text">{{ total }}</span> registros
    </p>

    <div v-if="totalPaginas > 1" class="flex items-center gap-1.5">
      <button
        type="button"
        :disabled="paginaActual <= 1 || loading"
        @click="irAPagina(paginaActual - 1)"
        class="inline-flex items-center justify-center min-h-[38px] min-w-[38px] px-2.5 rounded-xl border border-[var(--wms-border-strong)] bg-[var(--wms-surface-2)] text-[var(--wms-text-secondary)] hover:bg-[var(--wms-surface-3)] disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer text-xs font-semibold transition"
        aria-label="Página anterior"
      >
        <AppIcon name="chevron-left" :size="16" />
        <span class="hidden sm:inline ml-1">Anterior</span>
      </button>

      <div class="hidden sm:flex items-center gap-1">
        <template v-for="(item, idx) in paginasVisibles" :key="`${item}-${idx}`">
          <span v-if="item === '...'" class="px-2 text-xs wms-text-subtle">...</span>
          <button
            v-else
            type="button"
            :disabled="loading"
            @click="irAPagina(item)"
            :class="[
              'min-h-[38px] min-w-[38px] px-2.5 rounded-xl text-xs font-bold tabular-nums transition cursor-pointer',
              item === paginaActual
                ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] border border-transparent shadow-xs'
                : 'bg-[var(--wms-surface-2)] border border-[var(--wms-border-strong)] text-[var(--wms-text-secondary)] hover:bg-[var(--wms-surface-3)]',
            ]"
          >
            {{ item }}
          </button>
        </template>
      </div>

      <span class="sm:hidden px-3 py-1.5 text-xs font-bold wms-text bg-[var(--wms-surface-2)] border border-[var(--wms-border-strong)] rounded-xl tabular-nums">
        {{ paginaActual }} / {{ totalPaginas }}
      </span>

      <button
        type="button"
        :disabled="paginaActual >= totalPaginas || loading"
        @click="irAPagina(paginaActual + 1)"
        class="inline-flex items-center justify-center min-h-[38px] min-w-[38px] px-2.5 rounded-xl border border-[var(--wms-border-strong)] bg-[var(--wms-surface-2)] text-[var(--wms-text-secondary)] hover:bg-[var(--wms-surface-3)] disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer text-xs font-semibold transition"
        aria-label="Página siguiente"
      >
        <span class="hidden sm:inline mr-1">Siguiente</span>
        <AppIcon name="chevron-right" :size="16" />
      </button>
    </div>
  </div>
</template>
