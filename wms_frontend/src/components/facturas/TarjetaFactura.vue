<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ESTADOS_FACTURA } from '../../config'
import { facturasService } from '../../services/facturasService'
import { pesoFacturaKg } from '../../utils/facturas'
import { useAuthStore } from '../../stores/auth'
import { useDataStore } from '../../stores/data'
import { useUiStore } from '../../stores/ui'
import { useToast } from '../../composables/useToast'
import { useConfirm } from '../../composables/useConfirm'
import { useMediaUrl } from '../../composables/useMediaUrl'
import AppIcon from '../ui/AppIcon.vue'
import AppButton from '../ui/AppButton.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import AgregarADespachoModal from './AgregarADespachoModal.vue'

const props = defineProps({
  factura: { type: Object, required: true },
  abrirEnEdicion: { type: Boolean, default: false },
  abrirItemEdicion: { type: Number, default: null },
  puedeEditar: { type: Boolean, default: true },
  puedeEliminar: { type: Boolean, default: true },
  modoEmbebido: { type: Boolean, default: false },
  ocultarAgregarDespacho: { type: Boolean, default: false },
})

const emit = defineEmits(['recargar', 'abrir-modal', 'ir-cliente', 'ir-contenedor', 'cerrar-edicion'])

const router = useRouter()
const auth = useAuthStore()
const dataStore = useDataStore()
const ui = useUiStore()
const { toastSuccess, toastWarning, toastCatch } = useToast()
const { confirmarEliminar } = useConfirm()
const { obtenerUrlMedia } = useMediaUrl()

function invalidarCachesFactura() {
  dataStore.invalidarFactura(props.factura.id)
  dataStore.facturasLoaded = false
}

const pesoTotalFactura = computed(() => pesoFacturaKg(props.factura))

const sobrantes = computed(() => {
  const esp = Number(props.factura.cantidad_esperada) || 0
  const rec = Number(props.factura.cantidad_recibida) || 0
  return rec > esp ? rec - esp : 0
})

const puedeVerFotoFactura = computed(() => auth.tienePermiso('ver_foto_factura'))
const puedeVerFotoItem = computed(() => auth.tienePermiso('ver_foto_item'))
const puedeVerFirmas = computed(() => auth.tienePermiso('ver_firmas'))
const esTenant = computed(() => auth.rol === 'cliente' || Boolean((auth.codigoCliente || '').trim()))
const puedeCargarDespacho = computed(
  () =>
    !props.ocultarAgregarDespacho &&
    !esTenant.value &&
    auth.tienePermiso('mod_despachos') &&
    (auth.tienePermiso('crear') || auth.tienePermiso('editar')),
)
const stockDisponibleFactura = computed(() =>
  Math.max(0, (Number(props.factura.cantidad_recibida) || 0) - (Number(props.factura.cantidad_despachada) || 0)),
)
const modalDespachoAbierto = ref(false)

const tieneAdjuntosHeader = computed(
  () =>
    Boolean(props.factura.foto_factura_url && puedeVerFotoFactura.value) ||
    Boolean(
      puedeVerFirmas.value &&
        ((props.factura.firmas && props.factura.firmas.length > 0) ||
          props.factura.foto_guia_firmada_url),
    ),
)

function verImagen(ruta, titulo) {
  const url = obtenerUrlMedia(ruta)
  ui.abrirVisor(url, titulo)
  emit('abrir-modal', ruta)
}

function navegarCliente(codigo) {
  emit('ir-cliente', codigo)
  if (auth.tienePermiso('mod_clientes') && codigo) {
    router.push(`/clientes/${encodeURIComponent(codigo)}`)
  }
}

function navegarContenedor(numero) {
  emit('ir-contenedor', numero)
  if ((auth.tienePermiso('mod_contenedores') || auth.tienePermiso('mod_inventario')) && numero) {
    router.push(`/contenedores/${encodeURIComponent(numero)}`)
  }
}

// Edición de factura
const isEditing = ref(false)
const guardandoFactura = ref(false)
const datosEdicion = ref({
  numero_factura: '',
  contenedor: '',
  cliente: '',
  bultos: 0,
  recibidas: 0,
  monto: 0,
  cbm: 0,
  estado: 'En Tránsito',
  foto: null,
  notas_faltante: '',
})

function iniciarEdicion() {
  if (!props.puedeEditar) return
  itemEditandoId.value = null
  isEditing.value = true
  const contVal = (props.factura.contenedor || '').trim()
  const cliVal = (props.factura.codigo_cliente || '').trim()
  datosEdicion.value = {
    numero_factura: props.factura.numero_factura || '',
    contenedor: contVal && contVal !== 'S/N' ? contVal : '',
    cliente: cliVal && cliVal !== 'N/A' ? cliVal : '',
    bultos: props.factura.cantidad_esperada ?? 0,
    recibidas: props.factura.cantidad_recibida ?? 0,
    monto: props.factura.monto_mercancia ?? 0,
    cbm: props.factura.cbm_total ?? 0,
    estado: props.factura.estado_llegada || 'En Tránsito',
    foto: null,
    notas_faltante: props.factura.notas_faltante || '',
  }
}

function cancelarEdicionFactura() {
  isEditing.value = false
  emit('cerrar-edicion')
}

async function guardarEdicion() {
  const numFactura = (datosEdicion.value.numero_factura || '').trim()
  if (!numFactura) {
    toastWarning('El número de factura es obligatorio.')
    return
  }
  const contNum = (datosEdicion.value.contenedor || '').trim()
  const codCli = (datosEdicion.value.cliente || '').trim()
  if (contNum.toUpperCase() === 'S/N' || contNum.toUpperCase() === 'N/A') {
    toastWarning('Ingresa un número de contenedor válido o déjalo vacío.')
    return
  }
  if (['N/A', 'S/N', '_HUERFANAS'].includes(codCli.toUpperCase())) {
    toastWarning('Ingresa un código de cliente válido o déjalo vacío.')
    return
  }

  guardandoFactura.value = true
  try {
    const formData = new FormData()
    formData.append('numero_factura', numFactura)
    if (contNum) {
      formData.append('contenedor_numero', contNum)
    }
    if (codCli) {
      formData.append('codigo_cliente', codCli)
    }
    formData.append('monto_mercancia', datosEdicion.value.monto || 0)
    formData.append('cbm_total', datosEdicion.value.cbm || 0)
    formData.append('cantidad_esperada', datosEdicion.value.bultos || 0)
    formData.append('cantidad_recibida', datosEdicion.value.recibidas || 0)
    formData.append('estado_llegada', datosEdicion.value.estado || 'En Tránsito')
    formData.append('notas_faltante', (datosEdicion.value.notas_faltante || '').trim())
    if (datosEdicion.value.foto) {
      formData.append('foto', datosEdicion.value.foto)
    }

    await facturasService.actualizar(props.factura.id, formData)
    invalidarCachesFactura()
    dataStore.opcionesFacturas.loaded = false
    isEditing.value = false
    emit('cerrar-edicion')
    toastSuccess(`Factura ${numFactura} actualizada`)
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo actualizar la factura.')
  } finally {
    guardandoFactura.value = false
  }
}

async function borrarNotaRapida() {
  const ok = await confirmarEliminar({
    titulo: 'Borrar observación',
    mensaje: `¿Seguro que deseas eliminar la nota de la factura ${props.factura.numero_factura}?`,
    confirmarTexto: 'Borrar nota',
  })
  if (!ok) return
  try {
    await facturasService.guardarNota(props.factura.id, '')
    invalidarCachesFactura()
    toastSuccess('Observación eliminada')
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo borrar la nota.')
  }
}

async function eliminarFactura() {
  const ok = await confirmarEliminar({
    titulo: `Eliminar factura ${props.factura.numero_factura}`,
    mensaje: 'Esta acción eliminará la factura, sus cajas y sus fotos asociadas de forma permanente.',
    confirmarTexto: 'Eliminar factura',
  })
  if (!ok) return
  try {
    await facturasService.eliminar(props.factura.id)
    invalidarCachesFactura()
    dataStore.opcionesFacturas.loaded = false
    isEditing.value = false
    emit('cerrar-edicion')
    toastSuccess(`Factura ${props.factura.numero_factura} eliminada`)
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo eliminar la factura.')
  }
}

async function eliminarFotoFactura() {
  const ok = await confirmarEliminar({
    titulo: 'Eliminar foto de factura',
    mensaje: '¿Deseas eliminar permanentemente la imagen de esta factura?',
    confirmarTexto: 'Eliminar foto',
  })
  if (!ok) return
  try {
    await facturasService.eliminarFoto(props.factura.id)
    invalidarCachesFactura()
    toastSuccess('Foto de factura eliminada')
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo eliminar la foto.')
  }
}

// Edición de ítems
const itemEditandoId = ref(null)
const guardandoItem = ref(false)
const datosItem = ref({
  descripcion: '',
  cantidad: 0,
  medidas: '',
  cbm: 0,
  peso_unitario: 0,
  peso_total: 0,
  foto: null,
})

function iniciarEdicionItem(item) {
  if (!props.puedeEditar) return
  isEditing.value = false
  agregandoItem.value = false
  itemEditandoId.value = item.id
  datosItem.value = {
    descripcion: item.descripcion_traducida || '',
    cantidad: item.cantidad ?? 0,
    medidas: item.medidas_caja || '',
    cbm: item.cbm_caja || 0,
    peso_unitario: item.peso_unitario || 0,
    peso_total: item.peso_total || 0,
    foto: null,
  }
}

function cancelarEdicionItem() {
  itemEditandoId.value = null
  emit('cerrar-edicion')
}

function recalcularPesoTotalEdicion() {
  const cant = Number(datosItem.value.cantidad) || 0
  const pu = Number(datosItem.value.peso_unitario) || 0
  if (cant > 0 && pu > 0) {
    datosItem.value.peso_total = Math.round(cant * pu * 100) / 100
  }
}

async function guardarEdicionItem(id) {
  const descripcionLimpia = (datosItem.value.descripcion || '').trim()
  if (!descripcionLimpia) {
    toastWarning('La descripción del artículo es obligatoria.')
    return
  }
  guardandoItem.value = true
  try {
    const formData = new FormData()
    formData.append('descripcion', descripcionLimpia)
    formData.append('cantidad', datosItem.value.cantidad || 0)
    formData.append('medidas', datosItem.value.medidas || '')
    formData.append('cbm', datosItem.value.cbm || 0)
    formData.append('peso_unitario', datosItem.value.peso_unitario || 0)
    formData.append('peso_total', datosItem.value.peso_total || 0)
    if (datosItem.value.foto) {
      formData.append('foto', datosItem.value.foto)
    }

    await facturasService.actualizarItem(id, formData)
    invalidarCachesFactura()
    itemEditandoId.value = null
    emit('cerrar-edicion')
    toastSuccess('Artículo actualizado')
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo actualizar el artículo.')
  } finally {
    guardandoItem.value = false
  }
}

async function eliminarItem(id) {
  const ok = await confirmarEliminar({
    titulo: 'Eliminar artículo / caja',
    mensaje: '¿Seguro que deseas eliminar este artículo de la factura?',
    confirmarTexto: 'Eliminar artículo',
  })
  if (!ok) return
  try {
    await facturasService.eliminarItem(id)
    invalidarCachesFactura()
    itemEditandoId.value = null
    emit('cerrar-edicion')
    toastSuccess('Artículo eliminado')
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo eliminar el artículo.')
  }
}

async function eliminarFotoItem(id) {
  const ok = await confirmarEliminar({
    titulo: 'Eliminar foto del artículo',
    mensaje: '¿Seguro que deseas borrar la foto de este artículo?',
    confirmarTexto: 'Eliminar foto',
  })
  if (!ok) return
  try {
    await facturasService.eliminarFotoItem(id)
    invalidarCachesFactura()
    toastSuccess('Foto del artículo eliminada')
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo eliminar la foto.')
  }
}

// Agregar nuevo ítem
const agregandoItem = ref(false)
const creandoItem = ref(false)
const formNuevoItemRef = ref(null)
const datosNuevoItem = ref({
  descripcion: '',
  cantidad: 1,
  medidas: '',
  cbm: 0,
  peso_unitario: 0,
  peso_total: 0,
  foto: null,
})

watch(
  () => props.factura?.id,
  () => {
    agregandoItem.value = false
  },
)

function iniciarNuevoItem() {
  if (!props.puedeEditar) return
  itemEditandoId.value = null
  datosNuevoItem.value = {
    descripcion: '',
    cantidad: 1,
    medidas: '',
    cbm: 0,
    peso_unitario: 0,
    peso_total: 0,
    foto: null,
  }
  agregandoItem.value = true
  nextTick(() => {
    formNuevoItemRef.value?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  })
}

function cancelarNuevoItem() {
  agregandoItem.value = false
}

function recalcularPesoNuevoItem() {
  const cant = Number(datosNuevoItem.value.cantidad) || 0
  const pu = Number(datosNuevoItem.value.peso_unitario) || 0
  if (cant > 0 && pu > 0) {
    datosNuevoItem.value.peso_total = Math.round(cant * pu * 100) / 100
  }
}

async function guardarNuevoItem() {
  const descripcionLimpia = (datosNuevoItem.value.descripcion || '').trim()
  if (!descripcionLimpia) {
    toastWarning('La descripción del artículo es obligatoria.')
    return
  }
  const cantidadInt = Number(datosNuevoItem.value.cantidad)
  if (!Number.isInteger(cantidadInt) || cantidadInt < 1) {
    toastWarning('La cantidad de cajas debe ser un número entero mayor o igual a 1.')
    return
  }
  creandoItem.value = true
  try {
    const formData = new FormData()
    formData.append('descripcion', descripcionLimpia)
    formData.append('cantidad', cantidadInt)
    formData.append('medidas', (datosNuevoItem.value.medidas || '').trim())
    formData.append('cbm', Number(datosNuevoItem.value.cbm) || 0)
    formData.append('peso_unitario', Number(datosNuevoItem.value.peso_unitario) || 0)
    formData.append('peso_total', Number(datosNuevoItem.value.peso_total) || 0)
    if (datosNuevoItem.value.foto) {
      formData.append('foto', datosNuevoItem.value.foto)
    }

    await facturasService.crearItem(props.factura.id, formData)
    if (isEditing.value) {
      datosEdicion.value.bultos = (Number(datosEdicion.value.bultos) || 0) + cantidadInt
    }
    invalidarCachesFactura()
    agregandoItem.value = false
    toastSuccess('Artículo agregado')
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo agregar el artículo.')
  } finally {
    creandoItem.value = false
  }
}

watch(
  () => props.abrirEnEdicion,
  (val) => {
    if (props.abrirItemEdicion) return
    if (val && props.puedeEditar) iniciarEdicion()
  },
  { immediate: true },
)

watch(
  () => props.abrirItemEdicion,
  (itemId) => {
    if (!itemId && props.abrirEnEdicion) return
    if (itemId && props.puedeEditar) {
      const encontrado = (props.factura.items || []).find((i) => i.id === itemId)
      if (encontrado) iniciarEdicionItem(encontrado)
    }
  },
  { immediate: true },
)
</script>

<template>
  <article class="wms-invoice-card">
    <!-- Header -->
    <div
      v-if="!modoEmbebido || tieneAdjuntosHeader || (!isEditing && (puedeEditar || puedeCargarDespacho))"
      :class="[
        'wms-invoice-header flex flex-wrap items-center justify-between gap-2.5',
        modoEmbebido ? 'px-4 py-2.5' : 'px-4 sm:px-5 py-3',
      ]"
    >
      <div class="flex flex-wrap items-center gap-2 min-w-0">
        <div v-if="!modoEmbebido" class="flex items-center gap-2 min-w-0">
          <span class="px-2.5 py-1 rounded-lg wms-pill-accent text-xs sm:text-sm font-extrabold tracking-wide tabular-nums">
            #{{ factura.numero_factura }}
          </span>
          <StatusBadge :status="factura.estado_llegada || 'En Tránsito'" />
        </div>

        <div class="flex flex-wrap items-center gap-1.5">
          <button
            v-if="factura.foto_factura_url && puedeVerFotoFactura"
            type="button"
            @click="verImagen(factura.foto_factura_url, `Factura ${factura.numero_factura}`)"
            class="wms-btn-photo inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-bold cursor-pointer transition active:scale-[0.98]"
          >
            <AppIcon name="photo" :size="14" />
            <span>Foto factura</span>
          </button>

          <template v-if="puedeVerFirmas && factura.firmas && factura.firmas.length > 0">
            <button
              v-for="(firma, idx) in factura.firmas"
              :key="`firma-${idx}`"
              type="button"
              @click="verImagen(firma, `Firma ${factura.numero_factura}`)"
              class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-amber-50 border border-amber-200 hover:bg-amber-100 text-amber-800 dark:bg-amber-500/12 dark:border-amber-500/35 dark:hover:bg-amber-500/20 text-xs font-semibold dark:text-amber-300 cursor-pointer transition"
            >
              <AppIcon name="check-circle" :size="14" class="text-amber-600 dark:text-amber-400" />
              <span>Firma {{ factura.firmas.length > 1 ? idx + 1 : '' }}</span>
            </button>
          </template>
          <button
            v-else-if="puedeVerFirmas && factura.foto_guia_firmada_url"
            type="button"
            @click="verImagen(factura.foto_guia_firmada_url, `Firma ${factura.numero_factura}`)"
            class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-amber-50 border border-amber-200 hover:bg-amber-100 text-amber-800 dark:bg-amber-500/12 dark:border-amber-500/35 dark:hover:bg-amber-500/20 text-xs font-semibold dark:text-amber-300 cursor-pointer transition"
          >
            <AppIcon name="check-circle" :size="14" class="text-amber-600 dark:text-amber-400" />
            <span>Ver firma</span>
          </button>

          <span v-else-if="modoEmbebido && !tieneAdjuntosHeader" class="text-xs wms-text-subtle">
            Sin fotos ni firmas adjuntas
          </span>
        </div>
      </div>

      <div v-if="!isEditing && (puedeEditar || puedeCargarDespacho)" class="flex flex-wrap items-center gap-2 shrink-0 ml-auto">
        <AppButton
          v-if="puedeCargarDespacho"
          :variant="stockDisponibleFactura > 0 ? 'success-soft' : 'secondary'"
          size="xs"
          icon="truck"
          @click="modalDespachoAbierto = true"
        >
          A despacho
        </AppButton>
        <AppButton v-if="puedeEditar" variant="secondary" size="xs" icon="edit" @click="iniciarEdicion">
          Editar factura
        </AppButton>
      </div>
    </div>

    <!-- Body Summary / Edit Mode -->
    <div class="p-3.5 sm:p-5 space-y-4">
      <!-- Edit Mode -->
      <div
        v-if="isEditing && puedeEditar"
        class="rounded-2xl bg-[var(--wms-surface-2)] border border-[var(--wms-accent-border)] p-4 sm:p-5 space-y-4"
      >
        <div class="flex items-center justify-between border-b border-[var(--wms-divider)] pb-3">
          <h4 class="text-sm font-extrabold text-[var(--wms-accent-text)]">Editar información de la factura</h4>
          <span class="text-xs font-bold wms-text-muted tabular-nums">ID #{{ factura.id }}</span>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
          <div>
            <label class="wms-label">N° Factura</label>
            <input v-model="datosEdicion.numero_factura" type="text" class="wms-input" />
          </div>
          <div>
            <label class="wms-label">Contenedor</label>
            <input v-model="datosEdicion.contenedor" type="text" class="wms-input" />
          </div>
          <div>
            <label class="wms-label">Código Cliente</label>
            <input v-model="datosEdicion.cliente" type="text" class="wms-input" />
          </div>
          <div>
            <label class="wms-label">Monto / Deuda ($)</label>
            <input v-model.number="datosEdicion.monto" type="number" step="0.01" class="wms-input tabular-nums" />
          </div>

          <div>
            <label class="wms-label">Cajas Esperadas</label>
            <input v-model.number="datosEdicion.bultos" type="number" class="wms-input tabular-nums" />
          </div>
          <div>
            <label class="wms-label text-emerald-700 dark:text-emerald-300">Cajas Recibidas</label>
            <input v-model.number="datosEdicion.recibidas" type="number" class="wms-input border-emerald-500/50 tabular-nums" />
          </div>
          <div>
            <label class="wms-label">CBM Total (m³)</label>
            <input v-model.number="datosEdicion.cbm" type="number" step="0.0001" class="wms-input tabular-nums" />
          </div>
          <div>
            <label class="wms-label">Estado</label>
            <select v-model="datosEdicion.estado" class="wms-input">
              <option v-for="est in ESTADOS_FACTURA" :key="est" :value="est">{{ est }}</option>
            </select>
          </div>
        </div>

        <div class="grid grid-cols-1 lg:grid-cols-2 gap-3.5">
          <div>
            <label class="wms-label">Actualizar foto de factura</label>
            <div class="flex items-center gap-2">
              <input
                type="file"
                accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
                @change="(e) => { datosEdicion.foto = e.target.files[0] || null }"
                class="wms-input text-xs file:mr-3 file:py-1 file:px-2.5 file:rounded-lg file:border file:border-[var(--wms-accent-border)] file:text-xs file:font-semibold file:bg-[var(--wms-accent-soft)] file:text-[var(--wms-accent-text)]"
              />
              <AppButton
                v-if="factura.foto_factura_url && puedeEliminar"
                variant="danger-soft"
                size="sm"
                icon="trash"
                @click="eliminarFotoFactura"
                title="Eliminar foto actual"
              />
            </div>
          </div>

          <div>
            <label class="wms-label text-amber-700 dark:text-amber-300">Observación / Faltante</label>
            <textarea
              v-model="datosEdicion.notas_faltante"
              rows="2"
              class="wms-input"
              placeholder="Ej: Faltan 2 cajas, empaque dañado..."
            />
          </div>
        </div>

        <div class="flex flex-col-reverse sm:flex-row sm:items-center justify-between gap-2.5 pt-3 border-t border-[var(--wms-divider)]">
          <div class="flex flex-wrap items-center gap-2">
            <AppButton v-if="puedeEliminar" variant="danger-soft" size="sm" icon="trash" @click="eliminarFactura">
              Eliminar factura
            </AppButton>
            <AppButton variant="secondary" size="sm" icon="plus" @click="iniciarNuevoItem">
              Agregar artículo
            </AppButton>
          </div>
          <div class="flex items-center gap-2 justify-end">
            <AppButton variant="secondary" size="sm" @click="cancelarEdicionFactura">
              Cancelar
            </AppButton>
            <AppButton variant="success" size="sm" icon="check" :loading="guardandoFactura" @click="guardarEdicion">
              Guardar cambios
            </AppButton>
          </div>
        </div>
      </div>

      <!-- Read Mode Metadata -->
      <div v-else class="space-y-3.5">
        <!-- Client & Container (solo cuando no está embebido bajo una fila que ya los muestra) -->
        <div
          v-if="!modoEmbebido"
          class="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 text-sm"
        >
          <div class="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 min-w-0">
            <span class="wms-text-muted font-medium">Cliente:</span>
            <button
              type="button"
              @click="navegarCliente(factura.codigo_cliente)"
              class="font-bold wms-link hover:underline text-left cursor-pointer"
            >
              {{ factura.cliente }} ({{ factura.codigo_cliente }})
            </button>
          </div>
          <div class="flex items-center gap-2 shrink-0">
            <span class="wms-text-muted font-medium">Contenedor:</span>
            <button
              type="button"
              @click="navegarContenedor(factura.contenedor)"
              class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border-strong)] hover:border-[var(--wms-accent-border)] text-[var(--wms-accent-text)] hover:bg-[var(--wms-accent-soft)] font-bold text-xs cursor-pointer transition"
            >
              <AppIcon name="ship" :size="13" />
              <span>{{ factura.contenedor || '—' }}</span>
            </button>
          </div>
        </div>

        <!-- Unified Metrics Strip -->
        <div class="wms-subcard grid grid-cols-2 sm:grid-cols-4 overflow-hidden">
          <div class="px-3.5 py-2.5 border-b sm:border-b-0 border-r border-[var(--wms-divider)]">
            <p class="text-[11px] font-bold uppercase tracking-wide wms-text-muted">Cajas</p>
            <p class="mt-0.5 text-sm font-extrabold wms-text tabular-nums">
              {{ factura.cantidad_recibida || 0 }}
              <span class="text-xs font-medium wms-text-subtle">/ {{ factura.cantidad_esperada || 0 }}</span>
              <span v-if="sobrantes > 0" class="ml-1 text-[11px] font-bold text-amber-600 dark:text-amber-400">
                +{{ sobrantes }}
              </span>
            </p>
          </div>

          <div class="px-3.5 py-2.5 border-b sm:border-b-0 sm:border-r border-[var(--wms-divider)]">
            <p class="text-[11px] font-bold uppercase tracking-wide wms-text-muted">Despachadas</p>
            <p class="mt-0.5 text-sm font-extrabold text-emerald-600 dark:text-emerald-400 tabular-nums">
              {{ factura.cantidad_despachada || 0 }}
            </p>
          </div>

          <div class="px-3.5 py-2.5 border-r border-[var(--wms-divider)]">
            <p class="text-[11px] font-bold uppercase tracking-wide wms-text-muted">Deuda Flete</p>
            <p class="mt-0.5 text-sm font-extrabold text-amber-700 dark:text-amber-300 tabular-nums">
              ${{ Number(factura.monto_mercancia || 0).toFixed(2) }}
            </p>
          </div>

          <div class="px-3.5 py-2.5">
            <p class="text-[11px] font-bold uppercase tracking-wide wms-text-muted">Volumen / Peso</p>
            <p class="mt-0.5 text-sm font-extrabold wms-text tabular-nums">
              {{ factura.cbm_total || 0 }} m³
              <span v-if="pesoTotalFactura > 0" class="text-xs font-semibold wms-text-muted">
                · {{ pesoTotalFactura }} kg
              </span>
            </p>
          </div>
        </div>

        <!-- Note Alert -->
        <div
          v-if="factura.notas_faltante && factura.notas_faltante.trim()"
          class="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 px-3.5 py-2.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 dark:bg-amber-500/12 dark:border-amber-500/35 dark:text-amber-200 text-xs sm:text-sm"
        >
          <div class="flex items-start gap-2 min-w-0">
            <AppIcon name="alert" :size="16" class="text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
            <p class="break-words">
              <span class="font-bold text-amber-800 dark:text-amber-300">Observación:</span> {{ factura.notas_faltante }}
            </p>
          </div>
          <button
            v-if="puedeEditar"
            type="button"
            @click="borrarNotaRapida"
            class="self-end sm:self-center shrink-0 px-2.5 py-1 rounded-lg bg-amber-100 border border-amber-300 text-amber-900 hover:bg-amber-200 dark:bg-amber-500/20 dark:border-amber-500/40 dark:text-amber-200 dark:hover:bg-amber-500/30 text-xs font-semibold cursor-pointer"
          >
            Borrar nota
          </button>
        </div>
      </div>

      <!-- Items Combo Container -->
      <div
        v-if="(factura.items && factura.items.length > 0) || puedeEditar"
        class="wms-invoice-items"
      >
        <div class="px-3.5 py-2 wms-invoice-header flex flex-wrap items-center justify-between gap-2 text-xs">
          <span class="font-extrabold wms-text uppercase tracking-wide inline-flex items-center gap-1.5">
            <AppIcon name="box" :size="14" class="text-[var(--wms-accent-text)]" />
            Artículos / Cajas ({{ factura.items?.length || 0 }})
          </span>
          <div class="flex items-center gap-2.5 ml-auto">
            <span v-if="pesoTotalFactura > 0" class="font-semibold wms-text-muted tabular-nums">
              Peso total: {{ pesoTotalFactura }} kg
            </span>
            <AppButton
              v-if="puedeEditar && !agregandoItem"
              variant="secondary"
              size="xs"
              icon="plus"
              @click="iniciarNuevoItem"
            >
              Agregar artículo
            </AppButton>
          </div>
        </div>

        <!-- Inline New Item Form (Desktop & Mobile) -->
        <div
          v-if="agregandoItem && puedeEditar"
          ref="formNuevoItemRef"
          class="p-3.5 sm:p-4 bg-[var(--wms-surface-2)] border-b border-[var(--wms-accent-border)] space-y-3"
        >
          <div class="flex items-center justify-between">
            <h5 class="text-xs font-extrabold uppercase tracking-wider text-[var(--wms-accent-text)]">
              Nuevo artículo / caja
            </h5>
            <AppButton variant="ghost" size="xs" icon="x" @click="cancelarNuevoItem">
              Cerrar
            </AppButton>
          </div>

          <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <div class="sm:col-span-2">
              <label class="wms-label">Descripción *</label>
              <input v-model="datosNuevoItem.descripcion" type="text" class="wms-input" placeholder="Descripción de mercancía" />
            </div>
            <div>
              <label class="wms-label">Cant. Cajas *</label>
              <input
                v-model.number="datosNuevoItem.cantidad"
                type="number"
                min="1"
                class="wms-input tabular-nums"
                @input="recalcularPesoNuevoItem"
              />
            </div>
            <div>
              <label class="wms-label">Medidas</label>
              <input v-model="datosNuevoItem.medidas" type="text" class="wms-input" placeholder="50*40*30" />
            </div>
          </div>

          <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <div>
              <label class="wms-label">Peso / Caja (kg)</label>
              <input
                v-model.number="datosNuevoItem.peso_unitario"
                type="number"
                step="0.01"
                min="0"
                class="wms-input tabular-nums"
                placeholder="14.2"
                @input="recalcularPesoNuevoItem"
              />
            </div>
            <div>
              <label class="wms-label">Peso Total (kg)</label>
              <input
                v-model.number="datosNuevoItem.peso_total"
                type="number"
                step="0.01"
                min="0"
                class="wms-input tabular-nums"
                placeholder="284"
              />
            </div>
            <div>
              <label class="wms-label">CBM (m³)</label>
              <input
                v-model.number="datosNuevoItem.cbm"
                type="number"
                step="0.0001"
                min="0"
                class="wms-input tabular-nums"
                placeholder="0.12"
              />
            </div>
            <div>
              <label class="wms-label">Foto artículo</label>
              <input
                type="file"
                accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
                @change="(e) => { datosNuevoItem.foto = e.target.files[0] || null }"
                class="wms-input text-xs file:mr-2 file:py-1 file:px-2 file:rounded-lg file:border file:border-[var(--wms-accent-border)] file:text-xs file:font-semibold file:bg-[var(--wms-accent-soft)] file:text-[var(--wms-accent-text)]"
              />
            </div>
          </div>

          <div class="flex items-center justify-end gap-2 pt-2 border-t border-[var(--wms-divider)]">
            <AppButton variant="secondary" size="xs" @click="cancelarNuevoItem">
              Cancelar
            </AppButton>
            <AppButton variant="success" size="xs" icon="check" :loading="creandoItem" @click="guardarNuevoItem">
              Agregar artículo
            </AppButton>
          </div>
        </div>

        <template v-if="factura.items && factura.items.length > 0">
        <!-- Items List: Desktop Table (Descripción primero + Peso consolidado) -->
        <div class="hidden md:block overflow-x-auto bg-[var(--wms-surface)]">
          <table class="min-w-full wms-divide-y text-sm">
            <thead class="wms-thead">
              <tr>
                <th class="px-3.5 py-2.5 text-left">Descripción</th>
                <th class="px-3 py-2.5 text-center w-16">Cant.</th>
                <th class="px-3 py-2.5 text-center w-28">Medidas</th>
                <th class="px-3 py-2.5 text-right w-28">Peso</th>
                <th class="px-3 py-2.5 text-right w-24">CBM</th>
                <th class="px-3 py-2.5 text-center w-28">Foto</th>
                <th v-if="puedeEditar" class="px-3 py-2.5 text-right w-24">Acción</th>
              </tr>
            </thead>
            <tbody class="wms-divide-y bg-[var(--wms-surface)]">
              <tr v-for="item in factura.items" :key="item.id" class="wms-row-hover">
                <template v-if="itemEditandoId === item.id && puedeEditar">
                  <td class="p-2 min-w-[220px]">
                    <input v-model="datosItem.descripcion" type="text" class="wms-input-sm" placeholder="Descripción" />
                  </td>
                  <td class="p-2">
                    <input
                      v-model.number="datosItem.cantidad"
                      type="number"
                      class="wms-input-sm text-center tabular-nums"
                      @input="recalcularPesoTotalEdicion"
                    />
                  </td>
                  <td class="p-2">
                    <input v-model="datosItem.medidas" type="text" class="wms-input-sm text-center" placeholder="50*40*30" />
                  </td>
                  <td class="p-2">
                    <div class="space-y-1">
                      <input
                        v-model.number="datosItem.peso_total"
                        type="number"
                        step="0.01"
                        class="wms-input-sm text-right tabular-nums"
                        placeholder="Total kg"
                        title="Peso total (kg)"
                      />
                      <input
                        v-model.number="datosItem.peso_unitario"
                        type="number"
                        step="0.01"
                        class="wms-input-sm text-right tabular-nums"
                        placeholder="Unit. kg"
                        title="Peso por caja (kg)"
                        @input="recalcularPesoTotalEdicion"
                      />
                    </div>
                  </td>
                  <td class="p-2">
                    <input v-model.number="datosItem.cbm" type="number" step="0.0001" class="wms-input-sm text-right tabular-nums" />
                  </td>
                  <td class="p-2">
                    <div class="flex items-center gap-1">
                      <input
                        type="file"
                        accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
                        @change="(e) => { datosItem.foto = e.target.files[0] || null }"
                        class="w-24 text-[11px] wms-text-secondary"
                      />
                      <button
                        v-if="item.foto_articulo_url && puedeEliminar"
                        type="button"
                        @click="eliminarFotoItem(item.id)"
                        class="p-1.5 rounded-lg bg-rose-50 text-rose-600 hover:bg-rose-100 dark:bg-rose-500/15 dark:text-rose-300 dark:hover:bg-rose-500/25 cursor-pointer"
                        title="Borrar foto"
                      >
                        <AppIcon name="trash" :size="13" />
                      </button>
                    </div>
                  </td>
                  <td class="p-2 text-right whitespace-nowrap">
                    <div class="inline-flex items-center gap-1">
                      <button
                        type="button"
                        :disabled="guardandoItem"
                        @click="guardarEdicionItem(item.id)"
                        class="p-1.5 rounded-lg bg-emerald-600 text-white hover:bg-emerald-500 cursor-pointer"
                        title="Guardar"
                      >
                        <AppIcon name="check" :size="14" />
                      </button>
                      <button
                        type="button"
                        @click="cancelarEdicionItem"
                        class="p-1.5 rounded-lg bg-[var(--wms-surface-3)] wms-text-secondary hover:opacity-80 cursor-pointer"
                        title="Cancelar"
                      >
                        <AppIcon name="x" :size="14" />
                      </button>
                      <button
                        v-if="puedeEliminar"
                        type="button"
                        @click="eliminarItem(item.id)"
                        class="p-1.5 rounded-lg bg-rose-50 text-rose-600 hover:bg-rose-100 dark:bg-rose-500/15 dark:text-rose-300 dark:hover:bg-rose-500/25 cursor-pointer"
                        title="Eliminar"
                      >
                        <AppIcon name="trash" :size="14" />
                      </button>
                    </div>
                  </td>
                </template>

                <template v-else>
                  <td class="px-3.5 py-2.5 min-w-[220px]">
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
                      @click="verImagen(item.foto_articulo_url, item.descripcion_traducida || 'Artículo')"
                      class="wms-btn-photo inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-bold whitespace-nowrap cursor-pointer transition active:scale-[0.98]"
                    >
                      <AppIcon name="photo" :size="13" />
                      <span>Ver foto</span>
                    </button>
                    <span v-else class="text-xs wms-text-subtle">—</span>
                  </td>
                  <td v-if="puedeEditar" class="px-3 py-2.5 text-right">
                    <AppButton variant="ghost" size="xs" icon="edit" @click="iniciarEdicionItem(item)">
                      Editar
                    </AppButton>
                  </td>
                </template>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- Items List: Mobile Compact List -->
        <div class="md:hidden wms-divide-y bg-[var(--wms-surface)]">
          <div
            v-for="item in factura.items"
            :key="`mob-${item.id}`"
            class="px-3.5 py-3 space-y-2"
          >
            <!-- Mobile Item Edit -->
            <div v-if="itemEditandoId === item.id && puedeEditar" class="space-y-3">
              <div>
                <label class="wms-label">Descripción</label>
                <input v-model="datosItem.descripcion" type="text" class="wms-input" />
              </div>
              <div class="grid grid-cols-2 gap-2.5">
                <div>
                  <label class="wms-label">Cantidad</label>
                  <input v-model.number="datosItem.cantidad" type="number" class="wms-input tabular-nums" @input="recalcularPesoTotalEdicion" />
                </div>
                <div>
                  <label class="wms-label">Medidas</label>
                  <input v-model="datosItem.medidas" type="text" class="wms-input" />
                </div>
                <div>
                  <label class="wms-label">Peso/u (kg)</label>
                  <input v-model.number="datosItem.peso_unitario" type="number" step="0.01" class="wms-input tabular-nums" @input="recalcularPesoTotalEdicion" />
                </div>
                <div>
                  <label class="wms-label">Peso Total</label>
                  <input v-model.number="datosItem.peso_total" type="number" step="0.01" class="wms-input tabular-nums" />
                </div>
                <div>
                  <label class="wms-label">CBM (m³)</label>
                  <input v-model.number="datosItem.cbm" type="number" step="0.0001" class="wms-input tabular-nums" />
                </div>
                <div>
                  <label class="wms-label">Foto artículo</label>
                  <input type="file" accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp" @change="(e) => { datosItem.foto = e.target.files[0] || null }" class="wms-input text-xs" />
                </div>
              </div>
              <div class="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[var(--wms-divider)]">
                <div class="flex gap-1.5">
                  <AppButton v-if="puedeEliminar" variant="danger-soft" size="xs" icon="trash" @click="eliminarItem(item.id)">
                    Eliminar
                  </AppButton>
                  <AppButton v-if="item.foto_articulo_url && puedeEliminar" variant="danger-soft" size="xs" @click="eliminarFotoItem(item.id)">
                    Borrar foto
                  </AppButton>
                </div>
                <div class="flex gap-1.5 ml-auto">
                  <AppButton variant="secondary" size="xs" @click="cancelarEdicionItem">Cancelar</AppButton>
                  <AppButton variant="success" size="xs" :loading="guardandoItem" @click="guardarEdicionItem(item.id)">Guardar</AppButton>
                </div>
              </div>
            </div>

            <!-- Mobile Item View -->
            <template v-else>
              <div class="flex items-start justify-between gap-2">
                <div class="min-w-0 flex-1">
                  <p class="text-sm font-bold wms-text leading-snug">
                    {{ item.descripcion_traducida || 'Sin descripción' }}
                  </p>
                  <p v-if="item.descripcion_original" class="text-xs wms-text-muted mt-0.5 truncate">
                    {{ item.descripcion_original }}
                  </p>
                </div>
                <span class="shrink-0 px-2 py-0.5 rounded-md bg-[var(--wms-surface-3)] text-[var(--wms-text)] border border-[var(--wms-border)] text-xs font-bold tabular-nums">
                  {{ item.cantidad }} cj
                </span>
              </div>

              <div class="flex flex-wrap items-center justify-between gap-2 pt-0.5 text-xs tabular-nums">
                <div class="flex flex-wrap items-center gap-x-2 gap-y-0.5 wms-text-muted">
                  <span>{{ item.medidas_caja || '—' }}</span>
                  <span>·</span>
                  <span class="font-bold text-[var(--wms-accent-text)]">
                    {{ item.peso_total ? `${item.peso_total} kg` : '—' }}
                  </span>
                  <span>·</span>
                  <span class="font-semibold wms-text-secondary">
                    {{ item.cbm_caja ? `${item.cbm_caja} m³` : '—' }}
                  </span>
                </div>

                <div v-if="(item.foto_articulo_url && puedeVerFotoItem) || puedeEditar" class="flex items-center gap-1.5 ml-auto">
                  <AppButton
                    v-if="item.foto_articulo_url && puedeVerFotoItem"
                    variant="photo"
                    size="xs"
                    icon="photo"
                    @click="verImagen(item.foto_articulo_url, item.descripcion_traducida || 'Artículo')"
                  >
                    Foto
                  </AppButton>
                  <AppButton
                    v-if="puedeEditar"
                    variant="ghost"
                    size="xs"
                    icon="edit"
                    @click="iniciarEdicionItem(item)"
                  >
                    Editar
                  </AppButton>
                </div>
              </div>
            </template>
          </div>
        </div>
        </template>
        <p v-else-if="!agregandoItem" class="p-4 text-xs wms-text-subtle italic bg-[var(--wms-surface)]">
          Esta factura no tiene artículos detallados.
        </p>
      </div>

      <p v-else class="text-xs wms-text-subtle italic">Esta factura no tiene artículos detallados.</p>
    </div>

    <AgregarADespachoModal
      v-if="puedeCargarDespacho"
      v-model="modalDespachoAbierto"
      :factura="factura"
      @cargada="emit('recargar')"
    />
  </article>
</template>
