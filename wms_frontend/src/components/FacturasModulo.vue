<template>
  <div class="card fade-in">
    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; flex-wrap: wrap; gap: 10px;">
      <h2 style="margin: 0;">🧾 {{ subVistaFacturas === 'lista' ? 'Historial de Facturas' : 'Registro Manual' }}</h2>
      <button v-if="subVistaFacturas === 'lista' && (esAdmin || permisos.crear)" class="btn-primary" @click="abrirFormularioManual()">➕ Nueva Factura Manual</button>
      <button v-else-if="subVistaFacturas !== 'lista'" class="btn-outline" @click="subVistaFacturas = 'lista'">⬅️ Volver al Historial</button>
    </div>

    <!-- SUB-VISTA: LISTA DE FACTURAS -->
    <div v-if="subVistaFacturas === 'lista'" class="fade-in">
      
      <!-- PANEL DE FILTROS AVANZADOS -->
      <div class="filter-panel" style="background: #f8fafc; border: 1px solid #e2e8f0; padding: 15px; border-radius: 8px; margin-bottom: 20px; display: flex; gap: 15px; flex-wrap: wrap; align-items: flex-end;">
        
        <div style="flex: 1; min-width: 200px;">
          <label style="font-size: 12px; color: #64748b; font-weight: bold; margin-bottom: 5px; display: block;">Búsqueda Global:</label>
          <input type="text" v-model="filtroBusqueda" placeholder="🔍 N° Factura, Cliente, Código, Descripción..." class="text-input" />
        </div>

        <div style="width: 280px; max-width: 100%;">
          <label style="font-size: 12px; color: #64748b; font-weight: bold; margin-bottom: 5px; display: block;">Cliente:</label>
          <ClienteFiltroSelect
            v-model="filtroCliente"
            :clientes="clientesDisponibles"
            placeholder="🔍 Buscar cliente por código o nombre..."
          />
        </div>
        
        <div style="width: 150px;">
          <label style="font-size: 12px; color: #64748b; font-weight: bold; margin-bottom: 5px; display: block;">Contenedor:</label>
          <select v-model="filtroContenedor" class="text-input">
            <option value="">Todos</option>
            <option v-for="cont in contenedoresDisponibles" :key="cont" :value="cont">{{ cont }}</option>
          </select>
        </div>
        
        <div style="width: 200px;">
          <label style="font-size: 12px; color: #64748b; font-weight: bold; margin-bottom: 5px; display: block;">Filtrar por Estado:</label>
          <select v-model="filtroEstado" class="text-input">
            <option value="">Todos los Estados</option>
            <option value="En Tránsito">En Tránsito</option>
            <option value="Por Confirmar">Por Confirmar</option>
            <option value="Llegada Parcial">Llegada Parcial</option>
            <option value="No Recibido">No Recibido</option>
            <option value="Recibida">Recibida</option>
            <option value="En Carga">En Carga</option>
            <option value="Despacho Parcial">Despacho Parcial</option>
            <option value="Entregado">Entregado</option>
          </select>
        </div>
        
        <button v-if="filtroBusqueda || filtroEstado || filtroContenedor || filtroCliente" class="btn-outline" @click="limpiarFiltros" style="height: 42px;">🧹 Limpiar</button>
      </div>
      
      <!-- CONTENEDOR DE TARJETAS PAGINADAS POR EL SERVIDOR -->
      <div v-if="listaFacturas.length > 0" class="results-container">
        <TarjetaFactura 
          v-for="factura in listaFacturas" 
          :key="factura.id" 
          :factura="factura" 
          :backend-url="backendUrl"
          :puede-editar="esAdmin || Boolean(permisos.editar)"
          :puede-eliminar="esAdmin || Boolean(permisos.eliminar)"
          @recargar="$emit('recargar')"
          @abrir-modal="$emit('abrir-modal',$event)"
          @ir-cliente="$emit('ir-cliente',$event)"
          @ir-contenedor="$emit('ir-contenedor',$event)"
        />

        <Paginador
          :pagina="facturasPagina"
          :total="facturasTotal"
          :por-pagina="facturasPorPagina"
          :cantidad="listaFacturas.length"
          :cargando="cargandoFacturas"
          @cambiar="recargar"
        />
      </div>
      <div v-else-if="cargandoFacturas" class="alert empty-alert">Cargando facturas...</div>
      <div v-else class="alert empty-alert">No se encontraron facturas con estos filtros.</div>
    </div>

    <!-- SUB-VISTA: FORMULARIO MANUAL GENERAL -->
    <div v-else-if="subVistaFacturas === 'manual' && (esAdmin || permisos.crear)" class="fade-in">
      <p class="text-slate mb-15">Registra una factura rápidamente sin necesidad de un Excel.</p>
      <FormularioFacturaManual
        :backend-url="backendUrl"
        @guardado="alGuardarFacturaManual"
      />
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue';
import { storeToRefs } from 'pinia';
import { useDataStore } from '../stores/data';
import { useDebouncedValue } from '../composables/useDebouncedValue';
import TarjetaFactura from './TarjetaFactura.vue'; 
import FormularioFacturaManual from './FormularioFacturaManual.vue';
import ClienteFiltroSelect from './ClienteFiltroSelect.vue';
import Paginador from './Paginador.vue';

const data = useDataStore();
const {
  facturas: listaFacturas,
  facturasTotal,
  facturasPagina,
  facturasPorPagina,
  facturasOpciones,
  facturasClientesOpciones,
  cargandoFacturas
} = storeToRefs(data);

const props = defineProps({
  backendUrl: String,
  esAdmin: { type: Boolean, default: false },
  permisos: { type: Object, default: () => ({}) }
});

const emit = defineEmits(['recargar', 'abrir-modal', 'ir-cliente', 'ir-contenedor']);

const subVistaFacturas = ref('lista');

// --- ESTADOS DE FILTRO ---
const filtroBusqueda = ref(data.facturasFiltros.q || '');
const filtroEstado = ref(data.facturasFiltros.estado || '');
const filtroContenedor = ref(data.facturasFiltros.contenedor || '');
const filtroCliente = ref(data.facturasFiltros.cliente || '');
const filtroBusquedaDebounced = useDebouncedValue(filtroBusqueda, 250);

const contenedoresDisponibles = computed(() => {
  if (facturasOpciones.value.length > 0) return facturasOpciones.value;
  return [...new Set(
    listaFacturas.value.map(f => f.contenedor).filter(c => c && c !== 'S/N')
  )].sort();
});

const clientesDisponibles = computed(() => {
  if (facturasClientesOpciones.value.length > 0) return facturasClientesOpciones.value;

  // Si el endpoint de opciones no responde, al menos se puede filtrar por los
  // clientes que aparecen en la página actual.
  const mapa = new Map();
  listaFacturas.value.forEach(fac => {
    if (!fac.codigo_cliente || fac.codigo_cliente === 'N/A') return;
    if (!mapa.has(fac.codigo_cliente)) {
      mapa.set(fac.codigo_cliente, {
        codigo: fac.codigo_cliente,
        nombre: fac.cliente || ''
      });
    }
  });
  return [...mapa.values()].sort((a, b) =>
    a.nombre.localeCompare(b.nombre) || a.codigo.localeCompare(b.codigo)
  );
});

const recargar = (page = facturasPagina.value) => {
  return data.cargarFacturas({
    page,
    q: filtroBusqueda.value,
    estado: filtroEstado.value,
    contenedor: filtroContenedor.value,
    cliente: filtroCliente.value
  }).catch((error) => {
    console.error('Error cargando facturas:', error);
  });
};

watch([filtroBusquedaDebounced, filtroEstado, filtroContenedor, filtroCliente], () => {
  recargar(1);
});

const limpiarFiltros = () => {
  filtroBusqueda.value = '';
  filtroEstado.value = '';
  filtroContenedor.value = '';
  filtroCliente.value = '';
};

// El módulo se encarga de su primera carga; App solo orquesta la navegación.
onMounted(() => {
  data.cargarOpcionesFacturas().catch((error) => {
    console.error('Error cargando opciones de facturas:', error);
  });
  if (!data.facturasCargadas) recargar(1);
});

// --- INGRESO MANUAL ---
const abrirFormularioManual = () => { subVistaFacturas.value = 'manual'; };
const alGuardarFacturaManual = () => {
  subVistaFacturas.value = 'lista';
  emit('recargar');
};
</script>