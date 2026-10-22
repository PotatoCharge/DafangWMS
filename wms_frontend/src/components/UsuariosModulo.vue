<template>
  <div class="card fade-in">
    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; flex-wrap: wrap; gap: 10px;">
      <div>
        <h2 style="margin: 0;">🔐 Administración de Usuarios y Permisos Modulares</h2>
        <p class="text-slate" style="margin: 5px 0 0 0; font-size: 14px;">
          Configura permisos y asocia múltiples códigos si el usuario es un Broker.
        </p>
      </div>
      <button class="btn-primary" @click="abrirModalCrear">➕ Nuevo Usuario</button>
    </div>

    <!-- TABLA DE USUARIOS -->
    <div class="table-responsive">
      <table class="items-table">
        <thead>
          <tr>
            <th>ID</th>
            <th>Usuario</th>
            <th>Rol Base</th>
            <th>Permisos Activos</th>
            <th>Clientes / Brokers Asignados</th>
            <th>Estado</th>
            <th>Acciones</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="u in listaUsuarios" :key="u.id">
            <td class="font-bold">{{ u.id }}</td>
            <td class="font-bold highlight-blue">{{ u.username }}</td>
            <td>
              <span v-if="u.rol === 'admin'" class="badge badge-info">👑 Admin Total</span>
              <span v-else-if="u.rol === 'visor'" class="badge badge-warning">🛠️ Personalizado</span>
              <span v-else class="badge badge-success">👤 Cliente/Broker</span>
            </td>
            <td>
              <span v-if="u.rol === 'admin'" class="badge badge-info">✨ Todos los permisos</span>
              <div v-else style="display: flex; gap: 4px; flex-wrap: wrap; max-width: 250px;">
                <span v-for="etiqueta in obtenerEtiquetasPermisos(u.permisos)" :key="etiqueta" class="badge" style="background: #e2e8f0; color: #1e293b; font-size: 11px;">
                  {{ etiqueta }}
                </span>
              </div>
            </td>
            <td>
              <div v-if="u.codigo_cliente_asignado" style="display: flex; gap: 4px; flex-wrap: wrap; max-width: 280px;">
                <span v-for="cod in u.codigo_cliente_asignado.split(',')" :key="cod" style="background: #e0f2fe; color: #0369a1; border: 1px solid #7dd3fc; padding: 4px 8px; border-radius: 12px; font-size: 11px; font-weight: bold;">
                  {{ cod.trim() }}
                </span>
              </div>
              <span v-else class="text-muted">Acceso Global</span>
            </td>
            <td>
              <span class="badge" :class="u.activo ? 'badge-success' : 'error'">
                {{ u.activo ? 'Activo' : 'Inactivo' }}
              </span>
            </td>
            <td style="white-space: nowrap;">
              <button class="btn-outline btn-sm" style="margin-right: 6px;" @click="abrirModalEditar(u)">✏️ Configurar</button>
              <button class="btn-danger btn-sm" @click="eliminarUsuario(u)">🗑️</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <UsuarioFormModal
      v-if="modalAbierto"
      :modo="modo"
      :usuario="usuarioEditando"
      :guardando="guardando"
      @cerrar="cerrarModal"
      @guardar="guardarUsuario"
    />
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue';
import axios from 'axios';
import UsuarioFormModal from './UsuarioFormModal.vue';
import { obtenerEtiquetasPermisos } from '../composables/permisos';

const props = defineProps({
  backendUrl: String
});

const listaUsuarios = ref([]);
const modalAbierto = ref(false);
const modo = ref('crear');
const usuarioEditando = ref(null);
const guardando = ref(false);

const cargarUsuarios = async () => {
  try {
    const res = await axios.get(`${props.backendUrl}/api/auth/usuarios`);
    listaUsuarios.value = res.data;
  } catch (err) { console.error("Error cargando usuarios:", err); }
};

onMounted(() => cargarUsuarios());
defineExpose({ cargarUsuarios });

const abrirModalCrear = () => {
  modo.value = 'crear';
  usuarioEditando.value = null;
  modalAbierto.value = true;
};

const abrirModalEditar = (u) => {
  modo.value = 'editar';
  usuarioEditando.value = u;
  modalAbierto.value = true;
};

const cerrarModal = () => {
  modalAbierto.value = false;
  usuarioEditando.value = null;
};

const guardarUsuario = async (payload) => {
  guardando.value = true;
  try {
    if (modo.value === 'crear') {
      await axios.post(`${props.backendUrl}/api/auth/usuarios`, payload);
    } else {
      await axios.put(`${props.backendUrl}/api/auth/usuarios/${payload.id}`, payload);
    }
    cerrarModal();
    await cargarUsuarios();
  } catch (err) {
    alert(err.response?.data?.detail || "Error al guardar el usuario.");
  } finally {
    guardando.value = false;
  }
};

const eliminarUsuario = async (u) => {
  if (!confirm(`⚠️ ¿Seguro que deseas eliminar al usuario '${u.username}'?`)) return;
  try {
    await axios.delete(`${props.backendUrl}/api/auth/usuarios/${u.id}`);
    await cargarUsuarios();
  } catch (err) { alert(err.response?.data?.detail || "Error al eliminar el usuario."); }
};
</script>
