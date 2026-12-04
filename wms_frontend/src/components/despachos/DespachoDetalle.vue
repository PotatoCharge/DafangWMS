<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { useAuthStore } from '../../stores/auth'
import { useDataStore } from '../../stores/data'
import { useUiStore } from '../../stores/ui'
import { despachosService } from '../../services/despachosService'
import { facturasService } from '../../services/facturasService'
import { useDebouncedValue } from '../../composables/useDebouncedValue'
import { useToast } from '../../composables/useToast'
import { useConfirm } from '../../composables/useConfirm'
import { useMediaUrl } from '../../composables/useMediaUrl'
import AppIcon from '../ui/AppIcon.vue'
import AppButton from '../ui/AppButton.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import BaseModal from '../ui/BaseModal.vue'
import TarjetaFactura from '../facturas/TarjetaFactura.vue'

const props = defineProps({
  codigo: { type: String, required: true },
})

const emit = defineEmits(['volver', 'recargar'])

const router = useRouter()
const auth = useAuthStore()
const dataStore = useDataStore()
const ui = useUiStore()
const { choferes } = storeToRefs(dataStore)
const { toastSuccess, toastWarning, toastCatch } = useToast()
const { confirm, confirmarEliminar } = useConfirm()
const { obtenerUrlMedia } = useMediaUrl()

const puedeCrear = computed(() => auth.tienePermiso('crear'))
const puedeEditar = computed(() => auth.tienePermiso('editar'))
const puedeEliminar = computed(() => auth.tienePermiso('eliminar'))
const puedeQuitarFactura = computed(() => puedeEliminar.value || puedeEditar.value)
const puedeVerFirmas = computed(() => auth.tienePermiso('ver_firmas'))

const cargando = ref(false)
const detalle = ref(null)
const facturasDetalle = ref({})
const cargandoFacturaIds = ref({})
const facturasExpandidas = ref([])
let seqDetalle = 0

// Edit dispatch header
const editandoDatos = ref(false)
const guardandoDatos = ref(false)
const formEditar = ref({
  fecha: '',
  hora: '',
  chofer_id: 0,
  ruta: '',
})

// Add invoice search
const buscadorContainer = ref(null)
const buscarFacturaTexto = ref('')
const buscarDebounced = useDebouncedValue(buscarFacturaTexto, 250)
const mostrarDropdown = ref(false)
const buscandoFacturas = ref(false)
const resultadosBusqueda = ref([])
const facturaSeleccionada = ref(null)
const agregandoFactura = ref(false)
const recibiendoDesdeDespacho = ref(false)
let seqBusqueda = 0

// Signature upload (iOS Safari safe)
const inputCamara = ref(null)
const inputGaleria = ref(null)
const firmaObjetivoDetalleId = ref(null)
const subiendoFirmaId = ref(null)

// Note modal
const modalNotaAbierto = ref(false)
const guardandoNota = ref(false)
const notaActual = ref({ id: null, numero: '', texto: '' })

function hoyISO() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function horaParaInput(hora) {
  const texto = String(hora || '').trim()
  const coincidencia = texto.match(/^(\d{1,2}):(\d{2})\s*([AaPp])\.?[Mm]\.?$/)
  if (coincidencia) {
    let h = parseInt(coincidencia[1], 10) % 12
    if (coincidencia[3].toUpperCase() === 'P') h += 12
    return `${String(h).padStart(2, '0')}:${coincidencia[2]}`
  }
  return /^\d{1,2}:\d{2}$/.test(texto) ? texto.padStart(5, '0') : ''
}

function sincronizarHoraPc() {
  const ahora = new Date()
  formEditar.value.hora = `${String(ahora.getHours()).padStart(2, '0')}:${String(ahora.getMinutes()).padStart(2, '0')}`
}

function formatearFecha(fechaISO) {
  if (!fechaISO || fechaISO === 'N/A') return fechaISO || 'N/A'
  const p = String(fechaISO).split('-')
  return p.length === 3 ? `${p[2]}/${p[1]}/${p[0]}` : fechaISO
}

const cbmDespacho = computed(() => {
  const v = Number(detalle.value?.total_cbm)
  return Number.isFinite(v) ? v.toFixed(3) : '0.000'
})

const pesoDespacho = computed(() => {
  const v = Number(detalle.value?.total_peso)
  return Number.isFinite(v) ? v.toFixed(2) : '0.00'
})

const firmasFirmadas = computed(() =>
  (detalle.value?.detalles || []).filter((d) => Boolean(d.tiene_firma || d.foto_firma)).length,
)

const totalFacturasViaje = computed(() => (detalle.value?.detalles || []).length)

async function cargarFacturaDetalle(facturaId, { forzar = false, seq = seqDetalle } = {}) {
  if (!facturaId) return
  if (!forzar && facturasDetalle.value[facturaId]) return
  cargandoFacturaIds.value = { ...cargandoFacturaIds.value, [facturaId]: true }
  try {
    const data = await dataStore.obtenerFactura(facturaId, forzar)
    if (seq !== seqDetalle) return
    facturasDetalle.value = { ...facturasDetalle.value, [facturaId]: data }
  } catch {
    // La UI muestra aviso si alguna factura no carga
  } finally {
    const copia = { ...cargandoFacturaIds.value }
    delete copia[facturaId]
    cargandoFacturaIds.value = copia
  }
}

async function cargarDetalle({ limpiarBuscador = true } = {}) {
  if (!props.codigo) return
  const seq = ++seqDetalle
  cargando.value = true
  try {
    const res = await despachosService.obtenerDetalle(props.codigo)
    if (seq !== seqDetalle) return
    if (res && Array.isArray(res.detalles)) {
      res.detalles = res.detalles.map((d) => ({
        ...d,
        _cajas_original: d.cajas_enviadas,
      }))
    }
    detalle.value = res
    editandoDatos.value = false
    if (limpiarBuscador) {
      facturaSeleccionada.value = null
      buscarFacturaTexto.value = ''
      mostrarDropdown.value = false
    }

    const idsActivos = new Set((res?.detalles || []).map((d) => d.factura_id))
    facturasExpandidas.value = facturasExpandidas.value.filter((id) => idsActivos.has(id))
    const copiaDetalle = { ...facturasDetalle.value }
    for (const key of Object.keys(copiaDetalle)) {
      if (!idsActivos.has(Number(key))) {
        delete copiaDetalle[key]
      }
    }
    facturasDetalle.value = copiaDetalle

    if (facturasExpandidas.value.length > 0) {
      await Promise.all(
        facturasExpandidas.value.map((id) => cargarFacturaDetalle(id, { forzar: true, seq })),
      )
    }
  } catch (err) {
    if (seq === seqDetalle) {
      toastCatch(err, 'No se pudo cargar el detalle del despacho.')
    }
  } finally {
    if (seq === seqDetalle) {
      cargando.value = false
    }
  }
}

watch(
  () => props.codigo,
  () => {
    facturasExpandidas.value = []
    facturasDetalle.value = {}
    cargandoFacturaIds.value = {}
    cargarDetalle()
  },
  { immediate: true },
)

function iniciarEdicion() {
  if (!detalle.value) return
  formEditar.value = {
    fecha: detalle.value.fecha && detalle.value.fecha !== 'N/A' ? detalle.value.fecha : hoyISO(),
    hora: horaParaInput(detalle.value.hora),
    chofer_id: detalle.value.retiro_cliente ? 0 : (detalle.value.chofer_id ?? 0),
    ruta: detalle.value.ruta || '',
  }
  editandoDatos.value = true
}

async function guardarDatosDespacho() {
  if (!detalle.value) return
  guardandoDatos.value = true
  try {
    const esRetiro = Number(formEditar.value.chofer_id) === 0
    await despachosService.actualizar(detalle.value.codigo_despacho, {
      fecha: formEditar.value.fecha,
      hora: formEditar.value.hora,
      ruta: formEditar.value.ruta,
      retiro_cliente: esRetiro,
      chofer_id: esRetiro ? null : Number(formEditar.value.chofer_id),
    })
    dataStore.actualizarFechaHistorial(detalle.value.codigo_despacho, formEditar.value.fecha)
    editandoDatos.value = false
    toastSuccess('Datos del viaje actualizados')
    await cargarDetalle()
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo actualizar los datos del despacho.')
  } finally {
    guardandoDatos.value = false
  }
}

async function cambiarEstado(nuevoEstado) {
  if (!detalle.value) return
  if (nuevoEstado === 'Confirmado' && totalFacturasViaje.value === 0) {
    toastWarning('No puedes confirmar un camión vacío. Agrega al menos una factura.')
    return
  }
  if (nuevoEstado === 'En Carga') {
    const ok = await confirm({
      titulo: 'Reabrir camión en carga',
      mensaje: 'Podrás volver a agregar, ajustar o retirar facturas de este viaje.',
      confirmarTexto: 'Reabrir viaje',
      variante: 'warning',
    })
    if (!ok) return
  }

  try {
    await despachosService.cambiarEstado(detalle.value.codigo_despacho, nuevoEstado)
    toastSuccess(nuevoEstado === 'Confirmado' ? 'Despacho confirmado' : 'Despacho reabierto a En Carga')
    await cargarDetalle()
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo cambiar el estado del despacho.')
  }
}

async function eliminarDespacho() {
  if (!detalle.value) return
  const codigo = detalle.value.codigo_despacho
  const ok = await confirmarEliminar({
    titulo: `Eliminar despacho ${codigo}`,
    mensaje: 'Todas las facturas cargadas regresarán al inventario del almacén.',
    confirmarTexto: 'Eliminar despacho',
  })
  if (!ok) return

  try {
    await despachosService.eliminar(codigo)
    dataStore.facturasLoaded = false
    toastSuccess(`Despacho ${codigo} eliminado`)
    emit('recargar')
    emit('volver')
  } catch (err) {
    toastCatch(err, 'No se pudo eliminar el despacho.')
  }
}

// Search & Add invoices
function esFacturaEnTransito(fac) {
  return fac?.estado_llegada === 'En Tránsito' || fac?.estado_contenedor === 'En Tránsito'
}

function disponibleFactura(fac) {
  return Math.max(0, (Number(fac?.cantidad_recibida) || 0) - (Number(fac?.cantidad_despachada) || 0))
}

function puedeRecibirFactura(fac) {
  if (!fac || esFacturaEnTransito(fac)) return false
  if ((Number(fac.cantidad_esperada) || 0) <= 0) return false
  return (
    ['Por Confirmar', 'Llegada Parcial', 'No Recibido'].includes(fac.estado_llegada) ||
    (Number(fac.cantidad_recibida) || 0) < (Number(fac.cantidad_esperada) || 0)
  )
}

const facturasDisponiblesBusqueda = computed(() =>
  resultadosBusqueda.value.filter((fac) => !esFacturaEnTransito(fac)),
)

watch(buscarFacturaTexto, (val) => {
  if (!(val || '').trim()) {
    buscandoFacturas.value = false
    resultadosBusqueda.value = []
  } else {
    buscandoFacturas.value = true
  }
})

watch(buscarDebounced, async (val) => {
  const q = (val || '').trim()
  const seq = ++seqBusqueda
  if (!q) {
    buscandoFacturas.value = false
    resultadosBusqueda.value = []
    return
  }
  buscandoFacturas.value = true
  try {
    const items = await dataStore.buscarFacturasParaDespacho(q, 20)
    if (seq === seqBusqueda) resultadosBusqueda.value = items
  } catch {
    if (seq === seqBusqueda) resultadosBusqueda.value = []
  } finally {
    if (seq === seqBusqueda) buscandoFacturas.value = false
  }
})

async function recibirFacturaDesdeDespacho(fac) {
  if (!fac || recibiendoDesdeDespacho.value) return
  if (esFacturaEnTransito(fac)) {
    toastWarning(`El contenedor ${fac.contenedor || ''} figura "En Tránsito". Márcalo primero como Recibida.`)
    return
  }

  const esParcial =
    fac.estado_llegada === 'Llegada Parcial' ||
    ((Number(fac.cantidad_recibida) || 0) > 0 &&
      (Number(fac.cantidad_recibida) || 0) < (Number(fac.cantidad_esperada) || 0))

  const ok = await confirm({
    titulo: `Recibir factura ${fac.numero_factura}`,
    mensaje: esParcial
      ? `Esta factura tiene recepción parcial. Si continúas, se completará al 100% (${fac.cantidad_esperada} cajas).`
      : `¿Confirmas recepción física de las ${fac.cantidad_esperada} cajas de la factura ${fac.numero_factura}?`,
    confirmarTexto: 'Recibir cajas',
    variante: esParcial ? 'warning' : 'primary',
  })
  if (!ok) return

  const habiaUno = facturasDisponiblesBusqueda.value.length === 1
  const queryActual = buscarFacturaTexto.value.trim()

  recibiendoDesdeDespacho.value = true
  try {
    await facturasService.recepcionMasiva([fac.id])
    dataStore.invalidarFactura(fac.id)
    dataStore.facturasLoaded = false

    const estaEnViaje = (detalle.value?.detalles || []).some((d) => d.factura_id === fac.id)
    if (estaEnViaje) {
      await cargarDetalle({ limpiarBuscador: false })
    }

    const disp = Math.max(0, (Number(fac.cantidad_esperada) || 0) - (Number(fac.cantidad_despachada) || 0))
    if (disp > 0) {
      facturaSeleccionada.value = {
        id: fac.id,
        numero_factura: fac.numero_factura,
        contenedor: fac.contenedor,
        cliente: fac.cliente,
        disponible: disp,
        a_enviar: disp,
      }
    }

    mostrarDropdown.value = false
    if (habiaUno) {
      buscarFacturaTexto.value = ''
      resultadosBusqueda.value = []
    } else if (queryActual) {
      resultadosBusqueda.value = await dataStore.buscarFacturasParaDespacho(queryActual, 20)
    }

    toastSuccess(`Factura ${fac.numero_factura} recibida en inventario`)
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo procesar la recepción en inventario.')
  } finally {
    recibiendoDesdeDespacho.value = false
  }
}

function seleccionarFactura(fac) {
  const disp = disponibleFactura(fac)
  if (disp <= 0) {
    if (puedeRecibirFactura(fac)) {
      recibirFacturaDesdeDespacho(fac)
      return
    }
    toastWarning('Esta factura no tiene cajas recibidas disponibles.')
    return
  }
  facturaSeleccionada.value = {
    id: fac.id,
    numero_factura: fac.numero_factura,
    contenedor: fac.contenedor,
    cliente: fac.cliente,
    disponible: disp,
    a_enviar: disp,
  }
  buscarFacturaTexto.value = ''
  mostrarDropdown.value = false
}

async function confirmarAgregarFactura() {
  if (!facturaSeleccionada.value || !detalle.value) return
  agregandoFactura.value = true
  try {
    await despachosService.cargarFacturas(detalle.value.codigo_despacho, [
      {
        factura_id: facturaSeleccionada.value.id,
        numero_factura: facturaSeleccionada.value.numero_factura,
        contenedor_interno: facturaSeleccionada.value.contenedor,
        cajas_a_enviar: Number(facturaSeleccionada.value.a_enviar) || 1,
      },
    ])
    const agregadaId = facturaSeleccionada.value.id
    toastSuccess(`Factura ${facturaSeleccionada.value.numero_factura} cargada al camión`)
    dataStore.invalidarFactura(agregadaId)
    facturaSeleccionada.value = null
    dataStore.facturasLoaded = false
    await cargarDetalle()
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo agregar la factura al despacho.')
  } finally {
    agregandoFactura.value = false
  }
}

async function actualizarCantidad(det) {
  try {
    await despachosService.actualizarCantidadDetalle(det.detalle_id, Number(det.cajas_enviadas))
    det._cajas_original = Number(det.cajas_enviadas)
    dataStore.invalidarFactura(det.factura_id)
    dataStore.facturasLoaded = false
    toastSuccess('Cantidad actualizada')
    await cargarDetalle()
    emit('recargar')
  } catch (err) {
    if (det._cajas_original !== undefined) {
      det.cajas_enviadas = det._cajas_original
    }
    toastCatch(err, 'No se pudo actualizar la cantidad.')
  }
}

async function quitarFactura(det) {
  const ok = await confirmarEliminar({
    titulo: `Quitar factura ${det.numero_factura}`,
    mensaje: 'Las cajas asignadas regresarán al inventario disponible del almacén.',
    confirmarTexto: 'Quitar del camión',
  })
  if (!ok) return
  try {
    await despachosService.eliminarDetalle(det.detalle_id)
    dataStore.invalidarFactura(det.factura_id)
    toastSuccess(`Factura ${det.numero_factura} retirada del camión`)
    dataStore.facturasLoaded = false
    await cargarDetalle()
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo quitar la factura.')
  }
}

function toggleFactura(facturaId) {
  if (facturasExpandidas.value.includes(facturaId)) {
    facturasExpandidas.value = facturasExpandidas.value.filter((x) => x !== facturaId)
  } else {
    facturasExpandidas.value = [...facturasExpandidas.value, facturaId]
    cargarFacturaDetalle(facturaId, { forzar: false })
  }
}

// Signatures
function iniciarFirma(det, entrada) {
  if (!det || subiendoFirmaId.value !== null) return
  const el = entrada?.value ?? entrada
  if (!el || typeof el.click !== 'function') return
  firmaObjetivoDetalleId.value = det.detalle_id
  el.value = ''
  el.click()
}

function firmarConCamara(det) {
  iniciarFirma(det, inputCamara)
}

function firmarConGaleria(det) {
  iniciarFirma(det, inputGaleria)
}

function onArchivoFirmaElegido(e) {
  const input = e.target
  const archivo = input.files?.[0]
  const detalleId = firmaObjetivoDetalleId.value
  firmaObjetivoDetalleId.value = null
  if (!archivo || !detalleId) {
    input.value = ''
    return
  }
  subirFirma(detalleId, archivo).finally(() => {
    input.value = ''
  })
}

async function subirFirma(detalleId, archivo) {
  if (!archivo || !detalleId || subiendoFirmaId.value !== null) return
  subiendoFirmaId.value = detalleId
  try {
    const formData = new FormData()
    formData.append('file', archivo)
    const res = await despachosService.subirFirmaDetalle(detalleId, formData)
    const fila = (detalle.value?.detalles || []).find((d) => d.detalle_id === detalleId)
    if (fila) {
      fila.tiene_firma = true
      fila.foto_firma = res?.ruta_foto || fila.foto_firma
      if (fila.factura_id) {
        dataStore.invalidarFactura(fila.factura_id)
        const copiaDetalle = { ...facturasDetalle.value }
        delete copiaDetalle[fila.factura_id]
        facturasDetalle.value = copiaDetalle
        if (facturasExpandidas.value.includes(fila.factura_id)) {
          cargarFacturaDetalle(fila.factura_id, { forzar: true })
        }
      }
      dataStore.facturasLoaded = false
      toastSuccess(`Firma guardada en factura ${fila.numero_factura}`)
    } else {
      dataStore.facturasLoaded = false
      toastSuccess('Firma guardada')
    }
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo subir la firma. Intenta de nuevo.')
  } finally {
    subiendoFirmaId.value = null
  }
}

// Notes modal
function abrirModalNota(det) {
  notaActual.value = {
    id: det.factura_id,
    numero: det.numero_factura,
    texto: det.notas_faltante || '',
  }
  modalNotaAbierto.value = true
}

async function guardarNota() {
  guardandoNota.value = true
  try {
    await facturasService.guardarNota(notaActual.value.id, notaActual.value.texto)
    dataStore.invalidarFactura(notaActual.value.id)
    dataStore.facturasLoaded = false
    modalNotaAbierto.value = false
    toastSuccess('Observación guardada')
    await cargarDetalle()
  } catch (err) {
    toastCatch(err, 'No se pudo guardar la observación.')
  } finally {
    guardandoNota.value = false
  }
}

function irACliente(codigo) {
  if (auth.tienePermiso('mod_clientes') && codigo) {
    router.push(`/clientes/${encodeURIComponent(codigo)}`)
  }
}

function onPointerDownOutside(e) {
  if (buscadorContainer.value && !buscadorContainer.value.contains(e.target)) {
    mostrarDropdown.value = false
  }
}

onMounted(() => document.addEventListener('pointerdown', onPointerDownOutside))
onBeforeUnmount(() => document.removeEventListener('pointerdown', onPointerDownOutside))
</script>

<template>
  <div class="space-y-5">
    <!-- Top Back & Delete -->
    <div class="flex items-center justify-between gap-2">
      <AppButton variant="secondary" size="sm" icon="arrow-left" @click="emit('volver')">
        Volver al historial
      </AppButton>
      <AppButton
        v-if="detalle && puedeEliminar"
        variant="danger-soft"
        size="sm"
        icon="trash"
        @click="eliminarDespacho"
      >
        Eliminar despacho
      </AppButton>
    </div>

    <div v-if="cargando && !detalle" class="wms-card p-10 text-center text-sm wms-text-muted">
      Cargando viaje {{ codigo }}...
    </div>

    <template v-else-if="detalle">
      <!-- Dispatch Hero / Metadata -->
      <section class="wms-card p-4 sm:p-6 space-y-4">
        <div v-if="editandoDatos" class="space-y-4">
          <div class="flex items-center justify-between border-b border-[var(--wms-divider)] pb-3">
            <h3 class="text-base font-extrabold wms-text">
              Editar viaje {{ detalle.codigo_despacho }}
            </h3>
          </div>
          <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
            <div>
              <label class="wms-label">Fecha</label>
              <input v-model="formEditar.fecha" type="date" class="wms-input" />
            </div>
            <div>
              <label class="wms-label">Hora de salida</label>
              <div class="flex gap-1.5">
                <input v-model="formEditar.hora" type="time" class="wms-input flex-1" />
                <AppButton variant="secondary" size="sm" @click="sincronizarHoraPc">Ahora</AppButton>
              </div>
            </div>
            <div>
              <label class="wms-label">Responsable / Chofer</label>
              <select v-model="formEditar.chofer_id" class="wms-input font-semibold">
                <option v-for="c in choferes" :key="c.id" :value="c.id">{{ c.nombre }}</option>
              </select>
            </div>
            <div>
              <label class="wms-label">Ruta / Destino</label>
              <input v-model="formEditar.ruta" type="text" class="wms-input" placeholder="Ej: Caracas / Valencia" />
            </div>
          </div>

          <div class="flex items-center justify-end gap-2 pt-2 border-t border-[var(--wms-divider)]">
            <AppButton variant="secondary" size="sm" @click="editandoDatos = false">Cancelar</AppButton>
            <AppButton variant="success" size="sm" icon="check" :loading="guardandoDatos" @click="guardarDatosDespacho">
              Guardar cambios
            </AppButton>
          </div>
        </div>

        <div v-else class="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div class="space-y-2">
            <div class="flex flex-wrap items-center gap-2.5">
              <h2 class="text-xl sm:text-2xl font-extrabold text-[var(--wms-accent-text)] tracking-tight">
                {{ detalle.codigo_despacho }}
              </h2>
              <StatusBadge :status="detalle.estado" />
              <AppButton
                v-if="puedeEditar"
                variant="secondary"
                size="xs"
                icon="edit"
                @click="iniciarEdicion"
              >
                Editar viaje
              </AppButton>
            </div>

            <div class="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs sm:text-sm wms-text-muted">
              <span>
                Chofer: <strong class="wms-text">{{ detalle.responsable }}</strong>
              </span>
              <span class="tabular-nums">
                Fecha: <strong class="wms-text">{{ formatearFecha(detalle.fecha) }} {{ detalle.hora }}</strong>
              </span>
              <span v-if="detalle.ruta">
                Ruta: <strong class="wms-text">{{ detalle.ruta }}</strong>
              </span>
            </div>

            <div class="flex flex-wrap items-center gap-2 pt-1 text-xs font-bold tabular-nums">
              <span class="px-2.5 py-1 rounded-lg bg-[var(--wms-surface-2)] border border-[var(--wms-border)] wms-text-secondary">
                CBM: {{ cbmDespacho }} m³
              </span>
              <span class="px-2.5 py-1 rounded-lg bg-[var(--wms-surface-2)] border border-[var(--wms-border)] wms-text-secondary">
                Peso: {{ pesoDespacho }} kg
              </span>
              <span
                class="px-2.5 py-1 rounded-lg border"
                :class="
                  firmasFirmadas === totalFacturasViaje && totalFacturasViaje > 0
                    ? 'bg-emerald-50 border-emerald-200 text-emerald-700 dark:bg-emerald-500/12 dark:border-emerald-500/35 dark:text-emerald-300'
                    : 'bg-amber-50 border-amber-200 text-amber-800 dark:bg-amber-500/12 dark:border-amber-500/35 dark:text-amber-300'
                "
              >
                Firmas: {{ firmasFirmadas }} / {{ totalFacturasViaje }}
              </span>
            </div>
          </div>

          <!-- Workflow & Export Actions -->
          <div class="flex flex-wrap items-center gap-2 shrink-0">
            <template v-if="detalle.estado === 'Confirmado'">
              <AppButton
                v-if="puedeEditar"
                variant="warning"
                size="sm"
                icon="refresh"
                @click="cambiarEstado('En Carga')"
              >
                Reabrir viaje
              </AppButton>
              <a
                :href="despachosService.urlPdf(detalle.codigo_despacho)"
                target="_blank"
                rel="noopener"
                class="wms-btn-export"
              >
                <AppIcon name="printer" :size="15" class="text-[var(--wms-accent-text)]" />
                <span>Guía PDF</span>
              </a>
              <a
                :href="despachosService.urlExcel(detalle.codigo_despacho)"
                target="_blank"
                rel="noopener"
                class="wms-btn-export"
              >
                <AppIcon name="download" :size="15" class="text-emerald-600 dark:text-emerald-400" />
                <span>Excel</span>
              </a>
            </template>

            <AppButton
              v-else-if="puedeEditar || puedeCrear"
              variant="success"
              size="md"
              icon="check"
              @click="cambiarEstado('Confirmado')"
            >
              Confirmar y cerrar camión
            </AppButton>
          </div>
        </div>
      </section>

      <!-- Add Invoice Box (En Carga) -->
      <section
        v-if="(puedeEditar || puedeCrear) && detalle.estado === 'En Carga'"
        class="wms-card p-4 sm:p-5 border border-dashed border-[var(--wms-accent-border)] bg-[var(--wms-surface-2)] space-y-3"
      >
        <h3 class="text-sm font-extrabold wms-text">Agregar factura al camión</h3>

        <div class="flex flex-col lg:flex-row lg:items-end gap-3">
          <div ref="buscadorContainer" class="relative flex-1">
            <label class="wms-label">Buscar factura o cliente (recibida o por confirmar)</label>
            <div class="relative">
              <AppIcon name="search" :size="17" class="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--wms-text-muted)] pointer-events-none" />
              <input
                v-model="buscarFacturaTexto"
                type="text"
                class="wms-input pl-10"
                placeholder="Escribe N° factura, código o nombre de cliente..."
                @focus="mostrarDropdown = true"
                @click="mostrarDropdown = true"
                @input="mostrarDropdown = true"
                @keydown.esc="mostrarDropdown = false"
              />
            </div>

            <!-- Live Search Results Dropdown -->
            <div
              v-if="mostrarDropdown && buscarFacturaTexto.trim() && (buscandoFacturas || facturasDisponiblesBusqueda.length > 0)"
              class="absolute z-30 left-0 right-0 mt-1.5 max-h-72 overflow-y-auto wms-popover wms-divide-y"
            >
              <div v-if="buscandoFacturas && facturasDisponiblesBusqueda.length === 0" class="px-4 py-3 text-xs wms-text-muted">
                Buscando facturas...
              </div>
              <div
                v-for="fac in facturasDisponiblesBusqueda"
                :key="fac.id"
                @click="seleccionarFactura(fac)"
                class="p-3.5 hover:bg-[var(--wms-accent-soft)] flex flex-col sm:flex-row sm:items-center justify-between gap-2 cursor-pointer transition"
              >
                <div class="min-w-0">
                  <p class="text-sm font-bold wms-text">
                    #{{ fac.numero_factura }}
                    <span class="wms-text-muted font-normal">
                      · Cont {{ fac.contenedor }} · {{ fac.codigo_cliente }} - {{ fac.cliente }}
                    </span>
                  </p>
                  <div class="flex flex-wrap items-center gap-2 mt-1 text-xs">
                    <span v-if="disponibleFactura(fac) > 0" class="font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
                      Disp: {{ disponibleFactura(fac) }} cj
                    </span>
                    <StatusBadge v-if="puedeRecibirFactura(fac)" :status="fac.estado_llegada" size="xs" />
                    <span v-if="puedeRecibirFactura(fac)" class="wms-text-muted tabular-nums">
                      Rec: {{ fac.cantidad_recibida || 0 }} / Esp: {{ fac.cantidad_esperada || 0 }}
                    </span>
                  </div>
                </div>

                <AppButton
                  v-if="puedeRecibirFactura(fac)"
                  variant="success"
                  size="xs"
                  :loading="recibiendoDesdeDespacho"
                  @click.stop="recibirFacturaDesdeDespacho(fac)"
                >
                  {{
                    disponibleFactura(fac) > 0
                      ? `Recibir todo (${fac.cantidad_esperada})`
                      : `Recibir (${fac.cantidad_esperada} cj)`
                  }}
                </AppButton>
              </div>
            </div>

            <div
              v-else-if="mostrarDropdown && buscarFacturaTexto.trim() && !buscandoFacturas && facturasDisponiblesBusqueda.length === 0"
              class="absolute z-30 left-0 right-0 mt-1.5 wms-popover px-4 py-3 text-xs wms-text-muted"
            >
              No hay facturas disponibles ni pendientes con ese término.
            </div>
          </div>

          <div
            v-if="facturaSeleccionada"
            class="flex flex-wrap items-end gap-2 bg-[var(--wms-surface)] p-3 rounded-xl border border-[var(--wms-accent-border)] shadow-xs"
          >
            <div>
              <p class="text-xs font-extrabold text-[var(--wms-accent-text)]">#{{ facturaSeleccionada.numero_factura }}</p>
              <label class="block text-[11px] wms-text-muted">
                Enviar (máx {{ facturaSeleccionada.disponible }}):
              </label>
              <input
                v-model.number="facturaSeleccionada.a_enviar"
                type="number"
                min="1"
                :max="facturaSeleccionada.disponible"
                class="wms-input-sm w-24 text-center font-extrabold tabular-nums mt-0.5"
              />
            </div>
            <AppButton variant="primary" size="md" :loading="agregandoFactura" @click="confirmarAgregarFactura">
              Subir al camión
            </AppButton>
            <AppButton variant="ghost" size="md" icon="x" @click="facturaSeleccionada = null" />
          </div>
        </div>
      </section>

      <!-- Truck Manifest List -->
      <section class="wms-card overflow-hidden">
        <div class="px-4 sm:px-6 py-3.5 bg-[var(--wms-surface-2)] border-b border-[var(--wms-divider)] flex items-center justify-between">
          <h3 class="text-sm sm:text-base font-extrabold wms-text">
            Facturas en este viaje ({{ totalFacturasViaje }})
          </h3>
        </div>

        <div v-if="totalFacturasViaje === 0" class="p-10 text-center text-sm wms-text-muted">
          El camión está vacío. Agrega facturas desde el buscador superior.
        </div>

        <template v-else>
          <!-- Desktop Table -->
          <div class="hidden lg:block overflow-x-auto">
            <table class="min-w-full wms-divide-y text-sm">
              <thead class="wms-thead">
                <tr>
                  <th class="px-4 py-3 text-left">Cliente</th>
                  <th class="px-4 py-3 text-left">Factura</th>
                  <th class="px-4 py-3 text-center">Contenedor</th>
                  <th class="px-4 py-3 text-center">Cajas enviadas</th>
                  <th class="px-4 py-3 text-left">Entrega y firma</th>
                  <th v-if="detalle.estado === 'En Carga' && puedeQuitarFactura" class="px-4 py-3 text-right w-28">Quitar</th>
                </tr>
              </thead>
              <tbody class="wms-divide-y">
                <template v-for="det in detalle.detalles" :key="det.detalle_id">
                  <tr :class="det.tiene_firma || det.foto_firma ? 'bg-emerald-500/8 hover:bg-emerald-500/12' : 'wms-row-hover'">
                    <td class="px-4 py-3.5">
                      <button
                        type="button"
                        @click="irACliente(det.codigo_cliente || det.cliente)"
                        class="font-bold wms-text hover:text-[var(--wms-accent-text)] text-left cursor-pointer"
                      >
                        {{ det.cliente }}
                        <span v-if="det.codigo_cliente" class="text-xs font-bold text-[var(--wms-accent-text)]">
                          ({{ det.codigo_cliente }})
                        </span>
                      </button>
                    </td>
                    <td class="px-4 py-3.5">
                      <button
                        type="button"
                        @click="toggleFactura(det.factura_id)"
                        class="inline-flex items-center gap-1 font-extrabold wms-link hover:underline cursor-pointer"
                      >
                        <AppIcon
                          :name="facturasExpandidas.includes(det.factura_id) ? 'chevron-down' : 'chevron-right'"
                          :size="14"
                        />
                        <span>#{{ det.numero_factura }}</span>
                      </button>
                      <div
                        v-if="det.notas_faltante"
                        class="mt-1 px-2 py-0.5 rounded bg-amber-50 border border-amber-200 text-amber-800 dark:bg-amber-500/12 dark:border-amber-500/35 dark:text-amber-200 text-[11px] font-semibold max-w-[220px]"
                      >
                        {{ det.notas_faltante }}
                      </div>
                    </td>
                    <td class="px-4 py-3.5 text-center font-semibold wms-text-secondary">{{ det.contenedor }}</td>
                    <td class="px-4 py-3.5 text-center">
                      <div v-if="puedeEditar && detalle.estado === 'En Carga'" class="inline-flex items-center gap-1.5">
                        <input
                          v-model.number="det.cajas_enviadas"
                          type="number"
                          min="1"
                          :max="det.max_disponible"
                          class="wms-input-sm w-16 text-center font-bold tabular-nums"
                        />
                        <button
                          type="button"
                          @click="actualizarCantidad(det)"
                          class="h-8 px-2 rounded-lg bg-emerald-600 text-white hover:bg-emerald-500 text-xs font-bold cursor-pointer"
                          title="Guardar cantidad"
                        >
                          <AppIcon name="check" :size="14" />
                        </button>
                      </div>
                      <span v-else class="text-base font-extrabold text-emerald-600 dark:text-emerald-400 tabular-nums">
                        {{ det.cajas_enviadas }}
                      </span>
                    </td>
                    <td class="px-4 py-3.5">
                      <div class="flex flex-wrap items-center gap-1.5">
                        <StatusBadge
                          :status="det.tiene_firma || det.foto_firma ? 'Firmado' : 'Sin Firma'"
                          size="xs"
                        />
                        <AppButton
                          v-if="puedeEditar"
                          variant="warning"
                          size="xs"
                          icon="camera"
                          :loading="subiendoFirmaId === det.detalle_id"
                          :disabled="subiendoFirmaId !== null"
                          @click="firmarConCamara(det)"
                        >
                          {{ det.tiene_firma || det.foto_firma ? 'Reemplazar' : 'Firmar' }}
                        </AppButton>
                        <AppButton
                          v-if="puedeEditar"
                          variant="secondary"
                          size="xs"
                          icon="photo"
                          :disabled="subiendoFirmaId !== null"
                          @click="firmarConGaleria(det)"
                          title="Elegir de galería"
                        />
                        <AppButton
                          v-if="puedeEditar"
                          variant="secondary"
                          size="xs"
                          icon="note"
                          @click="abrirModalNota(det)"
                        >
                          Nota
                        </AppButton>
                        <AppButton
                          v-if="det.foto_firma && puedeVerFirmas"
                          variant="secondary"
                          size="xs"
                          icon="eye"
                          @click="ui.abrirVisor(obtenerUrlMedia(det.foto_firma), `Firma factura ${det.numero_factura}`)"
                        >
                          Ver firma
                        </AppButton>
                      </div>
                    </td>
                    <td v-if="detalle.estado === 'En Carga' && puedeQuitarFactura" class="px-4 py-3.5 text-right">
                      <AppButton
                        variant="danger-soft"
                        size="xs"
                        icon="trash"
                        @click="quitarFactura(det)"
                      >
                        Quitar
                      </AppButton>
                    </td>
                  </tr>

                  <tr v-if="facturasExpandidas.includes(det.factura_id)">
                    <td :colspan="detalle.estado === 'En Carga' && puedeQuitarFactura ? 6 : 5" class="p-4 bg-[var(--wms-bg)] border-l-4 border-l-[var(--wms-accent)]">
                      <TarjetaFactura
                        v-if="facturasDetalle[det.factura_id]"
                        :factura="facturasDetalle[det.factura_id]"
                        :puede-editar="puedeEditar"
                        :puede-eliminar="puedeEliminar"
                        ocultar-agregar-despacho
                        @recargar="() => cargarDetalle({ limpiarBuscador: false })"
                      />
                      <p v-else class="text-center text-xs wms-text-muted py-4">
                        {{ cargandoFacturaIds[det.factura_id] ? 'Cargando cajas...' : 'No se pudo cargar el detalle.' }}
                      </p>
                    </td>
                  </tr>
                </template>
              </tbody>
            </table>
          </div>

          <!-- Mobile Touch-First Delivery Cards -->
          <div class="lg:hidden p-3 space-y-3 bg-[var(--wms-bg)]">
            <div
              v-for="det in detalle.detalles"
              :key="`mob-${det.detalle_id}`"
              :class="[
                'wms-subcard p-4 space-y-3 border-l-4',
                det.tiene_firma || det.foto_firma
                  ? 'border-l-emerald-500'
                  : 'border-l-amber-500',
              ]"
            >
              <div class="flex items-start justify-between gap-2">
                <div class="min-w-0">
                  <button
                    type="button"
                    @click="toggleFactura(det.factura_id)"
                    class="inline-flex items-center gap-1.5 text-base font-extrabold wms-link cursor-pointer"
                  >
                    <span>Factura #{{ det.numero_factura }}</span>
                    <AppIcon
                      :name="facturasExpandidas.includes(det.factura_id) ? 'chevron-up' : 'chevron-down'"
                      :size="16"
                    />
                  </button>
                  <p class="text-sm font-bold wms-text truncate mt-0.5">
                    {{ det.cliente }}
                    <span v-if="det.codigo_cliente" class="text-[var(--wms-accent-text)]">({{ det.codigo_cliente }})</span>
                  </p>
                  <p class="text-xs wms-text-muted">Contenedor: {{ det.contenedor }}</p>
                </div>
                <StatusBadge :status="det.tiene_firma || det.foto_firma ? 'Firmado' : 'Sin Firma'" size="xs" />
              </div>

              <div
                v-if="det.notas_faltante"
                class="px-3 py-2 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 dark:bg-amber-500/12 dark:border-amber-500/35 dark:text-amber-200 text-xs font-semibold"
              >
                {{ det.notas_faltante }}
              </div>

              <!-- Box Quantity Row -->
              <div class="flex items-center justify-between gap-2 bg-[var(--wms-surface)] border border-[var(--wms-border)] rounded-xl px-3 py-2">
                <span class="text-xs font-bold wms-text-secondary">Cajas en camión:</span>
                <div v-if="puedeEditar && detalle.estado === 'En Carga'" class="flex items-center gap-1.5">
                  <input
                    v-model.number="det.cajas_enviadas"
                    type="number"
                    min="1"
                    :max="det.max_disponible"
                    class="wms-input-sm w-16 text-center font-extrabold tabular-nums"
                  />
                  <AppButton variant="success" size="xs" icon="check" @click="actualizarCantidad(det)">
                    Guardar
                  </AppButton>
                </div>
                <span v-else class="text-base font-extrabold text-emerald-600 dark:text-emerald-400 tabular-nums">
                  {{ det.cajas_enviadas }} cajas
                </span>
              </div>

              <!-- Thumb-Friendly Mobile Action Buttons -->
              <div class="grid grid-cols-2 gap-2">
                <AppButton
                  v-if="puedeEditar"
                  variant="warning"
                  size="sm"
                  icon="camera"
                  :loading="subiendoFirmaId === det.detalle_id"
                  :disabled="subiendoFirmaId !== null"
                  @click="firmarConCamara(det)"
                >
                  {{ det.tiene_firma || det.foto_firma ? 'Reemplazar firma' : 'Firmar cámara' }}
                </AppButton>
                <AppButton
                  v-if="puedeEditar"
                  variant="secondary"
                  size="sm"
                  icon="photo"
                  :disabled="subiendoFirmaId !== null"
                  @click="firmarConGaleria(det)"
                >
                  Galería
                </AppButton>
                <AppButton v-if="puedeEditar" variant="secondary" size="sm" icon="note" @click="abrirModalNota(det)">
                  Nota
                </AppButton>
                <AppButton
                  v-if="det.foto_firma && puedeVerFirmas"
                  variant="secondary"
                  size="sm"
                  icon="eye"
                  @click="ui.abrirVisor(obtenerUrlMedia(det.foto_firma), `Firma factura ${det.numero_factura}`)"
                >
                  Ver firma
                </AppButton>
              </div>

              <AppButton
                v-if="detalle.estado === 'En Carga' && puedeQuitarFactura"
                variant="danger-soft"
                size="xs"
                block
                icon="trash"
                @click="quitarFactura(det)"
              >
                Quitar factura del camión
              </AppButton>

              <div v-if="facturasExpandidas.includes(det.factura_id)" class="pt-2">
                <TarjetaFactura
                  v-if="facturasDetalle[det.factura_id]"
                  :factura="facturasDetalle[det.factura_id]"
                  :puede-editar="puedeEditar"
                  :puede-eliminar="puedeEliminar"
                  ocultar-agregar-despacho
                  @recargar="() => cargarDetalle({ limpiarBuscador: false })"
                />
                <p v-else class="text-center text-xs wms-text-muted py-3">
                  {{ cargandoFacturaIds[det.factura_id] ? 'Cargando factura...' : 'Detalle no disponible.' }}
                </p>
              </div>
            </div>
          </div>
        </template>
      </section>
    </template>

    <!-- iOS-Safe Visually Hidden Signature File Inputs (never display:none; fixed top-0 avoids scroll jump on mobile) -->
    <input
      ref="inputCamara"
      type="file"
      accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
      capture="environment"
      tabindex="-1"
      aria-hidden="true"
      class="fixed top-0 left-0 w-px h-px opacity-0 overflow-hidden pointer-events-none"
      @change="onArchivoFirmaElegido"
    />
    <input
      ref="inputGaleria"
      type="file"
      accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
      tabindex="-1"
      aria-hidden="true"
      class="fixed top-0 left-0 w-px h-px opacity-0 overflow-hidden pointer-events-none"
      @change="onArchivoFirmaElegido"
    />

    <!-- Note Modal -->
    <BaseModal
      v-model="modalNotaAbierto"
      title="Nota / Observación"
      :subtitle="`Factura #${notaActual.numero}`"
      size="sm"
    >
      <div class="space-y-3">
        <label class="wms-label">Texto de observación o faltante</label>
        <textarea
          v-model="notaActual.texto"
          rows="4"
          class="wms-input"
          placeholder="Ej: Faltaron 2 cajas al descargar, empaque húmedo..."
        />
      </div>
      <template #footer>
        <AppButton variant="secondary" @click="modalNotaAbierto = false">Cancelar</AppButton>
        <AppButton variant="primary" :loading="guardandoNota" @click="guardarNota">Guardar nota</AppButton>
      </template>
    </BaseModal>
  </div>
</template>
