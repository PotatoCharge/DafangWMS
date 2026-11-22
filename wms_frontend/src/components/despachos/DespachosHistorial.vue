<script setup>
import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useAuthStore } from '../../stores/auth'
import { useDataStore } from '../../stores/data'
import { despachosService } from '../../services/despachosService'
import { normalizarTextoBusqueda } from '../../utils/facturas'
import { useDebouncedValue } from '../../composables/useDebouncedValue'
import { useToast } from '../../composables/useToast'
import { useConfirm } from '../../composables/useConfirm'
import AppIcon from '../ui/AppIcon.vue'
import AppButton from '../ui/AppButton.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import EmptyState from '../ui/EmptyState.vue'
import Paginador from '../ui/Paginador.vue'
import CalendarioSelector from '../ui/CalendarioSelector.vue'

const emit = defineEmits(['abrir-detalle', 'nuevo-viaje'])

const auth = useAuthStore()
const dataStore = useDataStore()
const { toastSuccess, toastCatch } = useToast()
const { confirmarEliminar } = useConfirm()

const {
  historial,
  historialTotal,
  historialSkip,
  historialLimit,
  historialLoading,
  historialLoaded,
  historialQ,
  historialFecha,
} = storeToRefs(dataStore)

const puedeEliminar = computed(() => auth.tienePermiso('eliminar'))

const filtroQ = ref(historialQ.value || '')
const qDebounced = useDebouncedValue(filtroQ, 300)
const fechaSeleccionada = ref(historialFecha.value || '')

watch(historialFecha, (nuevaFecha) => {
  if (nuevaFecha !== undefined && nuevaFecha !== fechaSeleccionada.value) {
    fechaSeleccionada.value = nuevaFecha
  }
})

function hoyISO() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function formatearFecha(fechaISO) {
  if (!fechaISO || fechaISO === 'N/A') return fechaISO || 'N/A'
  const partes = String(fechaISO).split('-')
  if (partes.length !== 3) return fechaISO
  return `${partes[2]}/${partes[1]}/${partes[0]}`
}

function moverDia(delta) {
  const base = fechaSeleccionada.value
    ? (() => {
        const [y, m, d] = fechaSeleccionada.value.split('-').map(Number)
        return new Date(y, m - 1, d)
      })()
    : new Date()
  base.setDate(base.getDate() + delta)
  fechaSeleccionada.value = `${base.getFullYear()}-${String(base.getMonth() + 1).padStart(2, '0')}-${String(base.getDate()).padStart(2, '0')}`
}

async function cargar(skip = 0) {
  await dataStore.cargarHistorial({
    skip,
    q: qDebounced.value,
    fecha: fechaSeleccionada.value,
  })
}

watch([qDebounced, fechaSeleccionada], () => {
  if (!historialLoaded.value) return
  cargar(0)
})

const despachosConCoincidencias = computed(() => {
  const q = normalizarTextoBusqueda(qDebounced.value)
  return historial.value.map((d) => {
    if (!q) return { ...d, info_busqueda: null }
    const facturas = (d.facturas || []).filter((f) => normalizarTextoBusqueda(f).includes(q))
    const clientes = (d.clientes || []).filter((c) => normalizarTextoBusqueda(c).includes(q))
    return {
      ...d,
      info_busqueda: facturas.length || clientes.length ? { facturas, clientes } : null,
    }
  })
})

async function eliminarDespacho(codigo) {
  const ok = await confirmarEliminar({
    titulo: `Eliminar despacho ${codigo}`,
    mensaje:
      'Todas las facturas cargadas en este viaje regresarán automáticamente al inventario disponible del galpón.',
    confirmarTexto: 'Eliminar despacho',
  })
  if (!ok) return

  try {
    await despachosService.eliminar(codigo)
    dataStore.facturasLoaded = false
    toastSuccess(`Despacho ${codigo} eliminado`)
    await cargar(historialSkip.value)
  } catch (err) {
    toastCatch(err, 'No se pudo eliminar el despacho.')
  }
}
</script>

<template>
  <div class="space-y-4">
    <!-- Filters -->
    <section class="wms-card p-3.5 sm:p-4 space-y-3">
      <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <!-- Date controls -->
        <div class="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            @click="moverDia(-1)"
            class="h-10 w-9 rounded-xl border border-[var(--wms-border-strong)] bg-[var(--wms-surface-2)] hover:bg-[var(--wms-surface-3)] wms-text-secondary flex items-center justify-center cursor-pointer transition"
            title="Día anterior"
          >
            <AppIcon name="chevron-left" :size="16" />
          </button>

          <CalendarioSelector v-model="fechaSeleccionada" />

          <button
            type="button"
            @click="moverDia(1)"
            class="h-10 w-9 rounded-xl border border-[var(--wms-border-strong)] bg-[var(--wms-surface-2)] hover:bg-[var(--wms-surface-3)] wms-text-secondary flex items-center justify-center cursor-pointer transition"
            title="Día siguiente"
          >
            <AppIcon name="chevron-right" :size="16" />
          </button>

          <AppButton variant="secondary" size="sm" @click="fechaSeleccionada = hoyISO()">
            Hoy
          </AppButton>
          <AppButton v-if="fechaSeleccionada" variant="ghost" size="sm" @click="fechaSeleccionada = ''">
            Ver todos
          </AppButton>
        </div>

        <!-- Search input -->
        <div class="relative flex-1 lg:max-w-sm">
          <AppIcon name="search" :size="17" class="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--wms-text-muted)] pointer-events-none" />
          <input
            v-model="filtroQ"
            type="text"
            class="wms-input pl-10 pr-9"
            placeholder="Buscar código, factura o cliente..."
          />
          <button
            v-if="filtroQ"
            type="button"
            @click="filtroQ = ''"
            class="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 rounded-lg wms-text-muted hover:text-[var(--wms-text)] cursor-pointer"
          >
            <AppIcon name="x" :size="15" />
          </button>
        </div>
      </div>

      <p class="text-xs font-semibold wms-text-muted">
        {{
          fechaSeleccionada
            ? `Mostrando despachos del ${formatearFecha(fechaSeleccionada)}`
            : 'Mostrando todos los despachos registrados'
        }}
        <span v-if="historialTotal" class="text-[var(--wms-accent-text)]"> · {{ historialTotal }} registro(s)</span>
      </p>
    </section>

    <div v-if="historialLoading && historial.length === 0" class="wms-card p-10 text-center text-sm wms-text-muted">
      Cargando historial de despachos...
    </div>

    <EmptyState
      v-else-if="despachosConCoincidencias.length === 0"
      icon="despachos"
      :title="fechaSeleccionada ? `Sin despachos el ${formatearFecha(fechaSeleccionada)}` : 'Sin despachos registrados'"
      description="Ajusta la fecha o el filtro de búsqueda, o crea un nuevo viaje."
    >
      <div class="flex flex-wrap justify-center gap-2">
        <AppButton v-if="fechaSeleccionada || filtroQ" variant="secondary" size="sm" @click="fechaSeleccionada = ''; filtroQ = ''">
          Mostrar todos
        </AppButton>
        <AppButton v-if="auth.tienePermiso('crear')" variant="primary" size="sm" icon="plus" @click="emit('nuevo-viaje')">
          Nuevo viaje
        </AppButton>
      </div>
    </EmptyState>

    <div v-else class="wms-card overflow-hidden">
      <!-- Desktop Table -->
      <div class="hidden md:block overflow-x-auto">
        <table class="min-w-full wms-divide-y text-sm">
          <thead class="wms-thead">
            <tr>
              <th class="px-5 py-3 text-left">Código Despacho</th>
              <th class="px-5 py-3 text-left">Fecha / Hora</th>
              <th class="px-5 py-3 text-left">Responsable / Chofer</th>
              <th class="px-5 py-3 text-center">Cajas Movidas</th>
              <th class="px-5 py-3 text-center">Estado</th>
              <th class="px-5 py-3 text-right">Acciones</th>
            </tr>
          </thead>
          <tbody class="wms-divide-y">
            <tr
              v-for="d in despachosConCoincidencias"
              :key="d.id"
              class="wms-row-hover transition"
            >
              <td class="px-5 py-3.5">
                <button
                  type="button"
                  @click="emit('abrir-detalle', d.codigo_despacho)"
                  class="font-extrabold wms-link hover:underline cursor-pointer"
                >
                  {{ d.codigo_despacho }}
                </button>
                <div
                  v-if="d.info_busqueda"
                  class="mt-1 inline-flex flex-wrap gap-2 px-2 py-0.5 rounded-md bg-emerald-50 border border-emerald-200 text-emerald-700 dark:bg-emerald-500/12 dark:border-emerald-500/35 text-[11px] font-semibold dark:text-emerald-300"
                >
                  <span v-if="d.info_busqueda.facturas.length">
                    Fact: {{ d.info_busqueda.facturas.join(', ') }}
                  </span>
                  <span v-if="d.info_busqueda.clientes.length">
                    Cliente: {{ d.info_busqueda.clientes.join(', ') }}
                  </span>
                </div>
              </td>
              <td class="px-5 py-3.5 tabular-nums">
                <span class="font-medium wms-text">{{ formatearFecha(d.fecha) }}</span>
                <span class="text-xs wms-text-muted ml-1">{{ d.hora }}</span>
              </td>
              <td class="px-5 py-3.5">
                <span class="inline-flex px-2.5 py-1 rounded-lg bg-[var(--wms-surface-2)] border border-[var(--wms-border)] wms-text-secondary text-xs font-bold">
                  {{ d.responsable }}
                </span>
              </td>
              <td class="px-5 py-3.5 text-center font-extrabold text-emerald-600 dark:text-emerald-400 text-base tabular-nums">
                {{ d.total_cajas }}
              </td>
              <td class="px-5 py-3.5 text-center">
                <StatusBadge :status="d.estado" size="xs" />
              </td>
              <td class="px-5 py-3.5 text-right whitespace-nowrap">
                <div class="inline-flex items-center gap-1.5">
                  <AppButton
                    variant="secondary"
                    size="xs"
                    @click="emit('abrir-detalle', d.codigo_despacho)"
                  >
                    {{ d.estado === 'En Carga' ? 'Armar camión' : 'Ver detalle' }}
                  </AppButton>
                  <AppButton
                    v-if="puedeEliminar"
                    variant="danger-soft"
                    size="xs"
                    icon="trash"
                    @click="eliminarDespacho(d.codigo_despacho)"
                    title="Eliminar despacho"
                  />
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Mobile Cards -->
      <div class="md:hidden wms-divide-y">
        <div
          v-for="d in despachosConCoincidencias"
          :key="`mob-${d.id}`"
          class="p-4 space-y-3"
        >
          <div class="flex items-start justify-between gap-2">
            <div>
              <button
                type="button"
                @click="emit('abrir-detalle', d.codigo_despacho)"
                class="text-base font-extrabold wms-link cursor-pointer"
              >
                {{ d.codigo_despacho }}
              </button>
              <p class="text-xs wms-text-muted tabular-nums mt-0.5">
                {{ formatearFecha(d.fecha) }} · {{ d.hora }}
              </p>
            </div>
            <StatusBadge :status="d.estado" size="xs" />
          </div>

          <div class="flex items-center justify-between gap-2 bg-[var(--wms-surface-2)] border border-[var(--wms-border)] rounded-xl px-3 py-2 text-xs">
            <span class="font-bold wms-text-secondary truncate">{{ d.responsable }}</span>
            <span class="font-extrabold text-emerald-600 dark:text-emerald-400 shrink-0 tabular-nums">{{ d.total_cajas }} cajas</span>
          </div>

          <div
            v-if="d.info_busqueda"
            class="px-2.5 py-1.5 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-700 dark:bg-emerald-500/12 dark:border-emerald-500/35 text-xs font-semibold dark:text-emerald-300"
          >
            <span v-if="d.info_busqueda.facturas.length">Facturas: {{ d.info_busqueda.facturas.join(', ') }} </span>
            <span v-if="d.info_busqueda.clientes.length">Clientes: {{ d.info_busqueda.clientes.join(', ') }}</span>
          </div>

          <div class="flex items-center justify-between gap-2 pt-1">
            <AppButton
              :variant="d.estado === 'En Carga' ? 'primary' : 'secondary'"
              size="sm"
              class="flex-1"
              @click="emit('abrir-detalle', d.codigo_despacho)"
            >
              {{ d.estado === 'En Carga' ? 'Continuar armado' : 'Ver detalle y firmas' }}
            </AppButton>
            <AppButton
              v-if="puedeEliminar"
              variant="danger-soft"
              size="sm"
              icon="trash"
              @click="eliminarDespacho(d.codigo_despacho)"
              aria-label="Eliminar despacho"
            />
          </div>
        </div>
      </div>

      <div class="px-4 pb-4">
        <Paginador
          :total="historialTotal"
          :skip="historialSkip"
          :limit="historialLimit"
          :loading="historialLoading"
          @change="cargar"
        />
      </div>
    </div>
  </div>
</template>
