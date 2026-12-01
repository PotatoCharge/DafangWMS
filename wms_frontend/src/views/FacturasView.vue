<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useAuthStore } from '../stores/auth'
import { useDataStore } from '../stores/data'
import { useUiStore } from '../stores/ui'
import { useDebouncedValue } from '../composables/useDebouncedValue'
import AppButton from '../components/ui/AppButton.vue'
import EmptyState from '../components/ui/EmptyState.vue'
import Paginador from '../components/ui/Paginador.vue'
import FacturasFiltros from '../components/facturas/FacturasFiltros.vue'
import FacturasListaTabla from '../components/facturas/FacturasListaTabla.vue'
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
const facturasExpandidas = ref([])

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
const agruparFacturas = ref(facturasFiltros.value.agrupar ?? true)

const qDebounced = useDebouncedValue(filtroQ, 320)

const puedeCrear = computed(() => auth.tienePermiso('crear'))
const puedeEditar = computed(() => auth.tienePermiso('editar'))
const puedeEliminar = computed(() => auth.tienePermiso('eliminar'))

const hayFiltros = computed(() =>
  Boolean(filtroQ.value.trim() || filtroCliente.value || filtroContenedor.value || filtroEstado.value),
)

function claveFila(f) {
  return f?.clave_grupo || String(f?.id)
}

const expandidasVisiblesCount = computed(() => {
  const idsPagina = new Set(facturas.value.map(claveFila))
  return facturasExpandidas.value.filter((id) => idsPagina.has(id)).length
})

async function cargar(skip = 0, { conservarExpandidas = false } = {}) {
  await dataStore.cargarFacturas({
    skip,
    q: qDebounced.value,
    cliente: filtroCliente.value,
    contenedor: filtroContenedor.value,
    estado: filtroEstado.value,
    agrupar: agruparFacturas.value,
  })
  if (conservarExpandidas) {
    const idsPagina = new Set(facturas.value.map(claveFila))
    facturasExpandidas.value = facturasExpandidas.value.filter((id) => idsPagina.has(id))
  } else {
    facturasExpandidas.value = []
  }
}

watch([qDebounced, filtroCliente, filtroContenedor, filtroEstado, agruparFacturas], () => {
  if (!facturasLoaded.value) return
  cargar(0, { conservarExpandidas: false })
})

function limpiarFiltros() {
  filtroQ.value = ''
  filtroCliente.value = ''
  filtroContenedor.value = ''
  filtroEstado.value = ''
}

function verTodosContenedores() {
  filtroContenedor.value = ''
  filtroEstado.value = ''
}

async function recargarActual() {
  await cargar(facturasSkip.value, { conservarExpandidas: true })
}

async function alGuardarManual() {
  subVista.value = 'lista'
  dataStore.cargarOpcionesFacturas(true).catch(() => {})
  await cargar(0)
}

onMounted(async () => {
  const cambioModo = Boolean(facturasFiltros.value.agrupar) !== Boolean(agruparFacturas.value)
  await Promise.all([
    dataStore.cargarOpcionesFacturas().catch(() => {}),
    facturasLoaded.value && !cambioModo ? Promise.resolve() : cargar(facturasSkip.value || 0),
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
              ? `${facturasTotal} ${agruparFacturas ? 'factura(s) unificadas' : 'registro(s) por contenedor'}${hayFiltros ? ' según filtros activos' : ''}`
              : 'Carga una factura directamente sin subir hoja de Excel'
          }}
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <div
          v-if="subVista === 'lista'"
          class="inline-flex items-center p-1 rounded-xl bg-[var(--wms-surface)] border border-[var(--wms-border)]"
          role="group"
          aria-label="Modo de visualización de facturas"
        >
          <button
            type="button"
            @click="agruparFacturas = true"
            :class="[
              'px-2.5 py-1.5 rounded-lg text-xs font-bold cursor-pointer transition',
              agruparFacturas
                ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] shadow-2xs'
                : 'wms-text-muted hover:text-[var(--wms-text)]',
            ]"
          >
            Unificadas
          </button>
          <button
            type="button"
            @click="agruparFacturas = false"
            :class="[
              'px-2.5 py-1.5 rounded-lg text-xs font-bold cursor-pointer transition',
              !agruparFacturas
                ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] shadow-2xs'
                : 'wms-text-muted hover:text-[var(--wms-text)]',
            ]"
          >
            Por contenedor
          </button>
        </div>

        <AppButton
          v-if="subVista === 'lista' && expandidasVisiblesCount > 0"
          variant="secondary"
          size="sm"
          icon="chevron-up"
          @click="facturasExpandidas = []"
        >
          Contraer abiertas ({{ expandidasVisiblesCount }})
        </AppButton>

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
      <FacturasFiltros
        v-model:q="filtroQ"
        v-model:cliente="filtroCliente"
        v-model:contenedor="filtroContenedor"
        v-model:estado="filtroEstado"
        :clientes="opcionesClientesLista"
        :contenedores="opcionesContenedoresLista"
        @limpiar="limpiarFiltros"
      />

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

      <section v-else class="wms-card overflow-hidden">
        <FacturasListaTabla
          v-model:expandidas="facturasExpandidas"
          :facturas="facturas"
          :puede-editar="puedeEditar"
          :puede-eliminar="puedeEliminar"
          @recargar="recargarActual"
          @ver-todos-contenedores="verTodosContenedores"
        />

        <div class="px-4 pb-4">
          <Paginador
            :total="facturasTotal"
            :skip="facturasSkip"
            :limit="facturasLimit"
            :loading="facturasLoading"
            @change="(nuevoSkip) => cargar(nuevoSkip)"
          />
        </div>
      </section>
    </template>

    <!-- Manual Invoice View -->
    <template v-else-if="subVista === 'manual' && puedeCrear">
      <FormularioFacturaManual @guardado="alGuardarManual" @cancelar="subVista = 'lista'" />
    </template>
  </div>
</template>
