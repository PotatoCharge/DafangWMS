<template>
  <div class="card fade-in">
    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; flex-wrap: wrap; gap: 10px;">
      <h2 style="margin: 0;">📦 Control de Inventario y Recepción</h2>
    </div>

    <!-- 1. SELECTOR DE CONTENEDOR -->
    <div style="background: #f8fafc; border: 1px solid #e2e8f0; padding: 20px; border-radius: 8px; margin-bottom: 20px;">
      <label style="font-weight: bold; color: #0f172a; display: block; margin-bottom: 10px; font-size: 15px;">
        Selecciona un Contenedor para iniciar la recepción física:
      </label>
      <select v-model="contenedorSeleccionado" class="text-input" style="max-width: 400px; font-size: 16px; padding: 10px; font-weight: bold; color: #0369a1;">
        <option value="">-- Seleccione un Contenedor --</option>
        <option v-for="c in contenedoresOpciones" :key="c.id" :value="c.numero_interno">
          Contenedor: {{ c.numero_interno }} ({{ c.estado }})
        </option>
      </select>
    </div>

    <!-- 2. MANIFIESTO OPERATIVO -->
    <div v-if="contenedorSeleccionado" class="fade-in">

      <!-- AVISO DE BLOQUEO SI EL CONTENEDOR ESTÁ EN TRÁNSITO -->
      <div v-if="contenedorEnTransito" style="background: #fef08a; color: #854d0e; border: 2px solid #eab308; padding: 15px 20px; border-radius: 8px; margin-bottom: 20px; display: flex; align-items: center; gap: 15px;">
        <span style="font-size: 28px;">⚠️</span>
        <div>
          <strong style="font-size: 15px;">Este contenedor figura "En Tránsito"</strong>
          <p style="margin: 4px 0 0 0; font-size: 13px;">
            Para poder realizar el inventario físico, ve primero al módulo <strong>🚢 Contenedores</strong> y cambia el estado del contenedor <strong>{{ contenedorSeleccionado }}</strong> a <strong>"Recibida"</strong> (las facturas pasarán automáticamente a <em>"Por Confirmar"</em>).
          </p>
        </div>
      </div>
      
      <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #e2e8f0; padding-bottom: 10px; margin-bottom: 15px; flex-wrap: wrap; gap: 10px;">
        <h3 style="margin: 0; color: #0c4a6e;">Manifiesto Operativo: {{ contenedorSeleccionado }}</h3>
        <input type="text" v-model="filtroCliente" placeholder="🔍 Filtrar cliente o factura..." class="text-input" style="max-width: 300px;" />
      </div>

      <!-- AGRUPACIÓN POR CLIENTE -->
      <div v-for="(grupo, clave) in facturasAgrupadasPorCliente" :key="clave" class="card" style="padding: 0; overflow: hidden; margin-bottom: 35px; border: 1px solid #bae6fd; border-top: 5px solid #0284c7; box-shadow: 0 8px 20px rgba(0,0,0,0.08);">
        
        <!-- ENCABEZADO DEL CLIENTE RESALTADO -->
        <div style="background: #f0f9ff; padding: 15px 20px; border-bottom: 1px solid #bae6fd; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;">
          
          <h4 style="margin: 0; color: #0c4a6e; font-size: 18px; display: flex; align-items: center; flex-wrap: wrap;">
            <!-- Icono de Avatar Redondo -->
            <span style="background: #0284c7; color: white; border-radius: 50%; width: 34px; height: 34px; display: inline-flex; align-items: center; justify-content: center; margin-right: 12px; font-size: 16px; box-shadow: 0 2px 4px rgba(0,0,0,0.1);">👤</span>
            
            <!-- Nombre del Cliente -->
            <span class="clickable-text" style="color: #0369a1; font-weight: 800;" @click="$emit('ir-cliente', grupo.codigo_cliente)">
              {{ grupo.cliente }}
            </span> 
            
            <!-- Etiqueta del Código -->
            <span style="font-size: 12px; font-weight: bold; color: #0284c7; background: #e0f2fe; padding: 4px 12px; border-radius: 20px; margin-left: 12px; border: 1px solid #7dd3fc;">
              Cód: {{ grupo.codigo_cliente }}
            </span>
          </h4>
          
          <!-- Botón de Acción Principal (Bloqueado si el contenedor sigue En Tránsito) -->
          <span v-if="contenedorEnTransito" class="badge badge-warning" style="font-size: 13px; padding: 8px 14px;">
            🚢 En Tránsito (Recepción Bloqueada)
          </span>

          <button v-else-if="grupo.pendientes.length > 0 && permisos.editar" class="btn-success pulse-btn" style="padding: 10px 20px; font-size: 14px; box-shadow: 0 4px 10px rgba(16, 185, 129, 0.3); border: 2px solid #059669;" @click="recibirMasivo(grupo.pendientes)">
            ✔️ Recibir Todo de este Cliente
          </button>
          
          <!-- Etiqueta de Completado y Botón Revertir -->
          <div v-else-if="grupo.pendientes.length === 0" style="display: flex; gap: 10px; align-items: center;">
            <span style="font-size: 14px; padding: 8px 18px; background: #dcfce7; color: #166534; border: 2px solid #86efac; border-radius: 25px; font-weight: bold; box-shadow: 0 2px 5px rgba(0,0,0,0.05);">
              ✅ Inventario Completo
            </span>
            <button v-if="permisos.editar && !contenedorEnTransito" class="btn-outline btn-sm" style="border-color: #ef4444; color: #dc2626; padding: 8px 15px; font-size: 13px; font-weight: bold;" @click="revertirMasivo(grupo.facturas.map(f => f.id))" title="Devolver todo a Por Confirmar (0)">
              🔄 Revertir a 0
            </button>
          </div>
        </div>

        <!-- RESUMEN COMPACTO DEL CLIENTE -->
        <div style="margin: 8px 20px 10px; background: #f8fafc; padding: 6px 14px; display: flex; justify-content: flex-end; align-items: center; flex-wrap: wrap; gap: 8px;">
          <span style="font-size: 12px; color: #64748b; margin-right: auto;">
            <template v-if="filtroCliente">
              Mostrando <strong>{{ grupo.facturas.length }}</strong> de <strong>{{ grupo.totalFacturasCliente }}</strong> factura(s) del cliente
            </template>
            <template v-else>
              <strong>{{ grupo.totalFacturasCliente }}</strong> factura(s) en este contenedor
            </template>
          </span>
          <span style="font-size: 12px; font-weight: bold; color: #075985; background: #e0f2fe; border: 1px solid #7dd3fc; padding: 3px 10px; border-radius: 14px;">
            📦 Cajas esperadas: {{ grupo.totalEsperadasCliente }}
          </span>
          <span style="font-size: 12px; font-weight: bold; color: #166534; background: #dcfce7; border: 1px solid #86efac; padding: 3px 10px; border-radius: 14px;">
            ✅ Cajas recibidas: {{ grupo.totalRecibidasCliente }}
          </span>
          <span style="font-size: 12px; font-weight: bold; color: #0e7490; background: #ecfeff; border: 1px solid #a5f3fc; padding: 3px 10px; border-radius: 14px;">
            📐 CBM total: {{ grupo.totalCbmCliente.toFixed(3) }} m³
          </span>
        </div>
        
        <div class="table-responsive">
          <table class="items-table" style="margin: 0;">
            <thead>
              <tr>
                <th>N° Factura</th>
                <th class="text-center">Esp. (China)</th>
                <th class="text-center">Rec. (Almacén)</th>
                <th>Estado</th>
                <th class="text-right">Acción</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="fac in grupo.facturas" :key="fac.id">
                
                <!-- FILA DE LA FACTURA -->
                <tr style="background-color: #f8fafc;">
                  <td class="font-bold highlight-blue" title="Toca para ver detalles">
                    <span class="clickable-text" @click="toggleFactura(fac.id)">
                      {{ fac.numero_factura }}
                      <span style="font-size: 10px; color: #64748b; margin-left: 5px;">{{ facturasExpandidas.includes(fac.id) ? '▼' : '▶' }} Detalles</span>
                    </span>
                    
                    <!-- NUEVOS BOTONES DE ATAJO -->
                    <button v-if="permisos.editar" @click.stop="abrirEdicionFactura(fac.id)" class="btn-outline btn-sm" style="margin-left: 10px; padding: 2px 6px; font-size: 10px; background: white; border-color: #0ea5e9; color: #0284c7;">✏️ Editar</button>
                    <button v-if="fac.foto_factura_url && permisos.ver_foto_factura" @click.stop="$emit('abrir-modal', fac.foto_factura_url)" class="btn-outline btn-sm" style="margin-left: 6px; padding: 2px 6px; font-size: 10px; background: white;">📷 Foto</button>

                    <div v-if="fac.notas_faltante" style="font-size: 11px; background:#fef08a; padding: 2px 4px; border-radius: 4px; margin-top:4px; max-width: 150px; color: #854d0e;">
                      ⚠️ {{ fac.notas_faltante }}
                    </div>
                  </td>
                  <td class="text-center font-bold" style="font-size: 16px;">{{ fac.cantidad_esperada }}</td>
                  
                  <!-- Lógica de 3 colores: Rojo (Faltante), Verde (Exacto), Amarillo Ámbar (Sobrante) -->
                  <td class="text-center font-bold" style="font-size: 16px;" :style="
                    fac.cantidad_recibida > fac.cantidad_esperada ? 'color:#d97706;' : 
                    (fac.cantidad_recibida < fac.cantidad_esperada && fac.estado_llegada !== 'En Tránsito' ? 'color:#ef4444;' : 'color:#059669;')
                  ">
                    {{ fac.cantidad_recibida || 0 }}
                  </td>
                  
                  <td>
                    <span class="badge" :style="getBadgeStyle(fac.estado_llegada)">{{ fac.estado_llegada }}</span>
                  </td>
                  <td class="text-right">
                    <template v-if="permisos.editar && !contenedorEnTransito && fac.estado_llegada !== 'En Tránsito'">
                      <button v-if="['Por Confirmar', 'Llegada Parcial', 'No Recibido'].includes(fac.estado_llegada)" class="btn-outline btn-sm" style="border-color: #10b981; color: #059669; margin-bottom: 4px; margin-right: 4px;" @click="recibirMasivo([fac.id])" title="Marcar esta factura como recibida completa">
                        ✔️ Recibir Todo
                      </button>

                      <!-- NUEVO BOTÓN: NO RECIBIDO (Cuando no llegó ninguna caja de esta factura) -->
                      <button v-if="['Por Confirmar', 'Llegada Parcial'].includes(fac.estado_llegada) && (fac.cantidad_despachada || 0) === 0" class="btn-outline btn-sm" style="border-color: #dc2626; color: #dc2626; background: #fef2f2; margin-bottom: 4px; margin-right: 4px;" @click="marcarNoRecibido(fac)" title="Marcar factura como No Recibido (0 cajas)">
                        ❌ No Recibido
                      </button>

                      <!-- Mostrar botón revertir si ya se recibió algo o si está marcada como No Recibido y AÚN NO se ha despachado -->
                      <button v-if="(fac.cantidad_recibida > 0 || fac.estado_llegada === 'No Recibido') && (fac.cantidad_despachada || 0) === 0" class="btn-outline btn-sm" style="border-color: #ef4444; color: #dc2626;" @click="revertirMasivo([fac.id])" title="Devolver a Por Confirmar (0)">
                        🔄 Revertir a 0
                      </button>
                    </template>
                    <span v-else-if="contenedorEnTransito || fac.estado_llegada === 'En Tránsito'" class="text-muted" style="font-size: 11px;">
                      En Tránsito
                    </span>
                  </td>
                </tr>

                <!-- SUB-TABLA DE ÍTEMS CON RECEPCIÓN INDIVIDUAL -->
                <tr>
                  <td colspan="5" style="padding: 0; border-bottom: 2px solid #cbd5e1;">
                    <table style="width: 100%; border-collapse: collapse; background: white; font-size: 13px;">
                      <thead>
                        <tr style="background: #f1f5f9;">
                          <th style="padding: 4px; font-size: 11px;" class="text-center">Esp.</th>
                          <th style="padding: 4px; font-size: 11px;" class="text-center">Rec.</th>
                          <th style="padding: 4px; font-size: 11px;">Descripción</th>
                          <th style="padding: 4px; font-size: 11px;" class="text-center">Medidas</th>
                          <th style="padding: 4px; font-size: 11px;" class="text-center">Foto</th>
                          <th style="padding: 4px; font-size: 11px;" class="text-center">Acciones</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr v-for="item in fac.items" :key="item.id">
                          <td style="width: 60px; text-align: center; border-right: 1px dashed #e2e8f0; padding: 6px; color: #0f172a;">
                            <strong>{{ item.cantidad }} und</strong>
                          </td>
                          <td style="width: 60px; text-align: center; border-right: 1px dashed #e2e8f0; padding: 6px;">
                            <input type="number" v-model="item.cantidad_recibida" :disabled="!permisos.editar || contenedorEnTransito || fac.estado_llegada === 'En Tránsito'" class="text-input" style="padding: 4px; font-size: 12px; width: 50px; text-align: center;" :min="0" />
                          </td>
                          <td style="padding: 6px; border-right: 1px dashed #e2e8f0; color: #475569;">
                            {{ item.descripcion_traducida }}
                            <span v-if="item.descripcion_original" style="font-size: 11px; color: #94a3b8; display: block;">{{ item.descripcion_original }}</span>
                          </td>
                          <td style="width: 150px; text-align: center; color: #64748b; padding: 6px; border-right: 1px dashed #e2e8f0;">
                            {{ item.medidas_caja || 'Sin medidas' }}
                          </td>
                          <td style="width: 60px; text-align: center; padding: 6px; border-right: 1px dashed #e2e8f0;">
                            <button v-if="item.foto_articulo_url && permisos.ver_foto_item" @click="$emit('abrir-modal', item.foto_articulo_url)" class="thumbnail-link">📷 Ver</button>
                            <span v-else class="text-muted" style="font-size: 11px;">N/A</span>
                          </td>
                          
                          <!-- BOTONES INTERACTIVOS DE GUARDAR Y EDITAR -->
                          <td style="width: 110px; text-align: center; padding: 6px;">
                            <template v-if="permisos.editar">
                              <button v-if="!contenedorEnTransito && fac.estado_llegada !== 'En Tránsito'" class="btn-success btn-sm w-full" 
                                      @click="guardarRecepcionItem(item)"
                                      :disabled="estadosBoton[item.id] === 'guardando'"
                                      :style="estadosBoton[item.id] === 'guardado' ? 'background-color: #059669;' : ''"
                                      style="transition: background-color 0.3s ease;">
                                <span v-if="estadosBoton[item.id] === 'guardando'">⏳...</span>
                                <span v-else-if="estadosBoton[item.id] === 'guardado'">✅ ¡Listo!</span>
                                <span v-else>💾 Guardar</span>
                              </button>
                              
                              <!-- NUEVO BOTÓN DE ATAJO PARA EDITAR ÍTEM -->
                              <button class="btn-outline btn-sm w-full" style="margin-top: 5px; padding: 4px; font-size: 11px;" @click="abrirEdicionItem(fac.id, item.id)">
                                ✏️ Editar Ítem
                              </button>
                            </template>

                            <div v-if="item.cantidad_recibida >= item.cantidad && estadosBoton[item.id] !== 'guardando'" style="margin-top: 4px;">
                              <span class="text-emerald" style="font-size: 10px; font-weight: bold;">100% OK {{ item.cantidad_recibida > item.cantidad ? 'o +' : '' }}</span>
                            </div>
                          </td>
                        </tr>
                        <tr v-if="fac.items.length === 0">
                          <td colspan="6" class="text-muted text-center" style="padding: 8px;">Sin ítems registrados.</td>
                        </tr>
                      </tbody>
                    </table>
                  </td>
                </tr>
                
                <!-- ACORDEÓN: TARJETA FACTURA -->
                <tr v-if="facturasExpandidas.includes(fac.id)">
                  <td colspan="5" style="padding: 0; background-color: #f8fafc; border-bottom: 3px solid #94a3b8;">
                    <div style="padding: 20px; border-left: 4px solid #0ea5e9;">
                      <TarjetaFactura 
                        :factura="fac" 
                        :backend-url="backendUrl"
                        :puede-editar="Boolean(permisos.editar)"
                        :puede-eliminar="Boolean(permisos.eliminar)"
                        :abrir-en-edicion="facturaAEditar === fac.id"
                        :abrir-item-edicion="itemAEditar === itemAEditarId ? itemAEditarId : null"
                        @recargar="$emit('recargar')"
                        @abrir-modal="$emit('abrir-modal',$event)"
                        @ir-cliente="$emit('ir-cliente',$event)"
                      />
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </div>

      <div v-if="Object.keys(facturasAgrupadasPorCliente).length === 0" class="empty-state">
        <p>No se encontraron facturas pendientes o que coincidan con la búsqueda.</p>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, watch } from 'vue';
import { storeToRefs } from 'pinia';
import { useDataStore } from '../stores/data';
import axios from 'axios';
import TarjetaFactura from './TarjetaFactura.vue'; 

const data = useDataStore();
const { contenedoresOpciones } = storeToRefs(data);

const props = defineProps({
  backendUrl: String,
  permisos: { type: Object, default: () => ({}) }
});

const emit = defineEmits(['recargar', 'ir-cliente', 'abrir-modal']);

const contenedorSeleccionado = ref('');
const contenedorDetalle = ref(null);
const cargandoDetalle = ref(false);
const filtroCliente = ref('');
const facturasExpandidas = ref([]);
const estadosBoton = ref({});

// Variables para forzar edición a distancia
const facturaAEditar = ref(null);
const itemAEditar = ref(null);
const itemAEditarId = ref(null);

const cargarDetalleContenedor = async () => {
  if (!contenedorSeleccionado.value) {
    contenedorDetalle.value = null;
    return;
  }
  cargandoDetalle.value = true;
  contenedorDetalle.value = null;
  try {
    const { data: detalle } = await axios.get(
      `${props.backendUrl}/api/inventario/contenedor/${contenedorSeleccionado.value}`
    );
    contenedorDetalle.value = detalle;
  } catch (err) {
    alert(err.response?.data?.detail || 'Error al cargar el contenedor.');
  } finally {
    cargandoDetalle.value = false;
  }
};

const recargar = async () => {
  try {
    await data.cargarOpcionesContenedores();
  } catch (error) {
    console.error('Error cargando opciones de contenedores:', error);
  }
  await cargarDetalleContenedor();
};

watch(contenedorSeleccionado, cargarDetalleContenedor);

onMounted(() => {
  data.cargarOpcionesContenedores().catch((error) => {
    console.error('Error cargando opciones de contenedores:', error);
  });
});

// Detecta si el contenedor seleccionado sigue En Tránsito
const contenedorEnTransito = computed(() => {
  if (!contenedorSeleccionado.value) return false;
  const cont = contenedoresOpciones.value.find(c => c.numero_interno === contenedorSeleccionado.value);
  return cont ? cont.estado === 'En Tránsito' : false;
});

const toggleFactura = (id) => {
  if (!facturasExpandidas.value.includes(id)) {
    facturaAEditar.value = null; 
    itemAEditar.value = null;
    facturasExpandidas.value.push(id);
  } else {
    facturasExpandidas.value.splice(facturasExpandidas.value.indexOf(id), 1);
  }
};

// MÉTODOS DE ATAJO
const abrirEdicionFactura = (idFactura) => {
  facturaAEditar.value = null; 
  setTimeout(() => {
    facturaAEditar.value = idFactura;
    itemAEditar.value = null;
    if (!facturasExpandidas.value.includes(idFactura)) {
      facturasExpandidas.value.push(idFactura);
    }
  }, 10); 
};

const abrirEdicionItem = (idFactura, idItem) => {
  itemAEditar.value = null; 
  setTimeout(() => {
    facturaAEditar.value = null;
    itemAEditar.value = idItem;
    itemAEditarId.value = idItem; 
    if (!facturasExpandidas.value.includes(idFactura)) {
      facturasExpandidas.value.push(idFactura);
    }
  }, 10);
};

const getBadgeStyle = (estado) => {
  if (estado === 'En Tránsito') return 'background-color: #fef08a; color: #854d0e; padding: 4px 10px; border-radius: 20px; font-size: 12px; font-weight: bold;';
  if (estado === 'Por Confirmar') return 'background-color: #bae6fd; color: #075985; padding: 4px 10px; border-radius: 20px; font-size: 12px; font-weight: bold;';
  if (estado === 'Llegada Parcial') return 'background-color: #ffedd5; color: #c2410c; padding: 4px 10px; border-radius: 20px; font-size: 12px; font-weight: bold;';
  if (estado === 'No Recibido') return 'background-color: #fee2e2; color: #991b1b; padding: 4px 10px; border-radius: 20px; font-size: 12px; font-weight: bold; border: 1px solid #f87171;';
  if (estado === 'Recibida' || estado === 'Entregado') return 'background-color: #bbf7d0; color: #166534; padding: 4px 10px; border-radius: 20px; font-size: 12px; font-weight: bold;';
  if (estado === 'Despacho Parcial') return 'background-color: #f3e8ff; color: #7e22ce; padding: 4px 10px; border-radius: 20px; font-size: 12px; font-weight: bold;';
  if (estado === 'En Carga') return 'background-color: #fef3c7; color: #b45309; padding: 4px 10px; border-radius: 20px; font-size: 12px; font-weight: bold; border: 1px solid #f59e0b;';
  return 'background-color: #e2e8f0; color: #475569; padding: 4px 10px; border-radius: 20px; font-size: 12px; font-weight: bold;';
};

const facturasDelContenedor = computed(() => {
  if (!contenedorSeleccionado.value) return [];
  return contenedorDetalle.value?.facturas || [];
});

const facturasAgrupadasPorCliente = computed(() => {
  const grupos = {};
  const q = filtroCliente.value.toLowerCase();
  
  facturasDelContenedor.value.forEach(fac => {
    const clave = `${fac.cliente} (${fac.codigo_cliente})`;
    if (!grupos[clave]) {
      grupos[clave] = {
        cliente: fac.cliente,
        codigo_cliente: fac.codigo_cliente,
        facturas: [],
        pendientes: [],
        totalFacturasCliente: 0,
        totalEsperadasCliente: 0,
        totalRecibidasCliente: 0,
        totalCbmCliente: 0
      };
    }

    // Los totales del cliente se acumulan con todas sus facturas del contenedor,
    // sin importar el filtro de búsqueda.
    grupos[clave].totalFacturasCliente += 1;
    grupos[clave].totalEsperadasCliente += fac.cantidad_esperada || 0;
    grupos[clave].totalRecibidasCliente += fac.cantidad_recibida || 0;
    grupos[clave].totalCbmCliente += fac.cbm_total || 0;

    if (q && !fac.cliente.toLowerCase().includes(q) && !fac.codigo_cliente.toLowerCase().includes(q) && !fac.numero_factura.toLowerCase().includes(q)) {
        return; 
    }

    grupos[clave].facturas.push(fac);
    
    if (['En Tránsito', 'Por Confirmar', 'Llegada Parcial'].includes(fac.estado_llegada)) {
      grupos[clave].pendientes.push(fac.id);
    }
  });

  // Ocultar clientes que no tienen ninguna factura que coincida con la búsqueda.
  Object.keys(grupos).forEach(clave => {
    if (grupos[clave].facturas.length === 0) {
      delete grupos[clave];
    }
  });

  return grupos;
});

const recibirMasivo = async (factura_ids) => {
  if (contenedorEnTransito.value) {
    alert("Debes marcar primero el contenedor como 'Recibida' en el módulo de Contenedores.");
    return;
  }

  const facturasParciales = facturasDelContenedor.value.filter(
    f => factura_ids.includes(f.id) && (
      f.estado_llegada === 'Llegada Parcial' ||
      ((f.cantidad_recibida || 0) > 0 && (f.cantidad_recibida || 0) < (f.cantidad_esperada || 0))
    )
  );

  if (facturasParciales.length > 0) {
    const confirmarParciales = confirm(
      `⚠️ Atención: ${facturasParciales.length} de las facturas seleccionadas ya tienen recepción parcial registrada.\n\n` +
      `Si continúas, sus cantidades recibidas se sobreescribirán al 100% de la cantidad esperada. ¿Deseas continuar?`
    );
    if (!confirmarParciales) return;
  } else {
    if (!confirm(`¿Confirmas que contaste y recibiste físicamente en el almacén las cajas completas de esta(s) ${factura_ids.length} factura(s)?`)) return;
  }

  try {
    await axios.put(`${props.backendUrl}/api/inventario/facturas/recepcion-masiva`, { factura_ids });
    emit('recargar');
  } catch (err) {
    alert(err.response?.data?.detail || "Error procesando la recepción en inventario.");
  }
};

const revertirMasivo = async (factura_ids) => {
  if(!confirm(`¿Seguro que deseas REVERTIR A CERO (0) la recepción de esta(s) ${factura_ids.length} factura(s)? Pasarán a estatus 'Por Confirmar'.`)) return;
  try {
    await axios.put(`${props.backendUrl}/api/inventario/facturas/revertir-masiva`, { factura_ids });
    emit('recargar');
  } catch (err) {
    alert(err.response?.data?.detail || "Error al revertir la recepción.");
  }
};

const marcarNoRecibido = async (fac) => {
  if(!confirm(`¿Confirmas que NO LLEGÓ ninguna caja de la factura ${fac.numero_factura}? Se marcará con estatus 'No Recibido' y 0 cajas.`)) return;
  try {
    await axios.put(`${props.backendUrl}/api/inventario/factura/${fac.id}/no-recibido`);
    emit('recargar');
  } catch (err) {
    alert(err.response?.data?.detail || "Error al marcar la factura como No Recibido.");
  }
};

const guardarRecepcionItem = async (item) => {
  if (contenedorEnTransito.value) {
    alert("Debes marcar primero el contenedor como 'Recibida' en el módulo de Contenedores.");
    return;
  }
  estadosBoton.value[item.id] = 'guardando';
  try {
    await axios.put(`${props.backendUrl}/api/inventario/item/${item.id}/recibir`, {
      cantidad_recibida: item.cantidad_recibida
    });
    estadosBoton.value[item.id] = 'guardado';
    emit('recargar');
    setTimeout(() => {
      estadosBoton.value[item.id] = null;
    }, 2000);
  } catch (err) {
    estadosBoton.value[item.id] = null;
    alert(err.response?.data?.detail || "Error al guardar la recepción del ítem.");
  }
};

defineExpose({ recargar });
</script>