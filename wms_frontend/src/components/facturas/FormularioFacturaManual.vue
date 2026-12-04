<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'
import { useDataStore } from '../../stores/data'
import { facturasService } from '../../services/facturasService'
import { extraerMensajeError, useToast } from '../../composables/useToast'
import AppIcon from '../ui/AppIcon.vue'
import AppButton from '../ui/AppButton.vue'

const props = defineProps({
  clienteFijo: { type: Object, default: null },
  contenedorFijo: { type: String, default: '' },
  mostrarCancelar: { type: Boolean, default: true },
})

const emit = defineEmits(['guardado', 'cancelar'])

const dataStore = useDataStore()
const { toastSuccess } = useToast()

const guardando = ref(false)
const error = ref('')
let nextItemUid = 1

function crearItem() {
  return {
    _uid: nextItemUid++,
    descripcion: '',
    cantidad: 1,
    medidas: '',
    cbm: null,
    peso_unitario: null,
    peso_total: null,
    foto: null,
  }
}

const form = ref({
  contenedor: props.contenedorFijo || '',
  numero_factura: '',
  monto_mercancia: null,
  cbm_total: null,
  foto_factura: null,
  codigo_cliente: '',
  nombre_cliente: '',
  telefono_cliente: '',
  items: [crearItem()],
})

watch(
  () => props.clienteFijo,
  (cliente) => {
    if (!cliente) return
    form.value.codigo_cliente = cliente.codigo || ''
    form.value.nombre_cliente = cliente.nombre || ''
    form.value.telefono_cliente = cliente.telefono || ''
  },
  { immediate: true },
)

watch(
  () => props.contenedorFijo,
  (num) => {
    if (num) form.value.contenedor = num
  },
  { immediate: true },
)

let timerCliente = null
let seqCliente = 0

watch(
  () => form.value.codigo_cliente,
  (codigo) => {
    if (props.clienteFijo) return
    const texto = String(codigo || '').trim()
    if (timerCliente) window.clearTimeout(timerCliente)
    if (texto.length < 2) return

    timerCliente = window.setTimeout(async () => {
      const seq = ++seqCliente
      try {
        const encontrados = await dataStore.buscarClientes(texto, 5)
        if (seq !== seqCliente) return
        const exacto = encontrados.find((c) => String(c.codigo) === texto)
        if (exacto) {
          form.value.nombre_cliente = exacto.nombre || ''
          form.value.telefono_cliente = exacto.telefono || ''
        }
      } catch {
        // Silencioso: el usuario puede completar manualmente
      }
    }, 320)
  },
)

onBeforeUnmount(() => {
  if (timerCliente) window.clearTimeout(timerCliente)
})

function recalcularPeso(item) {
  const cantidad = Number(item.cantidad) || 0
  const pu = Number(item.peso_unitario) || 0
  if (cantidad > 0 && pu > 0) {
    item.peso_total = Math.round(cantidad * pu * 100) / 100
  }
}

function agregarItem() {
  form.value.items.push(crearItem())
}

async function enviar() {
  error.value = ''
  guardando.value = true
  try {
    const formData = new FormData()
    const datos = {
      contenedor: form.value.contenedor,
      cliente: {
        codigo: form.value.codigo_cliente,
        nombre: form.value.nombre_cliente,
        telefono: form.value.telefono_cliente,
      },
      factura: {
        numero: form.value.numero_factura,
        monto: form.value.monto_mercancia,
        cbm: form.value.cbm_total,
      },
      items: form.value.items.map((i) => ({
        descripcion: i.descripcion,
        cantidad: i.cantidad,
        medidas: i.medidas,
        cbm: i.cbm,
        peso_unitario: i.peso_unitario,
        peso_total: i.peso_total,
      })),
    }

    formData.append('datos', JSON.stringify(datos))
    if (form.value.foto_factura) {
      formData.append('foto_factura', form.value.foto_factura)
    }
    form.value.items.forEach((item, idx) => {
      if (item.foto) {
        formData.append(`foto_item_${idx}`, item.foto)
      }
    })

    const res = await facturasService.crearManual(formData)
    dataStore.facturasLoaded = false
    dataStore.clientesLoaded = false
    dataStore.opcionesFacturas.loaded = false
    dataStore.opcionesContenedoresLoaded = false
    Object.values(dataStore.contenedores).forEach((g) => {
      g.loaded = false
    })
    toastSuccess(`Factura ${form.value.numero_factura} registrada`)
    emit('guardado', res)
  } catch (err) {
    error.value = extraerMensajeError(err, 'Error al guardar la factura.')
  } finally {
    guardando.value = false
  }
}
</script>

<template>
  <form @submit.prevent="enviar" class="space-y-6">
    <div
      v-if="error"
      class="flex items-start gap-2.5 p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 dark:bg-rose-500/12 dark:border-rose-500/40 dark:text-rose-200 text-sm"
    >
      <AppIcon name="alert" :size="18" class="shrink-0 mt-0.5 text-rose-600 dark:text-rose-400" />
      <span>{{ error }}</span>
    </div>

    <!-- Section 1 -->
    <section class="wms-card p-4 sm:p-6 space-y-4">
      <div class="flex items-center gap-2 border-b border-[var(--wms-divider)] pb-3">
        <span class="w-6 h-6 rounded-full bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] text-xs font-extrabold flex items-center justify-center">
          1
        </span>
        <h3 class="text-sm sm:text-base font-extrabold wms-text">Datos principales de la factura</h3>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-3 gap-3.5">
        <div>
          <label class="wms-label">N° Contenedor Interno *</label>
          <input v-model="form.contenedor" required class="wms-input" placeholder="Ej: LCL-105" />
        </div>
        <div>
          <label class="wms-label">Número de Factura *</label>
          <input v-model="form.numero_factura" required class="wms-input" placeholder="Ej: 9942" />
        </div>
        <div>
          <label class="wms-label">Foto de la Factura</label>
          <input
            type="file"
            accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
            @change="(e) => { form.foto_factura = e.target.files[0] || null }"
            class="wms-input text-xs file:mr-3 file:py-1 file:px-2.5 file:rounded-lg file:border file:border-[var(--wms-accent-border)] file:text-xs file:font-semibold file:bg-[var(--wms-accent-soft)] file:text-[var(--wms-accent-text)]"
          />
        </div>
      </div>

      <div v-if="!clienteFijo" class="grid grid-cols-1 sm:grid-cols-3 gap-3.5">
        <div>
          <label class="wms-label">Código del Cliente *</label>
          <input v-model="form.codigo_cliente" required class="wms-input font-bold text-[var(--wms-accent-text)]" placeholder="Ej: 63218" />
        </div>
        <div>
          <label class="wms-label">Nombre del Cliente *</label>
          <input v-model="form.nombre_cliente" required class="wms-input" placeholder="Nombre completo" />
        </div>
        <div>
          <label class="wms-label">Teléfono</label>
          <input v-model="form.telefono_cliente" class="wms-input" placeholder="Ej: 0412-1234567" />
        </div>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
        <div>
          <label class="wms-label">Deuda Total ($)</label>
          <input v-model.number="form.monto_mercancia" type="number" step="0.01" class="wms-input tabular-nums" placeholder="0.00" />
        </div>
        <div>
          <label class="wms-label">CBM Total (m³)</label>
          <input v-model.number="form.cbm_total" type="number" step="0.0001" class="wms-input tabular-nums" placeholder="0.000" />
        </div>
      </div>
    </section>

    <!-- Section 2 -->
    <section class="wms-card p-4 sm:p-6 space-y-4">
      <div class="flex items-center justify-between border-b border-[var(--wms-divider)] pb-3">
        <div class="flex items-center gap-2">
          <span class="w-6 h-6 rounded-full bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] text-xs font-extrabold flex items-center justify-center">
            2
          </span>
          <h3 class="text-sm sm:text-base font-extrabold wms-text">Artículos / Cajas</h3>
        </div>
        <span class="text-xs font-semibold text-[var(--wms-accent-text)]">{{ form.items.length }} caja(s)</span>
      </div>

      <div
        v-for="(item, index) in form.items"
        :key="item._uid"
        class="wms-subcard p-4 space-y-3"
      >
        <div class="flex items-center justify-between">
          <span class="text-xs font-extrabold uppercase tracking-wider text-[var(--wms-accent-text)]">
            Artículo #{{ index + 1 }}
          </span>
          <AppButton
            v-if="form.items.length > 1"
            variant="danger-soft"
            size="xs"
            icon="trash"
            @click="form.items.splice(index, 1)"
          >
            Quitar
          </AppButton>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-4 gap-3">
          <div class="sm:col-span-2">
            <label class="wms-label">Descripción *</label>
            <input v-model="item.descripcion" required class="wms-input" placeholder="Descripción de mercancía" />
          </div>
          <div>
            <label class="wms-label">Cant. Cajas *</label>
            <input
              v-model.number="item.cantidad"
              type="number"
              required
              min="1"
              class="wms-input tabular-nums"
              @input="recalcularPeso(item)"
            />
          </div>
          <div>
            <label class="wms-label">Medidas</label>
            <input v-model="item.medidas" class="wms-input" placeholder="50*40*30" />
          </div>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-4 gap-3">
          <div>
            <label class="wms-label">Peso / Caja (kg)</label>
            <input
              v-model.number="item.peso_unitario"
              type="number"
              step="0.01"
              class="wms-input tabular-nums"
              placeholder="14.2"
              @input="recalcularPeso(item)"
            />
          </div>
          <div>
            <label class="wms-label">Peso Total (kg)</label>
            <input
              v-model.number="item.peso_total"
              type="number"
              step="0.01"
              class="wms-input tabular-nums"
              placeholder="284"
            />
          </div>
          <div>
            <label class="wms-label">CBM (m³)</label>
            <input
              v-model.number="item.cbm"
              type="number"
              step="0.0001"
              class="wms-input tabular-nums"
              placeholder="0.12"
            />
          </div>
          <div>
            <label class="wms-label">Foto de la caja</label>
            <input
              type="file"
              accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
              @change="(e) => { item.foto = e.target.files[0] || null }"
              class="wms-input text-xs file:mr-2 file:py-1 file:px-2 file:rounded-lg file:border file:border-[var(--wms-accent-border)] file:text-xs file:font-semibold file:bg-[var(--wms-accent-soft)] file:text-[var(--wms-accent-text)]"
            />
          </div>
        </div>
      </div>

      <AppButton variant="secondary" block icon="plus" @click="agregarItem">
        Añadir otra caja / artículo
      </AppButton>
    </section>

    <!-- Actions -->
    <div class="flex flex-col-reverse sm:flex-row sm:items-center justify-end gap-3 pt-2">
      <AppButton v-if="mostrarCancelar" variant="secondary" @click="emit('cancelar')">
        Cancelar
      </AppButton>
      <AppButton type="submit" variant="primary" size="lg" icon="check" :loading="guardando">
        {{ guardando ? 'Guardando...' : 'Guardar factura manual' }}
      </AppButton>
    </div>
  </form>
</template>
