<script setup>
import { computed, ref, watch } from 'vue'
import { formatearBytes } from '../../utils/respaldos'
import BaseModal from '../ui/BaseModal.vue'
import AppButton from '../ui/AppButton.vue'
import AppIcon from '../ui/AppIcon.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  config: { type: Object, default: null },
  almacenamiento: { type: Object, default: null },
  ejecutando: { type: Boolean, default: false },
})

const emit = defineEmits(['update:modelValue', 'ejecutar'])

const opciones = ref({
  subir_a_gdrive: true,
  sincronizar_imagenes: false,
  sincronizar_firmas_legacy: false,
})

const driveConectado = computed(() => Boolean(props.config?.gdrive_conectado))

watch(
  () => props.modelValue,
  (abierto) => {
    if (abierto) {
      opciones.value = {
        subir_a_gdrive: driveConectado.value && Boolean(props.config?.subir_a_gdrive ?? true),
        sincronizar_imagenes: driveConectado.value && Boolean(props.config?.sincronizar_imagenes ?? false),
        sincronizar_firmas_legacy:
          driveConectado.value && Boolean(props.config?.sincronizar_firmas_legacy ?? false),
      }
    }
  },
)

const esPrimeraSyncFotos = computed(
  () =>
    (opciones.value.sincronizar_imagenes || opciones.value.sincronizar_firmas_legacy) &&
    Number(props.almacenamiento?.archivos_sincronizados_drive || 0) === 0,
)

function cerrar() {
  if (!props.ejecutando) emit('update:modelValue', false)
}

function confirmar() {
  emit('ejecutar', {
    subir_a_gdrive: driveConectado.value ? opciones.value.subir_a_gdrive : false,
    sincronizar_imagenes: driveConectado.value ? opciones.value.sincronizar_imagenes : false,
    sincronizar_firmas_legacy: driveConectado.value ? opciones.value.sincronizar_firmas_legacy : false,
  })
}
</script>

<template>
  <BaseModal
    :model-value="modelValue"
    title="Ejecutar respaldo manual"
    subtitle="El respaldo corre en segundo plano sin interrumpir el uso del sistema."
    size="md"
    :persistent="ejecutando"
    @update:model-value="(v) => { if (!v) cerrar() }"
  >
    <div class="space-y-3">
      <div class="flex items-start gap-2.5 p-3 rounded-xl bg-[var(--wms-surface-2)] border border-[var(--wms-border)]">
        <input type="checkbox" checked disabled class="mt-0.5 w-4 h-4 rounded opacity-70" />
        <div class="min-w-0 flex-1">
          <p class="text-sm font-bold wms-text">Snapshot de Base de Datos (.sql.gz)</p>
          <p class="text-xs wms-text-muted">
            Respaldo lógico consistente en disco local ({{ formatearBytes(almacenamiento?.bd_bytes) }} actuales).
          </p>
        </div>
      </div>

      <label
        :class="[
          'flex items-start gap-2.5 p-3 rounded-xl border transition',
          driveConectado
            ? 'bg-[var(--wms-surface)] border-[var(--wms-border-strong)] cursor-pointer hover:border-[var(--wms-accent-border)]'
            : 'bg-[var(--wms-surface-2)]/50 border-[var(--wms-border)] opacity-60 cursor-not-allowed',
        ]"
      >
        <input
          v-model="opciones.subir_a_gdrive"
          type="checkbox"
          :disabled="!driveConectado"
          class="mt-0.5 w-4 h-4 rounded border-[var(--wms-border-strong)] text-[var(--wms-accent)]"
        />
        <div class="min-w-0 flex-1">
          <p class="text-sm font-bold wms-text">Subir snapshot de BD a Google Drive</p>
          <p class="text-xs wms-text-muted">
            {{
              driveConectado
                ? `Destino: ${config?.gdrive_email || 'Google Drive'} · ${config?.gdrive_folder_name}/db/`
                : 'Conecta primero tu cuenta de Google Drive.'
            }}
          </p>
        </div>
      </label>

      <label
        :class="[
          'flex items-start gap-2.5 p-3 rounded-xl border transition',
          driveConectado
            ? 'bg-[var(--wms-surface)] border-[var(--wms-border-strong)] cursor-pointer hover:border-[var(--wms-accent-border)]'
            : 'bg-[var(--wms-surface-2)]/50 border-[var(--wms-border)] opacity-60 cursor-not-allowed',
        ]"
      >
        <input
          v-model="opciones.sincronizar_imagenes"
          type="checkbox"
          :disabled="!driveConectado"
          class="mt-0.5 w-4 h-4 rounded border-[var(--wms-border-strong)] text-[var(--wms-accent)]"
        />
        <div class="min-w-0 flex-1">
          <p class="text-sm font-bold wms-text">Sincronizar fotos (static/images) en Drive</p>
          <p class="text-xs wms-text-muted">
            {{ almacenamiento?.imagenes_archivos ?? 0 }} archivos ({{ formatearBytes(almacenamiento?.imagenes_bytes) }}) · incremental y reanudable.
          </p>
        </div>
      </label>

      <label
        :class="[
          'flex items-start gap-2.5 p-3 rounded-xl border transition',
          driveConectado
            ? 'bg-[var(--wms-surface)] border-[var(--wms-border-strong)] cursor-pointer hover:border-[var(--wms-accent-border)]'
            : 'bg-[var(--wms-surface-2)]/50 border-[var(--wms-border)] opacity-60 cursor-not-allowed',
        ]"
      >
        <input
          v-model="opciones.sincronizar_firmas_legacy"
          type="checkbox"
          :disabled="!driveConectado"
          class="mt-0.5 w-4 h-4 rounded border-[var(--wms-border-strong)] text-[var(--wms-accent)]"
        />
        <div class="min-w-0 flex-1">
          <p class="text-sm font-bold wms-text">Sincronizar firmas legacy (Facturas_Firmadas)</p>
          <p class="text-xs wms-text-muted">
            {{ almacenamiento?.firmas_legacy_archivos ?? 0 }} archivos ({{ formatearBytes(almacenamiento?.firmas_legacy_bytes) }}).
          </p>
        </div>
      </label>

      <div
        v-if="esPrimeraSyncFotos"
        class="flex items-start gap-2.5 p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 dark:bg-amber-500/12 dark:border-amber-500/35 dark:text-amber-200 text-xs"
      >
        <AppIcon name="alert" :size="16" class="mt-0.5 shrink-0" />
        <p>
          <strong>Primera sincronización completa:</strong> se subirán todas las fotos existentes en segundo plano.
          Puedes monitorear el avance o cancelar en cualquier momento; la siguiente corrida continuará desde donde quedó.
        </p>
      </div>
    </div>

    <template #footer>
      <AppButton variant="secondary" size="sm" :disabled="ejecutando" @click="cerrar">
        Cancelar
      </AppButton>
      <AppButton variant="primary" size="sm" icon="play" :loading="ejecutando" @click="confirmar">
        Iniciar respaldo
      </AppButton>
    </template>
  </BaseModal>
</template>
