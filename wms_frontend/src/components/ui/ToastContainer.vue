<script setup>
import { storeToRefs } from 'pinia'
import { useUiStore } from '../../stores/ui'
import AppIcon from './AppIcon.vue'

const ui = useUiStore()
const { toasts } = storeToRefs(ui)

const ESTILOS = {
  success:
    'bg-white/95 text-stone-900 border-emerald-200 dark:bg-[#1b221e]/95 dark:text-stone-100 dark:border-emerald-500/30',
  error:
    'bg-white/95 text-stone-900 border-rose-200 dark:bg-[#261a1b]/95 dark:text-stone-100 dark:border-rose-500/30',
  warning:
    'bg-white/95 text-stone-900 border-amber-200 dark:bg-[#251f16]/95 dark:text-stone-100 dark:border-amber-500/30',
  info:
    'bg-white/95 text-stone-900 border-stone-200 dark:bg-[#221f1c]/95 dark:text-stone-100 dark:border-stone-700',
}

const ICONOS = {
  success: 'check-circle',
  error: 'alert',
  warning: 'alert',
  info: 'info',
}

const ICONO_COLOR = {
  success: 'text-emerald-600 dark:text-emerald-400',
  error: 'text-rose-600 dark:text-rose-400',
  warning: 'text-amber-600 dark:text-amber-400',
  info: 'text-[var(--wms-accent-text)]',
}
</script>

<template>
  <Teleport to="body">
    <div
      class="fixed top-3 left-3 right-3 md:left-auto md:top-4 md:right-4 md:w-96 z-[80] flex flex-col gap-2 pointer-events-none pt-safe"
      aria-live="polite"
    >
      <TransitionGroup
        enter-active-class="transition duration-200 ease-out"
        enter-from-class="opacity-0 -translate-y-2 scale-95"
        enter-to-class="opacity-100 translate-y-0 scale-100"
        leave-active-class="transition duration-150 ease-in"
        leave-from-class="opacity-100 scale-100"
        leave-to-class="opacity-0 scale-95"
      >
        <div
          v-for="toast in toasts"
          :key="toast.id"
          :class="[
            'pointer-events-auto flex items-start gap-3 px-4 py-3 rounded-2xl border shadow-xl backdrop-blur-md text-sm',
            ESTILOS[toast.tipo] || ESTILOS.info,
          ]"
        >
          <AppIcon
            :name="ICONOS[toast.tipo] || 'info'"
            :size="18"
            :class="['mt-0.5 shrink-0', ICONO_COLOR[toast.tipo] || 'text-brand-400']"
          />
          <div class="min-w-0 flex-1">
            <p v-if="toast.titulo" class="font-bold text-xs uppercase tracking-wider opacity-90 mb-0.5">
              {{ toast.titulo }}
            </p>
            <p class="leading-snug break-words">{{ toast.mensaje }}</p>
          </div>
          <button
            type="button"
            @click="ui.cerrarToast(toast.id)"
            class="shrink-0 p-1 rounded-lg text-[var(--wms-text-muted)] hover:text-[var(--wms-text)] hover:bg-[var(--wms-surface-3)] transition cursor-pointer"
            aria-label="Cerrar notificación"
          >
            <AppIcon name="x" :size="15" />
          </button>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>
