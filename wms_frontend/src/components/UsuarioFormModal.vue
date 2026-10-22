<template>
  <div class="modal-overlay" @click="$emit('cerrar')">
    <div class="modal-content form-modal" @click.stop style="width: 620px; max-width: 96%; max-height: 92vh; overflow-y: auto;">
      <button class="modal-close" @click="$emit('cerrar')">✖</button>
      <h3 style="margin-top: 0; border-bottom: 2px solid #f1f5f9; padding-bottom: 10px; width: 100%;">
        {{ modo === 'crear' ? '➕ Crear Nuevo Usuario' : `✏️ Editar Usuario: ${form.username}` }}
      </h3>

      <form @submit.prevent="enviar" style="display: flex; flex-direction: column; gap: 14px; margin-top: 10px; width: 100%;">
        <div class="grid-3" style="grid-template-columns: 1fr 1fr;">
          <div>
            <label>Nombre de Usuario (Login) *</label>
            <input type="text" v-model="form.username" required class="text-input" placeholder="Ej: recepcion_galpon" />
          </div>
          <div>
            <label>{{ modo === 'crear' ? 'Contraseña *' : 'Nueva Contraseña (opcional)' }}</label>
            <input type="password" v-model="form.password" :required="modo === 'crear'" class="text-input" placeholder="••••••••" />
          </div>
        </div>

        <div>
          <label>Tipo de Cuenta *</label>
          <select v-model="form.rol" @change="alCambiarRol" class="text-input" style="font-weight: bold;">
            <option value="admin">👑 Administrador Total (Tiene todos los permisos siempre)</option>
            <option value="visor">🛠️ Operador / Visor Personalizado (Seleccionar permisos abajo)</option>
            <option value="cliente">👤 Cliente Específico o Broker (Filtrar por código)</option>
          </select>
        </div>

        <MultiClienteSelect
          v-if="form.rol === 'cliente'"
          v-model="form.codigos_clientes_asignados"
        />

        <PermisosCheckboxes
          v-model="form.permisos"
          :rol="form.rol"
        />

        <div style="display: flex; align-items: center; gap: 8px;">
          <input type="checkbox" id="userActivo" v-model="form.activo" style="width: 18px; height: 18px; cursor: pointer;" />
          <label for="userActivo" style="margin: 0; cursor: pointer;">Cuenta activa (Permitir inicio de sesión)</label>
        </div>

        <button type="submit" class="btn-primary w-full" style="padding: 12px;" :disabled="guardando">
          {{ guardando ? '⏳ Guardando...' : '💾 Guardar Usuario y Permisos' }}
        </button>
      </form>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue';
import MultiClienteSelect from './MultiClienteSelect.vue';
import PermisosCheckboxes from './PermisosCheckboxes.vue';
import { crearPermisosDefault, permisosParaRol } from '../composables/permisos';

const props = defineProps({
  modo: { type: String, default: 'crear' },
  usuario: { type: Object, default: null },
  guardando: { type: Boolean, default: false }
});

const emit = defineEmits(['cerrar', 'guardar']);

const crearFormulario = () => {
  if (props.usuario) {
    return {
      id: props.usuario.id,
      username: props.usuario.username || '',
      password: '',
      rol: props.usuario.rol || 'visor',
      codigos_clientes_asignados: props.usuario.codigo_cliente_asignado
        ? props.usuario.codigo_cliente_asignado.split(',').map(c => c.trim()).filter(c => c)
        : [],
      permisos: { ...crearPermisosDefault(), ...(props.usuario.permisos || {}) },
      activo: Boolean(props.usuario.activo)
    };
  }

  return {
    id: null,
    username: '',
    password: '',
    rol: 'visor',
    codigos_clientes_asignados: [],
    permisos: crearPermisosDefault(),
    activo: true
  };
};

const form = ref(crearFormulario());

const alCambiarRol = () => {
  if (form.value.rol === 'cliente') {
    form.value.permisos = permisosParaRol('cliente');
  }
};

const enviar = () => {
  if (form.value.rol === 'cliente' && form.value.codigos_clientes_asignados.length === 0) {
    alert('Debes asignar al menos un cliente / broker al usuario.');
    return;
  }

  emit('guardar', {
    id: form.value.id,
    username: form.value.username,
    password: form.value.password,
    rol: form.value.rol,
    codigo_cliente_asignado: form.value.rol === 'cliente'
      ? form.value.codigos_clientes_asignados.join(', ')
      : null,
    puede_ver_firmas: form.value.rol === 'admin'
      ? true
      : Boolean(form.value.permisos.ver_firmas),
    permisos: form.value.permisos,
    activo: form.value.activo
  });
};
</script>
