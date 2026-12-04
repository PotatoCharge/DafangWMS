<script setup>
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { contenedoresService } from '../../services/contenedoresService'
import { facturasService } from '../../services/facturasService'
import { useAuthStore } from '../../stores/auth'
import { useUiStore } from '../../stores/ui'
import { useToast } from '../../composables/useToast'
import { useConfirm } from '../../composables/useConfirm'
import { useMediaUrl } from '../../composables/useMediaUrl'
import { agruparFacturasPorCliente } from '../../utils/facturas'
import AppIcon from '../ui/AppIcon.vue'
import AppButton from '../ui/AppButton.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import EmptyState from '../ui/EmptyState.vue'
import TarjetaFactura from '../facturas/TarjetaFactura.vue'
import RecibirFacturaModal from '../facturas/RecibirFacturaModal.vue'

const props = defineProps({
  contenedorDetalle: { type: Object, required: true },
  filtroTexto: { type: String, default: '' },
})

const emit = defineEmits(['recargar'])

const router = useRouter()
const auth = useAuthStore()
const ui = useUiStore()
const { toastSuccess, toastWarning, toastCatch } = useToast()
const { confirm } = useConfirm()
const { obtenerUrlMedia } = useMediaUrl()

const soloPendientes = ref(false)
const facturasExpandidas = ref([])
const estadosBoton = ref({})
const timersBoton = {}
const procesandoAccion = ref(false)
const modalRecibirAbierto = ref(false)
const facturaARecibir = ref(null)
const targetEdicion = ref({ facturaId: null, itemId: null })
const cantidadesDraft = reactive({})

const contenedor = computed(() => props.contenedorDetalle?.contenedor || {})
const facturas = computed(() => props.contenedorDetalle?.facturas || [])

const puedeEditar = computed(() => auth.tienePermiso('editar'))
const puedeContar = computed(() => auth.tienePermiso('mod_inventario') && puedeEditar.value)
const puedeRecibirMasivo = computed(
  () => auth.tienePermiso('mod_inventario') && (puedeEditar.value || auth.tienePermiso('crear')),
)
const puedeEliminar = computed(() => auth.tienePermiso('eliminar'))
const puedeVerFotoFactura = computed(() => auth.tienePermiso('ver_foto_factura'))
const puedeVerFotoItem = computed(() => auth.tienePermiso('ver_foto_item'))
const puedeVerClientes = computed(() => auth.tienePermiso('mod_clientes'))

const contenedorEnTransito = computed(() => contenedor.value?.estado === 'En Tránsito')

function sincronizarDrafts() {
  const idsActivos = new Set()
  for (const fac of facturas.value) {
    for (const item of fac.items || []) {
      idsActivos.add(item.id)
      cantidadesDraft[item.id] = Number(item.cantidad_recibida) || 0
    }
  }
  for (const key of Object.keys(cantidadesDraft)) {
    if (!idsActivos.has(Number(key))) {
      delete cantidadesDraft[key]
    }
  }
}

watch(
  () => props.contenedorDetalle,
  () => {
    sincronizarDrafts()
  },
  { immediate: true, deep: true },
)

watch(
  () => contenedor.value?.id,
  () => {
    facturasExpandidas.value = []
    targetEdicion.value = { facturaId: null, itemId: null }
    estadosBoton.value = {}
  },
)

onBeforeUnmount(() => {
  for (const timer of Object.values(timersBoton)) {
    window.clearTimeout(timer)
  }
})

const gruposPorCliente = computed(() =>
  agruparFacturasPorCliente(facturas.value, {
    filtroTexto: props.filtroTexto,
    soloPendientes: soloPendientes.value,
  }),
)

function irACliente(codigo) {
  if (!puedeVerClientes.value || !codigo) return
  router.push(`/clientes/${encodeURIComponent(codigo)}`)
}

function toggleFactura(id) {
  if (facturasExpandidas.value.includes(id)) {
    facturasExpandidas.value = facturasExpandidas.value.filter((x) => x !== id)
    targetEdicion.value = { facturaId: null, itemId: null }
  } else {
    facturasExpandidas.value = [...facturasExpandidas.value, id]
  }
}

async function abrirEdicionFactura(facturaId) {
  targetEdicion.value = { facturaId: null, itemId: null }
  if (!facturasExpandidas.value.includes(facturaId)) {
    facturasExpandidas.value = [...facturasExpandidas.value, facturaId]
  }
  await nextTick()
  targetEdicion.value = { facturaId, itemId: null }
}

async function abrirEdicionItem(facturaId, itemId) {
  targetEdicion.value = { facturaId: null, itemId: null }
  if (!facturasExpandidas.value.includes(facturaId)) {
    facturasExpandidas.value = [...facturasExpandidas.value, facturaId]
  }
  await nextTick()
  targetEdicion.value = { facturaId, itemId }
}

function colorCantidadRecibida(fac) {
  const rec = Number(fac.cantidad_recibida) || 0
  const esp = Number(fac.cantidad_esperada) || 0
  if (rec > esp) return 'text-amber-600 dark:text-amber-400'
  if (rec < esp && fac.estado_llegada !== 'En Tránsito') return 'text-rose-600 dark:text-rose-400'
  return 'text-emerald-600 dark:text-emerald-400'
}

function bordeFacturaInventario(estado) {
  if (estado === 'Recibida' || estado === 'Entregado') {
    return 'border-[var(--wms-border)] border-l-4 border-l-emerald-500'
  }
  if (estado === 'Llegada Parcial' || estado === 'En Tránsito') {
    return 'border-[var(--wms-border)] border-l-4 border-l-amber-500'
  }
  if (estado === 'No Recibido') {
    return 'border-[var(--wms-border)] border-l-4 border-l-rose-500'
  }
  if (estado === 'Despacho Parcial') {
    return 'border-[var(--wms-border)] border-l-4 border-l-violet-500'
  }
  return 'border-[var(--wms-combo-border)] border-l-4 border-l-[var(--wms-accent)]'
}

function ajustarCantidadItem(item, delta) {
  const actual = Number(cantidadesDraft[item.id]) || 0
  cantidadesDraft[item.id] = Math.max(0, actual + delta)
}

function llenarCantidadEsperada(item) {
  cantidadesDraft[item.id] = Number(item.cantidad) || 0
}

function todasNoRecibidas(grupo) {
  const lista = grupo?.facturas || []
  return lista.length > 0 && lista.every((f) => f.estado_llegada === 'No Recibido')
}

function algunaNoRecibida(grupo) {
  const lista = grupo?.facturas || []
  return lista.some((f) => f.estado_llegada === 'No Recibido')
}

function revertiblesGrupo(grupo) {
  return (grupo?.facturas || [])
    .filter(
      (f) =>
        ((Number(f.cantidad_recibida) || 0) > 0 || f.estado_llegada === 'No Recibido') &&
        (Number(f.cantidad_despachada) || 0) === 0,
    )
    .map((f) => f.id)
}

function abrirFoto(ruta, titulo) {
  const url = obtenerUrlMedia(ruta)
  if (url) ui.abrirVisor(url, titulo)
}

async function marcarContenedorRecibidoAhora() {
  if (!puedeEditar.value || !contenedor.value?.id || procesandoAccion.value) return
  const ok = await confirm({
    titulo: `Marcar contenedor #${contenedor.value.numero_interno} como Recibido`,
    mensaje:
      'Las facturas en estado "En Tránsito" pasarán a "Por Confirmar" y se habilitará el conteo físico en esta misma pantalla.',
    confirmarTexto: 'Marcar Recibido',
    variante: 'primary',
  })
  if (!ok) return

  procesandoAccion.value = true
  try {
    await contenedoresService.actualizar(contenedor.value.id, {
      numero_interno: contenedor.value.numero_interno,
      serial: contenedor.value.serial || null,
      estado: 'Recibida',
    })
    toastSuccess(`Contenedor #${contenedor.value.numero_interno} marcado como Recibida — conteo habilitado`)
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo actualizar el estado del contenedor')
  } finally {
    procesandoAccion.value = false
  }
}

function abrirModalRecibir(fac) {
  if (!puedeRecibirMasivo.value || !fac) return
  if (contenedorEnTransito.value) {
    toastWarning("Debes marcar primero el contenedor como 'Recibida'.")
    return
  }
  facturaARecibir.value = fac
  modalRecibirAbierto.value = true
}

async function recibirMasivo(facturaIds) {
  if (!puedeRecibirMasivo.value || procesandoAccion.value) return
  if (contenedorEnTransito.value) {
    toastWarning("Debes marcar primero el contenedor como 'Recibida'.")
    return
  }

  const parciales = facturas.value.filter(
    (f) =>
      facturaIds.includes(f.id) &&
      (f.estado_llegada === 'Llegada Parcial' ||
        ((Number(f.cantidad_recibida) || 0) > 0 &&
          (Number(f.cantidad_recibida) || 0) < (Number(f.cantidad_esperada) || 0))),
  )

  const ok = await confirm({
    titulo: parciales.length > 0 ? 'Sobreescribir recepción parcial' : 'Confirmar recepción completa',
    mensaje:
      parciales.length > 0
        ? `${parciales.length} factura(s) ya tienen recepción parcial registrada.\n\nSi continúas, se marcarán al 100% de sus cajas esperadas.`
        : `¿Confirmas que contaste y recibiste en almacén las cajas completas de ${facturaIds.length} factura(s)?`,
    confirmarTexto: 'Recibir completo',
    variante: parciales.length > 0 ? 'warning' : 'primary',
  })
  if (!ok) return

  procesandoAccion.value = true
  try {
    await facturasService.recepcionMasiva(facturaIds)
    toastSuccess('Recepción confirmada')
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo registrar la recepción')
  } finally {
    procesandoAccion.value = false
  }
}

async function revertirMasivo(facturaIds) {
  if (!puedeContar.value || procesandoAccion.value) return
  const ok = await confirm({
    titulo: 'Revertir recepción a cero',
    mensaje: `¿Seguro que deseas devolver a 0 la recepción de ${facturaIds.length} factura(s)? Pasarán a estado "Por Confirmar".`,
    confirmarTexto: 'Revertir a 0',
    variante: 'danger',
  })
  if (!ok) return

  procesandoAccion.value = true
  try {
    await facturasService.revertirMasiva(facturaIds)
    toastSuccess('Recepción revertida a 0')
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo revertir la recepción')
  } finally {
    procesandoAccion.value = false
  }
}

async function marcarNoRecibido(fac) {
  if (!puedeContar.value || procesandoAccion.value) return
  const ok = await confirm({
    titulo: `Marcar factura ${fac.numero_factura} como No Recibido`,
    mensaje: 'Se registrará que no llegó ninguna caja de esta factura (0 cajas recibidas).',
    confirmarTexto: 'Marcar No Recibido',
    variante: 'danger',
  })
  if (!ok) return

  procesandoAccion.value = true
  try {
    await facturasService.marcarNoRecibido(fac.id)
    toastSuccess(`Factura ${fac.numero_factura} marcada como No Recibido`)
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo marcar la factura como No Recibido')
  } finally {
    procesandoAccion.value = false
  }
}

async function guardarRecepcionItem(item) {
  if (!puedeContar.value) return
  if (contenedorEnTransito.value) {
    toastWarning('Debes cambiar el estado del contenedor antes de recibir cajas.')
    return
  }
  const cantidad = Number(cantidadesDraft[item.id])
  if (Number.isNaN(cantidad) || cantidad < 0) {
    toastWarning('Ingresa una cantidad recibida válida (0 o mayor).')
    return
  }

  estadosBoton.value[item.id] = 'guardando'
  try {
    await facturasService.recibirItem(item.id, cantidad)
    estadosBoton.value[item.id] = 'guardado'
    toastSuccess('Cantidad recibida guardada')
    emit('recargar')
    if (timersBoton[item.id]) window.clearTimeout(timersBoton[item.id])
    timersBoton[item.id] = window.setTimeout(() => {
      if (estadosBoton.value[item.id] === 'guardado') {
        estadosBoton.value[item.id] = null
      }
      delete timersBoton[item.id]
    }, 1600)
  } catch (err) {
    estadosBoton.value[item.id] = null
    toastCatch(err, 'No se pudo guardar la recepción del artículo')
  }
}
</script>

<template>
  <div class="space-y-4">
    <!-- Alerta En Tránsito con acción directa -->
    <div
      v-if="contenedorEnTransito"
      class="rounded-2xl bg-amber-50 border border-amber-200 text-amber-900 dark:bg-amber-500/12 dark:border-amber-500/35 p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
    >
      <div class="flex items-start gap-3">
        <div class="w-10 h-10 rounded-xl bg-amber-100 border border-amber-300 text-amber-700 dark:bg-amber-500/20 dark:border-amber-500/40 dark:text-amber-300 flex items-center justify-center shrink-0">
          <AppIcon name="alert" :size="20" />
        </div>
        <div>
          <p class="text-sm font-extrabold text-amber-900 dark:text-amber-200">
            Contenedor "#{{ contenedor.numero_interno }}" figura En Tránsito
          </p>
          <p class="text-xs sm:text-sm text-amber-800 dark:text-amber-300/90 mt-0.5">
            Debes marcar el contenedor como "Recibida" antes de habilitar el conteo físico en almacén.
          </p>
        </div>
      </div>
      <AppButton
        v-if="puedeEditar"
        variant="warning"
        size="sm"
        icon="check-circle"
        :loading="procesandoAccion"
        @click="marcarContenedorRecibidoAhora"
      >
        Marcar como Recibido ahora
      </AppButton>
    </div>

    <!-- Barra rápida de filtro -->
    <div class="flex flex-wrap items-center justify-between gap-2">
      <p class="text-xs font-semibold wms-text-muted">
        Conteo físico por cliente y artículo (los cambios actualizan los KPIs superiores al guardar)
      </p>
      <div class="inline-flex items-center gap-1 p-1 rounded-xl bg-[var(--wms-surface)] border border-[var(--wms-border)]">
        <button
          type="button"
          @click="soloPendientes = false"
          :class="[
            'px-2.5 py-1 rounded-lg text-xs font-bold cursor-pointer transition',
            !soloPendientes ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)]' : 'wms-text-muted hover:text-[var(--wms-text)]',
          ]"
        >
          Todas
        </button>
        <button
          type="button"
          @click="soloPendientes = true"
          :class="[
            'px-2.5 py-1 rounded-lg text-xs font-bold cursor-pointer transition',
            soloPendientes ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)]' : 'wms-text-muted hover:text-[var(--wms-text)]',
          ]"
        >
          Solo pendientes
        </button>
      </div>
    </div>

    <EmptyState
      v-if="gruposPorCliente.length === 0"
      icon="search"
      title="Sin facturas que mostrar"
      description="No hay facturas que coincidan con el filtro actual en este contenedor."
      compact
    />

    <div v-else class="space-y-6">
      <section
        v-for="grupo in gruposPorCliente"
        :key="grupo.clave"
        class="wms-card overflow-hidden border-t-4 border-t-[var(--wms-accent)]"
      >
        <div class="px-4 sm:px-6 py-4 wms-invoice-header flex flex-col lg:flex-row lg:items-center justify-between gap-3">
          <div class="flex items-center gap-3 min-w-0">
            <div class="w-10 h-10 rounded-full bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] font-extrabold text-sm flex items-center justify-center shrink-0 shadow-xs">
              {{ (grupo.cliente || 'CL').slice(0, 2).toUpperCase() }}
            </div>
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <button
                  v-if="puedeVerClientes && grupo.codigo_cliente"
                  type="button"
                  @click="irACliente(grupo.codigo_cliente)"
                  class="text-base font-extrabold wms-text hover:text-[var(--wms-accent-text)] truncate cursor-pointer text-left"
                >
                  {{ grupo.cliente }}
                </button>
                <span v-else class="text-base font-extrabold wms-text truncate">
                  {{ grupo.cliente }}
                </span>
                <span
                  v-if="grupo.codigo_cliente"
                  class="px-2.5 py-0.5 rounded-full wms-pill-accent text-xs font-bold"
                >
                  Cód: {{ grupo.codigo_cliente }}
                </span>
              </div>
              <div class="flex flex-wrap items-center gap-x-3 gap-y-1 mt-1 text-xs font-semibold wms-text-muted tabular-nums">
                <span>{{ grupo.totalFacturas }} factura(s)</span>
                <span>Esp: <strong class="wms-text">{{ grupo.totalEsperadas }}</strong></span>
                <span>Rec: <strong class="text-emerald-600 dark:text-emerald-400">{{ grupo.totalRecibidas }}</strong></span>
                <span>CBM: <strong class="text-[var(--wms-accent-text)]">{{ grupo.totalCbm.toFixed(3) }} m³</strong></span>
              </div>
            </div>
          </div>

          <div class="flex flex-wrap items-center gap-2 shrink-0">
            <StatusBadge v-if="contenedorEnTransito" status="En Tránsito">
              En Tránsito (Bloqueado)
            </StatusBadge>
            <AppButton
              v-else-if="grupo.pendientesIds.length > 0 && puedeRecibirMasivo"
              variant="success"
              size="sm"
              icon="check"
              :loading="procesandoAccion"
              @click="recibirMasivo(grupo.pendientesIds)"
            >
              Recibir todo del cliente
            </AppButton>
            <template v-else-if="grupo.pendientesIds.length === 0">
              <StatusBadge v-if="todasNoRecibidas(grupo)" status="No Recibido">
                No recibido
              </StatusBadge>
              <StatusBadge v-else-if="algunaNoRecibida(grupo)" status="Llegada Parcial">
                Conteo cerrado (con faltantes)
              </StatusBadge>
              <StatusBadge v-else status="Recibida">Inventario completo</StatusBadge>
              <AppButton
                v-if="puedeContar && !contenedorEnTransito && revertiblesGrupo(grupo).length > 0"
                variant="danger-soft"
                size="xs"
                icon="refresh"
                :loading="procesandoAccion"
                @click="revertirMasivo(revertiblesGrupo(grupo))"
              >
                Revertir a 0
              </AppButton>
            </template>
          </div>
        </div>

        <div class="p-3 sm:p-4 space-y-4 bg-[var(--wms-bg)]">
          <div
            v-for="fac in grupo.facturas"
            :key="fac.id"
            :class="[
              'rounded-2xl border bg-[var(--wms-surface)] overflow-hidden shadow-xs',
              bordeFacturaInventario(fac.estado_llegada),
            ]"
          >
            <div class="px-4 sm:px-5 py-3.5 bg-[var(--wms-surface-2)] border-b border-[var(--wms-divider)] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div class="space-y-1.5 min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    @click="toggleFactura(fac.id)"
                    class="inline-flex items-center gap-1.5 font-extrabold wms-link cursor-pointer text-sm sm:text-base"
                  >
                    <AppIcon
                      :name="facturasExpandidas.includes(fac.id) ? 'chevron-down' : 'chevron-right'"
                      :size="16"
                    />
                    <span>Factura #{{ fac.numero_factura }}</span>
                  </button>
                  <StatusBadge :status="fac.estado_llegada" />
                  <span
                    v-if="fac.notas_faltante"
                    class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-amber-50 border border-amber-200 text-amber-800 dark:bg-amber-500/12 dark:border-amber-500/35 dark:text-amber-200 text-xs font-semibold"
                  >
                    <AppIcon name="alert" :size="12" class="text-amber-600 dark:text-amber-400" />
                    {{ fac.notas_faltante }}
                  </span>
                </div>

                <div class="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs sm:text-sm tabular-nums">
                  <span class="wms-text-muted">
                    Esperadas: <strong class="wms-text">{{ fac.cantidad_esperada }}</strong>
                  </span>
                  <span class="wms-text-muted">
                    Recibidas: <strong :class="colorCantidadRecibida(fac)">{{ fac.cantidad_recibida || 0 }}</strong>
                  </span>
                  <span v-if="fac.cantidad_despachada" class="wms-text-muted">
                    Despachadas: <strong class="text-emerald-600 dark:text-emerald-400">{{ fac.cantidad_despachada }}</strong>
                  </span>
                </div>
              </div>

              <div class="flex flex-wrap items-center gap-2 shrink-0">
                <AppButton
                  v-if="fac.foto_factura_url && puedeVerFotoFactura"
                  variant="photo"
                  size="xs"
                  icon="photo"
                  @click="abrirFoto(fac.foto_factura_url, `Factura ${fac.numero_factura}`)"
                >
                  Foto factura
                </AppButton>
                <AppButton
                  v-if="puedeEditar"
                  variant="secondary"
                  size="xs"
                  icon="edit"
                  @click="abrirEdicionFactura(fac.id)"
                >
                  Editar
                </AppButton>

                <template v-if="!contenedorEnTransito && fac.estado_llegada !== 'En Tránsito'">
                  <AppButton
                    v-if="
                      puedeRecibirMasivo &&
                      (['Por Confirmar', 'Llegada Parcial', 'Incompleta', 'No Recibido'].includes(fac.estado_llegada) ||
                        (Number(fac.cantidad_recibida) || 0) < (Number(fac.cantidad_esperada) || 0))
                    "
                    variant="success-soft"
                    size="xs"
                    icon="check"
                    :disabled="procesandoAccion"
                    @click="abrirModalRecibir(fac)"
                  >
                    Recibir
                  </AppButton>
                  <AppButton
                    v-if="puedeContar && ['Por Confirmar', 'Llegada Parcial'].includes(fac.estado_llegada) && (fac.cantidad_despachada || 0) === 0"
                    variant="danger-soft"
                    size="xs"
                    :loading="procesandoAccion"
                    @click="marcarNoRecibido(fac)"
                  >
                    No recibido
                  </AppButton>
                  <AppButton
                    v-if="puedeContar && ((fac.cantidad_recibida || 0) > 0 || fac.estado_llegada === 'No Recibido') && (fac.cantidad_despachada || 0) === 0"
                    variant="secondary"
                    size="xs"
                    icon="refresh"
                    :loading="procesandoAccion"
                    @click="revertirMasivo([fac.id])"
                  >
                    Revertir a 0
                  </AppButton>
                </template>
              </div>
            </div>

            <!-- Tabla desktop -->
            <div v-if="fac.items && fac.items.length > 0" class="hidden md:block overflow-x-auto">
              <table class="min-w-full wms-divide-y text-sm">
                <thead class="wms-thead">
                  <tr>
                    <th class="px-4 py-2 text-center w-20">Esp.</th>
                    <th class="px-4 py-2 text-center w-36">Recibidas</th>
                    <th class="px-4 py-2 text-left">Descripción</th>
                    <th class="px-4 py-2 text-center w-36">Medidas</th>
                    <th class="px-4 py-2 text-center w-28">Foto</th>
                    <th class="px-4 py-2 text-right w-48">Acciones</th>
                  </tr>
                </thead>
                <tbody class="wms-divide-y bg-[var(--wms-surface)]">
                  <tr v-for="item in fac.items" :key="item.id" class="wms-row-hover">
                    <td class="px-4 py-2.5 text-center font-extrabold wms-text tabular-nums">
                      {{ item.cantidad }}
                    </td>
                    <td class="px-4 py-2.5">
                      <div class="flex items-center justify-center gap-1">
                        <button
                          type="button"
                          :disabled="!puedeContar || contenedorEnTransito || fac.estado_llegada === 'En Tránsito'"
                          @click="ajustarCantidadItem(item, -1)"
                          class="w-7 h-8 rounded-lg border border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100 dark:border-rose-500/35 dark:bg-rose-500/12 dark:hover:bg-rose-500/20 dark:text-rose-300 font-bold disabled:opacity-40 cursor-pointer"
                        >
                          -
                        </button>
                        <input
                          v-model.number="cantidadesDraft[item.id]"
                          type="number"
                          min="0"
                          :disabled="!puedeContar || contenedorEnTransito || fac.estado_llegada === 'En Tránsito'"
                          class="wms-input-sm w-16 text-center font-bold tabular-nums disabled:opacity-50"
                        />
                        <button
                          type="button"
                          :disabled="!puedeContar || contenedorEnTransito || fac.estado_llegada === 'En Tránsito'"
                          @click="ajustarCantidadItem(item, 1)"
                          class="w-7 h-8 rounded-lg border border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100 dark:border-emerald-500/35 dark:bg-emerald-500/12 dark:hover:bg-emerald-500/20 dark:text-emerald-300 font-bold disabled:opacity-40 cursor-pointer"
                        >
                          +
                        </button>
                      </div>
                    </td>
                    <td class="px-4 py-2.5">
                      <p class="font-medium wms-text">{{ item.descripcion_traducida || 'Sin descripción' }}</p>
                      <p v-if="item.descripcion_original" class="text-xs wms-text-subtle">{{ item.descripcion_original }}</p>
                    </td>
                    <td class="px-4 py-2.5 text-center text-xs wms-text-muted tabular-nums">
                      {{ item.medidas_caja || 'Sin medidas' }}
                    </td>
                    <td class="px-4 py-2.5 text-center">
                      <button
                        v-if="item.foto_articulo_url && puedeVerFotoItem"
                        type="button"
                        @click="abrirFoto(item.foto_articulo_url, item.descripcion_traducida || 'Artículo')"
                        class="wms-btn-photo inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-bold whitespace-nowrap cursor-pointer transition active:scale-[0.98]"
                      >
                        <AppIcon name="photo" :size="13" />
                        <span>Ver foto</span>
                      </button>
                      <span v-else class="text-xs wms-text-subtle">—</span>
                    </td>
                    <td class="px-4 py-2.5 text-right">
                      <div class="inline-flex items-center gap-1.5">
                        <button
                          v-if="puedeContar && !contenedorEnTransito && fac.estado_llegada !== 'En Tránsito'"
                          type="button"
                          @click="llenarCantidadEsperada(item)"
                          class="h-7 px-2 rounded-lg wms-pill-accent hover:opacity-85 text-xs font-bold cursor-pointer"
                          title="Completar al 100% esperado"
                        >
                          100%
                        </button>
                        <AppButton
                          v-if="puedeContar && !contenedorEnTransito && fac.estado_llegada !== 'En Tránsito'"
                          :variant="estadosBoton[item.id] === 'guardado' ? 'success' : 'primary'"
                          size="xs"
                          :loading="estadosBoton[item.id] === 'guardando'"
                          @click="guardarRecepcionItem(item)"
                        >
                          {{ estadosBoton[item.id] === 'guardado' ? 'Listo' : 'Guardar' }}
                        </AppButton>
                        <AppButton
                          v-if="puedeEditar"
                          variant="ghost"
                          size="xs"
                          icon="edit"
                          @click="abrirEdicionItem(fac.id, item.id)"
                          title="Editar artículo"
                        />
                      </div>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>

            <!-- Tarjetas móviles táctiles -->
            <div v-if="fac.items && fac.items.length > 0" class="md:hidden p-2.5 space-y-2.5 bg-[var(--wms-surface)]">
              <div v-for="item in fac.items" :key="`mob-${item.id}`" class="wms-subcard p-3.5 space-y-3">
                <div class="flex items-start justify-between gap-2">
                  <div class="min-w-0 flex-1">
                    <p class="text-sm font-bold wms-text leading-snug">
                      {{ item.descripcion_traducida || 'Sin descripción' }}
                    </p>
                    <p class="text-xs wms-text-muted mt-0.5">
                      {{ item.medidas_caja || 'Sin medidas' }}
                      <span v-if="item.descripcion_original"> · {{ item.descripcion_original }}</span>
                    </p>
                  </div>
                  <div class="flex items-center gap-1.5 shrink-0">
                    <button
                      v-if="item.foto_articulo_url && puedeVerFotoItem"
                      type="button"
                      @click="abrirFoto(item.foto_articulo_url, item.descripcion_traducida || 'Artículo')"
                      class="wms-btn-photo h-9 px-2.5 rounded-xl inline-flex items-center gap-1.5 text-xs font-bold whitespace-nowrap cursor-pointer transition active:scale-[0.98]"
                      aria-label="Ver foto"
                    >
                      <AppIcon name="photo" :size="15" />
                      <span>Ver foto</span>
                    </button>
                    <button
                      v-if="puedeEditar"
                      type="button"
                      @click="abrirEdicionItem(fac.id, item.id)"
                      class="w-9 h-9 rounded-xl border border-[var(--wms-border-strong)] bg-[var(--wms-surface)] wms-text-muted hover:text-[var(--wms-text)] flex items-center justify-center cursor-pointer"
                      aria-label="Editar artículo"
                    >
                      <AppIcon name="edit" :size="15" />
                    </button>
                  </div>
                </div>

                <div class="flex items-center justify-between gap-2 bg-[var(--wms-surface)] rounded-xl p-2 border border-[var(--wms-border)]">
                  <div class="flex items-center gap-1.5">
                    <button
                      type="button"
                      :disabled="!puedeContar || contenedorEnTransito || fac.estado_llegada === 'En Tránsito'"
                      @click="ajustarCantidadItem(item, -1)"
                      class="w-10 h-10 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 dark:bg-rose-500/12 dark:border-rose-500/35 dark:text-rose-300 font-extrabold text-lg flex items-center justify-center active:scale-95 disabled:opacity-40 cursor-pointer"
                    >
                      -
                    </button>
                    <div class="text-center px-1">
                      <input
                        v-model.number="cantidadesDraft[item.id]"
                        type="number"
                        min="0"
                        :disabled="!puedeContar || contenedorEnTransito || fac.estado_llegada === 'En Tránsito'"
                        class="wms-input-sm w-14 h-10 text-center font-extrabold tabular-nums"
                      />
                    </div>
                    <button
                      type="button"
                      :disabled="!puedeContar || contenedorEnTransito || fac.estado_llegada === 'En Tránsito'"
                      @click="ajustarCantidadItem(item, 1)"
                      class="w-10 h-10 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 dark:bg-emerald-500/12 dark:border-emerald-500/35 dark:text-emerald-300 font-extrabold text-lg flex items-center justify-center active:scale-95 disabled:opacity-40 cursor-pointer"
                    >
                      +
                    </button>
                    <span class="text-xs font-bold wms-text-muted ml-1 tabular-nums">/ {{ item.cantidad }}</span>
                  </div>

                  <div class="flex items-center gap-1.5">
                    <button
                      v-if="puedeContar && !contenedorEnTransito && fac.estado_llegada !== 'En Tránsito'"
                      type="button"
                      @click="llenarCantidadEsperada(item)"
                      class="h-10 px-2.5 rounded-xl wms-pill-accent hover:opacity-85 text-xs font-bold cursor-pointer"
                    >
                      100%
                    </button>
                    <AppButton
                      v-if="puedeContar && !contenedorEnTransito && fac.estado_llegada !== 'En Tránsito'"
                      :variant="estadosBoton[item.id] === 'guardado' ? 'success' : 'primary'"
                      size="sm"
                      :loading="estadosBoton[item.id] === 'guardando'"
                      @click="guardarRecepcionItem(item)"
                    >
                      {{ estadosBoton[item.id] === 'guardado' ? 'Listo' : 'Guardar' }}
                    </AppButton>
                  </div>
                </div>
              </div>
            </div>

            <div
              v-if="facturasExpandidas.includes(fac.id)"
              class="p-3.5 sm:p-5 bg-[var(--wms-bg)] border-t border-[var(--wms-combo-border)]"
            >
              <TarjetaFactura
                :factura="fac"
                :puede-editar="puedeEditar"
                :puede-eliminar="puedeEliminar"
                :abrir-en-edicion="targetEdicion.facturaId === fac.id && !targetEdicion.itemId"
                :abrir-item-edicion="targetEdicion.facturaId === fac.id ? targetEdicion.itemId : null"
                @recargar="emit('recargar')"
              />
            </div>
          </div>
        </div>
      </section>
    </div>

    <RecibirFacturaModal
      v-if="puedeRecibirMasivo"
      v-model="modalRecibirAbierto"
      :factura="facturaARecibir"
      @recibida="emit('recargar')"
    />
  </div>
</template>
