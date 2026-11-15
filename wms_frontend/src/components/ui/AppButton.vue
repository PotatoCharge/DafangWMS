<script setup>
import { computed } from 'vue'
import AppIcon from './AppIcon.vue'

const props = defineProps({
  variant: {
    type: String,
    default: 'primary',
  },
  size: {
    type: String,
    default: 'md',
  },
  type: {
    type: String,
    default: 'button',
  },
  loading: {
    type: Boolean,
    default: false,
  },
  disabled: {
    type: Boolean,
    default: false,
  },
  icon: {
    type: String,
    default: '',
  },
  block: {
    type: Boolean,
    default: false,
  },
})

const VARIANT_CLASSES = {
  primary:
    'bg-[#3b5bdb] hover:bg-[#364fc7] active:bg-[#2b4acb] dark:bg-[#4c6ef5] dark:hover:bg-[#5c7cfa] text-white shadow-xs focus-visible:ring-[#4c6ef5] border border-transparent',
  secondary:
    'bg-[var(--wms-surface-2)] text-[var(--wms-text)] hover:bg-[var(--wms-surface-3)] border border-[var(--wms-border-strong)] shadow-2xs focus-visible:ring-slate-400',
  danger:
    'bg-rose-600 text-white hover:bg-rose-700 dark:hover:bg-rose-500 active:bg-rose-800 shadow-xs focus-visible:ring-rose-500 border border-transparent',
  'danger-soft':
    'bg-rose-50 text-rose-700 hover:bg-rose-100 border border-rose-200 dark:bg-rose-500/12 dark:text-rose-300 dark:hover:bg-rose-500/20 dark:border-rose-500/30 focus-visible:ring-rose-400',
  success:
    'bg-emerald-600 text-white hover:bg-emerald-700 dark:hover:bg-emerald-500 active:bg-emerald-800 shadow-xs focus-visible:ring-emerald-500 border border-transparent',
  'success-soft':
    'bg-emerald-50 text-emerald-700 hover:bg-emerald-100 border border-emerald-200 dark:bg-emerald-500/12 dark:text-emerald-300 dark:hover:bg-emerald-500/20 dark:border-emerald-500/30 focus-visible:ring-emerald-400',
  warning:
    'bg-amber-50 text-amber-800 hover:bg-amber-100 border border-amber-300 dark:bg-amber-500/14 dark:text-amber-300 dark:hover:bg-amber-500/22 dark:border-amber-500/35 focus-visible:ring-amber-400',
  ghost:
    'bg-transparent text-[var(--wms-text-muted)] hover:bg-[var(--wms-surface-3)] hover:text-[var(--wms-text)] border border-transparent focus-visible:ring-slate-400',
}

const SIZE_CLASSES = {
  xs: 'min-h-[30px] px-2.5 py-1 text-xs rounded-lg gap-1.5',
  sm: 'min-h-[36px] px-3 py-1.5 text-xs sm:text-sm rounded-lg gap-1.5',
  md: 'min-h-[42px] px-4 py-2 text-sm rounded-xl gap-2',
  lg: 'min-h-[46px] px-5 py-2.5 text-base rounded-xl gap-2',
}

const buttonClasses = computed(() => [
  'inline-flex items-center justify-center font-semibold transition-all duration-150 select-none cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-1 disabled:opacity-55 disabled:cursor-not-allowed active:scale-[0.98]',
  VARIANT_CLASSES[props.variant] || VARIANT_CLASSES.primary,
  SIZE_CLASSES[props.size] || SIZE_CLASSES.md,
  props.block ? 'w-full' : '',
])
</script>

<template>
  <button
    :type="type"
    :disabled="disabled || loading"
    :class="buttonClasses"
  >
    <svg
      v-if="loading"
      class="animate-spin h-4 w-4 shrink-0"
      viewBox="0 0 24 24"
      fill="none"
    >
      <circle
        class="opacity-25"
        cx="12"
        cy="12"
        r="10"
        stroke="currentColor"
        stroke-width="3"
      />
      <path
        class="opacity-85"
        fill="currentColor"
        d="M4 12a8 8 0 0 1 8-8v3a5 5 0 0 0-5 5H4z"
      />
    </svg>
    <AppIcon v-else-if="icon" :name="icon" :size="size === 'xs' ? 14 : 16" />
    <slot />
  </button>
</template>
