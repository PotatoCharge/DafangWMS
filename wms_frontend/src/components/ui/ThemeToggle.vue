<script setup>
import { computed } from 'vue'
import { useUiStore } from '../../stores/ui'
import AppIcon from './AppIcon.vue'

const props = defineProps({
  compact: {
    type: Boolean,
    default: false,
  },
})

const ui = useUiStore()
const esClaro = computed(() => ui.tema === 'light')
</script>

<template>
  <button
    type="button"
    @click="ui.toggleTema()"
    :title="esClaro ? 'Cambiar a modo Grafito oscuro' : 'Cambiar a modo Claro'"
    :aria-label="esClaro ? 'Cambiar a modo Grafito oscuro' : 'Cambiar a modo Claro'"
    :class="[
      'inline-flex items-center justify-center gap-1.5 rounded-xl border font-semibold transition cursor-pointer shrink-0',
      'bg-[var(--wms-surface-2)] border-[var(--wms-border-strong)] text-[var(--wms-text-secondary)] hover:bg-[var(--wms-surface-3)] hover:text-[var(--wms-text)]',
      compact ? 'h-9 px-2.5 text-xs' : 'h-9 px-3 text-xs',
    ]"
  >
    <AppIcon :name="esClaro ? 'moon' : 'sun'" :size="15" class="text-[var(--wms-accent-text)]" />
    <span>{{ esClaro ? 'Grafito' : 'Claro' }}</span>
  </button>
</template>
