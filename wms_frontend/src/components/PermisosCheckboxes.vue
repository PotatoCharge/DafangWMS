<template>
  <div v-if="rol !== 'admin'" class="fade-in" style="border: 1px solid #cbd5e1; border-radius: 8px; padding: 15px; background: #f8fafc;">
    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; flex-wrap: wrap; gap: 6px;">
      <strong style="color: #0f172a; font-size: 14px;">🎛️ Lista de Permisos del Usuario:</strong>
      <div style="display: flex; gap: 6px;">
        <button type="button" class="btn-outline btn-sm" @click="aplicar('lectura')">👁️ Solo Lectura</button>
        <button type="button" class="btn-outline btn-sm" @click="aplicar('almacen')">📦 Operador Almacén</button>
      </div>
    </div>

    <div style="margin-bottom: 12px;">
      <label style="color: #0369a1; font-weight: bold; border-bottom: 1px solid #e2e8f0; padding-bottom: 4px; margin-bottom: 8px;">
        1. Pestañas / Módulos Visibles
      </label>
      <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 8px;">
        <label class="perm-check">
          <input type="checkbox" :checked="Boolean(permisos.mod_facturas)" @change="actualizar('mod_facturas', $event)" /> 🧾 Pestaña Facturas
        </label>
        <label v-if="rol !== 'cliente'" class="perm-check">
          <input type="checkbox" :checked="Boolean(permisos.mod_inventario)" @change="actualizar('mod_inventario', $event)" /> 📦 Pestaña Inventario
        </label>
        <label v-if="rol !== 'cliente'" class="perm-check">
          <input type="checkbox" :checked="Boolean(permisos.mod_clientes)" @change="actualizar('mod_clientes', $event)" /> 👥 Pestaña Clientes
        </label>
        <label v-if="rol !== 'cliente'" class="perm-check">
          <input type="checkbox" :checked="Boolean(permisos.mod_contenedores)" @change="actualizar('mod_contenedores', $event)" /> 🚢 Pestaña Contenedores
        </label>
        <label v-if="rol !== 'cliente'" class="perm-check">
          <input type="checkbox" :checked="Boolean(permisos.mod_despachos)" @change="actualizar('mod_despachos', $event)" /> 🚚 Pestaña Salidas
        </label>
        <label class="perm-check">
          <input type="checkbox" :checked="Boolean(permisos.mod_legacy)" @change="actualizar('mod_legacy', $event)" /> 🏛️ Pestaña Legacy
        </label>
        <label v-if="rol !== 'cliente'" class="perm-check">
          <input type="checkbox" :checked="Boolean(permisos.mod_usuarios)" @change="actualizar('mod_usuarios', $event)" /> 🔐 Pestaña Usuarios
        </label>
      </div>
    </div>

    <div style="margin-bottom: 12px;">
      <label style="color: #0369a1; font-weight: bold; border-bottom: 1px solid #e2e8f0; padding-bottom: 4px; margin-bottom: 8px;">
        2. Permisos de Fotos y Firmas
      </label>
      <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 8px;">
        <label class="perm-check">
          <input type="checkbox" :checked="Boolean(permisos.ver_foto_factura)" @change="actualizar('ver_foto_factura', $event)" /> 📷 Ver Foto Factura
        </label>
        <label class="perm-check">
          <input type="checkbox" :checked="Boolean(permisos.ver_foto_item)" @change="actualizar('ver_foto_item', $event)" /> 🖼️ Ver Foto de Cajas
        </label>
        <label class="perm-check" style="background: #fef9c3; border-color: #fde047;">
          <input type="checkbox" :checked="Boolean(permisos.ver_firmas)" @change="actualizar('ver_firmas', $event)" /> ✍️ Ver Firmas de Clientes
        </label>
      </div>
    </div>

    <div v-if="rol !== 'cliente'">
      <label style="color: #0369a1; font-weight: bold; border-bottom: 1px solid #e2e8f0; padding-bottom: 4px; margin-bottom: 8px;">
        3. Permisos de Edición y Borrado
      </label>
      <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 8px;">
        <label class="perm-check">
          <input type="checkbox" :checked="Boolean(permisos.crear)" @change="actualizar('crear', $event)" /> ➕ Crear / Importar
        </label>
        <label class="perm-check">
          <input type="checkbox" :checked="Boolean(permisos.editar)" @change="actualizar('editar', $event)" /> ✏️ Editar y Recibir Cajas
        </label>
        <label class="perm-check" style="background: #fef2f2; border-color: #fecaca;">
          <input type="checkbox" :checked="Boolean(permisos.eliminar)" @change="actualizar('eliminar', $event)" /> 🗑️ Eliminar Registros/Fotos
        </label>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue';
import { permisosPlantilla } from '../composables/permisos';

const props = defineProps({
  modelValue: { type: Object, default: () => ({}) },
  rol: { type: String, default: 'visor' }
});

const emit = defineEmits(['update:modelValue']);

const permisos = computed(() => props.modelValue || {});

const actualizar = (clave, event) => {
  emit('update:modelValue', {
    ...permisos.value,
    [clave]: Boolean(event.target.checked)
  });
};

const aplicar = (tipo) => {
  emit('update:modelValue', permisosPlantilla(tipo));
};
</script>

<style scoped>
.perm-check {
  display: flex;
  align-items: center;
  gap: 8px;
  background: white;
  border: 1px solid #e2e8f0;
  padding: 8px 10px;
  border-radius: 6px;
  font-size: 13px;
  cursor: pointer;
  margin: 0;
}
.perm-check input { width: 16px; height: 16px; cursor: pointer; }
</style>
