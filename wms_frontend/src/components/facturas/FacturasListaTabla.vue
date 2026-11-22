<script setup>
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '../../stores/auth'
import { pesoFacturaKg } from '../../utils/facturas'
import AppIcon from '../ui/AppIcon.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import TarjetaFactura from './TarjetaFactura.vue'

const props = defineProps({
  facturas: { type: Array, default: () => [] },
  expandidas: { type: Array, default: () => [] },
  puedeEditar: { type: Boolean, default: true },
  puedeEliminar: { type: Boolean, default: true },
})

const emit = defineEmits(['update:expandidas', 'recargar'])

const router = useRouter()
const auth = useAuthStore()

const puedeVerClientes = computed(() => auth.tienePermiso('mod_clientes'))
const puedeVerContenedores = computed(
  () => auth.tienePermiso('mod_contenedores') || auth.tienePermiso('mod_inventario'),
)
const puedeVerFotoFactura = computed(() => auth.tienePermiso('ver_foto_factura'))
const puedeVerFirmas = computed(() => auth.tienePermiso('ver_firmas'))

function estaExpandida(id) {
  return props.expandidas.includes(id)
}

function toggleFactura(id) {
  const siguiente = estaExpandida(id)
    ? props.expandidas.filter((x) => x !== id)
    : [...props.expandidas, id]
  emit('update:expandidas', siguiente)
}

function tieneFirmas(fac) {
  if (!puedeVerFirmas.value) return false
  return Boolean((fac.firmas && fac.firmas.length > 0) || fac.foto_guia_firmada_url)
}

function sobrantes(fac) {
  const esp = Number(fac.cantidad_esperada) || 0
  const rec = Number(fac.cantidad_recibida) || 0
  return rec > esp ? rec - esp : 0
}

const pesosPorFactura = computed(() => {
  const mapa = new Map()
  for (const fac of props.facturas || []) {
    mapa.set(fac.id, pesoFacturaKg(fac))
  }
  return mapa
})

function pesoDe(fac) {
  return pesosPorFactura.value.get(fac.id) || 0
}

function navegarCliente(codigo) {
  if (!puedeVerClientes.value || !codigo) return
  router.push(`/clientes/${encodeURIComponent(codigo)}`)
}

function navegarContenedor(numero) {
  if (!puedeVerContenedores.value || !numero || numero === 'S/N') return
  router.push(`/contenedores/${encodeURIComponent(numero)}`)
}
</script>

<template>
  <div>
    <!-- Vista tabla escritorio -->
    <div class="hidden md:block overflow-x-auto">
      <table class="min-w-full wms-divide-y text-sm">
        <thead class="wms-thead">
          <tr>
            <th class="px-4 py-3 text-left w-40">Factura</th>
            <th class="px-4 py-3 text-left">Cliente</th>
            <th class="px-4 py-3 text-left w-36">Contenedor</th>
            <th class="px-4 py-3 text-center w-28">Cajas</th>
            <th class="px-4 py-3 text-right w-32">Vol. / Peso</th>
            <th class="px-4 py-3 text-right w-28">Deuda</th>
            <th class="px-4 py-3 text-right w-36">Estado</th>
          </tr>
        </thead>
        <tbody class="wms-divide-y">
          <template v-for="fac in facturas" :key="fac.id">
            <tr
              class="wms-row-hover cursor-pointer"
              :class="estaExpandida(fac.id) ? 'bg-[var(--wms-surface-2)]' : ''"
              @click="toggleFactura(fac.id)"
            >
              <!-- N° Factura + micro-indicadores -->
              <td class="px-4 py-3 whitespace-nowrap">
                <div class="flex items-center gap-1.5">
                  <AppIcon
                    :name="estaExpandida(fac.id) ? 'chevron-down' : 'chevron-right'"
                    :size="15"
                    class="text-[var(--wms-text-muted)]"
                  />
                  <span class="font-extrabold text-[var(--wms-accent-text)] tabular-nums">
                    #{{ fac.numero_factura }}
                  </span>
                  <span class="inline-flex items-center gap-1 ml-0.5">
                    <span
                      v-if="fac.notas_faltante && fac.notas_faltante.trim()"
                      :title="`Observación: ${fac.notas_faltante}`"
                      class="text-amber-600 dark:text-amber-400"
                    >
                      <AppIcon name="alert" :size="13" />
                    </span>
                    <span
                      v-if="fac.foto_factura_url && puedeVerFotoFactura"
                      title="Tiene foto de factura"
                      class="text-sky-600 dark:text-sky-400"
                    >
                      <AppIcon name="photo" :size="13" />
                    </span>
                    <span
                      v-if="tieneFirmas(fac)"
                      title="Tiene firma registrada"
                      class="text-emerald-600 dark:text-emerald-400"
                    >
                      <AppIcon name="check-circle" :size="13" />
                    </span>
                  </span>
                </div>
              </td>

              <!-- Cliente -->
              <td class="px-4 py-3 min-w-[180px]">
                <button
                  v-if="puedeVerClientes && fac.codigo_cliente && fac.codigo_cliente !== 'N/A'"
                  type="button"
                  class="text-left group cursor-pointer max-w-full"
                  @click.stop="navegarCliente(fac.codigo_cliente)"
                >
                  <p class="font-semibold wms-text group-hover:underline leading-tight truncate max-w-[260px]">
                    {{ fac.cliente }}
                  </p>
                  <p class="text-xs wms-text-muted tabular-nums">
                    Cód. {{ fac.codigo_cliente }} · {{ fac.items?.length || 0 }} art.
                  </p>
                </button>
                <div v-else class="max-w-full">
                  <p class="font-semibold wms-text leading-tight truncate max-w-[260px]">
                    {{ fac.cliente }}
                  </p>
                  <p class="text-xs wms-text-muted tabular-nums">
                    Cód. {{ fac.codigo_cliente || '—' }} · {{ fac.items?.length || 0 }} art.
                  </p>
                </div>
              </td>

              <!-- Contenedor -->
              <td class="px-4 py-3 whitespace-nowrap">
                <button
                  v-if="puedeVerContenedores && fac.contenedor && fac.contenedor !== 'S/N'"
                  type="button"
                  @click.stop="navegarContenedor(fac.contenedor)"
                  class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[var(--wms-surface-2)] border border-[var(--wms-border-strong)] hover:border-[var(--wms-accent-border)] text-[var(--wms-accent-text)] hover:bg-[var(--wms-accent-soft)] font-bold text-xs cursor-pointer transition"
                >
                  <AppIcon name="ship" :size="13" />
                  <span>{{ fac.contenedor }}</span>
                </button>
                <span
                  v-else
                  class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[var(--wms-surface-2)] border border-[var(--wms-border)] wms-text-secondary font-semibold text-xs"
                >
                  {{ fac.contenedor || '—' }}
                </span>
              </td>

              <!-- Cajas -->
              <td class="px-4 py-3 text-center tabular-nums whitespace-nowrap">
                <p class="font-bold">
                  <span
                    :class="
                      (fac.cantidad_recibida || 0) < (fac.cantidad_esperada || 0)
                        ? 'text-rose-600 dark:text-rose-400'
                        : 'text-emerald-600 dark:text-emerald-400'
                    "
                  >
                    {{ fac.cantidad_recibida || 0 }}
                  </span>
                  <span class="wms-text-muted"> / {{ fac.cantidad_esperada || 0 }}</span>
                </p>
                <p
                  v-if="(fac.cantidad_despachada || 0) > 0 || sobrantes(fac) > 0"
                  class="text-[11px] wms-text-subtle"
                >
                  <span v-if="(fac.cantidad_despachada || 0) > 0">
                    {{ fac.cantidad_despachada }} desp.
                  </span>
                  <span v-if="sobrantes(fac) > 0" class="text-amber-600 dark:text-amber-400 font-semibold">
                    {{ (fac.cantidad_despachada || 0) > 0 ? ' · ' : '' }}+{{ sobrantes(fac) }} sobr.
                  </span>
                </p>
              </td>

              <!-- Volumen / Peso (kg) -->
              <td class="px-4 py-3 text-right tabular-nums whitespace-nowrap">
                <p class="font-bold wms-text">{{ fac.cbm_total || 0 }} m³</p>
                <p class="text-xs font-semibold wms-text-muted">
                  {{ pesoDe(fac) > 0 ? `${pesoDe(fac)} kg` : '—' }}
                </p>
              </td>

              <!-- Deuda -->
              <td class="px-4 py-3 text-right tabular-nums whitespace-nowrap">
                <p class="font-bold text-amber-700 dark:text-amber-300">
                  ${{ Number(fac.monto_mercancia || 0).toFixed(2) }}
                </p>
              </td>

              <!-- Estado -->
              <td class="px-4 py-3 text-right whitespace-nowrap">
                <StatusBadge :status="fac.estado_llegada || 'En Tránsito'" size="xs" />
              </td>
            </tr>

            <!-- Detalle expandido en acordeón -->
            <tr v-if="estaExpandida(fac.id)">
              <td
                colspan="7"
                class="p-4 bg-[var(--wms-bg)] border-l-4 border-l-[var(--wms-accent)]"
              >
                <TarjetaFactura
                  :factura="fac"
                  :puede-editar="puedeEditar"
                  :puede-eliminar="puedeEliminar"
                  modo-embebido
                  @recargar="emit('recargar')"
                />
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>

    <!-- Vista lista compacta móvil -->
    <div class="md:hidden wms-divide-y">
      <div v-for="fac in facturas" :key="`mob-${fac.id}`">
        <button
          type="button"
          @click="toggleFactura(fac.id)"
          class="w-full text-left p-3.5 space-y-1.5 hover:bg-[var(--wms-surface-2)] transition cursor-pointer"
          :class="estaExpandida(fac.id) ? 'bg-[var(--wms-surface-2)]' : ''"
        >
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-1.5 min-w-0">
              <span class="font-extrabold text-sm text-[var(--wms-accent-text)] tabular-nums">
                #{{ fac.numero_factura }}
              </span>
              <span
                v-if="fac.notas_faltante && fac.notas_faltante.trim()"
                title="Tiene observación"
                class="text-amber-600 dark:text-amber-400"
              >
                <AppIcon name="alert" :size="13" />
              </span>
              <span
                v-if="fac.foto_factura_url && puedeVerFotoFactura"
                title="Foto de factura"
                class="text-sky-600 dark:text-sky-400"
              >
                <AppIcon name="photo" :size="13" />
              </span>
              <span
                v-if="tieneFirmas(fac)"
                title="Con firma"
                class="text-emerald-600 dark:text-emerald-400"
              >
                <AppIcon name="check-circle" :size="13" />
              </span>
            </div>

            <div class="flex items-center gap-1.5 shrink-0">
              <StatusBadge :status="fac.estado_llegada || 'En Tránsito'" size="xs" />
              <AppIcon
                :name="estaExpandida(fac.id) ? 'chevron-up' : 'chevron-down'"
                :size="16"
                class="text-[var(--wms-text-muted)]"
              />
            </div>
          </div>

          <div class="flex items-center justify-between gap-2 text-xs">
            <span class="font-semibold wms-text truncate">
              {{ fac.cliente }}
              <span class="wms-text-muted font-normal">({{ fac.codigo_cliente }})</span>
            </span>
            <span class="shrink-0 px-2 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border-strong)] text-[var(--wms-accent-text)] font-bold text-[11px]">
              {{ fac.contenedor || '—' }}
            </span>
          </div>

          <div class="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs wms-text-muted tabular-nums">
            <span>
              Cajas:
              <strong
                :class="
                  (fac.cantidad_recibida || 0) < (fac.cantidad_esperada || 0)
                    ? 'text-rose-600 dark:text-rose-400'
                    : 'text-emerald-600 dark:text-emerald-400'
                "
              >
                {{ fac.cantidad_recibida || 0 }}
              </strong>/{{ fac.cantidad_esperada || 0 }}
            </span>
            <span>·</span>
            <span>{{ fac.cbm_total || 0 }} m³</span>
            <template v-if="pesoDe(fac) > 0">
              <span>·</span>
              <span class="font-semibold wms-text-secondary">{{ pesoDe(fac) }} kg</span>
            </template>
            <span>·</span>
            <span class="font-bold text-amber-700 dark:text-amber-300">
              ${{ Number(fac.monto_mercancia || 0).toFixed(2) }}
            </span>
          </div>
        </button>

        <div
          v-if="estaExpandida(fac.id)"
          class="p-3 bg-[var(--wms-bg)] border-t border-[var(--wms-combo-border)]"
        >
          <TarjetaFactura
            :factura="fac"
            :puede-editar="puedeEditar"
            :puede-eliminar="puedeEliminar"
            modo-embebido
            @recargar="emit('recargar')"
          />
        </div>
      </div>
    </div>
  </div>
</template>
