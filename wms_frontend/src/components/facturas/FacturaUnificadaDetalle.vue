<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '../../stores/auth'
import { useUiStore } from '../../stores/ui'
import { useMediaUrl } from '../../composables/useMediaUrl'
import { pesoFacturaKg } from '../../utils/facturas'
import AppIcon from '../ui/AppIcon.vue'
import AppButton from '../ui/AppButton.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import TarjetaFactura from './TarjetaFactura.vue'
import AgregarADespachoModal from './AgregarADespachoModal.vue'

const props = defineProps({
  grupo: { type: Object, required: true },
  puedeEditar: { type: Boolean, default: true },
  puedeEliminar: { type: Boolean, default: true },
  modoEmbebido: { type: Boolean, default: false },
})

const emit = defineEmits(['recargar', 'ver-todos-contenedores'])

const router = useRouter()
const auth = useAuthStore()
const ui = useUiStore()
const { obtenerUrlMedia } = useMediaUrl()

const tabActiva = ref('contenedores')
const partesExpandidas = ref([])
const parteEditarId = ref(null)
const itemEditarId = ref(null)
const mostrarTodasNotas = ref(false)

const partes = computed(() => props.grupo?.partes || [])

const puedeVerFotoFactura = computed(() => auth.tienePermiso('ver_foto_factura'))
const puedeVerFotoItem = computed(() => auth.tienePermiso('ver_foto_item'))
const puedeVerFirmas = computed(() => auth.tienePermiso('ver_firmas'))
const puedeVerClientes = computed(() => auth.tienePermiso('mod_clientes'))
const puedeVerContenedores = computed(
  () => auth.tienePermiso('mod_contenedores') || auth.tienePermiso('mod_inventario'),
)
const esTenant = computed(() => auth.rol === 'cliente' || Boolean((auth.codigoCliente || '').trim()))
const puedeCargarDespacho = computed(
  () =>
    !esTenant.value &&
    auth.tienePermiso('mod_despachos') &&
    (auth.tienePermiso('crear') || auth.tienePermiso('editar')),
)
const modalDespachoAbierto = ref(false)
const facturaParaDespacho = ref(null)

function abrirModalDespacho(parte) {
  facturaParaDespacho.value = parte
  modalDespachoAbierto.value = true
}

watch(
  () => props.grupo?.clave_grupo,
  () => {
    tabActiva.value = 'contenedores'
    partesExpandidas.value = []
    parteEditarId.value = null
    itemEditarId.value = null
    mostrarTodasNotas.value = false
  },
)

const pesoTotal = computed(() => pesoFacturaKg(props.grupo))

const sobrantes = computed(() => {
  const esp = Number(props.grupo?.cantidad_esperada) || 0
  const rec = Number(props.grupo?.cantidad_recibida) || 0
  return rec > esp ? rec - esp : 0
})

const fotosFacturaConsolidadas = computed(() => {
  if (!puedeVerFotoFactura.value) return []
  return partes.value
    .filter((p) => Boolean(p.foto_factura_url))
    .map((p) => ({
      id: p.id,
      contenedor: p.contenedor || 'S/N',
      url: p.foto_factura_url,
    }))
})

const firmasConsolidadas = computed(() => {
  if (!puedeVerFirmas.value) return []
  const lista = []
  for (const p of partes.value) {
    const cont = p.contenedor || 'S/N'
    if (Array.isArray(p.firmas) && p.firmas.length > 0) {
      p.firmas.forEach((f, idx) => {
        lista.push({
          key: `f-${p.id}-${idx}`,
          contenedor: cont,
          url: f,
        })
      })
    } else if (p.foto_guia_firmada_url) {
      lista.push({
        key: `fg-${p.id}`,
        contenedor: cont,
        url: p.foto_guia_firmada_url,
      })
    }
  }
  return lista
})

const notasConsolidadas = computed(() =>
  partes.value
    .filter((p) => p.notas_faltante && p.notas_faltante.trim())
    .map((p) => ({
      id: p.id,
      contenedor: p.contenedor || 'S/N',
      nota: p.notas_faltante.trim(),
    })),
)

const itemsConsolidados = computed(() => {
  const lista = []
  for (const p of partes.value) {
    for (const item of p.items || []) {
      lista.push({
        ...item,
        _parteId: p.id,
        _contenedor: p.contenedor || 'S/N',
      })
    }
  }
  return lista
})

const estadosResumenLista = computed(() =>
  Object.entries(props.grupo?.estados_resumen || {}).map(([estado, count]) => ({
    estado,
    count,
  })),
)

const todasExpandidas = computed(
  () => partes.value.length > 0 && partes.value.every((p) => partesExpandidas.value.includes(p.id)),
)

function estaExpandida(parteId) {
  return partesExpandidas.value.includes(parteId)
}

function limpiarEdicion() {
  parteEditarId.value = null
  itemEditarId.value = null
}

function alRecargar() {
  limpiarEdicion()
  emit('recargar')
}

function toggleParte(parteId) {
  if (estaExpandida(parteId)) {
    partesExpandidas.value = partesExpandidas.value.filter((x) => x !== parteId)
    if (parteEditarId.value === parteId) {
      parteEditarId.value = null
    }
    const parteCerrada = partes.value.find((p) => p.id === parteId)
    if (
      itemEditarId.value !== null &&
      parteCerrada?.items?.some((it) => it.id === itemEditarId.value)
    ) {
      itemEditarId.value = null
    }
  } else {
    partesExpandidas.value = [...partesExpandidas.value, parteId]
  }
}

function toggleExpandirTodas() {
  if (todasExpandidas.value) {
    partesExpandidas.value = []
    limpiarEdicion()
  } else {
    partesExpandidas.value = partes.value.map((p) => p.id)
  }
}

async function editarItemEnParte(parteId, itemId) {
  tabActiva.value = 'contenedores'
  parteEditarId.value = null
  if (itemEditarId.value === itemId) {
    itemEditarId.value = null
    await nextTick()
  }
  itemEditarId.value = itemId
  if (!estaExpandida(parteId)) {
    partesExpandidas.value = [...partesExpandidas.value, parteId]
  }
}

async function editarParte(parteId) {
  tabActiva.value = 'contenedores'
  itemEditarId.value = null
  if (parteEditarId.value === parteId) {
    parteEditarId.value = null
    await nextTick()
  }
  parteEditarId.value = parteId
  if (!estaExpandida(parteId)) {
    partesExpandidas.value = [...partesExpandidas.value, parteId]
  }
}

function abrirVisor(ruta, titulo) {
  const url = obtenerUrlMedia(ruta)
  if (url) ui.abrirVisor(url, titulo)
}

function irACliente(codigo) {
  if (puedeVerClientes.value && codigo && codigo !== 'N/A') {
    router.push(`/clientes/${encodeURIComponent(codigo)}`)
  }
}

function irAContenedor(numero) {
  if (puedeVerContenedores.value && numero && numero !== 'S/N') {
    router.push(`/contenedores/${encodeURIComponent(numero)}`)
  }
}

function pesoParte(parte) {
  return pesoFacturaKg(parte)
}
</script>

<template>
  <article class="wms-invoice-card">
    <!-- Cabecera Consolidada -->
    <div class="wms-invoice-header px-4 sm:px-5 py-3 flex flex-wrap items-center justify-between gap-2.5">
      <div class="flex flex-wrap items-center gap-2 min-w-0">
        <template v-if="!modoEmbebido">
          <span class="px-2.5 py-1 rounded-lg wms-pill-accent text-xs sm:text-sm font-extrabold tracking-wide tabular-nums">
            #{{ grupo.numero_factura }}
          </span>
          <StatusBadge :status="grupo.estado_llegada" />
        </template>

        <span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg wms-pill-accent text-xs font-extrabold tabular-nums">
          <AppIcon name="ship" :size="13" />
          <span>{{ partes.length }} contenedores</span>
        </span>

        <span
          v-if="estadosResumenLista.length > 1"
          class="text-xs font-medium wms-text-muted tabular-nums"
        >
          {{ estadosResumenLista.map((item) => `${item.count} ${item.estado}`).join(' · ') }}
        </span>
      </div>

      <!-- Fotos y Firmas consolidadas de todos los contenedores -->
      <div class="flex flex-wrap items-center gap-1.5">
        <button
          v-for="foto in fotosFacturaConsolidadas"
          :key="`foto-${foto.id}`"
          type="button"
          @click="abrirVisor(foto.url, `Factura ${grupo.numero_factura} · Cont. ${foto.contenedor}`)"
          class="wms-btn-photo inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-bold cursor-pointer transition active:scale-[0.98]"
        >
          <AppIcon name="photo" :size="13" />
          <span>Foto ({{ foto.contenedor }})</span>
        </button>

        <button
          v-for="firma in firmasConsolidadas"
          :key="firma.key"
          type="button"
          @click="abrirVisor(firma.url, `Firma ${grupo.numero_factura} · Cont. ${firma.contenedor}`)"
          class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-amber-50 border border-amber-200 hover:bg-amber-100 text-amber-800 dark:bg-amber-500/12 dark:border-amber-500/35 dark:hover:bg-amber-500/20 text-xs font-semibold dark:text-amber-300 cursor-pointer transition"
        >
          <AppIcon name="check-circle" :size="13" class="text-amber-600 dark:text-amber-400" />
          <span>Firma ({{ firma.contenedor }})</span>
        </button>
      </div>
    </div>

    <!-- Cuerpo -->
    <div class="p-3.5 sm:p-5 space-y-4">
      <!-- Aviso si un filtro oculta contenedores hermanos -->
      <div
        v-if="grupo.total_partes_factura > partes.length"
        class="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 rounded-xl bg-sky-50 border border-sky-200 text-sky-900 dark:bg-sky-500/12 dark:border-sky-500/35 dark:text-sky-200 text-xs"
      >
        <span>
          Mostrando <strong>{{ partes.length }}</strong> de
          <strong>{{ grupo.total_partes_factura }}</strong> contenedores de esta factura según el filtro activo.
        </span>
        <button
          type="button"
          @click="emit('ver-todos-contenedores')"
          class="font-bold underline hover:opacity-80 cursor-pointer"
        >
          Ver todos los contenedores
        </button>
      </div>

      <!-- Cliente en vista no embebida -->
      <div
        v-if="!modoEmbebido"
        class="flex flex-wrap items-center justify-between gap-2 text-sm"
      >
        <div class="flex flex-wrap items-baseline gap-x-2">
          <span class="wms-text-muted font-medium">Cliente:</span>
          <button
            type="button"
            @click="irACliente(grupo.codigo_cliente)"
            class="font-bold wms-link hover:underline cursor-pointer"
          >
            {{ grupo.cliente }} ({{ grupo.codigo_cliente }})
          </button>
        </div>
      </div>

      <!-- Métricas Consolidadas -->
      <div class="wms-subcard grid grid-cols-2 sm:grid-cols-4 overflow-hidden">
        <div class="px-3.5 py-2.5 border-b sm:border-b-0 border-r border-[var(--wms-divider)]">
          <p class="text-[11px] font-bold uppercase tracking-wide wms-text-muted">Cajas Totales</p>
          <p class="mt-0.5 text-sm font-extrabold wms-text tabular-nums">
            {{ grupo.cantidad_recibida || 0 }}
            <span class="text-xs font-medium wms-text-subtle">/ {{ grupo.cantidad_esperada || 0 }}</span>
            <span v-if="sobrantes > 0" class="ml-1 text-[11px] font-bold text-amber-600 dark:text-amber-400">
              +{{ sobrantes }}
            </span>
          </p>
        </div>

        <div class="px-3.5 py-2.5 border-b sm:border-b-0 sm:border-r border-[var(--wms-divider)]">
          <p class="text-[11px] font-bold uppercase tracking-wide wms-text-muted">Despachadas</p>
          <p class="mt-0.5 text-sm font-extrabold text-emerald-600 dark:text-emerald-400 tabular-nums">
            {{ grupo.cantidad_despachada || 0 }}
          </p>
        </div>

        <div class="px-3.5 py-2.5 border-r border-[var(--wms-divider)]">
          <p class="text-[11px] font-bold uppercase tracking-wide wms-text-muted">Deuda Flete Total</p>
          <p class="mt-0.5 text-sm font-extrabold text-amber-700 dark:text-amber-300 tabular-nums">
            ${{ Number(grupo.monto_mercancia || 0).toFixed(2) }}
          </p>
        </div>

        <div class="px-3.5 py-2.5">
          <p class="text-[11px] font-bold uppercase tracking-wide wms-text-muted">Volumen / Peso</p>
          <p class="mt-0.5 text-sm font-extrabold wms-text tabular-nums">
            {{ Number(grupo.cbm_total || 0).toFixed(3).replace(/\.?0+$/, '') || 0 }} m³
            <span v-if="pesoTotal > 0" class="text-xs font-semibold wms-text-muted">
              · {{ pesoTotal }} kg
            </span>
          </p>
        </div>
      </div>

      <!-- Observaciones consolidadas (compactas por defecto si hay varias) -->
      <div
        v-if="notasConsolidadas.length > 0"
        class="px-3.5 py-2.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 dark:bg-amber-500/12 dark:border-amber-500/35 dark:text-amber-200 text-xs sm:text-sm"
      >
        <div
          v-if="notasConsolidadas.length === 1"
          class="flex items-start gap-2"
        >
          <AppIcon name="alert" :size="15" class="text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
          <p class="break-words">
            <span class="font-bold text-amber-800 dark:text-amber-300">[Cont. {{ notasConsolidadas[0].contenedor }}]</span>
            {{ notasConsolidadas[0].nota }}
          </p>
        </div>

        <template v-else>
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-2 min-w-0">
              <AppIcon name="alert" :size="15" class="text-amber-600 dark:text-amber-400 shrink-0" />
              <p class="truncate">
                <span class="font-bold text-amber-800 dark:text-amber-300">Observaciones en {{ notasConsolidadas.length }} contenedores:</span>
                <span class="ml-1 opacity-90">[Cont. {{ notasConsolidadas[0].contenedor }}] {{ notasConsolidadas[0].nota }}</span>
              </p>
            </div>
            <button
              type="button"
              @click="mostrarTodasNotas = !mostrarTodasNotas"
              class="shrink-0 font-bold text-xs underline text-amber-800 dark:text-amber-300 hover:opacity-80 cursor-pointer"
            >
              {{ mostrarTodasNotas ? 'Ocultar' : `Ver todas (${notasConsolidadas.length})` }}
            </button>
          </div>

          <div v-if="mostrarTodasNotas" class="mt-2 pt-2 border-t border-amber-200/70 dark:border-amber-500/25 space-y-1.5">
            <div
              v-for="n in notasConsolidadas"
              :key="`nota-${n.id}`"
              class="flex items-start gap-2"
            >
              <span class="font-bold text-amber-800 dark:text-amber-300 shrink-0">[Cont. {{ n.contenedor }}]</span>
              <p class="break-words">{{ n.nota }}</p>
            </div>
          </div>
        </template>
      </div>

      <!-- Selector de Vista Interna: Por contenedor vs Todos los artículos -->
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="inline-flex items-center gap-1 p-1 rounded-xl bg-[var(--wms-surface-2)] border border-[var(--wms-border)]">
          <button
            type="button"
            @click="tabActiva = 'contenedores'"
            :class="[
              'px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer transition inline-flex items-center gap-1.5',
              tabActiva === 'contenedores'
                ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] shadow-2xs'
                : 'wms-text-muted hover:text-[var(--wms-text)]',
            ]"
          >
            <AppIcon name="ship" :size="13" />
            <span>Por contenedor ({{ partes.length }})</span>
          </button>

          <button
            type="button"
            @click="tabActiva = 'articulos'"
            :class="[
              'px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer transition inline-flex items-center gap-1.5',
              tabActiva === 'articulos'
                ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] shadow-2xs'
                : 'wms-text-muted hover:text-[var(--wms-text)]',
            ]"
          >
            <AppIcon name="box" :size="13" />
            <span>Todos los artículos ({{ itemsConsolidados.length }})</span>
          </button>
        </div>

        <AppButton
          v-if="tabActiva === 'contenedores' && partes.length > 1"
          variant="ghost"
          size="xs"
          :icon="todasExpandidas ? 'chevron-up' : 'chevron-down'"
          @click="toggleExpandirTodas"
        >
          {{ todasExpandidas ? 'Contraer contenedores' : 'Expandir todos' }}
        </AppButton>
      </div>

      <!-- TAB 1: Desglose por contenedor -->
      <div v-if="tabActiva === 'contenedores'" class="wms-invoice-items">
        <!-- Desktop Table -->
        <div class="hidden md:block overflow-x-auto bg-[var(--wms-surface)]">
          <table class="min-w-full wms-divide-y text-sm">
            <thead class="wms-thead">
              <tr>
                <th class="px-3.5 py-2.5 text-left">Contenedor</th>
                <th class="px-3 py-2.5 text-center">Estado</th>
                <th class="px-3 py-2.5 text-center">Cajas</th>
                <th class="px-3 py-2.5 text-right">Vol. / Peso</th>
                <th class="px-3 py-2.5 text-right">Deuda</th>
                <th class="px-3 py-2.5 text-center">Adjuntos</th>
                <th class="px-3.5 py-2.5 text-right">Detalle</th>
              </tr>
            </thead>
            <tbody class="wms-divide-y bg-[var(--wms-surface)]">
              <template v-for="parte in partes" :key="parte.id">
                <tr
                  class="wms-row-hover cursor-pointer"
                  :class="estaExpandida(parte.id) ? 'bg-[var(--wms-surface-2)]' : ''"
                  @click="toggleParte(parte.id)"
                >
                  <td class="px-3.5 py-2.5 whitespace-nowrap">
                    <div class="flex items-center gap-2">
                      <AppIcon
                        :name="estaExpandida(parte.id) ? 'chevron-down' : 'chevron-right'"
                        :size="14"
                        class="text-[var(--wms-text-muted)]"
                      />
                      <button
                        v-if="puedeVerContenedores && parte.contenedor && parte.contenedor !== 'S/N'"
                        type="button"
                        @click.stop="irAContenedor(parte.contenedor)"
                        class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border-strong)] hover:border-[var(--wms-accent-border)] text-[var(--wms-accent-text)] hover:bg-[var(--wms-accent-soft)] font-extrabold text-xs cursor-pointer transition"
                      >
                        <AppIcon name="ship" :size="12" />
                        <span>{{ parte.contenedor }}</span>
                      </button>
                      <span v-else class="font-bold text-xs wms-text">{{ parte.contenedor || '—' }}</span>
                      <span class="text-[11px] wms-text-subtle">
                        {{ parte.items?.length || 0 }} art.
                      </span>
                    </div>
                  </td>

                  <td class="px-3 py-2.5 text-center whitespace-nowrap">
                    <StatusBadge :status="parte.estado_llegada || 'En Tránsito'" size="xs" />
                  </td>

                  <td class="px-3 py-2.5 text-center tabular-nums whitespace-nowrap">
                    <span class="font-bold">
                      <span
                        :class="
                          (parte.cantidad_recibida || 0) < (parte.cantidad_esperada || 0)
                            ? 'text-rose-600 dark:text-rose-400'
                            : 'text-emerald-600 dark:text-emerald-400'
                        "
                      >
                        {{ parte.cantidad_recibida || 0 }}
                      </span>
                      <span class="wms-text-muted"> / {{ parte.cantidad_esperada || 0 }}</span>
                    </span>
                    <span
                      v-if="(parte.cantidad_despachada || 0) > 0"
                      class="block text-[11px] wms-text-subtle"
                    >
                      {{ parte.cantidad_despachada }} desp.
                    </span>
                  </td>

                  <td class="px-3 py-2.5 text-right tabular-nums whitespace-nowrap text-xs">
                    <p class="font-bold wms-text">{{ parte.cbm_total || 0 }} m³</p>
                    <p v-if="pesoParte(parte) > 0" class="wms-text-muted">{{ pesoParte(parte) }} kg</p>
                  </td>

                  <td class="px-3 py-2.5 text-right font-bold text-amber-700 dark:text-amber-300 tabular-nums whitespace-nowrap">
                    ${{ Number(parte.monto_mercancia || 0).toFixed(2) }}
                  </td>

                  <td class="px-3 py-2.5 text-center whitespace-nowrap" @click.stop>
                    <div class="inline-flex items-center gap-1">
                      <button
                        v-if="parte.foto_factura_url && puedeVerFotoFactura"
                        type="button"
                        @click="abrirVisor(parte.foto_factura_url, `Factura ${parte.numero_factura} · Cont. ${parte.contenedor}`)"
                        class="p-1.5 rounded-lg wms-btn-photo cursor-pointer"
                        title="Ver foto de factura"
                      >
                        <AppIcon name="photo" :size="13" />
                      </button>
                      <button
                        v-if="puedeVerFirmas && ((parte.firmas && parte.firmas.length > 0) || parte.foto_guia_firmada_url)"
                        type="button"
                        @click="abrirVisor((parte.firmas && parte.firmas[0]) || parte.foto_guia_firmada_url, `Firma ${parte.numero_factura} · Cont. ${parte.contenedor}`)"
                        class="p-1.5 rounded-lg bg-amber-50 border border-amber-200 text-amber-700 dark:bg-amber-500/15 dark:border-amber-500/35 dark:text-amber-300 cursor-pointer"
                        title="Ver firma"
                      >
                        <AppIcon name="check-circle" :size="13" />
                      </button>
                      <span
                        v-if="!(parte.foto_factura_url && puedeVerFotoFactura) && !(puedeVerFirmas && ((parte.firmas && parte.firmas.length > 0) || parte.foto_guia_firmada_url))"
                        class="text-xs wms-text-subtle"
                      >
                        —
                      </span>
                    </div>
                  </td>

                  <td class="px-3.5 py-2.5 text-right whitespace-nowrap" @click.stop>
                    <div class="inline-flex items-center gap-1">
                      <AppButton variant="ghost" size="xs" @click="toggleParte(parte.id)">
                        {{ estaExpandida(parte.id) ? 'Ocultar' : 'Ver artículos' }}
                      </AppButton>
                      <AppButton
                        v-if="puedeCargarDespacho"
                        :variant="
                          (Number(parte.cantidad_recibida) || 0) - (Number(parte.cantidad_despachada) || 0) > 0
                            ? 'success-soft'
                            : 'secondary'
                        "
                        size="xs"
                        icon="truck"
                        @click="abrirModalDespacho(parte)"
                        title="Agregar a despacho activo"
                      />
                      <AppButton
                        v-if="puedeEditar"
                        variant="secondary"
                        size="xs"
                        icon="edit"
                        @click="editarParte(parte.id)"
                        title="Editar esta parte"
                      />
                    </div>
                  </td>
                </tr>

                <tr v-if="estaExpandida(parte.id)">
                  <td
                    colspan="7"
                    class="p-3.5 bg-[var(--wms-bg)] border-l-4 border-l-[var(--wms-accent)]"
                  >
                    <TarjetaFactura
                      :factura="parte"
                      :abrir-en-edicion="parteEditarId === parte.id"
                      :abrir-item-edicion="itemEditarId"
                      :puede-editar="puedeEditar"
                      :puede-eliminar="puedeEliminar"
                      modo-embebido
                      @recargar="alRecargar"
                      @cerrar-edicion="limpiarEdicion"
                    />
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>

        <!-- Mobile Cards -->
        <div class="md:hidden wms-divide-y bg-[var(--wms-surface)]">
          <div v-for="parte in partes" :key="`mob-p-${parte.id}`">
            <button
              type="button"
              @click="toggleParte(parte.id)"
              class="w-full text-left px-3.5 py-3 space-y-1.5 hover:bg-[var(--wms-surface-2)] cursor-pointer"
              :class="estaExpandida(parte.id) ? 'bg-[var(--wms-surface-2)]' : ''"
            >
              <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-1.5">
                  <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md wms-pill-accent font-extrabold text-xs">
                    <AppIcon name="ship" :size="12" />
                    {{ parte.contenedor || '—' }}
                  </span>
                  <StatusBadge :status="parte.estado_llegada || 'En Tránsito'" size="xs" />
                </div>
                <AppIcon
                  :name="estaExpandida(parte.id) ? 'chevron-up' : 'chevron-down'"
                  :size="16"
                  class="text-[var(--wms-text-muted)]"
                />
              </div>

              <div class="flex flex-wrap items-center gap-x-2 text-xs wms-text-muted tabular-nums">
                <span>
                  Cajas:
                  <strong class="wms-text">{{ parte.cantidad_recibida || 0 }}</strong>/{{ parte.cantidad_esperada || 0 }}
                </span>
                <span>·</span>
                <span>{{ parte.cbm_total || 0 }} m³</span>
                <span>·</span>
                <span class="font-bold text-amber-700 dark:text-amber-300">
                  ${{ Number(parte.monto_mercancia || 0).toFixed(2) }}
                </span>
              </div>
            </button>

            <div
              v-if="estaExpandida(parte.id)"
              class="p-3 bg-[var(--wms-bg)] border-t border-[var(--wms-combo-border)]"
            >
              <TarjetaFactura
                :factura="parte"
                :abrir-en-edicion="parteEditarId === parte.id"
                :abrir-item-edicion="itemEditarId"
                :puede-editar="puedeEditar"
                :puede-eliminar="puedeEliminar"
                modo-embebido
                @recargar="alRecargar"
                @cerrar-edicion="limpiarEdicion"
              />
            </div>
          </div>
        </div>
      </div>

      <!-- TAB 2: Todos los artículos consolidados -->
      <div v-else class="wms-invoice-items">
        <div v-if="itemsConsolidados.length === 0" class="p-6 text-center text-xs wms-text-muted bg-[var(--wms-surface)]">
          Esta factura no tiene artículos detallados.
        </div>

        <template v-else>
          <!-- Desktop -->
          <div class="hidden md:block overflow-x-auto bg-[var(--wms-surface)]">
            <table class="min-w-full wms-divide-y text-sm">
              <thead class="wms-thead">
                <tr>
                  <th class="px-3.5 py-2.5 text-left w-28">Contenedor</th>
                  <th class="px-3.5 py-2.5 text-left">Descripción</th>
                  <th class="px-3 py-2.5 text-center w-20">Cant.</th>
                  <th class="px-3 py-2.5 text-center w-28">Medidas</th>
                  <th class="px-3 py-2.5 text-right w-28">Peso</th>
                  <th class="px-3 py-2.5 text-right w-24">CBM</th>
                  <th class="px-3 py-2.5 text-center w-24">Foto</th>
                  <th v-if="puedeEditar" class="px-3 py-2.5 text-right w-24">Acción</th>
                </tr>
              </thead>
              <tbody class="wms-divide-y bg-[var(--wms-surface)]">
                <tr v-for="item in itemsConsolidados" :key="item.id" class="wms-row-hover">
                  <td class="px-3.5 py-2.5 whitespace-nowrap">
                    <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border-strong)] text-[var(--wms-accent-text)] font-bold text-xs">
                      {{ item._contenedor }}
                    </span>
                  </td>
                  <td class="px-3.5 py-2.5 min-w-[200px]">
                    <p class="font-medium wms-text leading-snug">{{ item.descripcion_traducida || 'Sin descripción' }}</p>
                    <p v-if="item.descripcion_original" class="text-xs wms-text-subtle mt-0.5">{{ item.descripcion_original }}</p>
                  </td>
                  <td class="px-3 py-2.5 text-center font-extrabold wms-text tabular-nums">{{ item.cantidad }}</td>
                  <td class="px-3 py-2.5 text-center text-xs wms-text-muted tabular-nums">{{ item.medidas_caja || '—' }}</td>
                  <td class="px-3 py-2.5 text-right tabular-nums whitespace-nowrap">
                    <p class="text-xs font-bold text-[var(--wms-accent-text)]">
                      {{ item.peso_total ? `${item.peso_total} kg` : '—' }}
                    </p>
                    <p v-if="item.peso_unitario" class="text-[11px] wms-text-subtle">
                      {{ item.peso_unitario }} kg/u
                    </p>
                  </td>
                  <td class="px-3 py-2.5 text-right text-xs font-bold wms-text-secondary tabular-nums whitespace-nowrap">
                    {{ item.cbm_caja ? `${item.cbm_caja} m³` : '—' }}
                  </td>
                  <td class="px-3 py-2.5 text-center">
                    <button
                      v-if="item.foto_articulo_url && puedeVerFotoItem"
                      type="button"
                      @click="abrirVisor(item.foto_articulo_url, item.descripcion_traducida || 'Artículo')"
                      class="wms-btn-photo inline-flex items-center gap-1 px-2 py-1 rounded-lg text-xs font-bold cursor-pointer"
                    >
                      <AppIcon name="photo" :size="12" />
                      <span>Ver</span>
                    </button>
                    <span v-else class="text-xs wms-text-subtle">—</span>
                  </td>
                  <td v-if="puedeEditar" class="px-3 py-2.5 text-right">
                    <AppButton variant="ghost" size="xs" icon="edit" @click="editarItemEnParte(item._parteId, item.id)">
                      Editar
                    </AppButton>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <!-- Mobile -->
          <div class="md:hidden wms-divide-y bg-[var(--wms-surface)]">
            <div v-for="item in itemsConsolidados" :key="`mob-it-${item.id}`" class="px-3.5 py-3 space-y-1.5">
              <div class="flex items-start justify-between gap-2">
                <div class="min-w-0 flex-1">
                  <span class="inline-block mb-1 px-2 py-0.5 rounded bg-[var(--wms-surface-2)] border border-[var(--wms-border)] text-[var(--wms-accent-text)] text-[11px] font-bold">
                    Cont. {{ item._contenedor }}
                  </span>
                  <p class="text-sm font-bold wms-text leading-snug">{{ item.descripcion_traducida || 'Sin descripción' }}</p>
                  <p v-if="item.descripcion_original" class="text-xs wms-text-muted truncate">{{ item.descripcion_original }}</p>
                </div>
                <span class="shrink-0 px-2 py-0.5 rounded-md bg-[var(--wms-surface-3)] wms-text border border-[var(--wms-border)] text-xs font-bold tabular-nums">
                  {{ item.cantidad }} cj
                </span>
              </div>
              <div class="flex items-center justify-between text-xs wms-text-muted tabular-nums">
                <span>{{ item.medidas_caja || '—' }} · {{ item.cbm_caja ? `${item.cbm_caja} m³` : '—' }}</span>
                <div class="flex items-center gap-1.5">
                  <AppButton
                    v-if="item.foto_articulo_url && puedeVerFotoItem"
                    variant="photo"
                    size="xs"
                    icon="photo"
                    @click="abrirVisor(item.foto_articulo_url, item.descripcion_traducida || 'Artículo')"
                  >
                    Foto
                  </AppButton>
                  <AppButton
                    v-if="puedeEditar"
                    variant="ghost"
                    size="xs"
                    icon="edit"
                    @click="editarItemEnParte(item._parteId, item.id)"
                  >
                    Editar
                  </AppButton>
                </div>
              </div>
            </div>
          </div>
        </template>
      </div>
    </div>

    <AgregarADespachoModal
      v-if="puedeCargarDespacho"
      v-model="modalDespachoAbierto"
      :factura="facturaParaDespacho"
      @cargada="alRecargar"
    />
  </article>
</template>
