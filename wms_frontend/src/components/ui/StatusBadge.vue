<script setup>
import { computed } from 'vue'

const props = defineProps({
  status: {
    type: String,
    default: '',
  },
  tone: {
    type: String,
    default: '',
  },
  size: {
    type: String,
    default: 'sm',
  },
})

const NEUTRAL_STYLE = {
  cls: 'bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800/80 dark:text-slate-300 dark:border-slate-700',
  dot: 'bg-slate-500 dark:bg-slate-400',
}
const SUCCESS_STYLE = {
  cls: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-500/12 dark:text-emerald-300 dark:border-emerald-500/30',
  dot: 'bg-emerald-600 dark:bg-emerald-400',
}
const WARNING_STYLE = {
  cls: 'bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-500/12 dark:text-amber-300 dark:border-amber-500/30',
  dot: 'bg-amber-600 dark:bg-amber-400',
}
const ORANGE_STYLE = {
  cls: 'bg-orange-50 text-orange-700 border-orange-200 dark:bg-orange-500/12 dark:text-orange-300 dark:border-orange-500/30',
  dot: 'bg-orange-600 dark:bg-orange-400',
}
const INFO_STYLE = {
  cls: 'bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-500/12 dark:text-sky-300 dark:border-sky-500/30',
  dot: 'bg-sky-600 dark:bg-sky-400',
}
const VIOLET_STYLE = {
  cls: 'bg-violet-50 text-violet-700 border-violet-200 dark:bg-violet-500/12 dark:text-violet-300 dark:border-violet-500/30',
  dot: 'bg-violet-600 dark:bg-violet-400',
}
const BRAND_STYLE = {
  cls: 'bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-500/14 dark:text-indigo-300 dark:border-indigo-500/30',
  dot: 'bg-indigo-600 dark:bg-indigo-400',
}
const DANGER_STYLE = {
  cls: 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-500/12 dark:text-rose-300 dark:border-rose-500/30',
  dot: 'bg-rose-600 dark:bg-rose-400',
}

const STATUS_MAP = {
  'No Llegado': NEUTRAL_STYLE,
  'No Recibido': DANGER_STYLE,
  'En Espera': NEUTRAL_STYLE,
  'Por Confirmar': INFO_STYLE,
  'Llegada Parcial': ORANGE_STYLE,
  'En Almacén': SUCCESS_STYLE,
  Recibida: SUCCESS_STYLE,
  'Recibido Completo': SUCCESS_STYLE,
  'Recibido Parcial': WARNING_STYLE,
  'En Carga': WARNING_STYLE,
  'Despacho Parcial': VIOLET_STYLE,
  'Despachado Parcial': VIOLET_STYLE,
  'Despachado Completo': BRAND_STYLE,
  'En Tránsito': WARNING_STYLE,
  'En Aduana': ORANGE_STYLE,
  Borrador: NEUTRAL_STYLE,
  Confirmado: SUCCESS_STYLE,
  Entregado: BRAND_STYLE,
  Cancelado: DANGER_STYLE,
  Firmado: SUCCESS_STYLE,
  'Sin Firma': WARNING_STYLE,
  Activo: SUCCESS_STYLE,
  Inactivo: NEUTRAL_STYLE,
}

const TONE_MAP = {
  neutral: NEUTRAL_STYLE,
  success: SUCCESS_STYLE,
  warning: WARNING_STYLE,
  danger: DANGER_STYLE,
  info: INFO_STYLE,
  brand: BRAND_STYLE,
}

const estilo = computed(() => {
  if (props.tone && TONE_MAP[props.tone]) return TONE_MAP[props.tone]
  return STATUS_MAP[props.status] || TONE_MAP.neutral
})
</script>

<template>
  <span
    :class="[
      'inline-flex items-center gap-1.5 font-semibold border rounded-full whitespace-nowrap leading-none',
      size === 'xs' ? 'px-2 py-0.5 text-[11px]' : 'px-2.5 py-1 text-xs',
      estilo.cls,
    ]"
  >
    <span :class="['h-1.5 w-1.5 rounded-full shrink-0', estilo.dot]" />
    <slot>{{ status || '—' }}</slot>
  </span>
</template>
