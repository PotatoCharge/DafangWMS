<script setup>
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '../../stores/auth'
import { formatearResumenEstados, pesoFacturaKg } from '../../utils/facturas'
import AppIcon from '../ui/AppIcon.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import TarjetaFactura from './TarjetaFactura.vue'
import FacturaUnificadaDetalle from './FacturaUnificadaDetalle.vue'

const props = defineProps({
  facturas: { type: Array, default: () => [] },
  expandidas: { type: Array, default: () => [] },
  puedeEditar: { type: Boolean, default: true },
  puedeEliminar: { type: Boolean, default: true },
})

const emit = defineEmits(['update:expandidas', 'recargar', 'ver-todos-contenedores'])

const router = useRouter()
const auth = useAuthStore()

const puedeVerClientes = computed(() => auth.tienePermiso('mod_clientes'))
const puedeVerContenedores = computed(
  () => auth.tienePermiso('mod_contenedores') || auth.tienePermiso('mod_inventario'),
)
const puedeVerFotoFactura = computed(() => auth.tienePermiso('ver_foto_factura'))
const puedeVerFirmas = computed(() => auth.tienePermiso('ver_firmas'))

function claveFila(fac) {
  return fac?.clave_grupo || String(fac?.id)
}

function esUnificada(fac) {
  return Boolean(fac?.es_unificada || (Array.isArray(fac?.partes) && fac.partes.length > 1))
}

function contenedoresLista(fac) {
  if (Array.isArray(fac?.contenedores) && fac.contenedores.length > 0) {
    return fac.contenedores.filter((c) => c && c !== 'S/N')
  }
  return fac?.contenedor && fac.contenedor !== 'S/N' ? [fac.contenedor] : []
}

function estaExpandida(fac) {
  const clave = claveFila(fac)
  return props.expandidas.includes(clave)
}

function toggleFactura(fac) {
  const clave = claveFila(fac)
  const siguiente = estaExpandida(fac)
    ? props.expandidas.filter((x) => x !== clave)
    : [...props.expandidas, clave]
  emit('update:expandidas', siguiente)
}

function tieneNotas(fac) {
  return Boolean(fac?.tiene_notas ?? (fac?.notas_faltante && fac.notas_faltante.trim()))
}

function tieneFoto(fac) {
  if (!puedeVerFotoFactura.value) return false
  return Boolean(fac?.tiene_foto_factura ?? fac?.foto_factura_url)
}

function tieneFirmas(fac) {
  if (!puedeVerFirmas.value) return false
  return Boolean(
    fac?.tiene_firma ||
      (fac?.firmas && fac.firmas.length > 0) ||
      fac?.foto_guia_firmada_url,
  )
}

function totalArticulos(fac) {
  return fac?.total_items ?? (fac?.items?.length || 0)
}

function resumenEstados(fac) {
  return formatearResumenEstados(fac?.estados_resumen)
}

function sobrantes(fac) {
  const esp = Number(fac.cantidad_esperada) || 0
  const rec = Number(fac.cantidad_recibida) || 0
  return rec > esp ? rec - esp : 0
}

const pesosPorFactura = computed(() => {
  const mapa = new Map()
  for (const fac of props.facturas || []) {
    mapa.set(claveFila(fac), pesoFacturaKg(fac))
  }
  return mapa
})

function pesoDe(fac) {
  return pesosPorFactura.value.get(claveFila(fac)) || 0
}

function navegarCliente(codigo) {
  if (!puedeVerClientes.value || !codigo || codigo === 'N/A') return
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
            <th class="px-4 py-3 text-left w-44">Factura</th>
            <th class="px-4 py-3 text-left">Cliente</th>
            <th class="px-4 py-3 text-left w-48">Contenedor(es)</th>
            <th class="px-4 py-3 text-center w-28">Cajas</th>
            <th class="px-4 py-3 text-right w-32">Vol. / Peso</th>
            <th class="px-4 py-3 text-right w-28">Deuda</th>
            <th class="px-4 py-3 text-right w-44">Estado</th>
          </tr>
        </thead>
        <tbody class="wms-divide-y">
          <template v-for="fac in facturas" :key="claveFila(fac)">
            <tr
              class="wms-row-hover cursor-pointer"
              :class="estaExpandida(fac) ? 'bg-[var(--wms-surface-2)]' : ''"
              @click="toggleFactura(fac)"
            >
              <!-- N° Factura + badge multi-contenedor + micro-indicadores -->
              <td class="px-4 py-3 whitespace-nowrap">
                <div class="flex items-center gap-1.5 flex-wrap">
                  <AppIcon
                    :name="estaExpandida(fac) ? 'chevron-down' : 'chevron-right'"
                    :size="15"
                    class="text-[var(--wms-text-muted)] shrink-0"
                  />
                  <span class="font-extrabold text-[var(--wms-accent-text)] tabular-nums">
                    #{{ fac.numero_factura }}
                  </span>
                  <span
                    v-if="esUnificada(fac)"
                    class="px-1.5 py-0.5 rounded-md wms-pill-accent text-[11px] font-extrabold tabular-nums"
                    :title="`Unificada de ${fac.cantidad_partes} contenedores`"
                  >
                    {{ fac.cantidad_partes }} cont.
                  </span>
                  <span
                    v-else-if="fac.total_partes_factura > (fac.cantidad_partes || 1)"
                    class="px-1.5 py-0.5 rounded-md bg-sky-50 border border-sky-200 text-sky-700 dark:bg-sky-500/12 dark:border-sky-500/35 dark:text-sky-300 text-[10px] font-bold tabular-nums"
                    :title="`Esta factura existe en ${fac.total_partes_factura} contenedores`"
                  >
                    {{ fac.cantidad_partes || 1 }}/{{ fac.total_partes_factura }}
                  </span>
                  <span class="inline-flex items-center gap-1 ml-0.5">
                    <span
                      v-if="tieneNotas(fac)"
                      title="Tiene observación"
                      class="text-amber-600 dark:text-amber-400"
                    >
                      <AppIcon name="alert" :size="13" />
                    </span>
                    <span
                      v-if="tieneFoto(fac)"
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
                    Cód. {{ fac.codigo_cliente }} · {{ totalArticulos(fac) }} art.
                  </p>
                </button>
                <div v-else class="max-w-full">
                  <p class="font-semibold wms-text leading-tight truncate max-w-[260px]">
                    {{ fac.cliente }}
                  </p>
                  <p class="text-xs wms-text-muted tabular-nums">
                    Cód. {{ fac.codigo_cliente || '—' }} · {{ totalArticulos(fac) }} art.
                  </p>
                </div>
              </td>

              <!-- Contenedor(es) -->
              <td class="px-4 py-3 whitespace-nowrap">
                <div
                  v-if="contenedoresLista(fac).length > 0"
                  class="flex items-center gap-1"
                  :title="contenedoresLista(fac).join(', ')"
                >
                  <template v-for="cont in contenedoresLista(fac).slice(0, 2)" :key="cont">
                    <button
                      v-if="puedeVerContenedores"
                      type="button"
                      @click.stop="navegarContenedor(cont)"
                      class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border-strong)] hover:border-[var(--wms-accent-border)] text-[var(--wms-accent-text)] hover:bg-[var(--wms-accent-soft)] font-bold text-xs cursor-pointer transition tabular-nums"
                    >
                      <AppIcon name="ship" :size="11" />
                      <span>{{ cont }}</span>
                    </button>
                    <span
                      v-else
                      class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border)] wms-text-secondary font-semibold text-xs tabular-nums"
                    >
                      {{ cont }}
                    </span>
                  </template>
                  <span
                    v-if="contenedoresLista(fac).length > 2"
                    class="px-1.5 py-0.5 rounded-md bg-[var(--wms-surface-3)] border border-[var(--wms-border)] wms-text-muted font-bold text-[11px] tabular-nums"
                  >
                    +{{ contenedoresLista(fac).length - 2 }}
                  </span>
                </div>
                <span
                  v-else
                  class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[var(--wms-surface-2)] border border-[var(--wms-border)] wms-text-secondary font-semibold text-xs"
                >
                  —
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
                <p class="font-bold wms-text">{{ Number(fac.cbm_total || 0).toFixed(3).replace(/\.?0+$/, '') || 0 }} m³</p>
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
              <td class="px-4 py-3 text-right">
                <div class="inline-flex flex-col items-end gap-0.5">
                  <StatusBadge :status="fac.estado_llegada || 'En Tránsito'" size="xs" />
                  <span
                    v-if="resumenEstados(fac)"
                    :title="resumenEstados(fac)"
                    class="text-[11px] wms-text-muted leading-tight max-w-[210px] truncate text-right"
                  >
                    {{ resumenEstados(fac) }}
                  </span>
                </div>
              </td>
            </tr>

            <!-- Detalle expandido en acordeón -->
            <tr v-if="estaExpandida(fac)">
              <td
                colspan="7"
                class="p-4 bg-[var(--wms-bg)] border-l-4 border-l-[var(--wms-accent)]"
              >
                <FacturaUnificadaDetalle
                  v-if="esUnificada(fac)"
                  :grupo="fac"
                  :puede-editar="puedeEditar"
                  :puede-eliminar="puedeEliminar"
                  modo-embebido
                  @recargar="emit('recargar')"
                  @ver-todos-contenedores="emit('ver-todos-contenedores')"
                />
                <TarjetaFactura
                  v-else
                  :factura="fac.partes?.[0] || fac"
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
      <div v-for="fac in facturas" :key="`mob-${claveFila(fac)}`">
        <button
          type="button"
          @click="toggleFactura(fac)"
          class="w-full text-left p-3.5 space-y-1.5 hover:bg-[var(--wms-surface-2)] transition cursor-pointer"
          :class="estaExpandida(fac) ? 'bg-[var(--wms-surface-2)]' : ''"
        >
          <div class="flex items-center justify-between gap-2">
            <div class="flex items-center gap-1.5 min-w-0 flex-wrap">
              <span class="font-extrabold text-sm text-[var(--wms-accent-text)] tabular-nums">
                #{{ fac.numero_factura }}
              </span>
              <span
                v-if="esUnificada(fac)"
                class="px-1.5 py-0.5 rounded-md wms-pill-accent text-[10px] font-extrabold tabular-nums"
              >
                {{ fac.cantidad_partes }} cont.
              </span>
              <span
                v-if="tieneNotas(fac)"
                title="Tiene observación"
                class="text-amber-600 dark:text-amber-400"
              >
                <AppIcon name="alert" :size="13" />
              </span>
              <span
                v-if="tieneFoto(fac)"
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
                :name="estaExpandida(fac) ? 'chevron-up' : 'chevron-down'"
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
            <span class="shrink-0 px-2 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border-strong)] text-[var(--wms-accent-text)] font-bold text-[11px] max-w-[140px] truncate">
              {{ contenedoresLista(fac).join(', ') || '—' }}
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
            <span>{{ Number(fac.cbm_total || 0).toFixed(3).replace(/\.?0+$/, '') || 0 }} m³</span>
            <template v-if="pesoDe(fac) > 0">
              <span>·</span>
              <span class="font-semibold wms-text-secondary">{{ pesoDe(fac) }} kg</span>
            </template>
            <span>·</span>
            <span class="font-bold text-amber-700 dark:text-amber-300">
              ${{ Number(fac.monto_mercancia || 0).toFixed(2) }}
            </span>
          </div>
          <p v-if="resumenEstados(fac)" class="text-[11px] wms-text-subtle">
            {{ resumenEstados(fac) }}
          </p>
        </button>

        <div
          v-if="estaExpandida(fac)"
          class="p-3 bg-[var(--wms-bg)] border-t border-[var(--wms-combo-border)]"
        >
          <FacturaUnificadaDetalle
            v-if="esUnificada(fac)"
            :grupo="fac"
            :puede-editar="puedeEditar"
            :puede-eliminar="puedeEliminar"
            modo-embebido
            @recargar="emit('recargar')"
            @ver-todos-contenedores="emit('ver-todos-contenedores')"
          />
          <TarjetaFactura
            v-else
            :factura="fac.partes?.[0] || fac"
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
