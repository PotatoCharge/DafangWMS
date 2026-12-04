<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { facturasService } from '../services/facturasService'
import { useAuthStore } from '../stores/auth'
import { useDataStore } from '../stores/data'
import { useUiStore } from '../stores/ui'
import { useDebouncedValue } from '../composables/useDebouncedValue'
import { useConfirm } from '../composables/useConfirm'
import { useToast } from '../composables/useToast'
import AppButton from '../components/ui/AppButton.vue'
import AppIcon from '../components/ui/AppIcon.vue'
import BaseModal from '../components/ui/BaseModal.vue'
import ClienteFiltroSelect from '../components/ui/ClienteFiltroSelect.vue'
import EmptyState from '../components/ui/EmptyState.vue'
import Paginador from '../components/ui/Paginador.vue'
import StatusBadge from '../components/ui/StatusBadge.vue'
import TarjetaFactura from '../components/facturas/TarjetaFactura.vue'
import RecibirFacturaModal from '../components/facturas/RecibirFacturaModal.vue'

const LIMIT = 30

const router = useRouter()
const auth = useAuthStore()
const dataStore = useDataStore()
const ui = useUiStore()
const { confirm } = useConfirm()
const { toastSuccess, toastCatch } = useToast()

const { opcionesFacturas } = storeToRefs(dataStore)

const esTenant = computed(() => auth.rol === 'cliente' || Boolean((auth.codigoCliente || '').trim()))
const puedeEditar = computed(() => !esTenant.value && auth.tienePermiso('editar'))
const puedeEliminar = computed(() => !esTenant.value && auth.tienePermiso('eliminar'))
const puedeRecibir = computed(
  () => !esTenant.value && (auth.tienePermiso('editar') || auth.tienePermiso('crear')),
)
const puedeVerClientes = computed(() => auth.tienePermiso('mod_clientes'))
const puedeVerContenedores = computed(
  () => auth.tienePermiso('mod_contenedores') || auth.tienePermiso('mod_inventario'),
)

const tabActiva = ref('todos')
const filtroQ = ref('')
const filtroCliente = ref('')
const filtroContenedor = ref('')
const qDebounced = useDebouncedValue(filtroQ, 320)

const cargando = ref(false)
const procesandoId = ref(null)
const items = ref([])
const total = ref(0)
const skipActual = ref(0)
const expandidas = ref([])

const resumen = ref({
  total_incidencias: 0,
  no_recibidas: 0,
  incompletas: 0,
  por_confirmar: 0,
  cajas_faltantes_total: 0,
  cajas_faltantes_no_recibidas: 0,
  cajas_faltantes_incompletas: 0,
  cajas_faltantes_por_confirmar: 0,
})

// Modal nota rápida
const modalNotaAbierto = ref(false)
const notaFactura = ref(null)
const notaTexto = ref('')
const guardandoNota = ref(false)

// Modal recepción por cantidad
const modalRecibirAbierto = ref(false)
const facturaARecibir = ref(null)

let seqCarga = 0

const kpiCards = computed(() => [
  {
    key: 'todos',
    label: 'Todas las incidencias',
    count: resumen.value.total_incidencias,
    sub: `${resumen.value.cajas_faltantes_total} cj faltantes`,
    tone: 'neutral',
  },
  {
    key: 'no_recibido',
    label: 'No llegaron',
    count: resumen.value.no_recibidas,
    sub: `${resumen.value.cajas_faltantes_no_recibidas} cj sin recibir`,
    tone: 'danger',
  },
  {
    key: 'incompleta',
    label: 'Incompletas / Parciales',
    count: resumen.value.incompletas,
    sub: `${resumen.value.cajas_faltantes_incompletas} cj faltantes`,
    tone: 'warning',
  },
  {
    key: 'por_confirmar',
    label: 'Por confirmar',
    count: resumen.value.por_confirmar,
    sub: `${resumen.value.cajas_faltantes_por_confirmar} cj pendientes en almacén`,
    tone: 'info',
  },
])

const hayFiltros = computed(() =>
  Boolean(filtroQ.value.trim() || filtroCliente.value || filtroContenedor.value),
)

const expandidasVisiblesCount = computed(() => {
  const ids = new Set(items.value.map((f) => f.id))
  return expandidas.value.filter((id) => ids.has(id)).length
})

function cajasFaltantes(fac) {
  return Math.max(0, (Number(fac?.cantidad_esperada) || 0) - (Number(fac?.cantidad_recibida) || 0))
}

function estaExpandida(id) {
  return expandidas.value.includes(id)
}

function toggleExpandir(id) {
  if (estaExpandida(id)) {
    expandidas.value = expandidas.value.filter((x) => x !== id)
  } else {
    expandidas.value = [...expandidas.value, id]
  }
}

function irACliente(codigo) {
  if (!puedeVerClientes.value || !codigo || codigo === 'N/A') return
  router.push(`/clientes/${encodeURIComponent(codigo)}`)
}

function irAContenedor(numero) {
  if (!puedeVerContenedores.value || !numero || numero === 'S/N') return
  router.push(`/contenedores/${encodeURIComponent(numero)}`)
}

function limpiarFiltros() {
  filtroQ.value = ''
  filtroCliente.value = ''
  filtroContenedor.value = ''
}

function invalidarFacturaCaches(facturaId) {
  dataStore.invalidarFactura(facturaId)
  dataStore.facturasLoaded = false
}

async function cargar(skip = 0, { conservarExpandidas = false } = {}) {
  const seq = ++seqCarga
  cargando.value = true
  try {
    const filtrosComunes = {}
    if (qDebounced.value.trim()) filtrosComunes.q = qDebounced.value.trim()
    if (filtroCliente.value) filtrosComunes.cliente = filtroCliente.value
    if (filtroContenedor.value) filtrosComunes.contenedor = filtroContenedor.value

    const [resLista, resResumen] = await Promise.all([
      facturasService.listar({
        ...filtrosComunes,
        skip,
        limit: LIMIT,
        faltantes: tabActiva.value,
        agrupar: false,
      }),
      facturasService.resumenFaltantes(filtrosComunes),
    ])

    if (seq !== seqCarga) return

    const lista = Array.isArray(resLista) ? resLista : resLista?.items || []
    const totalRes = resLista?.total ?? lista.length
    if (lista.length === 0 && skip > 0 && totalRes > 0) {
      await cargar(Math.max(0, skip - LIMIT), { conservarExpandidas })
      return
    }
    items.value = lista
    total.value = totalRes
    skipActual.value = resLista?.skip ?? skip
    if (resResumen) {
      resumen.value = {
        total_incidencias: resResumen.total_incidencias ?? 0,
        no_recibidas: resResumen.no_recibidas ?? 0,
        incompletas: resResumen.incompletas ?? 0,
        por_confirmar: resResumen.por_confirmar ?? 0,
        cajas_faltantes_total: resResumen.cajas_faltantes_total ?? 0,
        cajas_faltantes_no_recibidas: resResumen.cajas_faltantes_no_recibidas ?? 0,
        cajas_faltantes_incompletas: resResumen.cajas_faltantes_incompletas ?? 0,
        cajas_faltantes_por_confirmar: resResumen.cajas_faltantes_por_confirmar ?? 0,
      }
    }

    if (conservarExpandidas) {
      const idsPagina = new Set(lista.map((f) => f.id))
      expandidas.value = expandidas.value.filter((id) => idsPagina.has(id))
    } else {
      expandidas.value = []
    }
  } catch (err) {
    if (seq === seqCarga) {
      toastCatch(err, 'No se pudieron cargar las facturas faltantes.')
    }
  } finally {
    if (seq === seqCarga) {
      cargando.value = false
    }
  }
}

async function recargarActual() {
  await cargar(skipActual.value, { conservarExpandidas: true })
}

watch([tabActiva, qDebounced, filtroCliente, filtroContenedor], () => {
  cargar(0, { conservarExpandidas: false })
})

watch(
  () => ui.resetNavegacionKey,
  () => {
    tabActiva.value = 'todos'
    limpiarFiltros()
    expandidas.value = []
  },
)

onMounted(async () => {
  await Promise.all([
    dataStore.cargarOpcionesFacturas().catch(() => {}),
    cargar(0),
  ])
})

function abrirModalNota(fac) {
  if (!puedeEditar.value) return
  notaFactura.value = fac
  notaTexto.value = fac.notas_faltante || ''
  modalNotaAbierto.value = true
}

async function guardarNotaRapida() {
  if (!notaFactura.value || guardandoNota.value) return
  guardandoNota.value = true
  try {
    await facturasService.guardarNota(notaFactura.value.id, notaTexto.value.trim())
    invalidarFacturaCaches(notaFactura.value.id)
    modalNotaAbierto.value = false
    toastSuccess('Observación actualizada')
    await recargarActual()
  } catch (err) {
    toastCatch(err, 'No se pudo actualizar la observación.')
  } finally {
    guardandoNota.value = false
  }
}

function abrirModalRecibir(fac) {
  if (!puedeRecibir.value || !fac) return
  facturaARecibir.value = fac
  modalRecibirAbierto.value = true
}

async function marcarNoLlegada(fac) {
  if (!puedeEditar.value || procesandoId.value) return
  const ok = await confirm({
    titulo: `Marcar factura #${fac.numero_factura} como No Recibido`,
    mensaje: 'Se registrará que esta factura no llegó en el contenedor (0 cajas recibidas).',
    confirmarTexto: 'Marcar No Recibido',
    variante: 'danger',
  })
  if (!ok) return

  procesandoId.value = fac.id
  try {
    await facturasService.marcarNoRecibido(fac.id)
    invalidarFacturaCaches(fac.id)
    toastSuccess(`Factura #${fac.numero_factura} marcada como No Recibido`)
    await recargarActual()
  } catch (err) {
    toastCatch(err, 'No se pudo marcar como No Recibido.')
  } finally {
    procesandoId.value = null
  }
}

function claseKpiCard(card) {
  const activa = tabActiva.value === card.key
  if (card.tone === 'danger') {
    return activa
      ? 'bg-rose-50 border-rose-400 dark:bg-rose-500/15 dark:border-rose-400 shadow-xs'
      : 'bg-[var(--wms-surface)] border-[var(--wms-border)] hover:border-rose-300 dark:hover:border-rose-500/40'
  }
  if (card.tone === 'warning') {
    return activa
      ? 'bg-amber-50 border-amber-400 dark:bg-amber-500/15 dark:border-amber-400 shadow-xs'
      : 'bg-[var(--wms-surface)] border-[var(--wms-border)] hover:border-amber-300 dark:hover:border-amber-500/40'
  }
  if (card.tone === 'info') {
    return activa
      ? 'bg-sky-50 border-sky-400 dark:bg-sky-500/15 dark:border-sky-400 shadow-xs'
      : 'bg-[var(--wms-surface)] border-[var(--wms-border)] hover:border-sky-300 dark:hover:border-sky-500/40'
  }
  return activa
    ? 'bg-[var(--wms-accent-soft)] border-[var(--wms-accent-border)] shadow-xs'
    : 'bg-[var(--wms-surface)] border-[var(--wms-border)] hover:border-[var(--wms-border-strong)]'
}

function claseCountKpi(card) {
  if (card.tone === 'danger') return 'text-rose-600 dark:text-rose-400'
  if (card.tone === 'warning') return 'text-amber-700 dark:text-amber-300'
  if (card.tone === 'info') return 'text-sky-700 dark:text-sky-300'
  return 'text-[var(--wms-accent-text)]'
}
</script>

<template>
  <div class="space-y-4">
    <!-- Header -->
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div>
        <h2 class="text-lg sm:text-xl font-extrabold wms-text tracking-tight">
          Facturas Faltantes e Incompletas
        </h2>
        <p class="text-xs sm:text-sm wms-text-muted tabular-nums">
          {{ total }} factura(s) en esta vista · {{ resumen.cajas_faltantes_total }} caja(s) faltantes en incidencias
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <AppButton
          v-if="expandidasVisiblesCount > 0"
          variant="secondary"
          size="sm"
          icon="chevron-up"
          @click="expandidas = []"
        >
          Contraer abiertas ({{ expandidasVisiblesCount }})
        </AppButton>

        <AppButton
          variant="secondary"
          size="sm"
          icon="refresh"
          :loading="cargando"
          @click="recargarActual"
        >
          Actualizar
        </AppButton>
      </div>
    </div>

    <!-- Clickable KPI Filter Cards -->
    <section class="grid grid-cols-2 lg:grid-cols-4 gap-3">
      <button
        v-for="card in kpiCards"
        :key="card.key"
        type="button"
        @click="tabActiva = card.key"
        :class="[
          'text-left rounded-2xl border p-3.5 sm:p-4 transition cursor-pointer',
          claseKpiCard(card),
        ]"
      >
        <p class="text-[11px] sm:text-xs font-bold uppercase tracking-wider wms-text-muted truncate">
          {{ card.label }}
        </p>
        <p :class="['mt-1 text-2xl sm:text-3xl font-extrabold tabular-nums leading-none', claseCountKpi(card)]">
          {{ card.count }}
        </p>
        <p class="mt-1.5 text-[11px] sm:text-xs font-semibold wms-text-secondary truncate tabular-nums">
          {{ card.sub }}
        </p>
      </button>
    </section>

    <!-- Search & Selectors -->
    <section class="wms-card p-3.5 sm:p-4">
      <div class="grid grid-cols-1 lg:grid-cols-12 gap-2.5 items-center">
        <div class="lg:col-span-5 relative">
          <AppIcon
            name="search"
            :size="16"
            class="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--wms-text-muted)] pointer-events-none"
          />
          <input
            v-model="filtroQ"
            type="text"
            class="wms-input pl-10 pr-9"
            placeholder="Buscar N° factura, cliente, contenedor o artículo..."
          />
          <button
            v-if="filtroQ"
            type="button"
            @click="filtroQ = ''"
            class="absolute right-2 top-1/2 -translate-y-1/2 p-1.5 rounded-lg text-[var(--wms-text-muted)] hover:text-[var(--wms-text)] hover:bg-[var(--wms-surface-3)] cursor-pointer"
            aria-label="Limpiar búsqueda"
          >
            <AppIcon name="x" :size="14" />
          </button>
        </div>

        <div class="lg:col-span-4">
          <ClienteFiltroSelect
            v-model="filtroCliente"
            :clientes="opcionesFacturas.clientes"
            placeholder="Filtrar cliente (código o nombre)..."
          />
        </div>

        <div class="lg:col-span-3 flex items-center gap-2">
          <select
            v-model="filtroContenedor"
            class="wms-input flex-1"
            aria-label="Filtrar por contenedor"
          >
            <option value="">Contenedor: Todos</option>
            <option v-for="cont in opcionesFacturas.contenedores" :key="cont" :value="cont">
              Contenedor: {{ cont }}
            </option>
          </select>

          <AppButton
            v-if="hayFiltros"
            variant="secondary"
            size="sm"
            @click="limpiarFiltros"
          >
            Limpiar
          </AppButton>
        </div>
      </div>
    </section>

    <!-- Results -->
    <div v-if="cargando && items.length === 0" class="wms-card p-10 text-center text-sm wms-text-muted">
      Cargando facturas faltantes...
    </div>

    <EmptyState
      v-else-if="items.length === 0"
      icon="check-circle"
      title="Sin facturas en esta categoría"
      :description="
        hayFiltros
          ? 'No hay facturas faltantes o incompletas que coincidan con los filtros activos.'
          : 'No se encontraron facturas pendientes en esta pestaña.'
      "
    >
      <AppButton v-if="hayFiltros" variant="secondary" size="sm" @click="limpiarFiltros">
        Limpiar filtros
      </AppButton>
    </EmptyState>

    <section v-else class="wms-card overflow-hidden">
      <!-- Desktop Table -->
      <div class="hidden md:block overflow-x-auto">
        <table class="min-w-full wms-divide-y text-sm">
          <thead class="wms-thead">
            <tr>
              <th class="px-4 py-3 text-left">Factura</th>
              <th class="px-4 py-3 text-left">Cliente</th>
              <th class="px-4 py-3 text-center">Contenedor</th>
              <th class="px-4 py-3 text-center">Estado</th>
              <th class="px-4 py-3 text-center">Rec. / Esp.</th>
              <th class="px-4 py-3 text-center">Faltan</th>
              <th class="px-4 py-3 text-left">Observación</th>
              <th v-if="!esTenant && (puedeEditar || puedeRecibir)" class="px-4 py-3 text-right">Acciones</th>
            </tr>
          </thead>
          <tbody class="wms-divide-y bg-[var(--wms-surface)]">
            <template v-for="fac in items" :key="fac.id">
              <tr
                @click="toggleExpandir(fac.id)"
                class="wms-row-hover cursor-pointer transition"
                :class="estaExpandida(fac.id) ? 'bg-[var(--wms-surface-2)]' : ''"
              >
                <td class="px-4 py-3 whitespace-nowrap">
                  <div class="flex items-center gap-2">
                    <AppIcon
                      :name="estaExpandida(fac.id) ? 'chevron-up' : 'chevron-down'"
                      :size="15"
                      class="text-[var(--wms-text-muted)] shrink-0"
                    />
                    <span class="font-extrabold text-[var(--wms-accent-text)] tabular-nums">
                      #{{ fac.numero_factura }}
                    </span>
                    <AppIcon
                      v-if="fac.foto_factura_url"
                      name="photo"
                      :size="13"
                      class="text-sky-600 dark:text-sky-400"
                      title="Tiene foto"
                    />
                  </div>
                </td>

                <td class="px-4 py-3 max-w-[230px]">
                  <button
                    v-if="puedeVerClientes && fac.codigo_cliente && fac.codigo_cliente !== 'N/A'"
                    type="button"
                    @click.stop="irACliente(fac.codigo_cliente)"
                    class="text-left font-bold wms-link hover:underline block truncate max-w-full cursor-pointer"
                  >
                    {{ fac.cliente }}
                  </button>
                  <p v-else class="font-bold wms-text truncate">{{ fac.cliente }}</p>
                  <p class="text-xs wms-text-muted tabular-nums">{{ fac.codigo_cliente }}</p>
                </td>

                <td class="px-4 py-3 text-center whitespace-nowrap">
                  <button
                    v-if="puedeVerContenedores && fac.contenedor && fac.contenedor !== 'S/N'"
                    type="button"
                    @click.stop="irAContenedor(fac.contenedor)"
                    class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border-strong)] hover:border-[var(--wms-accent-border)] text-[var(--wms-accent-text)] hover:bg-[var(--wms-accent-soft)] font-bold text-xs cursor-pointer transition"
                  >
                    <AppIcon name="ship" :size="12" />
                    <span>{{ fac.contenedor }}</span>
                  </button>
                  <span v-else class="text-xs font-bold wms-text-muted">{{ fac.contenedor || '—' }}</span>
                </td>

                <td class="px-4 py-3 text-center whitespace-nowrap">
                  <div class="inline-flex flex-col items-center gap-0.5">
                    <StatusBadge :status="fac.estado_llegada || 'Por Confirmar'" size="xs" />
                    <span v-if="(fac.cantidad_despachada || 0) > 0" class="text-[11px] wms-text-subtle tabular-nums">
                      Desp.: {{ fac.cantidad_despachada }}
                    </span>
                  </div>
                </td>

                <td class="px-4 py-3 text-center tabular-nums whitespace-nowrap font-bold">
                  <span class="text-rose-600 dark:text-rose-400">{{ fac.cantidad_recibida || 0 }}</span>
                  <span class="wms-text-muted"> / {{ fac.cantidad_esperada || 0 }}</span>
                </td>

                <td class="px-4 py-3 text-center whitespace-nowrap tabular-nums">
                  <span
                    v-if="cajasFaltantes(fac) > 0"
                    :class="[
                      'inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-extrabold border',
                      fac.estado_llegada === 'No Recibido'
                        ? 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/35'
                        : 'bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/35',
                    ]"
                  >
                    -{{ cajasFaltantes(fac) }} cj
                  </span>
                  <span v-else class="text-xs wms-text-subtle">—</span>
                </td>

                <td class="px-4 py-3 max-w-[260px]">
                  <p
                    v-if="fac.notas_faltante && fac.notas_faltante.trim()"
                    :title="fac.notas_faltante"
                    class="text-xs text-amber-800 dark:text-amber-200 truncate"
                  >
                    {{ fac.notas_faltante }}
                  </p>
                  <span v-else class="text-xs wms-text-subtle italic">Sin nota</span>
                </td>

                <td
                  v-if="!esTenant && (puedeEditar || puedeRecibir)"
                  class="px-4 py-3 text-right whitespace-nowrap"
                  @click.stop
                >
                  <div class="inline-flex items-center gap-1.5">
                    <AppButton
                      v-if="puedeEditar"
                      variant="secondary"
                      size="xs"
                      icon="note"
                      @click="abrirModalNota(fac)"
                      title="Editar observación"
                    >
                      Nota
                    </AppButton>
                    <AppButton
                      v-if="puedeRecibir && fac.estado_contenedor !== 'En Tránsito' && cajasFaltantes(fac) > 0"
                      variant="success-soft"
                      size="xs"
                      icon="check"
                      :disabled="procesandoId !== null"
                      @click="abrirModalRecibir(fac)"
                      title="Registrar cantidad de cajas recibidas"
                    >
                      Recibir
                    </AppButton>
                    <AppButton
                      v-if="puedeEditar && fac.estado_llegada === 'Por Confirmar' && fac.estado_contenedor !== 'En Tránsito' && (fac.cantidad_despachada || 0) === 0"
                      variant="danger-soft"
                      size="xs"
                      icon="alert"
                      :loading="procesandoId === fac.id"
                      :disabled="procesandoId !== null"
                      @click="marcarNoLlegada(fac)"
                      title="Marcar factura como No Recibido"
                    >
                      No llegó
                    </AppButton>
                  </div>
                </td>
              </tr>

              <tr v-if="estaExpandida(fac.id)">
                <td
                  :colspan="!esTenant && (puedeEditar || puedeRecibir) ? 8 : 7"
                  class="p-4 bg-[var(--wms-bg)] border-l-4 border-l-[var(--wms-accent)]"
                >
                  <TarjetaFactura
                    :factura="fac"
                    :puede-editar="puedeEditar"
                    :puede-eliminar="puedeEliminar"
                    modo-embebido
                    @recargar="recargarActual"
                  />
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>

      <!-- Mobile Compact Cards -->
      <div class="md:hidden wms-divide-y">
        <div v-for="fac in items" :key="`mob-${fac.id}`" class="bg-[var(--wms-surface)]">
          <div
            @click="toggleExpandir(fac.id)"
            class="p-3.5 space-y-2.5 cursor-pointer hover:bg-[var(--wms-surface-2)] transition"
            :class="estaExpandida(fac.id) ? 'bg-[var(--wms-surface-2)]' : ''"
          >
            <div class="flex items-start justify-between gap-2">
              <div class="min-w-0 space-y-0.5">
                <div class="flex items-center gap-1.5 flex-wrap">
                  <span class="font-extrabold text-sm text-[var(--wms-accent-text)] tabular-nums">
                    #{{ fac.numero_factura }}
                  </span>
                  <StatusBadge :status="fac.estado_llegada || 'Por Confirmar'" size="xs" />
                  <span
                    v-if="cajasFaltantes(fac) > 0"
                    :class="[
                      'px-2 py-0.5 rounded-full text-[11px] font-extrabold border tabular-nums',
                      fac.estado_llegada === 'No Recibido'
                        ? 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:border-rose-500/35'
                        : 'bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:border-amber-500/35',
                    ]"
                  >
                    -{{ cajasFaltantes(fac) }} cj
                  </span>
                </div>
                <p class="text-xs font-bold wms-text truncate">
                  {{ fac.cliente }} <span class="wms-text-muted font-normal">({{ fac.codigo_cliente }})</span>
                </p>
              </div>

              <div class="flex items-center gap-1.5 shrink-0">
                <span class="px-2 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border-strong)] text-[var(--wms-accent-text)] font-bold text-[11px]">
                  {{ fac.contenedor || '—' }}
                </span>
                <AppIcon
                  :name="estaExpandida(fac.id) ? 'chevron-up' : 'chevron-down'"
                  :size="16"
                  class="text-[var(--wms-text-muted)]"
                />
              </div>
            </div>

            <div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs tabular-nums wms-text-muted">
              <span>
                Recibidas: <strong class="text-rose-600 dark:text-rose-400">{{ fac.cantidad_recibida || 0 }}</strong> / {{ fac.cantidad_esperada || 0 }}
              </span>
              <span v-if="(fac.cantidad_despachada || 0) > 0">
                Desp.: <strong class="wms-text">{{ fac.cantidad_despachada }}</strong>
              </span>
            </div>

            <div
              v-if="fac.notas_faltante && fac.notas_faltante.trim()"
              class="px-2.5 py-1.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 dark:bg-amber-500/12 dark:border-amber-500/35 dark:text-amber-200 text-xs"
            >
              {{ fac.notas_faltante }}
            </div>

            <div
              v-if="!esTenant && (puedeEditar || puedeRecibir)"
              class="flex flex-wrap items-center gap-1.5 pt-1"
              @click.stop
            >
              <AppButton v-if="puedeEditar" variant="secondary" size="xs" icon="note" @click="abrirModalNota(fac)">
                Nota
              </AppButton>
              <AppButton
                v-if="puedeRecibir && fac.estado_contenedor !== 'En Tránsito' && cajasFaltantes(fac) > 0"
                variant="success-soft"
                size="xs"
                icon="check"
                :disabled="procesandoId !== null"
                @click="abrirModalRecibir(fac)"
              >
                Recibir
              </AppButton>
              <AppButton
                v-if="puedeEditar && fac.estado_llegada === 'Por Confirmar' && fac.estado_contenedor !== 'En Tránsito' && (fac.cantidad_despachada || 0) === 0"
                variant="danger-soft"
                size="xs"
                icon="alert"
                :loading="procesandoId === fac.id"
                :disabled="procesandoId !== null"
                @click="marcarNoLlegada(fac)"
              >
                No llegó
              </AppButton>
            </div>
          </div>

          <div
            v-if="estaExpandida(fac.id)"
            class="p-3 bg-[var(--wms-bg)] border-t border-[var(--wms-combo-border)]"
          >
            <TarjetaFactura
              :factura="fac"
              :puede-editar="puedeEditar"
              :puede-eliminar="puedeEliminar"
              modo-embebido
              @recargar="recargarActual"
            />
          </div>
        </div>
      </div>

      <div class="px-4 pb-4">
        <Paginador
          :total="total"
          :skip="skipActual"
          :limit="LIMIT"
          :loading="cargando"
          @change="(nuevoSkip) => cargar(nuevoSkip)"
        />
      </div>
    </section>

    <!-- Quick Note Modal -->
    <BaseModal
      :model-value="modalNotaAbierto"
      :title="`Observación · Factura #${notaFactura?.numero_factura || ''}`"
      size="sm"
      :persistent="guardandoNota"
      @update:model-value="(val) => { if (!val) modalNotaAbierto = false }"
    >
      <div class="space-y-2">
        <label class="wms-label">Detalle del faltante o novedad</label>
        <textarea
          v-model="notaTexto"
          rows="3"
          class="wms-input"
          placeholder="Ej: Faltan 3 cajas al abrir el contenedor..."
        />
      </div>
      <template #footer>
        <AppButton variant="secondary" :disabled="guardandoNota" @click="modalNotaAbierto = false">
          Cancelar
        </AppButton>
        <AppButton variant="success" icon="check" :loading="guardandoNota" @click="guardarNotaRapida">
          Guardar nota
        </AppButton>
      </template>
    </BaseModal>

    <RecibirFacturaModal
      v-if="puedeRecibir"
      v-model="modalRecibirAbierto"
      :factura="facturaARecibir"
      @recibida="recargarActual"
    />
  </div>
</template>
