<script setup>
import AppIcon from './AppIcon.vue'

defineProps({
  icon: {
    type: String,
    default: 'search',
  },
  title: {
    type: String,
    default: 'Sin resultados',
  },
  description: {
    type: String,
    default: '',
  },
  compact: {
    type: Boolean,
    default: false,
  },
})
</script>

<template>
  <div
    :class="[
      'flex flex-col items-center justify-center text-center bg-[var(--wms-surface)] border border-dashed border-[var(--wms-border-strong)] rounded-2xl',
      compact ? 'px-4 py-8' : 'px-6 py-12',
    ]"
  >
    <div class="w-12 h-12 rounded-2xl bg-[var(--wms-surface-2)] border border-[var(--wms-border)] text-[var(--wms-accent-text)] flex items-center justify-center mb-3">
      <AppIcon :name="icon" :size="24" />
    </div>
    <h3 class="text-sm sm:text-base font-bold text-[var(--wms-text)]">{{ title }}</h3>
    <p v-if="description" class="mt-1 text-xs sm:text-sm text-[var(--wms-text-muted)] max-w-md">
      {{ description }}
    </p>
    <div v-if="$slots.default" class="mt-4">
      <slot />
    </div>
  </div>
</template>
