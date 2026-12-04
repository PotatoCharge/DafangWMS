<script setup>
import { computed } from 'vue'
import { permisosParaRol, permisosPlantilla } from '../../composables/permisos'
import AppButton from '../ui/AppButton.vue'

const props = defineProps({
  modelValue: { type: Object, default: () => ({}) },
  rol: { type: String, default: 'visor' },
})

const emit = defineEmits(['update:modelValue'])

const permisos = computed(() => props.modelValue || {})

function actualizar(clave, event) {
  emit('update:modelValue', {
    ...permisos.value,
    [clave]: Boolean(event.target.checked),
  })
}

function aplicar(tipo) {
  if (props.rol === 'cliente') {
    emit('update:modelValue', permisosParaRol('cliente'))
    return
  }
  emit('update:modelValue', permisosPlantilla(tipo))
}

const MODULOS_CHECKS = [
  { key: 'mod_facturas', label: 'Facturas', siempre: true },
  { key: 'mod_faltantes', label: 'Faltantes (Incompletas / No recibidas)', siempre: true },
  { key: 'mod_contenedores', label: 'Contenedores', siempre: false },
  { key: 'mod_inventario', label: 'Recepción y conteo (Contenedores)', siempre: false },
  { key: 'mod_clientes', label: 'Clientes', siempre: false },
  { key: 'mod_despachos', label: 'Despachos', siempre: false },
  { key: 'mod_legacy', label: 'Histórico Legacy', siempre: true },
  { key: 'mod_usuarios', label: 'Usuarios', siempre: false },
]

const MEDIA_CHECKS = [
  { key: 'ver_foto_factura', label: 'Ver foto factura', highlight: false },
  { key: 'ver_foto_item', label: 'Ver foto de cajas', highlight: false },
  { key: 'ver_firmas', label: 'Ver firmas de clientes', highlight: true },
]

const EDICION_CHECKS = [
  { key: 'crear', label: 'Crear / Importar', danger: false },
  { key: 'editar', label: 'Editar y recibir cajas', danger: false },
  { key: 'eliminar', label: 'Eliminar registros / fotos', danger: true },
]
</script>

<template>
  <div
    v-if="rol !== 'admin'"
    class="wms-subcard p-4 space-y-4"
  >
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
      <h4 class="text-xs sm:text-sm font-extrabold wms-text">
        Permisos modulares del usuario
      </h4>
      <div class="flex flex-wrap gap-1.5">
        <AppButton variant="secondary" size="xs" @click="aplicar('lectura')">Solo lectura</AppButton>
        <AppButton v-if="rol !== 'cliente'" variant="secondary" size="xs" @click="aplicar('almacen')">Operador almacén</AppButton>
      </div>
    </div>

    <div class="space-y-2">
      <p class="text-xs font-bold uppercase tracking-wider text-[var(--wms-accent-text)]">1. Módulos visibles</p>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <label
          v-for="item in MODULOS_CHECKS.filter((m) => m.siempre || rol !== 'cliente')"
          :key="item.key"
          class="flex items-center gap-2.5 p-2.5 rounded-xl bg-[var(--wms-surface)] border border-[var(--wms-border-strong)] text-xs sm:text-sm font-semibold wms-text-secondary cursor-pointer hover:border-[var(--wms-accent-border)]"
        >
          <input
            type="checkbox"
            :checked="Boolean(permisos[item.key])"
            @change="actualizar(item.key, $event)"
            class="w-4 h-4 rounded border-[var(--wms-border-strong)] bg-[var(--wms-input-bg)] text-[var(--wms-accent)]"
          />
          <span>{{ item.label }}</span>
        </label>
      </div>
    </div>

    <div class="space-y-2">
      <p class="text-xs font-bold uppercase tracking-wider text-amber-700 dark:text-amber-300">2. Fotos y firmas</p>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <label
          v-for="item in MEDIA_CHECKS"
          :key="item.key"
          :class="[
            'flex items-center gap-2.5 p-2.5 rounded-xl border text-xs sm:text-sm font-semibold cursor-pointer',
            item.highlight
              ? 'bg-amber-50 border-amber-200 text-amber-900 dark:bg-amber-500/12 dark:border-amber-500/35 dark:text-amber-200'
              : 'bg-[var(--wms-surface)] border-[var(--wms-border-strong)] wms-text-secondary hover:border-[var(--wms-accent-border)]',
          ]"
        >
          <input
            type="checkbox"
            :checked="Boolean(permisos[item.key])"
            @change="actualizar(item.key, $event)"
            class="w-4 h-4 rounded border-[var(--wms-border-strong)] bg-[var(--wms-input-bg)] text-[var(--wms-accent)]"
          />
          <span>{{ item.label }}</span>
        </label>
      </div>
    </div>

    <div v-if="rol !== 'cliente'" class="space-y-2">
      <p class="text-xs font-bold uppercase tracking-wider text-emerald-700 dark:text-emerald-300">3. Acciones de edición</p>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <label
          v-for="item in EDICION_CHECKS"
          :key="item.key"
          :class="[
            'flex items-center gap-2.5 p-2.5 rounded-xl border text-xs sm:text-sm font-semibold cursor-pointer',
            item.danger
              ? 'bg-rose-50 border-rose-200 text-rose-800 dark:bg-rose-500/12 dark:border-rose-500/35 dark:text-rose-200'
              : 'bg-[var(--wms-surface)] border-[var(--wms-border-strong)] wms-text-secondary hover:border-[var(--wms-accent-border)]',
          ]"
        >
          <input
            type="checkbox"
            :checked="Boolean(permisos[item.key])"
            @change="actualizar(item.key, $event)"
            class="w-4 h-4 rounded border-[var(--wms-border-strong)] bg-[var(--wms-input-bg)] text-[var(--wms-accent)]"
          />
          <span>{{ item.label }}</span>
        </label>
      </div>
    </div>
  </div>
</template>
