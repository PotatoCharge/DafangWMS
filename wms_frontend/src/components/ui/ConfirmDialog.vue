<script setup>
import { computed } from 'vue'
import { useUiStore } from '../../stores/ui'
import BaseModal from './BaseModal.vue'
import AppButton from './AppButton.vue'
import AppIcon from './AppIcon.vue'

const ui = useUiStore()
const state = computed(() => ui.confirmState)

const esPeligroso = computed(() => state.value.variante === 'danger')
const esAdvertencia = computed(() => state.value.variante === 'warning')
</script>

<template>
  <BaseModal
    :model-value="state.visible"
    size="sm"
    :show-close="false"
    :z-index="75"
    @update:model-value="(val) => { if (!val) ui.resolverConfirmacion(false) }"
  >
    <div class="flex items-start gap-3.5 pt-1">
      <div
        :class="[
          'w-11 h-11 rounded-2xl flex items-center justify-center shrink-0 border',
          esPeligroso
            ? 'bg-rose-50 text-rose-600 border-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/35'
            : esAdvertencia
              ? 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/35'
              : 'wms-pill-accent',
        ]"
      >
        <AppIcon :name="esPeligroso || esAdvertencia ? 'alert' : 'info'" :size="22" />
      </div>
      <div class="min-w-0 flex-1">
        <h3 class="text-base sm:text-lg font-bold text-[var(--wms-text)] leading-snug">
          {{ state.titulo }}
        </h3>
        <p class="mt-1.5 text-sm text-[var(--wms-text-secondary)] whitespace-pre-line leading-relaxed">
          {{ state.mensaje }}
        </p>
      </div>
    </div>

    <template #footer>
      <AppButton variant="secondary" @click="ui.resolverConfirmacion(false)">
        {{ state.cancelarTexto }}
      </AppButton>
      <AppButton
        :variant="esPeligroso ? 'danger' : esAdvertencia ? 'warning' : 'primary'"
        @click="ui.resolverConfirmacion(true)"
      >
        {{ state.confirmarTexto }}
      </AppButton>
    </template>
  </BaseModal>
</template>
