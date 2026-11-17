<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { ESTADOS_FACTURA } from '../config'
import { useAuthStore } from '../stores/auth'
import { useDataStore } from '../stores/data'
import { useUiStore } from '../stores/ui'
import { useDebouncedValue } from '../composables/useDebouncedValue'
import AppIcon from '../components/ui/AppIcon.vue'
import AppButton from '../components/ui/AppButton.vue'
import EmptyState from '../components/ui/EmptyState.vue'
import Paginador from '../components/ui/Paginador.vue'
import ClienteFiltroSelect from '../components/ui/ClienteFiltroSelect.vue'
import TarjetaFactura from '../components/facturas/TarjetaFactura.vue'
import FormularioFacturaManual from '../components/facturas/FormularioFacturaManual.vue'

const auth = useAuthStore()
const dataStore = useDataStore()
const ui = useUiStore()

const {
  facturas,
  facturasTotal,
  facturasSkip,
  facturasLimit,
  facturasLoading,
  facturasLoaded,
  facturasFiltros,
  opcionesFacturas,
} = storeToRefs(dataStore)

const subVista = ref('lista')
const filtrosMovilAbiertos = ref(false)

watch(
  () => ui.resetNavegacionKey,
  () => {
    if (subVista.value !== 'lista') {
      subVista.value = 'lista'
    }
  },
)

const opcionesContenedoresLista = computed(() => {
  if (opcionesFacturas.value.contenedores?.length) {
    return opcionesFacturas.value.contenedores
  }
  const set = new Set()
  for (const f of facturas.value) {
    if (f.contenedor && f.contenedor !== 'S/N') set.add(f.contenedor)
  }
  return [...set].sort()
})

const opcionesClientesLista = computed(() => {
  if (opcionesFacturas.value.clientes?.length) {
    return opcionesFacturas.value.clientes
  }
  const vistos = new Map()
  for (const f of facturas.value) {
    const clave = f.codigo_cliente || f.cliente
    if (clave && f.cliente && f.cliente !== 'Desconocido' && !vistos.has(clave)) {
      vistos.set(clave, {
        codigo: f.codigo_cliente || '',
        nombre: f.cliente,
      })
    }
  }
  return [...vistos.values()].sort((a, b) => a.nombre.localeCompare(b.nombre))
})

const filtroQ = ref(facturasFiltros.value.q || '')
const filtroCliente = ref(facturasFiltros.value.cliente || '')
const filtroContenedor = ref(facturasFiltros.value.contenedor || '')
const filtroEstado = ref(facturasFiltros.value.estado || '')

const qDebounced = useDebouncedValue(filtroQ, 320)

const puedeCrear = computed(() => auth.tienePermiso('crear'))
const puedeEditar = computed(() => auth.tienePermiso('editar'))
const puedeEliminar = computed(() => auth.tienePermiso('eliminar'))

const filtrosActivosCount = computed(() => {
  let n = 0
  if (filtroCliente.value) n++
  if (filtroContenedor.value) n++
  if (filtroEstado.value) n++
  return n
})

const hayFiltros = computed(() =>
  Boolean(filtroQ.value.trim() || filtroCliente.value || filtroContenedor.value || filtroEstado.value),
)

async function cargar(skip = 0) {
  await dataStore.cargarFacturas({
    skip,
    q: qDebounced.value,
    cliente: filtroCliente.value,
    contenedor: filtroContenedor.value,
    estado: filtroEstado.value,
  })
}

watch([qDebounced, filtroCliente, filtroContenedor, filtroEstado], () => {
  if (!facturasLoaded.value) return
  cargar(0)
})

function limpiarFiltros() {
  filtroQ.value = ''
  filtroCliente.value = ''
  filtroContenedor.value = ''
  filtroEstado.value = ''
}

async function recargarActual() {
  await dataStore.cargarFacturas({ skip: facturasSkip.value })
}

async function alGuardarManual() {
  subVista.value = 'lista'
  dataStore.cargarOpcionesFacturas(true).catch(() => {})
  await cargar(0)
}

onMounted(async () => {
  await Promise.all([
    dataStore.cargarOpcionesFacturas().catch(() => {}),
    facturasLoaded.value ? Promise.resolve() : cargar(facturasSkip.value || 0),
  ])
})
</script>

<template>
  <div class="space-y-4">
    <!-- Top Header -->
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div>
        <h2 class="text-lg sm:text-xl font-extrabold wms-text tracking-tight">
          {{ subVista === 'lista' ? 'Historial de Facturas' : 'Registrar Factura Manual' }}
        </h2>
        <p class="text-xs sm:text-sm wms-text-muted">
          {{
            subVista === 'lista'
              ? `${facturasTotal} factura(s) encontradas según filtros activos`
              : 'Carga una factura directamente sin subir hoja de Excel'
          }}
        </p>
      </div>

      <div class="flex items-center gap-2">
        <AppButton
          v-if="subVista === 'lista' && puedeCrear"
          variant="primary"
          icon="plus"
          @click="subVista = 'manual'"
        >
          Nueva factura manual
        </AppButton>
        <AppButton
          v-else-if="subVista === 'manual'"
          variant="secondary"
          icon="arrow-left"
          @click="subVista = 'lista'"
        >
          Volver al listado
        </AppButton>
      </div>
    </div>

    <!-- List View -->
    <template v-if="subVista === 'lista'">
      <!-- Search & Filter Card -->
      <section class="wms-card p-3.5 sm:p-4 space-y-3">
        <div class="flex items-center gap-2">
          <div class="relative flex-1">
            <AppIcon name="search" :size="17" class="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--wms-text-muted)] pointer-events-none" />
            <input
              v-model="filtroQ"
              type="text"
              class="wms-input pl-10"
              placeholder="Buscar N° factura, cliente, código o mercancía..."
            />
          </div>

          <button
            type="button"
            @click="filtrosMovilAbiertos = !filtrosMovilAbiertos"
            class="md:hidden inline-flex items-center gap-1.5 min-h-[42px] px-3.5 rounded-xl border text-xs font-bold cursor-pointer transition shrink-0"
            :class="
              filtrosMovilAbiertos || filtrosActivosCount > 0
                ? 'wms-pill-accent'
                : 'bg-[var(--wms-surface-2)] border-[var(--wms-border-strong)] wms-text-secondary'
            "
          >
            <AppIcon name="filter" :size="15" />
            <span>Filtros</span>
            <span
              v-if="filtrosActivosCount > 0"
              class="w-5 h-5 rounded-full bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] text-[11px] flex items-center justify-center"
            >
              {{ filtrosActivosCount }}
            </span>
          </button>

          <AppButton
            v-if="hayFiltros"
            variant="ghost"
            size="sm"
            icon="x"
            class="hidden md:inline-flex"
            @click="limpiarFiltros"
          >
            Limpiar
          </AppButton>
        </div>

        <div
          :class="[
            'grid grid-cols-1 md:grid-cols-12 gap-3 pt-1',
            filtrosMovilAbiertos ? 'block' : 'hidden md:grid',
          ]"
        >
          <div class="md:col-span-5">
            <label class="wms-label">Cliente</label>
            <ClienteFiltroSelect
              v-model="filtroCliente"
              :clientes="opcionesClientesLista"
              placeholder="Todos los clientes..."
            />
          </div>

          <div class="md:col-span-3">
            <label class="wms-label">Contenedor</label>
            <select v-model="filtroContenedor" class="wms-input">
              <option value="">Todos los contenedores</option>
              <option v-for="cont in opcionesContenedoresLista" :key="cont" :value="cont">
                {{ cont }}
              </option>
            </select>
          </div>

          <div class="md:col-span-4">
            <label class="wms-label">Estado de carga</label>
            <select v-model="filtroEstado" class="wms-input">
              <option value="">Todos los estados</option>
              <option v-for="est in ESTADOS_FACTURA" :key="est" :value="est">{{ est }}</option>
            </select>
          </div>

          <div v-if="hayFiltros" class="md:hidden pt-1">
            <AppButton variant="secondary" size="sm" block icon="x" @click="limpiarFiltros">
              Limpiar todos los filtros
            </AppButton>
          </div>
        </div>
      </section>

      <!-- Results -->
      <div v-if="facturasLoading && facturas.length === 0" class="wms-card p-10 text-center text-sm wms-text-muted">
        Cargando facturas...
      </div>

      <EmptyState
        v-else-if="facturas.length === 0"
        icon="facturas"
        title="No hay facturas que coincidan"
        description="Ajusta la búsqueda o limpia los filtros activos para ver más resultados."
      >
        <AppButton v-if="hayFiltros" variant="secondary" size="sm" @click="limpiarFiltros">
          Limpiar filtros
        </AppButton>
      </EmptyState>

      <div v-else class="space-y-6">
        <TarjetaFactura
          v-for="factura in facturas"
          :key="factura.id"
          :factura="factura"
          :puede-editar="puedeEditar"
          :puede-eliminar="puedeEliminar"
          @recargar="recargarActual"
        />

        <Paginador
          :total="facturasTotal"
          :skip="facturasSkip"
          :limit="facturasLimit"
          :loading="facturasLoading"
          @change="cargar"
        />
      </div>
    </template>

    <!-- Manual Invoice View -->
    <template v-else-if="subVista === 'manual' && puedeCrear">
      <FormularioFacturaManual @guardado="alGuardarManual" @cancelar="subVista = 'lista'" />
    </template>
  </div>
</template>
