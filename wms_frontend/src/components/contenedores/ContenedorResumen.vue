<script setup>
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '../../stores/auth'
import { agruparFacturasPorCliente } from '../../utils/facturas'
import AppIcon from '../ui/AppIcon.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import EmptyState from '../ui/EmptyState.vue'
import TarjetaFactura from '../facturas/TarjetaFactura.vue'

const props = defineProps({
  contenedorDetalle: { type: Object, required: true },
  filtroTexto: { type: String, default: '' },
})

const emit = defineEmits(['recargar'])

const router = useRouter()
const auth = useAuthStore()

const facturasExpandidas = ref([])

const puedeEditar = computed(() => auth.tienePermiso('editar'))
const puedeEliminar = computed(() => auth.tienePermiso('eliminar'))
const puedeVerClientes = computed(() => auth.tienePermiso('mod_clientes'))

watch(
  () => props.contenedorDetalle?.contenedor?.id,
  () => {
    facturasExpandidas.value = []
  },
)

const gruposClientesContenedor = computed(() =>
  agruparFacturasPorCliente(props.contenedorDetalle?.facturas || [], {
    filtroTexto: props.filtroTexto,
  }),
)

function toggleFactura(id) {
  if (facturasExpandidas.value.includes(id)) {
    facturasExpandidas.value = facturasExpandidas.value.filter((x) => x !== id)
  } else {
    facturasExpandidas.value = [...facturasExpandidas.value, id]
  }
}

function irACliente(codigo) {
  if (!puedeVerClientes.value || !codigo) return
  router.push(`/clientes/${encodeURIComponent(codigo)}`)
}
</script>

<template>
  <EmptyState
    v-if="gruposClientesContenedor.length === 0"
    icon="facturas"
    title="Sin facturas que mostrar"
    description="No se encontraron facturas en este contenedor con el filtro actual."
    compact
  />

  <div v-else class="space-y-5">
    <section
      v-for="grupo in gruposClientesContenedor"
      :key="grupo.clave"
      class="wms-card overflow-hidden border-t-4 border-t-[var(--wms-accent)]"
    >
      <div class="px-4 sm:px-6 py-3.5 wms-invoice-header flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <button
            v-if="puedeVerClientes && grupo.codigo_cliente"
            type="button"
            @click="irACliente(grupo.codigo_cliente)"
            class="text-base font-extrabold wms-text hover:text-[var(--wms-accent-text)] cursor-pointer text-left"
          >
            {{ grupo.cliente }}
          </button>
          <span v-else class="text-base font-extrabold wms-text">
            {{ grupo.cliente }}
          </span>
          <span
            v-if="grupo.codigo_cliente"
            class="px-2.5 py-0.5 rounded-full wms-pill-accent text-xs font-bold"
          >
            Cód: {{ grupo.codigo_cliente }}
          </span>
        </div>

        <div class="flex flex-wrap items-center gap-2 text-xs font-bold tabular-nums">
          <span class="px-2.5 py-1 rounded-lg bg-[var(--wms-surface)] border border-[var(--wms-border)] wms-text-secondary">
            {{ grupo.totalFacturas }} fact.
          </span>
          <span class="px-2.5 py-1 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-700 dark:bg-emerald-500/12 dark:border-emerald-500/35 dark:text-emerald-300">
            {{ grupo.totalRecibidas }} / {{ grupo.totalEsperadas }} cj
          </span>
          <span class="px-2.5 py-1 rounded-lg bg-[var(--wms-surface)] border border-[var(--wms-border)] wms-text-secondary">
            {{ grupo.totalCbm.toFixed(3) }} m³
          </span>
          <span class="px-2.5 py-1 rounded-lg bg-amber-50 border border-amber-200 text-amber-800 dark:bg-amber-500/12 dark:border-amber-500/35 dark:text-amber-300">
            {{ grupo.totalPeso.toFixed(2) }} kg
          </span>
        </div>
      </div>

      <!-- Vista tabla desktop -->
      <div class="hidden md:block">
        <table class="min-w-full wms-divide-y text-sm">
          <thead class="wms-thead">
            <tr>
              <th class="px-5 py-2.5 text-left">N° Factura</th>
              <th class="px-5 py-2.5 text-center">Cajas (Rec / Esp)</th>
              <th class="px-5 py-2.5 text-right">CBM</th>
              <th class="px-5 py-2.5 text-right">Estado</th>
            </tr>
          </thead>
          <tbody class="wms-divide-y">
            <template v-for="fac in grupo.facturas" :key="fac.id">
              <tr class="wms-row-hover cursor-pointer" @click="toggleFactura(fac.id)">
                <td class="px-5 py-3 font-extrabold text-[var(--wms-accent-text)]">
                  <span class="inline-flex items-center gap-1.5">
                    <AppIcon
                      :name="facturasExpandidas.includes(fac.id) ? 'chevron-down' : 'chevron-right'"
                      :size="15"
                    />
                    #{{ fac.numero_factura }}
                  </span>
                </td>
                <td class="px-5 py-3 text-center tabular-nums">
                  <strong
                    :class="
                      (fac.cantidad_recibida || 0) < (fac.cantidad_esperada || 0)
                        ? 'text-rose-600 dark:text-rose-400'
                        : 'text-emerald-600 dark:text-emerald-400'
                    "
                  >
                    {{ fac.cantidad_recibida || 0 }}
                  </strong>
                  <span class="wms-text-muted"> / {{ fac.cantidad_esperada || 0 }}</span>
                </td>
                <td class="px-5 py-3 text-right font-semibold wms-text-secondary tabular-nums">
                  {{ fac.cbm_total || 0 }} m³
                </td>
                <td class="px-5 py-3 text-right">
                  <StatusBadge :status="fac.estado_llegada" size="xs" />
                </td>
              </tr>
              <tr v-if="facturasExpandidas.includes(fac.id)">
                <td colspan="4" class="p-4 bg-[var(--wms-bg)] border-l-4 border-l-[var(--wms-accent)]">
                  <TarjetaFactura
                    :factura="fac"
                    :puede-editar="puedeEditar"
                    :puede-eliminar="puedeEliminar"
                    @recargar="emit('recargar')"
                  />
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>

      <!-- Vista móvil tarjetas -->
      <div class="md:hidden wms-divide-y">
        <div v-for="fac in grupo.facturas" :key="`mob-${fac.id}`">
          <button
            type="button"
            @click="toggleFactura(fac.id)"
            class="w-full text-left p-4 flex items-center justify-between gap-3 hover:bg-[var(--wms-surface-2)] cursor-pointer"
          >
            <div class="space-y-1 min-w-0">
              <div class="flex items-center gap-2">
                <span class="font-extrabold text-[var(--wms-accent-text)]">#{{ fac.numero_factura }}</span>
                <StatusBadge :status="fac.estado_llegada" size="xs" />
              </div>
              <p class="text-xs wms-text-muted tabular-nums">
                Rec: {{ fac.cantidad_recibida || 0 }}/{{ fac.cantidad_esperada || 0 }} cj ·
                <span class="font-semibold wms-text-secondary">{{ fac.cbm_total || 0 }} m³</span>
              </p>
            </div>
            <AppIcon
              :name="facturasExpandidas.includes(fac.id) ? 'chevron-up' : 'chevron-down'"
              :size="18"
              class="text-[var(--wms-text-muted)]"
            />
          </button>
          <div
            v-if="facturasExpandidas.includes(fac.id)"
            class="p-3 bg-[var(--wms-bg)] border-t border-[var(--wms-combo-border)]"
          >
            <TarjetaFactura
              :factura="fac"
              :puede-editar="puedeEditar"
              :puede-eliminar="puedeEliminar"
              @recargar="emit('recargar')"
            />
          </div>
        </div>
      </div>
    </section>
  </div>
</template>
