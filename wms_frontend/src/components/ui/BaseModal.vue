<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import { registrarModalEscape, reservarZIndexModal } from '../../utils/modalStack'

const props = defineProps({
  modelValue: {
    type: Boolean,
    default: false,
  },
  title: {
    type: String,
    default: '',
  },
  subtitle: {
    type: String,
    default: '',
  },
  size: {
    type: String,
    default: 'md',
  },
  persistent: {
    type: Boolean,
    default: false,
  },
  showClose: {
    type: Boolean,
    default: true,
  },
  bodyClass: {
    type: String,
    default: '',
  },
  zIndex: {
    type: Number,
    default: null,
  },
})

const emit = defineEmits(['update:modelValue', 'close'])

const SIZE_CLASS = {
  sm: 'md:max-w-md',
  md: 'md:max-w-lg',
  lg: 'md:max-w-2xl',
  xl: 'md:max-w-4xl',
  full: 'md:max-w-5xl',
}

const maxWidthClass = computed(() => SIZE_CLASS[props.size] || SIZE_CLASS.md)

let bodyLocked = false

function lockBody() {
  if (bodyLocked) return
  bodyLocked = true
  const count = Number(document.body.dataset.modalLocks || 0) + 1
  document.body.dataset.modalLocks = String(count)
  document.body.style.overflow = 'hidden'
}

function unlockBody() {
  if (!bodyLocked) return
  bodyLocked = false
  const count = Math.max(0, Number(document.body.dataset.modalLocks || 1) - 1)
  document.body.dataset.modalLocks = String(count)
  if (count === 0) {
    document.body.style.overflow = ''
  }
}

let desregistrarEscape = null
const zIndexAsignado = ref(50)
let liberarZIndex = null
const zIndexEfectivo = computed(() => (props.zIndex != null ? props.zIndex : zIndexAsignado.value))

function cerrar() {
  if (props.persistent) return
  emit('update:modelValue', false)
  emit('close')
}

watch(
  () => props.modelValue,
  (abierto) => {
    if (abierto) {
      lockBody()
      if (props.zIndex == null && !liberarZIndex) {
        const { zIndex, liberar } = reservarZIndexModal()
        zIndexAsignado.value = zIndex
        liberarZIndex = liberar
      }
      if (!desregistrarEscape) {
        desregistrarEscape = registrarModalEscape(() => {
          if (props.modelValue && !props.persistent) {
            cerrar()
          }
        })
      }
    } else {
      unlockBody()
      desregistrarEscape?.()
      desregistrarEscape = null
      liberarZIndex?.()
      liberarZIndex = null
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  unlockBody()
  desregistrarEscape?.()
  desregistrarEscape = null
  liberarZIndex?.()
  liberarZIndex = null
})
</script>

<template>
  <Teleport to="body">
    <Transition name="fade">
      <div
        v-if="modelValue"
        class="fixed inset-0 flex items-end md:items-center justify-center bg-stone-950/55 dark:bg-black/70 backdrop-blur-[3px] md:p-4"
        :style="{ zIndex: zIndexEfectivo }"
        @click.self="cerrar"
        role="dialog"
        aria-modal="true"
      >
        <div
          :class="[
            'slide-up w-full bg-[var(--wms-surface)] text-[var(--wms-text)] shadow-2xl border border-[var(--wms-border-strong)] flex flex-col max-h-[92dvh] md:max-h-[90vh] rounded-t-3xl md:rounded-2xl overflow-hidden',
            maxWidthClass,
          ]"
        >
          <!-- Drag indicator on mobile -->
          <div class="md:hidden flex justify-center pt-2.5 pb-1 shrink-0">
            <div class="w-10 h-1.5 rounded-full bg-stone-300 dark:bg-stone-600" />
          </div>

          <header
            v-if="title || showClose || $slots.header"
            class="flex items-start justify-between gap-3 px-4 sm:px-6 py-3.5 sm:py-4 border-b border-[var(--wms-border)] bg-[var(--wms-surface-2)] shrink-0"
          >
            <div class="min-w-0 flex-1">
              <slot name="header">
                <h2 class="text-base sm:text-lg font-bold text-[var(--wms-text)] leading-tight truncate">
                  {{ title }}
                </h2>
                <p v-if="subtitle" class="mt-0.5 text-xs sm:text-sm text-[var(--wms-text-muted)]">
                  {{ subtitle }}
                </p>
              </slot>
            </div>
            <button
              v-if="showClose && !persistent"
              type="button"
              @click="cerrar"
              class="shrink-0 w-9 h-9 rounded-xl flex items-center justify-center text-[var(--wms-text-muted)] hover:text-[var(--wms-text)] hover:bg-[var(--wms-surface-3)] transition cursor-pointer"
              aria-label="Cerrar"
            >
              <AppIcon name="x" :size="18" />
            </button>
          </header>

          <div :class="['flex-1 overflow-y-auto px-4 sm:px-6 py-4', bodyClass]">
            <slot />
          </div>

          <footer
            v-if="$slots.footer"
            class="px-4 sm:px-6 py-3.5 bg-[var(--wms-surface-2)] border-t border-[var(--wms-border)] flex flex-col-reverse sm:flex-row sm:items-center sm:justify-end gap-2.5 shrink-0 pb-safe md:pb-3.5"
          >
            <slot name="footer" />
          </footer>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
