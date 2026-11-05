<template>
  <div class="card fade-in">
    <!-- VISTA 1: DIRECTORIO GENERAL -->
    <div v-if="!clienteActual">
      <h2>👥 Directorio de Clientes</h2>
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; flex-wrap: wrap; gap: 10px;">
        <input type="text" v-model="filtroClientes" placeholder="🔍 Buscar por nombre o código..." class="text-input" style="flex: 1; min-width: 250px;" />
        <button v-if="permisos.crear" class="btn-primary" @click="abrirCrearCliente">➕ Nuevo Cliente</button>
      </div>
      <div class="table-responsive">
        <table class="items-table">
          <thead><tr><th>Código</th><th>Nombre</th><th>Teléfono</th></tr></thead>
          <tbody>
            <tr v-for="c in listaClientes" :key="c.id">
              <td class="font-bold highlight-blue clickable-text" @click="$emit('ir-cliente', c.codigo)">{{ c.codigo }}</td>
              <td class="font-medium">{{ c.nombre }}</td>
              <td>{{ c.telefono || 'No registrado' }}</td>
            </tr>
            <tr v-if="listaClientes.length === 0">
              <td colspan="3" class="text-center text-muted" style="padding: 20px;">
                {{ cargandoClientes ? 'Cargando clientes...' : 'No se encontraron clientes con ese filtro.' }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <Paginador
        :pagina="clientesPagina"
        :total="clientesTotal"
        :por-pagina="clientesPorPagina"
        :cantidad="listaClientes.length"
        :cargando="cargandoClientes"
        @cambiar="recargar"
      />
    </div>

    <!-- VISTA 2: PERFIL DEL CLIENTE -->
    <div v-else class="cliente-profile fade-in">
      <button class="btn-outline" style="margin-bottom: 20px;" @click="$emit('volver-clientes')">⬅️ Volver al Directorio</button>
      
      <div class="profile-header">
        <div class="profile-avatar">👤</div>
        <div class="profile-details">
          <h3 style="margin: 0 0 8px 0;">{{ clienteActual.nombre }}</h3>
          <div class="profile-tags">
            <span class="tag-code" :class="{ 'clickable-tag': permisos.editar }" @click="permisos.editar && abrirEditarCliente(clienteActual)">
              Código: {{ clienteActual.codigo }} <template v-if="permisos.editar">✏️</template>
            </span>
            <span class="tag-phone">📞 {{ clienteActual.telefono || 'Sin teléfono' }}</span>
          </div>
          <div v-if="clienteActual.direccion" class="profile-address">📍 {{ clienteActual.direccion }}</div>
          <div v-else class="profile-address text-muted">📍 Sin dirección registrada</div>
        </div>
        <button v-if="permisos.editar" class="btn-outline btn-sm" @click="abrirEditarCliente(clienteActual)">✏️ Editar cliente</button>
      </div>
      
      <div class="client-workspace">
        <!-- SIDEBAR DE FACTURAS -->
        <div class="client-sidebar">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 15px;">
            <h4 class="sidebar-title" style="margin:0;">📦 Facturas ({{ facturasCliente.length }})</h4>
            <button v-if="permisos.crear" class="btn-primary btn-sm" @click="abrirFormularioManualCliente()">➕ Nueva</button>
          </div>
          
          <!-- PANEL DE FILTROS DEL CLIENTE -->
          <div style="display: flex; flex-direction: column; gap: 8px; margin-bottom: 15px;">
            <input type="text" v-model="filtroFacturasCliente" placeholder="🔍 Buscar factura..." class="text-input w-full" />
            <select v-model="filtroContenedorCliente" class="text-input w-full" style="font-size: 13px; padding: 8px;">
              <option value="">🚢 Todos los contenedores</option>
              <option v-for="cont in contenedoresClienteUnicos" :key="cont" :value="cont">Contenedor: {{ cont }}</option>
            </select>
          </div>

          <div class="invoice-list">
            <button v-for="fac in facturasClienteFiltradas" :key="fac.id" class="invoice-list-item" :class="{ 'active': facturaSeleccionadaCliente?.id === fac.id }" @click="seleccionarFacturaCliente(fac)">
              <span class="inv-number">N° {{ fac.numero_factura }}</span>
              <span class="inv-status" :class="fac.estado_llegada === 'En Tránsito' ? 'text-warning' : 'text-success'">{{ fac.estado_llegada }}</span>
            </button>
            <div v-if="facturasClienteFiltradas.length === 0" class="text-muted text-center" style="padding: 10px; font-size: 12px;">No hay resultados</div>
          </div>
        </div>
        
        <!-- ÁREA CENTRAL DE TRABAJO -->
        <div class="client-content">
          <div v-if="subVistaCliente === 'espera'" class="empty-state">
            <span class="emoji-icon">👈</span>
            <p>Selecciona una factura o registra una nueva.</p>
          </div>
          
          <!-- FORMULARIO MANUAL DENTRO DE CLIENTES -->
          <div v-else-if="subVistaCliente === 'manual'" class="fade-in">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 15px;">
              <h3 style="margin: 0; color: #0f172a;">➕ Registrar Factura para {{ clienteActual.nombre }}</h3>
              <button class="btn-outline btn-sm" @click="subVistaCliente = 'espera'">⬅️ Cancelar</button>
            </div>
            <FormularioFacturaManual
              :key="formularioKey"
              :backend-url="backendUrl"
              :cliente-fijo="clienteActual"
              @guardado="alGuardarFacturaCliente"
            />
          </div>

          <!-- TARJETA FACTURA -->
          <div v-else-if="subVistaCliente === 'detalle' && facturaSeleccionadaCliente" class="fade-in">
             <TarjetaFactura 
                :factura="facturaSeleccionadaCliente" 
                :backend-url="backendUrl"
                :puede-editar="Boolean(permisos.editar)"
                :puede-eliminar="Boolean(permisos.eliminar)"
                @recargar="refrescarDatosPadre"
                @abrir-modal="$emit('abrir-modal',$event)"
                @ir-contenedor="$emit('ir-contenedor',$event)"
              />
          </div>

        </div>
      </div>
    </div>

    <!-- MODAL CLIENTES -->
    <div v-if="modalClienteAbierto" class="modal-overlay" @click="cerrarModalCliente">
      <div class="modal-content form-modal" @click.stop style="width: 400px; max-width: 95%;">
        <button class="modal-close" @click="cerrarModalCliente">✖</button>
        <h3 style="margin-top: 0; border-bottom: 2px solid #f1f5f9; padding-bottom: 10px;">
          {{ modoCliente === 'crear' ? '➕ Registrar Cliente' : '✏️ Editar Cliente' }}
        </h3>
        <form @submit.prevent="guardarCliente" style="display: flex; flex-direction: column; gap: 15px; margin-top: 15px;">
          <div><label>Código del Cliente *</label><input type="text" v-model="formCliente.codigo_cliente" required class="text-input" :readonly="modoCliente === 'editar'" /></div>
          <div><label>Nombre del Cliente *</label><input type="text" v-model="formCliente.nombre" required class="text-input" /></div>
          <div><label>Teléfono</label><input type="text" v-model="formCliente.telefono" class="text-input" /></div>
          <div>
            <label>Dirección del negocio</label>
            <textarea v-model="formCliente.direccion" class="text-input" rows="2" maxlength="500" placeholder="Calle, número, ciudad, referencia..."></textarea>
          </div>
          <button type="submit" class="btn-primary w-full mt-10" style="padding: 12px;">💾 Guardar Cliente</button>
        </form>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, watch } from 'vue';
import { storeToRefs } from 'pinia';
import { useDataStore } from '../stores/data';
import { useDebouncedValue } from '../composables/useDebouncedValue';
import axios from 'axios';
import TarjetaFactura from './TarjetaFactura.vue'; 
import FormularioFacturaManual from './FormularioFacturaManual.vue';
import Paginador from './Paginador.vue';

const data = useDataStore();
const {
  clientes: listaClientes,
  clientesTotal,
  clientesPagina,
  clientesPorPagina,
  cargandoClientes
} = storeToRefs(data);

const props = defineProps({
  backendUrl: String,
  permisos: { type: Object, default: () => ({}) }
});

const emit = defineEmits(['recargar', 'abrir-modal', 'ir-contenedor', 'ir-cliente', 'volver-clientes']);

// ESTADO INTERNO DEL MÓDULO
const filtroClientes = ref(data.clientesFiltros.q || '');
const filtroClientesDebounced = useDebouncedValue(filtroClientes, 250);
const clienteActual = ref(null);
const facturasCliente = ref([]);
const filtroFacturasCliente = ref('');
const filtroFacturasClienteDebounced = useDebouncedValue(filtroFacturasCliente, 250);
const filtroContenedorCliente = ref(''); // Estado para el dropdown de contenedor
const facturaSeleccionadaCliente = ref(null);
const subVistaCliente = ref('espera');

const modalClienteAbierto = ref(false); 
const modoCliente = ref('crear'); 
const formCliente = ref({ id: null, codigo_cliente: '', nombre: '', telefono: '', direccion: '' });

const recargar = (page = clientesPagina.value) => {
  return data.cargarClientes({
    page,
    q: filtroClientes.value
  }).catch((error) => {
    console.error('Error cargando clientes:', error);
  });
};

watch(filtroClientesDebounced, () => {
  recargar(1);
});

onMounted(() => {
  if (!data.clientesCargadas) recargar(1);
});

// COMPUTADOS
const contenedoresClienteUnicos = computed(() => {
  if (!facturasCliente.value) return [];
  const contenedores = facturasCliente.value.map(f => f.contenedor).filter(c => c && c !== 'S/N');
  return [...new Set(contenedores)].sort();
});

// Filtra por texto y por contenedor simultáneamente
const facturasClienteFiltradas = computed(() => { 
  return facturasCliente.value.filter(fac => {
    const q = (filtroFacturasClienteDebounced.value || '').toLowerCase(); 
    const matchTexto = !q || String(fac.numero_factura || '').toLowerCase().includes(q) || String(fac.contenedor || '').toLowerCase().includes(q);
    const matchContenedor = !filtroContenedorCliente.value || fac.contenedor === filtroContenedorCliente.value;
    return matchTexto && matchContenedor;
  }); 
});

// GESTIÓN DEL MODAL Y CRUD DE CLIENTES
const abrirCrearCliente = () => { formCliente.value = { id: null, codigo_cliente: '', nombre: '', telefono: '', direccion: '' }; modoCliente.value = 'crear'; modalClienteAbierto.value = true; };
const abrirEditarCliente = (clienteData) => { formCliente.value = { id: clienteData.id, codigo_cliente: clienteData.codigo || clienteData.codigo_cliente, nombre: clienteData.nombre, telefono: clienteData.telefono || '', direccion: clienteData.direccion || '' }; modoCliente.value = 'editar'; modalClienteAbierto.value = true; };
const cerrarModalCliente = () => { modalClienteAbierto.value = false; };
const guardarCliente = async () => { 
  try { 
    const payload = {
      ...formCliente.value,
      direccion: (formCliente.value.direccion || '').trim() || null
    };
    if (modoCliente.value === 'crear') { await axios.post(`${props.backendUrl}/api/inventario/cliente/`, payload); } 
    else { await axios.put(`${props.backendUrl}/api/inventario/cliente/${formCliente.value.id}`, payload); } 
    modalClienteAbierto.value = false; 
    emit('recargar'); 
    if (clienteActual.value && modoCliente.value === 'editar') irACliente(formCliente.value.codigo_cliente); 
  } catch (err) { alert(err.response?.data?.detail || "Error al guardar el cliente."); } 
};

// NAVEGACIÓN INTERNA
const cerrarPerfilCliente = () => { 
  clienteActual.value = null; 
  facturaSeleccionadaCliente.value = null; 
  filtroFacturasCliente.value = ''; 
  filtroContenedorCliente.value = ''; // Limpiamos el filtro al salir
  subVistaCliente.value = 'espera'; 
};
const seleccionarFacturaCliente = (fac) => { 
  facturaSeleccionadaCliente.value = fac; subVistaCliente.value = 'detalle'; 
};

const irACliente = async (codigo) => { 
  cerrarPerfilCliente(); 
  try { 
    const response = await axios.get(`${props.backendUrl}/api/inventario/cliente/${codigo}`); 
    clienteActual.value = response.data.cliente; 
    
    // Inyectamos el nombre y código del cliente a la factura para la TarjetaFactura
    facturasCliente.value = response.data.facturas.map(fac => ({
      ...fac,
      codigo_cliente: response.data.cliente.codigo,
      cliente: response.data.cliente.nombre
    }));
    
    if(facturasCliente.value.length > 0) seleccionarFacturaCliente(facturasCliente.value[0]); 
  } catch (err) { alert("Error al cargar cliente"); } 
};

// Cuando TarjetaFactura se edite, refrescamos el perfil del cliente para ver los cambios
const refrescarDatosPadre = () => {
    emit('recargar');
    irACliente(clienteActual.value.codigo);
}

defineExpose({ irACliente, cerrarPerfilCliente });

// CREACIÓN MANUAL
const formularioKey = ref(0);
const abrirFormularioManualCliente = () => {
  facturaSeleccionadaCliente.value = null;
  formularioKey.value++;
  subVistaCliente.value = 'manual';
};

const alGuardarFacturaCliente = () => {
  emit('recargar');
  if (clienteActual.value) irACliente(clienteActual.value.codigo);
};
</script>