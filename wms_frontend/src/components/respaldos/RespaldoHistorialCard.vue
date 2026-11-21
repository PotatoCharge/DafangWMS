<script setup>
import { respaldosService } from '../../services/respaldosService'
import { useToast } from '../../composables/useToast'
import { useConfirm } from '../../composables/useConfirm'
import {
  badgeEstadoRespaldo,
  formatearBytes,
  formatearDuracion,
  formatearFechaHora,
} from '../../utils/respaldos'
import AppButton from '../ui/AppButton.vue'
import AppIcon from '../ui/AppIcon.vue'
import StatusBadge from '../ui/StatusBadge.vue'
import EmptyState from '../ui/EmptyState.vue'

const props = defineProps({
  items: { type: Array, default: () => [] },
  cargando: { type: Boolean, default: false },
})

const emit = defineEmits(['refrescar'])

const { toastSuccess, toastCatch } = useToast()
const { confirmarEliminar } = useConfirm()

function descargar(item) {
  const url = respaldosService.urlDescarga(item.id)
  window.open(url, '_blank', 'noopener')
}

async function eliminar(item) {
  const ok = await confirmarEliminar({
    titulo: `Eliminar registro de respaldo #${item.id}`,
    mensaje: item.disponible_local
      ? `Se eliminará el registro del historial y el archivo local "${item.archivo_local}" del servidor. La copia en Google Drive (si existe) se conservará.`
      : 'Se eliminará este registro del historial de respaldos.',
    confirmarTexto: 'Eliminar respaldo',
  })
  if (!ok) return

  try {
    await respaldosService.eliminarRespaldo(item.id, false)
    toastSuccess(`Respaldo #${item.id} eliminado.`)
    emit('refrescar')
  } catch (err) {
    toastCatch(err, 'No se pudo eliminar el respaldo.')
  }
}

function resumenArchivos(item) {
  if (!item.incluye_imagenes && !item.incluye_firmas_legacy) return 'Solo BD'
  if (item.archivos_totales === 0) return 'Sin archivos'
  const partes = [`+${item.archivos_subidos} sub.`]
  if (item.archivos_omitidos > 0) partes.push(`${item.archivos_omitidos} iguales`)
  if (item.archivos_error > 0) partes.push(`${item.archivos_error} err.`)
  return partes.join(' · ')
}
</script>

<template>
  <section class="wms-card overflow-hidden">
    <div class="px-4 sm:px-5 py-3.5 border-b border-[var(--wms-border)] flex items-center justify-between gap-3">
      <div>
        <h3 class="text-sm sm:text-base font-extrabold wms-text tracking-tight">
          Historial de Respaldos
        </h3>
        <p class="text-xs wms-text-muted">
          Snapshots locales descargables (<code>.sql.gz</code>) y registro de sincronizaciones con Google Drive
        </p>
      </div>
      <AppButton
        variant="secondary"
        size="xs"
        icon="refresh"
        :loading="cargando"
        @click="$emit('refrescar')"
      >
        Actualizar
      </AppButton>
    </div>

    <div v-if="cargando && items.length === 0" class="p-10 text-center text-sm wms-text-muted">
      Cargando historial de respaldos...
    </div>

    <EmptyState
      v-else-if="items.length === 0"
      icon="database"
      title="Aún no hay respaldos registrados"
      description="Pulsa 'Respaldar ahora' para generar tu primera copia de seguridad de la base de datos."
    />

    <div v-else>
      <!-- Desktop Table -->
      <div class="hidden lg:block overflow-x-auto">
        <table class="min-w-full wms-divide-y text-sm">
          <thead class="wms-thead">
            <tr>
              <th class="px-4 py-3 text-left">Fecha / Origen</th>
              <th class="px-4 py-3 text-left">Estado</th>
              <th class="px-4 py-3 text-left">Base de datos</th>
              <th class="px-4 py-3 text-left">Archivos Drive</th>
              <th class="px-4 py-3 text-left">Destinos</th>
              <th class="px-4 py-3 text-right">Acciones</th>
            </tr>
          </thead>
          <tbody class="wms-divide-y">
            <tr v-for="item in items" :key="item.id" class="wms-row-hover">
              <td class="px-4 py-3">
                <p class="font-bold wms-text tabular-nums">{{ formatearFechaHora(item.iniciado_en) }}</p>
                <p class="text-xs wms-text-muted">
                  <span class="capitalize font-semibold">{{ item.tipo }}</span>
                  · {{ item.iniciado_por }}
                  <span v-if="item.duracion_segundos"> · {{ formatearDuracion(item.duracion_segundos) }}</span>
                </p>
              </td>
              <td class="px-4 py-3">
                <div class="space-y-1">
                  <StatusBadge :tone="badgeEstadoRespaldo(item.estado).tone" size="xs">
                    {{ badgeEstadoRespaldo(item.estado).label }}
                  </StatusBadge>
                  <p v-if="item.detalle" class="text-[11px] wms-text-muted max-w-xs line-clamp-2" :title="item.detalle">
                    {{ item.detalle }}
                  </p>
                </div>
              </td>
              <td class="px-4 py-3">
                <p v-if="item.tamano_bd_bytes" class="font-bold wms-text tabular-nums">
                  {{ formatearBytes(item.tamano_bd_bytes) }}
                </p>
                <p v-else class="text-xs wms-text-subtle">—</p>
                <p v-if="item.tablas_respaldadas" class="text-[11px] wms-text-muted tabular-nums">
                  {{ item.tablas_respaldadas }} tablas · {{ item.filas_respaldadas.toLocaleString() }} filas
                </p>
              </td>
              <td class="px-4 py-3">
                <p class="text-xs font-semibold wms-text-secondary">
                  {{ resumenArchivos(item) }}
                </p>
                <p v-if="item.bytes_subidos > 0" class="text-[11px] wms-text-muted tabular-nums">
                  {{ formatearBytes(item.bytes_subidos) }} transferidos
                </p>
              </td>
              <td class="px-4 py-3">
                <div class="flex flex-wrap gap-1">
                  <span
                    v-if="item.disponible_local"
                    class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border)] text-[11px] font-semibold wms-text-secondary"
                  >
                    <AppIcon name="hard-drive" :size="12" />
                    Local
                  </span>
                  <span
                    v-else-if="item.archivo_local"
                    class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border)] text-[11px] wms-text-subtle line-through"
                    title="Purgado por retención o eliminado del VPS"
                  >
                    Local
                  </span>
                  <span
                    v-if="item.subido_gdrive_bd"
                    class="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200 dark:bg-emerald-500/12 dark:text-emerald-300 dark:border-emerald-500/30 text-[11px] font-semibold"
                  >
                    <AppIcon name="cloud" :size="12" />
                    Drive
                  </span>
                </div>
              </td>
              <td class="px-4 py-3 text-right whitespace-nowrap">
                <div class="inline-flex items-center gap-1.5">
                  <AppButton
                    v-if="item.disponible_local"
                    variant="secondary"
                    size="xs"
                    icon="download"
                    @click="descargar(item)"
                  >
                    Descargar BD
                  </AppButton>
                  <AppButton
                    v-if="item.estado !== 'en_progreso'"
                    variant="danger-soft"
                    size="xs"
                    icon="trash"
                    @click="eliminar(item)"
                  />
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Mobile Cards -->
      <div class="lg:hidden wms-divide-y">
        <div v-for="item in items" :key="`mob-${item.id}`" class="p-4 space-y-2.5">
          <div class="flex items-start justify-between gap-2">
            <div>
              <p class="text-sm font-extrabold wms-text tabular-nums">
                {{ formatearFechaHora(item.iniciado_en) }}
              </p>
              <p class="text-xs wms-text-muted">
                <span class="capitalize font-semibold">{{ item.tipo }}</span>
                · {{ item.iniciado_por }}
                <span v-if="item.duracion_segundos"> · {{ formatearDuracion(item.duracion_segundos) }}</span>
              </p>
            </div>
            <StatusBadge :tone="badgeEstadoRespaldo(item.estado).tone" size="xs">
              {{ badgeEstadoRespaldo(item.estado).label }}
            </StatusBadge>
          </div>

          <div class="flex flex-wrap items-center gap-2 text-xs wms-text-secondary">
            <span v-if="item.tamano_bd_bytes" class="font-bold tabular-nums">
              BD: {{ formatearBytes(item.tamano_bd_bytes) }}
            </span>
            <span>· {{ resumenArchivos(item) }}</span>
            <span v-if="item.subido_gdrive_bd" class="text-emerald-700 dark:text-emerald-300 font-semibold">
              · En Google Drive
            </span>
          </div>

          <p v-if="item.detalle" class="text-xs wms-text-muted leading-snug">
            {{ item.detalle }}
          </p>

          <div class="flex items-center gap-2 pt-1">
            <AppButton
              v-if="item.disponible_local"
              variant="secondary"
              size="sm"
              icon="download"
              class="flex-1"
              @click="descargar(item)"
            >
              Descargar BD (.sql.gz)
            </AppButton>
            <AppButton
              v-if="item.estado !== 'en_progreso'"
              variant="danger-soft"
              size="sm"
              icon="trash"
              @click="eliminar(item)"
            />
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
