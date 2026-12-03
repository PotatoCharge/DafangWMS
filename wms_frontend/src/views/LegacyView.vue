<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useAuthStore } from '../stores/auth'
import { useUiStore } from '../stores/ui'
import { legacyService } from '../services/legacyService'
import { useDebouncedValue } from '../composables/useDebouncedValue'
import { useToast } from '../composables/useToast'
import { useMediaUrl } from '../composables/useMediaUrl'
import AppIcon from '../components/ui/AppIcon.vue'
import AppButton from '../components/ui/AppButton.vue'
import StatusBadge from '../components/ui/StatusBadge.vue'
import EmptyState from '../components/ui/EmptyState.vue'
import Paginador from '../components/ui/Paginador.vue'

const auth = useAuthStore()
const ui = useUiStore()
const { toastSuccess, toastCatch } = useToast()
const { obtenerUrlMedia } = useMediaUrl()

const esTenant = computed(() => auth.rol === 'cliente' || Boolean((auth.codigoCliente || '').trim()))
const puedeSubirFirma = computed(() => !esTenant.value && (auth.tienePermiso('editar') || auth.tienePermiso('crear')))
const puedeVerFirmas = computed(() => auth.tienePermiso('ver_firmas'))

const cargando = ref(false)
const sincronizando = ref(false)
const resumen = ref({
  total_facturas: 0,
  total_clientes: 0,
  total_contenedores: 0,
  total_despachos: 0,
  facturas_con_firma: 0,
  facturas_sin_firma: 0,
})
const opcionesClientes = ref([])
const opcionesContenedores = ref([])
const facturas = ref([])
const total = ref(0)
const skip = ref(0)
const limit = ref(30)

const filtroBusqueda = ref('')
const filtroCliente = ref('')
const filtroContenedor = ref('')
const filtroFirma = ref('')
const busquedaDebounced = useDebouncedValue(filtroBusqueda, 260)

const inputArchivoFirma = ref(null)
const facturaObjetivo = ref(null)
const despachoObjetivo = ref(null)
const subiendoFacturaId = ref(null)

let solicitudSeq = 0

const hayFiltros = computed(() =>
  Boolean(filtroBusqueda.value.trim() || filtroCliente.value || filtroContenedor.value || filtroFirma.value),
)

function construirParams(nuevoSkip = 0) {
  const params = { offset: nuevoSkip, limit: limit.value }
  if (busquedaDebounced.value.trim()) params.q = busquedaDebounced.value.trim()
  if (filtroCliente.value) params.cliente = filtroCliente.value
  if (filtroContenedor.value) params.container = filtroContenedor.value
  if (filtroFirma.value) params.estado_firma = filtroFirma.value
  return params
}

async function cargarPanel(nuevoSkip = 0) {
  const seq = ++solicitudSeq
  cargando.value = true
  skip.value = nuevoSkip
  try {
    const panelRes = await legacyService.obtenerPanel(construirParams(nuevoSkip))
    if (seq !== solicitudSeq) return
    if (panelRes?.resumen) resumen.value = panelRes.resumen
    if (panelRes?.filtros) {
      opcionesClientes.value = panelRes.filtros.clientes || []
      opcionesContenedores.value = panelRes.filtros.contenedores || []
    }
    const items = panelRes?.facturas?.items || []
    facturas.value = items
    total.value = panelRes?.facturas?.total ?? items.length
  } catch (err) {
    if (seq === solicitudSeq) {
      toastCatch(err, 'No se pudo cargar el histórico Legacy.')
    }
  } finally {
    if (seq === solicitudSeq) cargando.value = false
  }
}

async function cargarPagina(nuevoSkip = 0) {
  const seq = ++solicitudSeq
  cargando.value = true
  skip.value = nuevoSkip
  try {
    const res = await legacyService.listarFacturas(construirParams(nuevoSkip))
    if (seq !== solicitudSeq) return
    facturas.value = res?.items || []
    total.value = res?.total || 0
  } catch (err) {
    if (seq === solicitudSeq) {
      toastCatch(err, 'Error cargando listado Legacy.')
    }
  } finally {
    if (seq === solicitudSeq) cargando.value = false
  }
}

function alternarFiltroFirma(valor) {
  filtroFirma.value = filtroFirma.value === valor ? '' : valor
}

function limpiarFiltros() {
  filtroBusqueda.value = ''
  filtroCliente.value = ''
  filtroContenedor.value = ''
  filtroFirma.value = ''
}

watch([busquedaDebounced, filtroCliente, filtroContenedor, filtroFirma], () => {
  cargarPagina(0)
})

async function sincronizarDesdeSqlite() {
  sincronizando.value = true
  try {
    const data = await legacyService.sincronizarSqlite(true)
    toastSuccess(
      `${data.detalle || 'Sincronización completa'} (${data.clientes || 0} clientes, ${data.facturas || 0} facturas)`,
    )
    await cargarPanel(0)
  } catch (err) {
    toastCatch(err, 'No se pudo sincronizar desde SQLite.')
  } finally {
    sincronizando.value = false
  }
}

function seleccionarArchivoFirma(fac, despachoId = null) {
  if (!fac || subiendoFacturaId.value !== null) return
  const el = inputArchivoFirma.value
  if (!el) return
  facturaObjetivo.value = fac
  despachoObjetivo.value = despachoId
  el.value = ''
  el.click()
}

async function procesarArchivoFirma(event) {
  const input = event.target
  const file = input.files?.[0]
  const fac = facturaObjetivo.value
  const despachoId = despachoObjetivo.value
  facturaObjetivo.value = null
  despachoObjetivo.value = null
  if (!file || !fac) {
    input.value = ''
    return
  }

  subiendoFacturaId.value = fac.id
  try {
    const formData = new FormData()
    formData.append('foto', file)
    if (despachoId !== null && despachoId !== undefined) {
      formData.append('despacho_id', String(despachoId))
    }
    await legacyService.subirFirma(fac.id, formData)
    toastSuccess(`Firma de factura ${fac.numero_factura} guardada`)
    await cargarPanel(skip.value)
  } catch (err) {
    toastCatch(err, 'No se pudo subir la foto de firma.')
  } finally {
    input.value = ''
    subiendoFacturaId.value = null
  }
}

onMounted(() => {
  cargarPanel(0)
})
</script>

<template>
  <div class="space-y-5">
    <!-- Top Header -->
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div>
        <h2 class="text-lg sm:text-xl font-extrabold wms-text tracking-tight">Archivo Histórico (Legacy)</h2>
        <p class="text-xs sm:text-sm wms-text-muted">
          Histórico consolidado de entregas y digitalización de firmas anteriores
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <AppButton
          v-if="puedeSubirFirma"
          variant="secondary"
          size="sm"
          icon="upload"
          :loading="sincronizando"
          :disabled="cargando"
          @click="sincronizarDesdeSqlite"
        >
          Sincronizar SQLite
        </AppButton>
        <AppButton variant="secondary" size="sm" icon="refresh" :loading="cargando" @click="cargarPanel(skip)">
          Actualizar
        </AppButton>
        <a
          v-if="puedeVerFirmas"
          :href="legacyService.urlExcelFirmasGlobal()"
          target="_blank"
          rel="noopener"
          class="wms-btn-export"
        >
          <AppIcon name="download" :size="15" class="text-emerald-600 dark:text-emerald-400" />
          <span>Excel firmas</span>
        </a>
      </div>
    </div>

    <!-- Clickable Summary Stats -->
    <section class="grid grid-cols-2 lg:grid-cols-4 gap-3">
      <button
        type="button"
        @click="limpiarFiltros()"
        class="wms-card p-4 text-left hover:border-[var(--wms-border-strong)] transition cursor-pointer"
      >
        <p class="text-xs font-bold uppercase tracking-wide wms-text-muted">Total Facturas</p>
        <p class="mt-1 text-xl sm:text-2xl font-extrabold wms-text tabular-nums">
          {{ resumen.total_facturas }}
        </p>
        <p class="text-[11px] wms-text-muted mt-0.5 tabular-nums">
          {{ resumen.total_clientes }} clientes · {{ resumen.total_contenedores }} cont.
        </p>
      </button>

      <div class="wms-card p-4">
        <p class="text-xs font-bold uppercase tracking-wide wms-text-muted">Total Despachos</p>
        <p class="mt-1 text-xl sm:text-2xl font-extrabold text-[var(--wms-accent-text)] tabular-nums">
          {{ resumen.total_despachos }}
        </p>
        <p class="text-[11px] wms-text-muted mt-0.5">Salidas históricas</p>
      </div>

      <button
        type="button"
        @click="alternarFiltroFirma('con_firma')"
        :class="[
          'wms-card p-4 text-left transition cursor-pointer',
          filtroFirma === 'con_firma'
            ? 'ring-2 ring-emerald-500/35 bg-emerald-500/8 border-emerald-500/60'
            : 'hover:border-emerald-500/50',
        ]"
      >
        <p class="text-xs font-bold uppercase tracking-wide text-emerald-700 dark:text-emerald-300">Con Foto de Firma</p>
        <p class="mt-1 text-xl sm:text-2xl font-extrabold text-emerald-600 dark:text-emerald-400 tabular-nums">
          {{ resumen.facturas_con_firma }}
        </p>
        <p class="text-[11px] wms-text-muted mt-0.5">Toca para filtrar</p>
      </button>

      <button
        type="button"
        @click="alternarFiltroFirma('sin_firma')"
        :class="[
          'wms-card p-4 text-left transition cursor-pointer',
          filtroFirma === 'sin_firma'
            ? 'ring-2 ring-amber-500/35 bg-amber-500/8 border-amber-500/60'
            : 'hover:border-amber-500/50',
        ]"
      >
        <p class="text-xs font-bold uppercase tracking-wide text-amber-700 dark:text-amber-300">Pendientes de Firma</p>
        <p class="mt-1 text-xl sm:text-2xl font-extrabold text-amber-700 dark:text-amber-300 tabular-nums">
          {{ resumen.facturas_sin_firma }}
        </p>
        <p class="text-[11px] wms-text-muted mt-0.5">Toca para ver faltantes</p>
      </button>
    </section>

    <!-- Filter Bar -->
    <section class="wms-card p-3.5 sm:p-4">
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 gap-3 items-end">
        <div class="sm:col-span-2 lg:col-span-5">
          <label class="wms-label">Búsqueda rápida</label>
          <div class="relative">
            <AppIcon name="search" :size="16" class="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--wms-text-muted)] pointer-events-none" />
            <input
              v-model="filtroBusqueda"
              type="text"
              class="wms-input pl-10"
              placeholder="Factura, cliente, contenedor o fecha..."
            />
          </div>
        </div>

        <div class="lg:col-span-3">
          <label class="wms-label">Cliente</label>
          <select v-model="filtroCliente" class="wms-input">
            <option value="">Todos ({{ opcionesClientes.length }})</option>
            <option v-for="cli in opcionesClientes" :key="cli" :value="cli">{{ cli }}</option>
          </select>
        </div>

        <div class="lg:col-span-2">
          <label class="wms-label">Contenedor</label>
          <select v-model="filtroContenedor" class="wms-input">
            <option value="">Todos</option>
            <option v-for="cont in opcionesContenedores" :key="cont" :value="cont">{{ cont }}</option>
          </select>
        </div>

        <div class="lg:col-span-2 flex gap-2">
          <select v-model="filtroFirma" class="wms-input">
            <option value="">Todas las firmas</option>
            <option value="con_firma">Firmadas</option>
            <option value="sin_firma">Sin firma</option>
          </select>
          <AppButton v-if="hayFiltros" variant="ghost" size="sm" icon="x" @click="limpiarFiltros" title="Limpiar filtros" />
        </div>
      </div>
    </section>

    <div v-if="cargando && facturas.length === 0" class="wms-card p-10 text-center text-sm wms-text-muted">
      Cargando registros históricos...
    </div>

    <EmptyState
      v-else-if="facturas.length === 0"
      icon="legacy"
      title="No hay facturas en histórico con estos filtros"
      description="Ajusta la búsqueda o limpia los filtros activos."
    >
      <AppButton v-if="hayFiltros" variant="secondary" size="sm" @click="limpiarFiltros">Limpiar filtros</AppButton>
    </EmptyState>

    <div v-else class="wms-card overflow-hidden">
      <!-- Desktop Table -->
      <div class="hidden lg:block overflow-x-auto">
        <table class="min-w-full wms-divide-y text-sm">
          <thead class="wms-thead">
            <tr>
              <th class="px-4 py-3 text-left">Cliente</th>
              <th class="px-4 py-3 text-left">N° Factura</th>
              <th class="px-4 py-3 text-right">Monto</th>
              <th class="px-4 py-3 text-left">Contenedor</th>
              <th class="px-4 py-3 text-left">Despachos registrados</th>
              <th class="px-4 py-3 text-left">Firma digitalizada</th>
            </tr>
          </thead>
          <tbody class="wms-divide-y">
            <tr v-for="fac in facturas" :key="fac.id" class="wms-row-hover">
              <td class="px-4 py-3.5">
                <button
                  type="button"
                  @click="filtroCliente = fac.cliente_codigo"
                  class="px-2.5 py-1 rounded-lg wms-pill-accent text-xs font-extrabold cursor-pointer hover:opacity-85"
                >
                  {{ fac.cliente_codigo }}
                </button>
              </td>
              <td class="px-4 py-3.5">
                <p class="font-extrabold wms-text">#{{ fac.numero_factura }}</p>
                <p v-if="fac.hora_registro" class="text-[11px] wms-text-muted">{{ fac.hora_registro }}</p>
              </td>
              <td class="px-4 py-3.5 text-right font-bold text-amber-700 dark:text-amber-300 tabular-nums">
                ${{ Number(fac.monto_total || 0).toFixed(2) }}
              </td>
              <td class="px-4 py-3.5">
                <div class="flex flex-wrap gap-1">
                  <template
                    v-for="cont in (fac.contenedores?.length ? fac.contenedores : [fac.container || 'S/N'])"
                    :key="cont"
                  >
                    <button
                      v-if="String(cont) !== 'S/N'"
                      type="button"
                      @click="filtroContenedor = String(cont)"
                      class="px-2 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border-strong)] hover:border-[var(--wms-accent-border)] wms-text-secondary hover:text-[var(--wms-accent-text)] text-xs font-bold cursor-pointer"
                    >
                      {{ cont }}
                    </button>
                    <span
                      v-else
                      class="px-2 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border)] wms-text-subtle text-xs font-semibold"
                    >
                      S/N
                    </span>
                  </template>
                </div>
              </td>
              <td class="px-4 py-3.5">
                <div v-if="fac.despachos && fac.despachos.length > 0" class="space-y-1.5">
                  <div
                    v-for="d in fac.despachos"
                    :key="d.id"
                    class="flex items-center justify-between gap-2 bg-[var(--wms-surface-2)] border border-[var(--wms-border)] px-2.5 py-1.5 rounded-lg text-xs"
                  >
                    <div class="tabular-nums">
                      <span v-if="fac.despachos.length > 1" class="font-bold text-[var(--wms-accent-text)]">#{{ d.numero_orden }}: </span>
                      <span class="wms-text-secondary">{{ d.fecha_despacho || 'Sin fecha' }}</span>
                      <span class="font-bold text-emerald-600 dark:text-emerald-400 ml-2">{{ d.cantidad }} cj</span>
                      <span v-if="fac.despachos.length > 1 && d.container" class="wms-text-subtle ml-1">
                        ({{ d.container }})
                      </span>
                    </div>
                    <div v-if="fac.despachos.length > 1" class="flex items-center gap-1">
                      <AppButton
                        v-if="d.foto_firma_url && puedeVerFirmas"
                        variant="secondary"
                        size="xs"
                        icon="eye"
                        @click="ui.abrirVisor(obtenerUrlMedia(d.foto_firma_url), `Firma ${fac.numero_factura}`)"
                      />
                      <AppButton
                        v-if="puedeSubirFirma"
                        variant="ghost"
                        size="xs"
                        icon="upload"
                        :disabled="subiendoFacturaId === fac.id"
                        @click="seleccionarArchivoFirma(fac, d.id)"
                        :title="d.foto_firma_url ? 'Reemplazar firma' : 'Subir firma'"
                      />
                    </div>
                  </div>
                </div>
                <span v-else class="text-xs wms-text-subtle">Sin despachos</span>
              </td>
              <td class="px-4 py-3.5">
                <div class="flex flex-wrap items-center gap-1.5">
                  <template v-if="fac.tiene_firma">
                    <template v-if="puedeVerFirmas && fac.fotos_firma?.length">
                      <AppButton
                        v-for="(fUrl, idx) in fac.fotos_firma"
                        :key="fUrl"
                        variant="primary"
                        size="xs"
                        icon="eye"
                        @click="ui.abrirVisor(obtenerUrlMedia(fUrl), `Firma ${fac.numero_factura}`)"
                      >
                        {{ fac.fotos_firma.length > 1 ? `Firma ${idx + 1}` : 'Ver firma' }}
                      </AppButton>
                    </template>
                    <StatusBadge v-else status="Firmado" size="xs" />
                  </template>
                  <StatusBadge v-else status="Sin Firma" size="xs" />

                  <AppButton
                    v-if="puedeSubirFirma"
                    variant="secondary"
                    size="xs"
                    icon="upload"
                    :loading="subiendoFacturaId === fac.id"
                    @click="seleccionarArchivoFirma(fac, null)"
                  >
                    {{ fac.tiene_firma ? 'Reemplazar' : 'Subir firma' }}
                  </AppButton>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Mobile Stacked Cards -->
      <div class="lg:hidden p-3 space-y-3 bg-[var(--wms-bg)]">
        <div
          v-for="fac in facturas"
          :key="`mob-${fac.id}`"
          :class="[
            'wms-subcard p-4 space-y-3 border-l-4',
            fac.tiene_firma ? 'border-l-emerald-500' : 'border-l-amber-500',
          ]"
        >
          <div class="flex items-start justify-between gap-2">
            <div>
              <div class="flex items-center gap-2">
                <span class="text-base font-extrabold wms-text">#{{ fac.numero_factura }}</span>
                <button
                  type="button"
                  @click="filtroCliente = fac.cliente_codigo"
                  class="px-2 py-0.5 rounded-md wms-pill-accent text-xs font-bold cursor-pointer"
                >
                  {{ fac.cliente_codigo }}
                </button>
              </div>
              <p class="text-xs wms-text-muted mt-0.5 tabular-nums">
                <span class="text-amber-700 dark:text-amber-300 font-semibold">${{ Number(fac.monto_total || 0).toFixed(2) }}</span> · Cont:
                {{ (fac.contenedores?.length ? fac.contenedores : [fac.container || 'S/N']).join(', ') }}
              </p>
            </div>
            <StatusBadge :status="fac.tiene_firma ? 'Firmado' : 'Sin Firma'" size="xs" />
          </div>

          <div v-if="fac.despachos && fac.despachos.length" class="space-y-1.5">
            <div
              v-for="d in fac.despachos"
              :key="`md-${d.id}`"
              class="flex items-center justify-between gap-2 bg-[var(--wms-surface)] border border-[var(--wms-border)] rounded-xl px-3 py-2 text-xs tabular-nums"
            >
              <div class="wms-text-secondary">
                <span v-if="fac.despachos.length > 1" class="font-bold text-[var(--wms-accent-text)]">#{{ d.numero_orden }} · </span>
                <span>{{ d.fecha_despacho || 'Sin fecha' }}</span>
                <span class="font-bold text-emerald-600 dark:text-emerald-400 ml-2">{{ d.cantidad }} cj</span>
              </div>
              <div v-if="fac.despachos.length > 1" class="flex items-center gap-1">
                <AppButton
                  v-if="d.foto_firma_url && puedeVerFirmas"
                  variant="secondary"
                  size="xs"
                  icon="eye"
                  @click="ui.abrirVisor(obtenerUrlMedia(d.foto_firma_url), `Firma ${fac.numero_factura}`)"
                />
                <AppButton
                  v-if="puedeSubirFirma"
                  variant="ghost"
                  size="xs"
                  icon="upload"
                  @click="seleccionarArchivoFirma(fac, d.id)"
                />
              </div>
            </div>
          </div>

          <div class="flex flex-wrap items-center gap-2 pt-1">
            <template v-if="fac.tiene_firma && puedeVerFirmas && fac.fotos_firma?.length">
              <AppButton
                v-for="(fUrl, idx) in fac.fotos_firma"
                :key="`mf-${fUrl}`"
                variant="primary"
                size="sm"
                icon="eye"
                @click="ui.abrirVisor(obtenerUrlMedia(fUrl), `Firma ${fac.numero_factura}`)"
              >
                {{ fac.fotos_firma.length > 1 ? `Firma ${idx + 1}` : 'Ver firma' }}
              </AppButton>
            </template>
            <AppButton
              v-if="puedeSubirFirma"
              variant="secondary"
              size="sm"
              icon="upload"
              class="flex-1"
              :loading="subiendoFacturaId === fac.id"
              @click="seleccionarArchivoFirma(fac, null)"
            >
              {{ fac.tiene_firma ? 'Reemplazar firma' : 'Subir firma' }}
            </AppButton>
          </div>
        </div>
      </div>

      <div class="px-4 pb-4">
        <Paginador
          :total="total"
          :skip="skip"
          :limit="limit"
          :loading="cargando"
          @change="cargarPagina"
        />
      </div>
    </div>

    <input
      ref="inputArchivoFirma"
      type="file"
      accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
      tabindex="-1"
      aria-hidden="true"
      class="fixed top-0 left-0 w-px h-px opacity-0 overflow-hidden pointer-events-none"
      @change="procesarArchivoFirma"
    />
  </div>
</template>
