<script setup>
import { ref, watch } from 'vue'
import { crearPermisosDefault, permisosParaRol } from '../../composables/permisos'
import { useToast } from '../../composables/useToast'
import BaseModal from '../ui/BaseModal.vue'
import AppButton from '../ui/AppButton.vue'
import MultiClienteSelect from '../ui/MultiClienteSelect.vue'
import PermisosCheckboxes from './PermisosCheckboxes.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  modo: { type: String, default: 'crear' },
  usuario: { type: Object, default: null },
  guardando: { type: Boolean, default: false },
})

const emit = defineEmits(['update:modelValue', 'guardar'])

const { toastWarning } = useToast()

function buildInitialForm() {
  if (props.usuario) {
    return {
      id: props.usuario.id,
      username: props.usuario.username || '',
      password: '',
      rol: props.usuario.rol || 'visor',
      codigos_clientes_asignados: props.usuario.codigo_cliente_asignado
        ? props.usuario.codigo_cliente_asignado
            .split(',')
            .map((c) => c.trim())
            .filter(Boolean)
        : [],
      permisos: { ...crearPermisosDefault(), ...(props.usuario.permisos || {}) },
      activo: Boolean(props.usuario.activo),
      exceptuar_horario: Boolean(props.usuario.exceptuar_horario),
    }
  }

  return {
    id: null,
    username: '',
    password: '',
    rol: 'visor',
    codigos_clientes_asignados: [],
    permisos: crearPermisosDefault(),
    activo: true,
    exceptuar_horario: false,
  }
}

const form = ref(buildInitialForm())

watch(
  () => [props.modelValue, props.usuario, props.modo],
  ([abierto]) => {
    if (abierto) {
      form.value = buildInitialForm()
    }
  },
)

function alCambiarRol() {
  if (form.value.rol === 'cliente') {
    form.value.permisos = permisosParaRol('cliente')
  }
  if (form.value.rol !== 'visor') {
    form.value.exceptuar_horario = false
  }
}

function enviar() {
  if (form.value.rol === 'cliente' && form.value.codigos_clientes_asignados.length === 0) {
    toastWarning('Debes asignar al menos un código de cliente al usuario Broker/Cliente.')
    return
  }

  emit('guardar', {
    id: form.value.id,
    username: form.value.username.trim(),
    password: form.value.password,
    rol: form.value.rol,
    codigo_cliente_asignado:
      form.value.rol === 'cliente'
        ? form.value.codigos_clientes_asignados.join(', ')
        : null,
    puede_ver_firmas:
      form.value.rol === 'admin' ? true : Boolean(form.value.permisos.ver_firmas),
    permisos: form.value.permisos,
    activo: form.value.activo,
    exceptuar_horario:
      form.value.rol === 'visor' ? Boolean(form.value.exceptuar_horario) : false,
  })
}
</script>

<template>
  <BaseModal
    :model-value="modelValue"
    :title="modo === 'crear' ? 'Crear Nuevo Usuario' : `Editar Usuario: ${form.username}`"
    subtitle="Configura rol, códigos de clientes asociados y permisos granulares"
    size="lg"
    @update:model-value="(val) => emit('update:modelValue', val)"
  >
    <form id="usuario-form" @submit.prevent="enviar" class="space-y-4">
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
        <div>
          <label class="wms-label">Nombre de usuario (Login) *</label>
          <input
            v-model="form.username"
            required
            autocomplete="off"
            class="wms-input"
            placeholder="Ej: recepcion_galpon"
          />
        </div>
        <div>
          <label class="wms-label">
            {{ modo === 'crear' ? 'Contraseña *' : 'Nueva contraseña (opcional)' }}
          </label>
          <input
            v-model="form.password"
            type="password"
            :required="modo === 'crear'"
            autocomplete="new-password"
            class="wms-input"
            placeholder="••••••••"
          />
        </div>
      </div>

      <div>
        <label class="wms-label">Tipo de cuenta *</label>
        <select v-model="form.rol" @change="alCambiarRol" class="wms-input font-semibold">
          <option value="admin">Administrador Total (todos los permisos)</option>
          <option value="visor">Operador / Visor Personalizado</option>
          <option value="cliente">Cliente / Broker (filtrado por código)</option>
        </select>
      </div>

      <MultiClienteSelect
        v-if="form.rol === 'cliente'"
        v-model="form.codigos_clientes_asignados"
      />

      <PermisosCheckboxes v-model="form.permisos" :rol="form.rol" />

      <label
        v-if="form.rol === 'visor'"
        class="flex items-start gap-2.5 p-3 rounded-xl bg-[var(--wms-surface-2)] border border-[var(--wms-border)] text-sm cursor-pointer select-none"
      >
        <input
          v-model="form.exceptuar_horario"
          type="checkbox"
          class="mt-0.5 w-4 h-4 rounded border-[var(--wms-border-strong)] bg-[var(--wms-input-bg)] text-[var(--wms-accent)]"
        />
        <span class="space-y-0.5">
          <span class="block font-semibold wms-text">Exceptuar de restricción de horario</span>
          <span class="block text-xs wms-text-muted">
            Permite que este visor inicie sesión y opere a cualquier hora, incluso fuera del horario general.
          </span>
        </span>
      </label>

      <label class="flex items-center gap-2.5 text-sm font-semibold wms-text-secondary cursor-pointer select-none">
        <input
          v-model="form.activo"
          type="checkbox"
          class="w-4 h-4 rounded border-[var(--wms-border-strong)] bg-[var(--wms-input-bg)] text-[var(--wms-accent)]"
        />
        <span>Cuenta activa (permitir inicio de sesión)</span>
      </label>
    </form>

    <template #footer>
      <AppButton variant="secondary" @click="emit('update:modelValue', false)">Cancelar</AppButton>
      <AppButton type="submit" form="usuario-form" variant="primary" :loading="guardando">
        {{ guardando ? 'Guardando...' : 'Guardar usuario y permisos' }}
      </AppButton>
    </template>
  </BaseModal>
</template>
