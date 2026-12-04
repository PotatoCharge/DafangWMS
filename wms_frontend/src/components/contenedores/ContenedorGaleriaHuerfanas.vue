<script setup>
import { ref, watch } from 'vue'
import { contenedoresService } from '../../services/contenedoresService'
import { facturasService } from '../../services/facturasService'
import { useDataStore } from '../../stores/data'
import { useUiStore } from '../../stores/ui'
import { useToast } from '../../composables/useToast'
import { useConfirm } from '../../composables/useConfirm'
import { useMediaUrl } from '../../composables/useMediaUrl'
import BaseModal from '../ui/BaseModal.vue'
import AppButton from '../ui/AppButton.vue'
import EmptyState from '../ui/EmptyState.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  numeroContenedor: { type: String, default: '' },
  facturas: { type: Array, default: () => [] },
  puedeEditar: { type: Boolean, default: false },
  puedeEliminar: { type: Boolean, default: false },
})

const emit = defineEmits(['update:modelValue', 'recargar'])

const dataStore = useDataStore()
const ui = useUiStore()
const { toastSuccess, toastWarning, toastCatch } = useToast()
const { confirmarEliminar } = useConfirm()
const { obtenerUrlMedia } = useMediaUrl()

const cargando = ref(false)
const listaHuerfanas = ref([])
const seleccionFactura = ref({})

async function cargarHuerfanas() {
  if (!props.numeroContenedor) return
  cargando.value = true
  seleccionFactura.value = {}
  try {
    listaHuerfanas.value = await contenedoresService.listarFotosHuerfanas(props.numeroContenedor)
  } catch (err) {
    listaHuerfanas.value = []
    toastCatch(err, 'No se pudo cargar la galería de fotos huérfanas.')
  } finally {
    cargando.value = false
  }
}

watch(
  () => props.modelValue,
  (abierto) => {
    if (abierto) cargarHuerfanas()
  },
)

async function asignar(huerfanaId) {
  const facturaId = seleccionFactura.value[huerfanaId]
  if (!facturaId) {
    toastWarning('Selecciona primero la factura destino.')
    return
  }
  try {
    const res = await facturasService.asignarHuerfana(facturaId, huerfanaId)
    dataStore.invalidarFactura(facturaId)
    dataStore.facturasLoaded = false
    delete seleccionFactura.value[huerfanaId]
    if (res?.foto_anterior_devuelta_a_huerfanas) {
      await cargarHuerfanas()
      toastSuccess('Foto comprobante intercambiada; la foto anterior volvió a huérfanas')
    } else {
      listaHuerfanas.value = listaHuerfanas.value.filter((h) => h.id !== huerfanaId)
      toastSuccess('Foto comprobante asignada a la factura')
    }
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo asignar la foto comprobante.')
  }
}

async function descartar(huerfanaId) {
  const ok = await confirmarEliminar({
    titulo: 'Descartar foto huérfana',
    mensaje: '¿Seguro que deseas eliminar permanentemente esta foto?',
    confirmarTexto: 'Descartar foto',
  })
  if (!ok) return
  try {
    await facturasService.eliminarHuerfana(huerfanaId)
    delete seleccionFactura.value[huerfanaId]
    listaHuerfanas.value = listaHuerfanas.value.filter((h) => h.id !== huerfanaId)
    toastSuccess('Foto eliminada')
    emit('recargar')
  } catch (err) {
    toastCatch(err, 'No se pudo eliminar la foto.')
  }
}
</script>

<template>
  <BaseModal
    :model-value="modelValue"
    :title="`Fotos huérfanas · Contenedor ${numeroContenedor}`"
    :subtitle="puedeEditar ? 'Toca cualquier foto para ampliarla con zoom y asígnala a su factura correspondiente' : 'Toca cualquier foto para ampliarla con zoom'"
    size="full"
    @update:model-value="(val) => emit('update:modelValue', val)"
  >
    <div v-if="cargando" class="py-12 text-center text-sm wms-text-muted">
      Cargando galería de fotos huérfanas...
    </div>

    <EmptyState
      v-else-if="listaHuerfanas.length === 0"
      icon="check-circle"
      title="No hay fotos huérfanas pendientes"
      description="Todas las fotos comprobantes de este contenedor ya han sido asignadas."
      compact
    />

    <div v-else class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
      <div
        v-for="h in listaHuerfanas"
        :key="`${h.id}-${h.ruta_foto}`"
        class="wms-subcard p-3.5 flex flex-col gap-3"
      >
        <img
          :src="obtenerUrlMedia(h.ruta_foto)"
          alt="Comprobante huérfano"
          class="w-full h-48 object-contain bg-[var(--wms-surface)] rounded-xl border border-[var(--wms-border)] cursor-zoom-in"
          @click="ui.abrirVisor(obtenerUrlMedia(h.ruta_foto), `OCR: ${h.numero_ocr || 'Sin lectura'}`)"
        />
        <div class="flex items-center justify-between text-xs wms-text-muted">
          <span>OCR: <strong class="text-[var(--wms-accent-text)]">{{ h.numero_ocr || '—' }}</strong></span>
          <span>Fila Excel: <strong class="wms-text">{{ h.fila_excel }}</strong></span>
        </div>

        <select v-if="puedeEditar" v-model="seleccionFactura[h.id]" class="wms-input-sm">
          <option :value="undefined">-- Seleccionar factura --</option>
          <option v-for="fac in facturas" :key="fac.id" :value="fac.id">
            #{{ fac.numero_factura }} · {{ fac.cliente }} ({{ fac.codigo_cliente }})
          </option>
        </select>

        <div v-if="puedeEditar || puedeEliminar" class="flex items-center gap-2 mt-auto">
          <AppButton v-if="puedeEditar" variant="success" size="sm" class="flex-1" icon="check" @click="asignar(h.id)">
            Asignar
          </AppButton>
          <AppButton
            v-if="puedeEliminar"
            variant="danger-soft"
            size="sm"
            icon="trash"
            @click="descartar(h.id)"
            title="Descartar foto"
          />
        </div>
      </div>
    </div>
  </BaseModal>
</template>
