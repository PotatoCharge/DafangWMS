<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useAuthStore } from '../stores/auth'
import { useDataStore } from '../stores/data'
import { useUiStore } from '../stores/ui'
import { despachosService } from '../services/despachosService'
import AppIcon from '../components/ui/AppIcon.vue'
import DespachosHistorial from '../components/despachos/DespachosHistorial.vue'
import DespachoNuevo from '../components/despachos/DespachoNuevo.vue'
import DespachoDetalle from '../components/despachos/DespachoDetalle.vue'
import DespachoChoferes from '../components/despachos/DespachoChoferes.vue'
import DespachoBalance from '../components/despachos/DespachoBalance.vue'

const auth = useAuthStore()
const dataStore = useDataStore()
const ui = useUiStore()

const subVista = ref('historial')
const codigoDetalle = ref('')

watch(
  () => ui.resetNavegacionKey,
  () => {
    if (subVista.value !== 'historial') {
      subVista.value = 'historial'
    }
  },
)

const puedeCrear = computed(() => auth.tienePermiso('crear'))
const puedeVerFirmas = computed(() => auth.tienePermiso('ver_firmas'))

function abrirDetalle(codigo) {
  codigoDetalle.value = codigo
  subVista.value = 'detalle'
}

function alCrearViaje(codigo) {
  dataStore.cargarDespachos(true).catch(() => {})
  abrirDetalle(codigo)
}

function refrescarDespachos() {
  dataStore.cargarDespachos(true).catch(() => {})
}

onMounted(async () => {
  if (!dataStore.historialLoaded || !dataStore.choferesLoaded) {
    await dataStore.cargarDespachos()
  }
})
</script>

<template>
  <div class="space-y-5">
    <!-- Top Tabs & Global Export -->
    <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
      <div class="flex items-center gap-1 bg-[var(--wms-surface)] p-1 rounded-2xl border border-[var(--wms-border)] shadow-2xs w-full lg:w-auto overflow-x-auto no-scrollbar">
        <button
          type="button"
          @click="subVista = 'historial'"
          :class="[
            'flex-1 sm:flex-initial whitespace-nowrap shrink-0 inline-flex items-center justify-center gap-1.5 px-3 sm:px-3.5 py-2 rounded-xl text-xs sm:text-sm font-bold cursor-pointer transition border',
            subVista === 'historial' || subVista === 'detalle'
              ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] border-transparent shadow-xs'
              : 'text-[var(--wms-text-muted)] border-transparent hover:bg-[var(--wms-surface-2)] hover:text-[var(--wms-text)]',
          ]"
        >
          <AppIcon name="history" :size="15" />
          <span>Historial</span>
        </button>

        <button
          v-if="puedeCrear"
          type="button"
          @click="subVista = 'nuevo'"
          :class="[
            'flex-1 sm:flex-initial whitespace-nowrap shrink-0 inline-flex items-center justify-center gap-1.5 px-3 sm:px-3.5 py-2 rounded-xl text-xs sm:text-sm font-bold cursor-pointer transition border',
            subVista === 'nuevo'
              ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] border-transparent shadow-xs'
              : 'text-[var(--wms-text-muted)] border-transparent hover:bg-[var(--wms-surface-2)] hover:text-[var(--wms-text)]',
          ]"
        >
          <AppIcon name="plus" :size="15" />
          <span>Nuevo viaje</span>
        </button>

        <button
          type="button"
          @click="subVista = 'choferes'"
          :class="[
            'flex-1 sm:flex-initial whitespace-nowrap shrink-0 inline-flex items-center justify-center gap-1.5 px-3 sm:px-3.5 py-2 rounded-xl text-xs sm:text-sm font-bold cursor-pointer transition border',
            subVista === 'choferes'
              ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] border-transparent shadow-xs'
              : 'text-[var(--wms-text-muted)] border-transparent hover:bg-[var(--wms-surface-2)] hover:text-[var(--wms-text)]',
          ]"
        >
          <AppIcon name="users" :size="15" />
          <span>Choferes</span>
        </button>

        <button
          type="button"
          @click="subVista = 'balance'"
          :class="[
            'flex-1 sm:flex-initial whitespace-nowrap shrink-0 inline-flex items-center justify-center gap-1.5 px-3 sm:px-3.5 py-2 rounded-xl text-xs sm:text-sm font-bold cursor-pointer transition border',
            subVista === 'balance'
              ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] border-transparent shadow-xs'
              : 'text-[var(--wms-text-muted)] border-transparent hover:bg-[var(--wms-surface-2)] hover:text-[var(--wms-text)]',
          ]"
        >
          <AppIcon name="calendar" :size="15" />
          <span>Cierre diario</span>
        </button>
      </div>

      <a
        v-if="puedeVerFirmas"
        :href="despachosService.urlExcelFirmasGlobal()"
        target="_blank"
        rel="noopener"
        class="wms-btn-export w-full sm:w-auto shrink-0"
      >
        <AppIcon name="download" :size="15" class="text-emerald-600 dark:text-emerald-400" />
        <span>Excel global de firmas</span>
      </a>
    </div>

    <!-- Active Subview -->
    <DespachosHistorial
      v-if="subVista === 'historial'"
      @abrir-detalle="abrirDetalle"
      @nuevo-viaje="subVista = 'nuevo'"
    />

    <DespachoNuevo
      v-else-if="subVista === 'nuevo'"
      @creado="alCrearViaje"
      @cancelar="subVista = 'historial'"
    />

    <DespachoDetalle
      v-else-if="subVista === 'detalle'"
      :codigo="codigoDetalle"
      @volver="subVista = 'historial'"
      @recargar="refrescarDespachos"
    />

    <DespachoChoferes v-else-if="subVista === 'choferes'" />

    <DespachoBalance v-else-if="subVista === 'balance'" />
  </div>
</template>
