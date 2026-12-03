<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { useAuthStore } from '../stores/auth'
import { useDataStore } from '../stores/data'
import { useUiStore } from '../stores/ui'
import { clientesService } from '../services/clientesService'
import { agruparFacturasPorNumero, normalizarTextoBusqueda } from '../utils/facturas'
import { useDebouncedValue } from '../composables/useDebouncedValue'
import { useToast } from '../composables/useToast'
import AppIcon from '../components/ui/AppIcon.vue'
import AppButton from '../components/ui/AppButton.vue'
import StatusBadge from '../components/ui/StatusBadge.vue'
import EmptyState from '../components/ui/EmptyState.vue'
import Paginador from '../components/ui/Paginador.vue'
import BaseModal from '../components/ui/BaseModal.vue'
import TarjetaFactura from '../components/facturas/TarjetaFactura.vue'
import FacturaUnificadaDetalle from '../components/facturas/FacturaUnificadaDetalle.vue'
import FormularioFacturaManual from '../components/facturas/FormularioFacturaManual.vue'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const dataStore = useDataStore()
const ui = useUiStore()
const { toastSuccess, toastCatch } = useToast()

const {
  clientes,
  clientesTotal,
  clientesSkip,
  clientesLimit,
  clientesLoaded,
  clientesLoading,
  clientesQ,
} = storeToRefs(dataStore)

const puedeCrear = computed(() => auth.tienePermiso('crear'))
const puedeEditar = computed(() => auth.tienePermiso('editar'))
const puedeEliminar = computed(() => auth.tienePermiso('eliminar'))

// Directory state
const busquedaClientes = ref(clientesQ.value || '')
const busquedaDebounced = useDebouncedValue(busquedaClientes, 300)

// Profile deep-link state
const codigoRuta = computed(() => (route.params.codigo ? String(route.params.codigo) : ''))
const clienteActual = ref(null)
const facturasCliente = ref([])
const cargandoPerfil = ref(false)
let seqPerfil = 0
const filtroFacturasTexto = ref('')
const filtroContenedorCliente = ref('')
const claveFacturaSeleccionada = ref('')
const subVistaPerfil = ref('detalle')

// Create/Edit Modal
const modalAbierto = ref(false)
const modoModal = ref('crear')
const guardandoCliente = ref(false)
const formCliente = ref({
  id: null,
  codigo_cliente: '',
  nombre: '',
  telefono: '',
  direccion: '',
})

async function cargarDirectorio(skip = 0) {
  await dataStore.cargarClientes({
    skip,
    q: busquedaDebounced.value,
  })
}

watch(busquedaDebounced, () => {
  if (codigoRuta.value) return
  cargarDirectorio(0)
})

async function cargarPerfil(codigo) {
  const seq = ++seqPerfil
  if (!codigo) {
    clienteActual.value = null
    facturasCliente.value = []
    claveFacturaSeleccionada.value = ''
    cargandoPerfil.value = false
    return
  }
  cargandoPerfil.value = true
  try {
    const res = await clientesService.obtenerDetalle(codigo)
    if (seq !== seqPerfil) return
    clienteActual.value = res.cliente
    const codigoCliente = res.cliente?.codigo || ''
    const nombreCliente = res.cliente?.nombre || ''
    facturasCliente.value = (res.facturas || []).map((fac) => ({
      ...fac,
      codigo_cliente: fac.codigo_cliente || codigoCliente,
      cliente: fac.cliente || nombreCliente,
    }))
    subVistaPerfil.value = 'detalle'
    const agrupadas = agruparFacturasPorNumero(facturasCliente.value)
    if (agrupadas.length > 0) {
      const actualClave = claveFacturaSeleccionada.value
      claveFacturaSeleccionada.value =
        agrupadas.find((f) => f.clave_grupo === actualClave)?.clave_grupo || agrupadas[0].clave_grupo
    } else {
      claveFacturaSeleccionada.value = ''
    }
  } catch (err) {
    if (seq !== seqPerfil) return
    toastCatch(err, 'No se pudo cargar el perfil del cliente.')
    clienteActual.value = null
  } finally {
    if (seq === seqPerfil) {
      cargandoPerfil.value = false
    }
  }
}

watch(
  () => ui.resetNavegacionKey,
  () => {
    if (codigoRuta.value) {
      router.push('/clientes')
    }
  },
)

watch(
  codigoRuta,
  (codigo) => {
    filtroFacturasTexto.value = ''
    filtroContenedorCliente.value = ''
    if (codigo) {
      cargarPerfil(codigo)
    } else {
      clienteActual.value = null
      facturasCliente.value = []
      claveFacturaSeleccionada.value = ''
      if (!clientesLoaded.value) cargarDirectorio(0)
    }
  },
  { immediate: true },
)

const contenedoresUnicos = computed(() => {
  const set = new Set(
    facturasCliente.value
      .map((f) => f.contenedor)
      .filter((c) => c && c !== 'S/N'),
  )
  return [...set].sort()
})

const facturasAgrupadas = computed(() =>
  agruparFacturasPorNumero(facturasCliente.value, {
    contenedorFiltro: filtroContenedorCliente.value,
  }),
)

const facturasFiltradas = computed(() => {
  const q = normalizarTextoBusqueda(filtroFacturasTexto.value)
  if (!q) return facturasAgrupadas.value
  return facturasAgrupadas.value.filter(
    (fac) =>
      normalizarTextoBusqueda(fac.numero_factura).includes(q) ||
      (fac.contenedores || []).some((c) => normalizarTextoBusqueda(c).includes(q)),
  )
})

const facturaSeleccionada = computed(() => {
  if (facturasFiltradas.value.length === 0) return null
  return (
    facturasFiltradas.value.find((f) => f.clave_grupo === claveFacturaSeleccionada.value) ||
    facturasFiltradas.value[0]
  )
})

const resumenCliente = computed(() => {
  let deuda = 0
  let cbm = 0
  let cajas = 0
  for (const f of facturasCliente.value) {
    deuda += Number(f.monto_mercancia) || 0
    cbm += Number(f.cbm_total) || 0
    cajas += Number(f.cantidad_esperada) || 0
  }
  return {
    totalFacturas: agruparFacturasPorNumero(facturasCliente.value).length,
    deuda: deuda.toFixed(2),
    cbm: cbm.toFixed(3),
    cajas,
  }
})

function abrirCrear() {
  modoModal.value = 'crear'
  formCliente.value = { id: null, codigo_cliente: '', nombre: '', telefono: '', direccion: '' }
  modalAbierto.value = true
}

function abrirEditar(c) {
  modoModal.value = 'editar'
  formCliente.value = {
    id: c.id,
    codigo_cliente: c.codigo || c.codigo_cliente || '',
    nombre: c.nombre || '',
    telefono: c.telefono || '',
    direccion: c.direccion || '',
  }
  modalAbierto.value = true
}

async function guardarCliente() {
  guardandoCliente.value = true
  try {
    const payload = {
      id: formCliente.value.id,
      codigo_cliente: formCliente.value.codigo_cliente.trim(),
      nombre: formCliente.value.nombre.trim(),
      telefono: (formCliente.value.telefono || '').trim() || null,
      direccion: (formCliente.value.direccion || '').trim() || null,
    }
    if (modoModal.value === 'crear') {
      await clientesService.crear(payload)
      toastSuccess('Cliente creado correctamente')
    } else {
      await clientesService.actualizar(payload.id, payload)
      toastSuccess('Datos del cliente actualizados')
    }
    modalAbierto.value = false
    dataStore.opcionesFacturas.loaded = false
    await cargarDirectorio(clientesSkip.value)
    if (clienteActual.value && modoModal.value === 'editar') {
      if (payload.codigo_cliente !== codigoRuta.value) {
        router.replace(`/clientes/${encodeURIComponent(payload.codigo_cliente)}`)
      } else {
        await cargarPerfil(payload.codigo_cliente)
      }
    }
  } catch (err) {
    toastCatch(err, 'No se pudo guardar el cliente.')
  } finally {
    guardandoCliente.value = false
  }
}

function irACliente(codigo) {
  router.push(`/clientes/${encodeURIComponent(codigo)}`)
}

function volverDirectorio() {
  router.push('/clientes')
}

async function alGuardarFacturaManual() {
  subVistaPerfil.value = 'detalle'
  dataStore.facturasLoaded = false
  dataStore.opcionesFacturas.loaded = false
  await cargarPerfil(codigoRuta.value)
}
</script>

<template>
  <div class="space-y-4">
    <!-- Directory Mode -->
    <template v-if="!codigoRuta">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 class="text-lg sm:text-xl font-extrabold wms-text tracking-tight">Directorio de Clientes</h2>
          <p class="text-xs sm:text-sm wms-text-muted">{{ clientesTotal }} cliente(s) registrados</p>
        </div>
        <AppButton v-if="puedeCrear" variant="primary" icon="plus" @click="abrirCrear">
          Nuevo cliente
        </AppButton>
      </div>

      <section class="wms-card p-3.5 sm:p-4">
        <div class="relative">
          <AppIcon name="search" :size="17" class="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--wms-text-muted)] pointer-events-none" />
          <input
            v-model="busquedaClientes"
            type="text"
            class="wms-input pl-10"
            placeholder="Buscar cliente por código, nombre o teléfono..."
          />
        </div>
      </section>

      <div v-if="clientesLoading && clientes.length === 0" class="wms-card p-10 text-center text-sm wms-text-muted">
        Cargando clientes...
      </div>

      <EmptyState
        v-else-if="clientes.length === 0"
        icon="clientes"
        title="No se encontraron clientes"
        description="Prueba con otro término de búsqueda o registra un nuevo cliente."
      />

      <div v-else class="wms-card overflow-hidden">
        <!-- Desktop Table -->
        <div class="hidden md:block overflow-x-auto">
          <table class="min-w-full wms-divide-y text-sm">
            <thead class="wms-thead">
              <tr>
                <th class="px-5 py-3 text-left w-36">Código</th>
                <th class="px-5 py-3 text-left">Nombre / Razón social</th>
                <th class="px-5 py-3 text-left w-48">Teléfono</th>
                <th class="px-5 py-3 text-right w-40">Acción</th>
              </tr>
            </thead>
            <tbody class="wms-divide-y">
              <tr
                v-for="c in clientes"
                :key="c.id"
                class="wms-row-hover transition cursor-pointer"
                @click="irACliente(c.codigo)"
              >
                <td class="px-5 py-3.5 font-extrabold text-[var(--wms-accent-text)]">{{ c.codigo }}</td>
                <td class="px-5 py-3.5 font-semibold wms-text">{{ c.nombre }}</td>
                <td class="px-5 py-3.5 wms-text-muted">{{ c.telefono || 'No registrado' }}</td>
                <td class="px-5 py-3.5 text-right">
                  <span class="inline-flex items-center gap-1 text-xs font-bold text-[var(--wms-accent-text)]">
                    Ver perfil
                    <AppIcon name="chevron-right" :size="14" />
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- Mobile List Cards -->
        <div class="md:hidden wms-divide-y">
          <button
            v-for="c in clientes"
            :key="`mob-${c.id}`"
            type="button"
            @click="irACliente(c.codigo)"
            class="w-full text-left p-4 flex items-center justify-between gap-3 hover:bg-[var(--wms-surface-2)] transition cursor-pointer"
          >
            <div class="flex items-center gap-3 min-w-0">
              <div class="w-10 h-10 rounded-xl wms-pill-accent font-extrabold text-xs flex items-center justify-center shrink-0">
                {{ c.codigo }}
              </div>
              <div class="min-w-0">
                <p class="text-sm font-bold wms-text truncate">{{ c.nombre }}</p>
                <p class="text-xs wms-text-muted truncate">{{ c.telefono || 'Sin teléfono' }}</p>
              </div>
            </div>
            <AppIcon name="chevron-right" :size="18" class="text-[var(--wms-text-subtle)] shrink-0" />
          </button>
        </div>

        <div class="px-4 pb-4">
          <Paginador
            :total="clientesTotal"
            :skip="clientesSkip"
            :limit="clientesLimit"
            :loading="clientesLoading"
            @change="cargarDirectorio"
          />
        </div>
      </div>
    </template>

    <!-- Client Profile Mode -->
    <template v-else>
      <div class="flex items-center justify-between gap-2">
        <AppButton variant="secondary" size="sm" icon="arrow-left" @click="volverDirectorio">
          Volver al directorio
        </AppButton>
        <div class="flex items-center gap-2">
          <AppButton
            v-if="clienteActual && puedeEditar"
            variant="secondary"
            size="sm"
            icon="edit"
            @click="abrirEditar(clienteActual)"
          >
            Editar cliente
          </AppButton>
          <AppButton
            v-if="clienteActual && puedeCrear && subVistaPerfil !== 'manual'"
            variant="primary"
            size="sm"
            icon="plus"
            @click="subVistaPerfil = 'manual'"
          >
            Nueva factura
          </AppButton>
        </div>
      </div>

      <div v-if="cargandoPerfil" class="wms-card p-10 text-center text-sm wms-text-muted">
        Cargando perfil del cliente {{ codigoRuta }}...
      </div>

      <template v-else-if="clienteActual">
        <!-- Client Banner -->
        <section class="wms-card p-5 space-y-4">
          <div class="flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div class="flex items-center gap-4 min-w-0">
              <div class="w-14 h-14 rounded-2xl bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] font-extrabold text-lg flex items-center justify-center shrink-0 shadow-xs">
                {{ (clienteActual.nombre || 'CL').slice(0, 2).toUpperCase() }}
              </div>
              <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <h2 class="text-xl font-extrabold wms-text truncate">{{ clienteActual.nombre }}</h2>
                  <span class="px-2.5 py-0.5 rounded-full wms-pill-accent text-xs font-extrabold">
                    Cód: {{ clienteActual.codigo }}
                  </span>
                </div>
                <p class="text-xs sm:text-sm wms-text-muted mt-1">
                  Tel: {{ clienteActual.telefono || 'No registrado' }} · Dir: {{ clienteActual.direccion || 'Sin dirección' }}
                </p>
              </div>
            </div>

            <!-- KPIs -->
            <div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5 shrink-0">
              <div class="wms-stat-box">
                <p class="text-[11px] font-bold uppercase tracking-wide wms-text-muted">Facturas</p>
                <p class="text-sm font-extrabold wms-text tabular-nums">{{ resumenCliente.totalFacturas }}</p>
              </div>
              <div class="wms-stat-box">
                <p class="text-[11px] font-bold uppercase tracking-wide wms-text-muted">Cajas</p>
                <p class="text-sm font-extrabold wms-text tabular-nums">{{ resumenCliente.cajas }}</p>
              </div>
              <div class="wms-stat-box">
                <p class="text-[11px] font-bold uppercase tracking-wide wms-text-muted">CBM Total</p>
                <p class="text-sm font-extrabold text-[var(--wms-accent-text)] tabular-nums">{{ resumenCliente.cbm }} m³</p>
              </div>
              <div class="wms-stat-box">
                <p class="text-[11px] font-bold uppercase tracking-wide wms-text-muted">Deuda Total</p>
                <p class="text-sm font-extrabold text-amber-700 dark:text-amber-300 tabular-nums">${{ resumenCliente.deuda }}</p>
              </div>
            </div>
          </div>
        </section>

        <!-- Manual Invoice Form Mode -->
        <section v-if="subVistaPerfil === 'manual'" class="space-y-3">
          <div class="flex items-center justify-between">
            <h3 class="text-base font-extrabold wms-text">
              Registrar factura manual para {{ clienteActual.nombre }}
            </h3>
            <AppButton variant="ghost" size="sm" @click="subVistaPerfil = 'detalle'">Cancelar</AppButton>
          </div>
          <FormularioFacturaManual
            :cliente-fijo="clienteActual"
            @guardado="alGuardarFacturaManual"
            @cancelar="subVistaPerfil = 'detalle'"
          />
        </section>

        <!-- Responsive Workspace: Sidebar on PC, Pills + Card on Mobile -->
        <div v-else class="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
          <!-- Invoice Picker -->
          <aside class="lg:col-span-4 wms-card p-4 space-y-3">
            <div class="flex items-center justify-between">
              <h3 class="text-sm font-extrabold wms-text">Facturas ({{ facturasFiltradas.length }})</h3>
            </div>

            <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-1 gap-2">
              <input
                v-model="filtroFacturasTexto"
                type="text"
                class="wms-input-sm"
                placeholder="Buscar N° factura o contenedor..."
              />
              <select v-model="filtroContenedorCliente" class="wms-input-sm">
                <option value="">Todos los contenedores</option>
                <option v-for="cont in contenedoresUnicos" :key="cont" :value="cont">
                  Contenedor {{ cont }}
                </option>
              </select>
            </div>

            <div v-if="facturasFiltradas.length === 0" class="py-6 text-center text-xs wms-text-muted">
              No hay facturas coincidentes.
            </div>

            <!-- Horizontal scroll on mobile, vertical list on lg -->
            <div class="flex lg:flex-col gap-2 overflow-x-auto lg:overflow-y-auto lg:max-h-[560px] pb-1 lg:pb-0">
              <button
                v-for="fac in facturasFiltradas"
                :key="fac.clave_grupo"
                type="button"
                @click="claveFacturaSeleccionada = fac.clave_grupo; subVistaPerfil = 'detalle'"
                :class="[
                  'shrink-0 lg:w-full text-left p-3 rounded-xl border transition cursor-pointer flex items-center justify-between gap-3 min-w-[210px] lg:min-w-0',
                  facturaSeleccionada?.clave_grupo === fac.clave_grupo
                    ? 'wms-pill-accent shadow-xs'
                    : 'bg-[var(--wms-surface-2)] border-[var(--wms-border)] hover:bg-[var(--wms-surface-3)]',
                ]"
              >
                <div class="min-w-0">
                  <div class="flex items-center gap-1.5">
                    <p :class="['text-sm font-extrabold', facturaSeleccionada?.clave_grupo === fac.clave_grupo ? 'text-[var(--wms-accent-text)]' : 'wms-text']">
                      #{{ fac.numero_factura }}
                    </p>
                    <span
                      v-if="fac.es_unificada"
                      class="px-1.5 py-0.5 rounded bg-[var(--wms-surface)] border border-[var(--wms-accent-border)] text-[10px] font-extrabold text-[var(--wms-accent-text)]"
                    >
                      {{ fac.cantidad_partes }} cont.
                    </span>
                  </div>
                  <p class="text-xs wms-text-muted truncate max-w-[160px]">
                    Cont: {{ fac.contenedores.join(', ') || '—' }}
                  </p>
                </div>
                <StatusBadge :status="fac.estado_llegada" size="xs" />
              </button>
            </div>
          </aside>

          <!-- Selected Invoice Detail -->
          <div class="lg:col-span-8">
            <FacturaUnificadaDetalle
              v-if="facturaSeleccionada && facturaSeleccionada.es_unificada"
              :grupo="facturaSeleccionada"
              :puede-editar="puedeEditar"
              :puede-eliminar="puedeEliminar"
              @recargar="cargarPerfil(codigoRuta)"
              @ver-todos-contenedores="filtroContenedorCliente = ''"
            />
            <TarjetaFactura
              v-else-if="facturaSeleccionada"
              :factura="facturaSeleccionada.partes?.[0] || facturaSeleccionada"
              :puede-editar="puedeEditar"
              :puede-eliminar="puedeEliminar"
              @recargar="cargarPerfil(codigoRuta)"
            />
            <EmptyState
              v-else
              icon="facturas"
              title="Sin factura seleccionada"
              description="Selecciona una factura del listado para inspeccionar sus cajas o editar sus datos."
              compact
            />
          </div>
        </div>
      </template>
    </template>

    <!-- Create / Edit Client Modal -->
    <BaseModal
      v-model="modalAbierto"
      :title="modoModal === 'crear' ? 'Nuevo Cliente' : 'Editar Cliente'"
      subtitle="Completa los datos del cliente o broker"
      size="sm"
    >
      <form id="cliente-form" @submit.prevent="guardarCliente" class="space-y-3.5">
        <div>
          <label class="wms-label">Código del cliente *</label>
          <input
            v-model="formCliente.codigo_cliente"
            required
            :readonly="modoModal === 'editar'"
            class="wms-input font-bold read-only:opacity-60 read-only:cursor-not-allowed"
            placeholder="Ej: 63218"
          />
        </div>
        <div>
          <label class="wms-label">Nombre / Empresa *</label>
          <input v-model="formCliente.nombre" required class="wms-input" placeholder="Nombre completo" />
        </div>
        <div>
          <label class="wms-label">Teléfono</label>
          <input v-model="formCliente.telefono" class="wms-input" placeholder="Ej: 0412-1234567" />
        </div>
        <div>
          <label class="wms-label">Dirección de entrega</label>
          <textarea v-model="formCliente.direccion" rows="2" class="wms-input" placeholder="Dirección habitual del cliente" />
        </div>
      </form>

      <template #footer>
        <AppButton variant="secondary" @click="modalAbierto = false">Cancelar</AppButton>
        <AppButton type="submit" form="cliente-form" variant="primary" :loading="guardandoCliente">
          {{ modoModal === 'crear' ? 'Crear cliente' : 'Guardar cambios' }}
        </AppButton>
      </template>
    </BaseModal>
  </div>
</template>
