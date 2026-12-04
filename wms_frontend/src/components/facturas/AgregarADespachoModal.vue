<script setup>
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { despachosService } from '../../services/despachosService'
import { facturasService } from '../../services/facturasService'
import { useAuthStore } from '../../stores/auth'
import { useDataStore } from '../../stores/data'
import { useToast } from '../../composables/useToast'
import BaseModal from '../ui/BaseModal.vue'
import AppButton from '../ui/AppButton.vue'
import AppIcon from '../ui/AppIcon.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import EmptyState from '../ui/EmptyState.vue'

const props = defineProps({
  modelValue: {
    type: Boolean,
    default: false,
  },
  factura: {
    type: Object,
    default: null,
  },
})

const emit = defineEmits(['update:modelValue', 'cargada'])

const router = useRouter()
const auth = useAuthStore()
const dataStore = useDataStore()
const { toastSuccess, toastWarning, toastCatch } = useToast()

const cargando = ref(false)
const guardando = ref(false)
const recibiendoFactura = ref(false)
const busquedaCamion = ref('')
const camiones = ref([])
const facturaFresca = ref(null)
const seleccion = ref({})

const facturaActual = computed(() => facturaFresca.value || props.factura || {})

const esEnTransito = computed(
  () =>
    facturaActual.value?.estado_llegada === 'En Tránsito' ||
    facturaActual.value?.estado_contenedor === 'En Tránsito',
)

const recibidaActual = computed(() => Number(facturaActual.value?.cantidad_recibida) || 0)
const esperadaActual = computed(() => Number(facturaActual.value?.cantidad_esperada) || 0)
const despachadaActual = computed(() => Number(facturaActual.value?.cantidad_despachada) || 0)
const stockDisponible = computed(() => Math.max(0, recibidaActual.value - despachadaActual.value))

const puedeRecibirAhora = computed(
  () =>
    !esEnTransito.value &&
    stockDisponible.value === 0 &&
    esperadaActual.value > 0 &&
    recibidaActual.value < esperadaActual.value &&
    (auth.tienePermiso('editar') || auth.tienePermiso('crear')),
)

const camionesFiltrados = computed(() => {
  const q = busquedaCamion.value.trim().toLowerCase()
  if (!q) return camiones.value
  return camiones.value.filter((c) => {
    const campos = [c.codigo_despacho, c.ruta, c.responsable, c.fecha]
    return campos.some((v) => String(v || '').toLowerCase().includes(q))
  })
})

const camionesSeleccionados = computed(() => {
  const lista = []
  for (const c of camiones.value) {
    const sel = seleccion.value[c.codigo_despacho]
    if (sel?.marcado) {
      lista.push({
        camion: c,
        codigo: c.codigo_despacho,
        cajas: Number(sel.cajas) || 0,
      })
    }
  }
  return lista
})

const totalAsignado = computed(() =>
  camionesSeleccionados.value.reduce((acc, s) => acc + (Number.isFinite(s.cajas) ? s.cajas : 0), 0),
)

const restantesPorAsignar = computed(() => stockDisponible.value - totalAsignado.value)

const cantidadesValidas = computed(() => {
  if (esEnTransito.value || stockDisponible.value <= 0) return false
  if (camionesSeleccionados.value.length === 0) return false
  if (totalAsignado.value <= 0 || totalAsignado.value > stockDisponible.value) return false
  return camionesSeleccionados.value.every((s) => Number.isInteger(s.cajas) && s.cajas >= 1)
})

function cajasYaEnCamion(camion) {
  const id = facturaActual.value?.id
  if (!id || !camion?.cajas_por_factura) return 0
  return Number(camion.cajas_por_factura[id] ?? camion.cajas_por_factura[String(id)] ?? 0) || 0
}

function otrosAsignados(codigoExcluido) {
  let suma = 0
  for (const c of camiones.value) {
    if (c.codigo_despacho === codigoExcluido) continue
    const sel = seleccion.value[c.codigo_despacho]
    if (sel?.marcado) {
      suma += Math.max(0, Number(sel.cajas) || 0)
    }
  }
  return suma
}

function toggleCamion(camion) {
  if (esEnTransito.value || stockDisponible.value <= 0 || guardando.value) return
  const codigo = camion.codigo_despacho
  const actual = seleccion.value[codigo]
  if (actual?.marcado) {
    seleccion.value[codigo] = { marcado: false, cajas: 0 }
    return
  }
  const restante = Math.max(0, stockDisponible.value - otrosAsignados(codigo))
  seleccion.value[codigo] = { marcado: true, cajas: restante > 0 ? restante : 1 }
}

function asignarRestante(codigo) {
  const entry = seleccion.value[codigo]
  if (!entry) return
  const disponibleParaEste = Math.max(1, stockDisponible.value - otrosAsignados(codigo))
  entry.marcado = true
  entry.cajas = disponibleParaEste
}

async function cargarDatos() {
  if (!props.factura?.id) return
  cargando.value = true
  busquedaCamion.value = ''
  try {
    const [histResult, facResult] = await Promise.allSettled([
      despachosService.listarHistorial({ estado: 'En Carga' }),
      facturasService.obtenerDetalle(props.factura.id),
    ])

    if (facResult.status === 'fulfilled' && facResult.value) {
      facturaFresca.value = facResult.value
    } else {
      facturaFresca.value = props.factura
    }

    if (histResult.status === 'fulfilled') {
      const payload = histResult.value
      const listaRaw = Array.isArray(payload) ? payload : payload?.items || []
      camiones.value = listaRaw.filter((d) => (d.estado || 'En Carga') === 'En Carga')
    } else {
      camiones.value = []
      toastCatch(histResult.reason, 'No se pudieron cargar los despachos activos.')
    }

    const nuevoSeleccion = {}
    for (const c of camiones.value) {
      nuevoSeleccion[c.codigo_despacho] = { marcado: false, cajas: 0 }
    }
    seleccion.value = nuevoSeleccion

    if (camiones.value.length === 1 && !esEnTransito.value && stockDisponible.value > 0) {
      const unico = camiones.value[0]
      seleccion.value[unico.codigo_despacho] = { marcado: true, cajas: stockDisponible.value }
    }
  } finally {
    cargando.value = false
  }
}

watch(
  () => props.modelValue,
  (abierto) => {
    if (abierto) {
      cargarDatos()
    } else {
      facturaFresca.value = null
    }
  },
)

function cerrar() {
  if (guardando.value) return
  emit('update:modelValue', false)
}

function irADespachos() {
  emit('update:modelValue', false)
  router.push('/despachos')
}

async function recibirFacturaPrimero() {
  if (!facturaActual.value?.id || recibiendoFactura.value) return
  recibiendoFactura.value = true
  try {
    await facturasService.recepcionMasiva([facturaActual.value.id])
    dataStore.invalidarFactura(facturaActual.value.id)
    dataStore.facturasLoaded = false
    toastSuccess(`Factura #${facturaActual.value.numero_factura} marcada como recibida`)
    emit('cargada')
    await cargarDatos()
  } catch (err) {
    toastCatch(err, 'No se pudo marcar la factura como recibida.')
  } finally {
    recibiendoFactura.value = false
  }
}

async function confirmarCarga() {
  if (camionesSeleccionados.value.length === 0) {
    toastWarning('Selecciona al menos un despacho activo.')
    return
  }
  if (!camionesSeleccionados.value.every((s) => Number.isInteger(s.cajas) && s.cajas >= 1)) {
    toastWarning('Ingresa una cantidad entera mayor o igual a 1 caja por cada camión marcado.')
    return
  }
  if (totalAsignado.value > stockDisponible.value) {
    toastWarning(`La suma de cajas (${totalAsignado.value}) supera las disponibles (${stockDisponible.value}).`)
    return
  }

  guardando.value = true
  const exitosos = []
  try {
    for (const item of camionesSeleccionados.value) {
      await despachosService.cargarFacturas(item.codigo, [
        {
          factura_id: facturaActual.value.id,
          numero_factura: facturaActual.value.numero_factura,
          contenedor_interno: facturaActual.value.contenedor || 'S/N',
          cajas_a_enviar: item.cajas,
        },
      ])
      exitosos.push(item)
    }

    dataStore.invalidarFactura(facturaActual.value.id)
    dataStore.facturasLoaded = false
    dataStore.historialLoaded = false
    emit('cargada')

    if (exitosos.length === 1) {
      const [unico] = exitosos
      toastSuccess(`${unico.cajas} caja(s) cargadas en ${unico.codigo}`)
    } else {
      toastSuccess(
        `${totalAsignado.value} caja(s) distribuidas en ${exitosos.length} camiones (${exitosos.map((e) => e.codigo).join(', ')})`,
      )
    }
    emit('update:modelValue', false)
  } catch (err) {
    if (exitosos.length > 0) {
      dataStore.invalidarFactura(facturaActual.value.id)
      dataStore.facturasLoaded = false
      dataStore.historialLoaded = false
      emit('cargada')
      toastWarning(
        `Se cargaron ${exitosos.length} camión(es) (${exitosos.map((e) => e.codigo).join(', ')}), pero falló el siguiente.`,
      )
      await cargarDatos()
    }
    toastCatch(err, 'No se pudo cargar la factura en el despacho.')
  } finally {
    guardando.value = false
  }
}
</script>

<template>
  <BaseModal
    :model-value="modelValue"
    title="Agregar factura a despacho activo"
    :subtitle="`Factura #${facturaActual.numero_factura || '—'} · ${facturaActual.cliente || ''} (${facturaActual.codigo_cliente || 'N/A'})`"
    size="lg"
    :persistent="guardando"
    @update:model-value="(val) => { if (!val) cerrar() }"
  >
    <div class="space-y-4">
      <!-- Invoice Stock Summary -->
      <div class="wms-subcard p-3.5 grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
        <div>
          <p class="font-bold uppercase tracking-wide wms-text-muted">Contenedor</p>
          <p class="mt-0.5 font-extrabold wms-text flex items-center gap-1">
            <AppIcon name="ship" :size="13" class="text-[var(--wms-accent-text)]" />
            <span>{{ facturaActual.contenedor || 'S/N' }}</span>
          </p>
        </div>
        <div>
          <p class="font-bold uppercase tracking-wide wms-text-muted">Recibidas</p>
          <p class="mt-0.5 text-sm font-extrabold wms-text tabular-nums">
            {{ recibidaActual }}
            <span class="text-xs font-medium wms-text-subtle">/ {{ esperadaActual }}</span>
          </p>
        </div>
        <div>
          <p class="font-bold uppercase tracking-wide wms-text-muted">Ya Despachadas</p>
          <p class="mt-0.5 text-sm font-extrabold text-amber-700 dark:text-amber-300 tabular-nums">
            {{ despachadaActual }}
          </p>
        </div>
        <div>
          <p class="font-bold uppercase tracking-wide wms-text-muted">Disponibles</p>
          <p
            :class="[
              'mt-0.5 text-sm font-extrabold tabular-nums',
              stockDisponible > 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-rose-600 dark:text-rose-400',
            ]"
          >
            {{ stockDisponible }} cj
          </p>
        </div>
      </div>

      <div v-if="cargando" class="py-10 text-center text-sm wms-text-muted">
        Buscando camiones en carga activos...
      </div>

      <template v-else>
        <!-- Warnings for unavailable stock -->
        <div
          v-if="esEnTransito"
          class="flex items-start gap-2.5 p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 dark:bg-amber-500/12 dark:border-amber-500/35 dark:text-amber-200 text-xs sm:text-sm"
        >
          <AppIcon name="alert" :size="18" class="shrink-0 mt-0.5 text-amber-600 dark:text-amber-400" />
          <p>
            El contenedor <strong>{{ facturaActual.contenedor || 'S/N' }}</strong> figura <strong>En Tránsito</strong>.
            Márcalo como Recibido en Contenedores antes de despachar esta factura.
          </p>
        </div>

        <div
          v-else-if="puedeRecibirAhora"
          class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 dark:bg-amber-500/12 dark:border-amber-500/35 dark:text-amber-200 text-xs sm:text-sm"
        >
          <div class="flex items-start gap-2.5">
            <AppIcon name="alert" :size="18" class="shrink-0 mt-0.5 text-amber-600 dark:text-amber-400" />
            <p>
              Esta factura tiene <strong>0 cajas disponibles</strong> para cargar (recibidas: {{ recibidaActual }} / {{ esperadaActual }}).
              Puedes confirmarla como recibida para cargarla de inmediato.
            </p>
          </div>
          <AppButton
            variant="warning"
            size="sm"
            icon="check"
            class="shrink-0"
            :loading="recibiendoFactura"
            @click="recibirFacturaPrimero"
          >
            Marcar recibida
          </AppButton>
        </div>

        <div
          v-else-if="stockDisponible === 0"
          class="flex items-start gap-2.5 p-3.5 rounded-xl bg-sky-50 border border-sky-200 text-sky-900 dark:bg-sky-500/12 dark:border-sky-500/35 dark:text-sky-200 text-xs sm:text-sm"
        >
          <AppIcon name="info" :size="18" class="shrink-0 mt-0.5 text-sky-600 dark:text-sky-400" />
          <p>
            Todas las cajas recibidas de esta factura ({{ recibidaActual }}) ya se encuentran asignadas a despachos.
          </p>
        </div>

        <!-- No active trucks -->
        <EmptyState
          v-if="camiones.length === 0"
          icon="truck"
          title="No hay camiones en carga activos"
          description="Crea o reabre un despacho en estado En Carga para poder asignarle facturas."
          compact
        >
          <AppButton variant="primary" size="sm" icon="truck" @click="irADespachos">
            Ir a Despachos
          </AppButton>
        </EmptyState>

        <!-- Truck selector (single or multiple active trucks) -->
        <div v-else class="space-y-3">
          <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <p class="text-xs font-bold uppercase tracking-wider wms-text-muted">
              {{
                camiones.length === 1
                  ? '1 despacho activo En Carga'
                  : `${camiones.length} camiones En Carga · puedes marcar uno o varios para dividir las cajas`
              }}
            </p>
            <input
              v-if="camiones.length > 4"
              v-model="busquedaCamion"
              type="text"
              class="wms-input-sm sm:w-56"
              placeholder="Filtrar por código, ruta o chofer..."
            />
          </div>

          <div class="space-y-2.5 max-h-[42vh] overflow-y-auto pr-0.5">
            <div
              v-for="cam in camionesFiltrados"
              :key="cam.codigo_despacho"
              :class="[
                'rounded-2xl border p-3.5 transition',
                seleccion[cam.codigo_despacho]?.marcado
                  ? 'bg-[var(--wms-accent-soft)]/50 border-[var(--wms-accent-border)] shadow-2xs'
                  : 'bg-[var(--wms-surface)] border-[var(--wms-border-strong)] hover:bg-[var(--wms-surface-2)]',
                esEnTransito || stockDisponible <= 0 ? 'opacity-70' : '',
              ]"
            >
              <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <button
                  type="button"
                  :disabled="esEnTransito || stockDisponible <= 0 || guardando"
                  @click="toggleCamion(cam)"
                  class="flex items-start gap-3 text-left min-w-0 flex-1 cursor-pointer disabled:cursor-not-allowed"
                >
                  <span
                    :class="[
                      'mt-0.5 w-5 h-5 rounded-md border flex items-center justify-center shrink-0 transition',
                      seleccion[cam.codigo_despacho]?.marcado
                        ? 'bg-[var(--wms-accent)] border-[var(--wms-accent)] text-[var(--wms-accent-fg)]'
                        : 'bg-[var(--wms-surface)] border-[var(--wms-border-strong)] text-transparent',
                    ]"
                  >
                    <AppIcon name="check" :size="13" />
                  </span>

                  <div class="min-w-0 flex-1 space-y-1">
                    <div class="flex flex-wrap items-center gap-2">
                      <span class="font-extrabold text-sm text-[var(--wms-accent-text)] tabular-nums">
                        {{ cam.codigo_despacho }}
                      </span>
                      <StatusBadge :status="cam.estado || 'En Carga'" size="xs" />
                      <span
                        v-if="cajasYaEnCamion(cam) > 0"
                        class="px-2 py-0.5 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-700 dark:bg-emerald-500/15 dark:border-emerald-500/35 dark:text-emerald-300 text-[11px] font-bold tabular-nums"
                      >
                        Ya tiene {{ cajasYaEnCamion(cam) }} cj de esta factura
                      </span>
                    </div>

                    <div class="flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-xs wms-text-secondary">
                      <span class="font-semibold wms-text">{{ cam.ruta || 'Sin ruta' }}</span>
                      <span>·</span>
                      <span>{{ cam.responsable || 'Sin asignar' }}</span>
                      <span>·</span>
                      <span class="wms-text-muted tabular-nums">{{ cam.fecha }} {{ cam.hora ? `· ${cam.hora}` : '' }}</span>
                      <span>·</span>
                      <span class="font-bold wms-text tabular-nums">{{ cam.total_cajas || 0 }} cj en camión</span>
                    </div>
                  </div>
                </button>

                <!-- Boxes input when selected -->
                <div
                  v-if="seleccion[cam.codigo_despacho]?.marcado"
                  class="flex items-center gap-2 pl-8 sm:pl-0 shrink-0"
                  @click.stop
                >
                  <label class="text-xs font-bold wms-text-muted whitespace-nowrap">Cajas:</label>
                  <input
                    v-model.number="seleccion[cam.codigo_despacho].cajas"
                    type="number"
                    min="1"
                    :max="stockDisponible"
                    class="wms-input-sm w-20 text-center font-extrabold tabular-nums"
                  />
                  <AppButton
                    v-if="restantesPorAsignar > 0"
                    variant="secondary"
                    size="xs"
                    @click="asignarRestante(cam.codigo_despacho)"
                  >
                    Restante
                  </AppButton>
                </div>
              </div>
            </div>
          </div>

          <!-- Distribution Summary -->
          <div
            v-if="stockDisponible > 0 && !esEnTransito"
            class="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 rounded-xl bg-[var(--wms-surface-2)] border border-[var(--wms-border)] text-xs tabular-nums"
          >
            <div class="flex flex-wrap items-center gap-3">
              <span class="wms-text-muted">
                Disponibles: <strong class="wms-text">{{ stockDisponible }}</strong>
              </span>
              <span class="wms-text-muted">
                Asignadas:
                <strong
                  :class="
                    totalAsignado > stockDisponible
                      ? 'text-rose-600 dark:text-rose-400'
                      : 'text-emerald-600 dark:text-emerald-400'
                  "
                >
                  {{ totalAsignado }}
                </strong>
              </span>
              <span class="wms-text-muted">
                Restantes:
                <strong
                  :class="
                    restantesPorAsignar < 0
                      ? 'text-rose-600 dark:text-rose-400'
                      : 'wms-text'
                  "
                >
                  {{ restantesPorAsignar }}
                </strong>
              </span>
            </div>
            <span v-if="totalAsignado > stockDisponible" class="font-bold text-rose-600 dark:text-rose-400">
              Excede el stock disponible
            </span>
          </div>
        </div>
      </template>
    </div>

    <template #footer>
      <AppButton variant="secondary" :disabled="guardando" @click="cerrar">
        Cancelar
      </AppButton>
      <AppButton
        v-if="camiones.length > 0 && stockDisponible > 0 && !esEnTransito"
        variant="success"
        icon="truck"
        :loading="guardando"
        :disabled="!cantidadesValidas"
        @click="confirmarCarga"
      >
        {{
          camionesSeleccionados.length > 1
            ? `Cargar en ${camionesSeleccionados.length} camiones (${totalAsignado} cj)`
            : 'Cargar en despacho'
        }}
      </AppButton>
    </template>
  </BaseModal>
</template>
