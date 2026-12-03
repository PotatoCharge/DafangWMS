<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useDataStore } from '../../stores/data'
import { despachosService } from '../../services/despachosService'
import { useDebouncedValue } from '../../composables/useDebouncedValue'
import { useToast } from '../../composables/useToast'
import AppIcon from '../ui/AppIcon.vue'
import AppButton from '../ui/AppButton.vue'

const emit = defineEmits(['creado', 'cancelar'])

const dataStore = useDataStore()
const { choferes } = storeToRefs(dataStore)
const { toastSuccess, toastWarning, toastCatch } = useToast()

function hoyISO() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

const form = ref({
  chofer_id: '',
  fecha: hoyISO(),
  ruta: '',
})

const buscadorRef = ref(null)
const buscarFactura = ref('')
const buscarDebounced = useDebouncedValue(buscarFactura, 250)
const mostrarResultados = ref(false)
const resultados = ref([])
const buscando = ref(false)
const carrito = ref([])
const guardando = ref(false)
const despachoCreadoCodigo = ref('')
let seqBusqueda = 0

watch(buscarDebounced, async (val) => {
  const q = (val || '').trim()
  const seq = ++seqBusqueda
  if (!q) {
    resultados.value = []
    buscando.value = false
    return
  }
  buscando.value = true
  try {
    const items = await dataStore.buscarFacturasDisponibles(q, 20)
    if (seq === seqBusqueda) resultados.value = items
  } catch {
    if (seq === seqBusqueda) resultados.value = []
  } finally {
    if (seq === seqBusqueda) buscando.value = false
  }
})

function onPointerDownOutside(e) {
  if (buscadorRef.value && !buscadorRef.value.contains(e.target)) {
    mostrarResultados.value = false
  }
}

onMounted(() => document.addEventListener('pointerdown', onPointerDownOutside))
onBeforeUnmount(() => document.removeEventListener('pointerdown', onPointerDownOutside))

function disponible(fac) {
  return Math.max(0, (Number(fac.cantidad_recibida) || 0) - (Number(fac.cantidad_despachada) || 0))
}

function agregarACarrito(fac) {
  if (carrito.value.some((c) => c.id === fac.id)) {
    buscarFactura.value = ''
    resultados.value = []
    mostrarResultados.value = false
    return
  }
  const disp = disponible(fac)
  if (disp <= 0) {
    toastWarning('Esta factura no tiene inventario físico disponible.')
    return
  }
  carrito.value.push({
    id: fac.id,
    numero_factura: fac.numero_factura,
    contenedor: fac.contenedor,
    cliente: fac.cliente,
    codigo_cliente: fac.codigo_cliente,
    disponible: disp,
    a_enviar: disp,
  })
  buscarFactura.value = ''
  resultados.value = []
  mostrarResultados.value = false
}

async function crearViaje() {
  if (form.value.chofer_id === '' || form.value.chofer_id === null) {
    toastWarning('Selecciona el responsable o chofer del viaje.')
    return
  }

  guardando.value = true
  let codigo = despachoCreadoCodigo.value
  try {
    const esRetiro = Number(form.value.chofer_id) === 0
    if (!codigo) {
      const resCrear = await despachosService.crear({
        ruta: form.value.ruta.trim(),
        retiro_cliente: esRetiro,
        chofer_id: esRetiro ? null : Number(form.value.chofer_id),
        fecha: form.value.fecha,
      })
      codigo = resCrear.codigo_despacho
      despachoCreadoCodigo.value = codigo
    } else {
      await despachosService.actualizar(codigo, {
        ruta: form.value.ruta.trim(),
        retiro_cliente: esRetiro,
        chofer_id: esRetiro ? null : Number(form.value.chofer_id),
        fecha: form.value.fecha,
      })
    }

    if (carrito.value.length > 0) {
      await despachosService.cargarFacturas(
        codigo,
        carrito.value.map((f) => ({
          factura_id: f.id,
          numero_factura: f.numero_factura,
          contenedor_interno: f.contenedor,
          cajas_a_enviar: Number(f.a_enviar) || 1,
        })),
      )
    }

    despachoCreadoCodigo.value = ''
    toastSuccess(`Despacho ${codigo} creado`)
    dataStore.historialFecha = form.value.fecha
    dataStore.facturasLoaded = false
    emit('creado', codigo)
  } catch (err) {
    if (codigo) {
      toastCatch(
        err,
        `El borrador ${codigo} quedó creado, pero no se pudieron cargar las facturas. Ajusta y reintenta para continuar en el mismo viaje.`,
      )
    } else {
      toastCatch(err, 'No se pudo crear el despacho.')
    }
  } finally {
    guardando.value = false
  }
}
</script>

<template>
  <form @submit.prevent="crearViaje" class="max-w-3xl mx-auto space-y-5">
    <section class="wms-card p-5 sm:p-6 space-y-4">
      <div>
        <h3 class="text-base sm:text-lg font-extrabold wms-text">1. Configurar nuevo viaje (Borrador)</h3>
        <p class="text-xs sm:text-sm wms-text-muted mt-0.5">
          Elige responsable y fecha. Podrás seguir agregando o ajustando facturas en la siguiente pantalla.
        </p>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-3 gap-3.5">
        <div>
          <label class="wms-label">¿Quién retira? *</label>
          <select v-model="form.chofer_id" required class="wms-input font-semibold">
            <option value="" disabled>Seleccione chofer...</option>
            <option v-for="c in choferes" :key="c.id" :value="c.id">
              {{ c.nombre }}
            </option>
          </select>
        </div>

        <div>
          <label class="wms-label">Fecha de salida *</label>
          <input v-model="form.fecha" type="date" required class="wms-input" />
        </div>

        <div>
          <label class="wms-label">Ruta / Destino</label>
          <input v-model="form.ruta" type="text" class="wms-input" placeholder="Ej: Valencia / Caracas" />
        </div>
      </div>
    </section>

    <section class="wms-card p-5 sm:p-6 space-y-4">
      <div>
        <h3 class="text-base font-extrabold wms-text">2. Cargar facturas iniciales (Opcional)</h3>
        <p class="text-xs wms-text-muted mt-0.5">
          Busca facturas ya recibidas en almacén con cajas disponibles para incluirlas de una vez.
        </p>
      </div>

      <div ref="buscadorRef" class="relative">
        <AppIcon name="search" :size="17" class="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--wms-text-muted)] pointer-events-none" />
        <input
          v-model="buscarFactura"
          type="text"
          class="wms-input pl-10"
          placeholder="Buscar por N° de factura o cliente disponible..."
          @focus="mostrarResultados = true"
          @click="mostrarResultados = true"
          @input="mostrarResultados = true"
          @keydown.esc="mostrarResultados = false"
        />

        <div
          v-if="mostrarResultados && buscarFactura.trim() && (buscando || resultados.length > 0)"
          class="absolute z-30 left-0 right-0 mt-1.5 max-h-60 overflow-y-auto wms-popover wms-divide-y"
        >
          <div v-if="buscando" class="px-4 py-3 text-xs wms-text-muted">Buscando...</div>
          <button
            v-for="fac in resultados"
            :key="fac.id"
            type="button"
            @click="agregarACarrito(fac)"
            class="w-full text-left px-4 py-3 hover:bg-[var(--wms-accent-soft)] flex items-center justify-between gap-2 cursor-pointer text-xs sm:text-sm"
          >
            <div class="min-w-0">
              <p class="font-bold wms-text">
                #{{ fac.numero_factura }} · {{ fac.cliente }} ({{ fac.codigo_cliente }})
              </p>
              <p class="text-xs wms-text-muted">Contenedor: {{ fac.contenedor }}</p>
            </div>
            <span class="shrink-0 font-bold text-emerald-600 dark:text-emerald-400 tabular-nums">
              {{ disponible(fac) }} disp.
            </span>
          </button>
        </div>
      </div>

      <div v-if="carrito.length > 0" class="space-y-2">
        <div
          v-for="(item, idx) in carrito"
          :key="item.id"
          class="wms-subcard flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 p-3"
        >
          <div class="min-w-0">
            <p class="text-sm font-extrabold text-[var(--wms-accent-text)]">
              #{{ item.numero_factura }} · <span class="wms-text">{{ item.cliente }}</span>
            </p>
            <p class="text-xs wms-text-muted">Cont: {{ item.contenedor }} · Disp: <strong class="text-emerald-600 dark:text-emerald-400">{{ item.disponible }} cajas</strong></p>
          </div>

          <div class="flex items-center gap-2 shrink-0">
            <label class="text-xs font-semibold wms-text-muted">Enviar:</label>
            <input
              v-model.number="item.a_enviar"
              type="number"
              min="1"
              :max="item.disponible"
              class="wms-input-sm w-20 text-center font-bold tabular-nums"
            />
            <AppButton variant="danger-soft" size="xs" icon="trash" @click="carrito.splice(idx, 1)" />
          </div>
        </div>
      </div>
    </section>

    <div class="flex flex-col-reverse sm:flex-row justify-end gap-2.5">
      <AppButton variant="secondary" @click="emit('cancelar')">Cancelar</AppButton>
      <AppButton type="submit" variant="primary" size="lg" icon="truck" :loading="guardando">
        {{
          despachoCreadoCodigo
            ? `Reintentar carga en ${despachoCreadoCodigo}`
            : carrito.length > 0
              ? `Crear viaje (${carrito.length} factura/s)`
              : 'Crear borrador de viaje'
        }}
      </AppButton>
    </div>
  </form>
</template>
