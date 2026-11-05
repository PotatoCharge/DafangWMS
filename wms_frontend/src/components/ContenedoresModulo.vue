<template>
  <div>
    
    <!-- SI NO ESTÁ IMPORTANDO, MOSTRAMOS LA VISTA NORMAL DE CONTENEDORES -->
    <div v-if="!mostrarImportacion" class="card fade-in">
      
      <!-- VISTA 1: RESUMEN DE CONTENEDORES -->
      <div v-if="!contenedorActual">
        <h2>🚢 Resumen de Contenedores</h2>
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; flex-wrap: wrap; gap: 10px;">
          <input type="text" v-model="filtroContenedores" placeholder="🔍 Buscar contenedor..." class="text-input" style="flex: 1; min-width: 250px;" />
          <div style="display: flex; gap: 10px; flex-wrap: wrap;">
            <button v-if="permisos.crear" class="btn-success pulse-btn" @click="mostrarImportacion = true" style="box-shadow: 0 4px 10px rgba(16, 185, 129, 0.3);">📥 Importar Excel</button>
            <button v-if="permisos.crear" class="btn-primary" @click="abrirCrearContenedor">➕ Nuevo Contenedor</button>
          </div>
        </div>
        
        <div v-for="g in gruposVisibles" :key="g.clave" class="grupo-contenedores">
          <h3 class="grupo-titulo">
            {{ g.titulo }}
            <span class="badge badge-info">{{ contenedoresTotal[g.clave] }}</span>
          </h3>
          <div class="table-responsive">
            <table class="items-table">
              <thead><tr><th>N° Contenedor Interno</th><th>Facturas</th><th>Bultos Totales</th><th>CBM Total</th><th>Estado</th></tr></thead>
              <tbody>
                <tr v-for="c in listaContenedores[g.clave]" :key="c.id">
                  <td class="font-bold highlight-blue clickable-text" @click="$emit('ir-contenedor', c.numero_interno)">{{ c.numero_interno }}</td>
                  <td class="font-bold">{{ c.total_facturas }}</td>
                  <td>{{ c.total_bultos }} bultos</td>
                  <td class="text-emerald font-bold">{{ c.total_cbm }} m³</td>
                  <td><span class="badge" :class="c.estado === 'En Tránsito' ? 'badge-warning' : 'badge-success'">{{ c.estado }}</span></td>
                </tr>
                <tr v-if="listaContenedores[g.clave].length === 0">
                  <td colspan="5" class="text-center text-muted" style="padding: 20px;">
                    {{ cargandoContenedores ? 'Cargando contenedores...' : g.vacio }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <Paginador
            :pagina="contenedoresPagina[g.clave]"
            :total="contenedoresTotal[g.clave]"
            :por-pagina="contenedoresPorPagina"
            :cantidad="listaContenedores[g.clave].length"
            :cargando="cargandoContenedores"
            :desplazar-arriba="false"
            @cambiar="(pagina) => recargarGrupo(g.clave, pagina)"
          />
        </div>
      </div>

      <!-- VISTA 2: PERFIL ADMINISTRATIVO DEL CONTENEDOR -->
      <div v-else class="fade-in">
        <button class="btn-outline" style="margin-bottom: 20px;" @click="$emit('volver-contenedores')">⬅️ Volver a Contenedores</button>
        
        <div style="background: #0f172a; color: white; padding: 20px; border-radius: 12px; margin-bottom: 20px;">
          
          <!-- EDICIÓN DEL CONTENEDOR -->
          <div v-if="contenedorEditando">
            <h3 style="margin-top: 0; color: #38bdf8;">✏️ Editar Contenedor</h3>
            <div class="grid-3">
              <div><label style="color: #94a3b8;">N° Contenedor Interno:</label><input type="text" v-model="datosEdicionContenedor.numero_interno" class="text-input" /></div>
              <div><label style="color: #94a3b8;">N° Contenedor (China):</label><input type="text" v-model="datosEdicionContenedor.serial" class="text-input" placeholder="Ej: MSMU4055158" /></div>
              <div><label style="color: #94a3b8;">Estado Global:</label><select v-model="datosEdicionContenedor.estado" class="text-input"><option value="En Tránsito">En Tránsito</option><option value="Recibida">Recibida</option></select></div>
            </div>
            <div class="edit-actions mt-10">
              <button v-if="permisos.editar" class="btn-success" @click="guardarEdicionContenedor()">💾 Guardar Cambios</button>
              <button class="btn-outline" style="background: #334155; color: white; border: none;" @click="contenedorEditando = false">❌ Cancelar</button>
              <button v-if="permisos.eliminar" class="btn-danger" style="margin-left: auto;" @click="eliminarContenedor(datosEdicionContenedor.id)">🗑️ Eliminar Contenedor Completo</button>
            </div>
          </div>
          
          <!-- VISTA DEL CONTENEDOR -->
          <div v-else style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 15px;">
            <div>
              <div style="display: flex; align-items: center; gap: 15px;">
                <h2 style="margin: 0; font-size: 24px;">N° Contenedor Interno: <span style="color: #38bdf8;">{{ contenedorActual.contenedor.numero_interno }}</span></h2>
                <button v-if="permisos.editar" class="btn-outline btn-sm" style="background: #334155; color: white; border: none;" @click="iniciarEdicionContenedor(contenedorActual.contenedor)">✏️ Editar</button>
              </div>
              <p style="margin: 5px 0 0 0; color: #94a3b8;">N° Contenedor (China): {{ contenedorActual.contenedor.serial || 'No registrado' }}</p>
            </div>
            
            <div style="display: flex; gap: 15px; align-items: center;">
               <button v-if="permisos.editar || permisos.eliminar" class="btn-outline pulse-btn" style="background:#fef3c7; border-color:#f59e0b; padding: 8px 15px; font-size: 14px;" @click="abrirGaleriaHuerfanas">
                 🖼️ Galería Huérfanas
               </button>
               
               <a :href="getDescargaUrl(`/api/inventario/contenedor/${contenedorActual.contenedor.numero_interno}/exportar-excel`)" target="_blank" class="btn-success pulse-btn" style="text-decoration: none; padding: 8px 15px; font-size: 14px;">
                 📊 Exportar Excel
               </a>
               <span class="badge" :class="contenedorActual.contenedor.estado === 'En Tránsito' ? 'badge-warning' : 'badge-success'" style="font-size: 14px; padding: 8px 15px;">{{ contenedorActual.contenedor.estado }}</span>
            </div>
          </div>
        </div>

        <div v-if="subVistaContenedor === 'detalle'">
          <div class="grid-3" style="margin-bottom: 25px;">
            <div style="background: #f0fdf4; border: 1px solid #bbf7d0; padding: 20px; border-radius: 8px; text-align: center;"><h3 style="margin: 0; color: #166534; font-size: 28px;">{{ contenedorActual.contenedor.total_bultos }}</h3><p style="margin: 5px 0 0 0; color: #15803d; font-weight: bold;">Bultos Totales</p></div>
            <div style="background: #ecfeff; border: 1px solid #a5f3fc; padding: 20px; border-radius: 8px; text-align: center;"><h3 style="margin: 0; color: #155e75; font-size: 28px;">{{ contenedorActual.contenedor.total_cbm }} m³</h3><p style="margin: 5px 0 0 0; color: #0e7490; font-weight: bold;">Volumen CBM Total</p></div>
            <div style="background: #fef2f2; border: 1px solid #fecaca; padding: 20px; border-radius: 8px; text-align: center;"><h3 style="margin: 0; color: #991b1b; font-size: 28px;">{{ contenedorActual.contenedor.total_facturas }}</h3><p style="margin: 5px 0 0 0; color: #b91c1c; font-weight: bold;">Facturas Emitidas</p></div>
          </div>
          
          <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #e2e8f0; padding-bottom: 10px; margin-bottom: 15px; flex-wrap: wrap; gap: 10px;">
            <div style="display: flex; align-items: center; gap: 15px; flex-wrap: wrap;">
              <h3 style="margin: 0; color: #0c4a6e; border: none; padding: 0;">Resumen de Facturas del Viaje</h3>
              <p class="text-muted" style="margin:0; font-size:13px;">(Ve a "📦 Inventario" para la recepción detallada)</p>
            </div>
            <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
              <input
                type="text"
                v-model="filtroFacturasContenedor"
                placeholder="🔍 Factura, cliente, código o descripción..."
                class="text-input"
                style="width: 340px; max-width: 100%;"
              />
              <button
                v-if="filtroFacturasContenedor"
                class="btn-outline btn-sm"
                @click="filtroFacturasContenedor = ''"
                title="Limpiar búsqueda"
              >
                🧹 Limpiar
              </button>
            </div>
          </div>

          <!-- TARJETA INDEPENDIENTE POR CLIENTE -->
          <div v-for="(grupo, clave) in facturasAgrupadasContenedor" :key="clave" class="card" style="padding: 0; overflow: hidden; margin-bottom: 30px; border: 1px solid #bae6fd; border-top: 5px solid #0284c7; border-radius: 12px; box-shadow: 0 8px 20px rgba(0,0,0,0.08);">
            
            <!-- ENCABEZADO DEL CLIENTE -->
            <div style="background: #f0f9ff; padding: 15px 20px; border-bottom: 1px solid #bae6fd; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;">
              <h4 style="margin: 0; color: #0c4a6e; font-size: 18px; display: flex; align-items: center; flex-wrap: wrap;">
                <span style="background: #0284c7; color: white; border-radius: 50%; width: 34px; height: 34px; display: inline-flex; align-items: center; justify-content: center; margin-right: 12px; font-size: 16px; box-shadow: 0 2px 4px rgba(0,0,0,0.1);">👤</span>
                <span class="clickable-text" style="color: #0369a1; font-weight: 800;" @click="$emit('ir-cliente', grupo.codigo_cliente)">
                  {{ grupo.cliente }}
                </span>
                <span style="font-size: 12px; font-weight: bold; color: #0284c7; background: #e0f2fe; padding: 4px 12px; border-radius: 20px; margin-left: 12px; border: 1px solid #7dd3fc;">
                  Cód: {{ grupo.codigo_cliente }}
                </span>
              </h4>
              <span style="font-size: 13px; font-weight: bold; color: #475569;">
                <template v-if="filtroFacturasContenedorDebounced">
                  Mostrando {{ grupo.facturas.length }} de {{ grupo.totalFacturasCliente }} factura(s)
                </template>
                <template v-else>
                  {{ grupo.totalFacturasCliente }} factura(s)
                </template>
              </span>
            </div>

            <div class="table-responsive">
              <table class="items-table" style="margin: 0;">
                <thead>
                  <tr><th>N° Factura</th><th class="text-center">Cajas (Esp/Rec)</th><th>CBM</th><th>Estado</th></tr>
                </thead>
                <tbody>
                  <template v-for="fac in grupo.facturas" :key="fac.id">
                    <tr>
                      <td class="font-bold highlight-blue clickable-text" @click="toggleFactura(fac.id)">
                        {{ fac.numero_factura }} <span style="font-size:10px; color:#64748b;">{{ facturasExpandidas.includes(fac.id) ? '▼' : '▶' }}</span>
                      </td>
                      <td class="text-center"><strong>{{ fac.cantidad_esperada }}</strong> / <span :style="fac.cantidad_recibida < fac.cantidad_esperada ? 'color:#ef4444;' : 'color:#059669;'">{{ fac.cantidad_recibida || 0 }}</span></td>
                      <td class="text-emerald">{{ fac.cbm_total }} m³</td>
                      <td><span class="badge" :class="fac.estado_llegada === 'En Tránsito' ? 'badge-warning' : 'badge-success'">{{ fac.estado_llegada }}</span></td>
                    </tr>
                    <tr v-if="facturasExpandidas.includes(fac.id)">
                      <td colspan="4" style="padding:0; background:#f1f5f9;">
                        <div style="padding:20px; border-left:4px solid #0ea5e9;">
                          <TarjetaFactura 
                            :factura="fac" 
                            :backend-url="backendUrl" 
                            :puede-editar="Boolean(permisos.editar)"
                            :puede-eliminar="Boolean(permisos.eliminar)"
                            @recargar="refrescarDatosPadre" 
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

            <!-- SUBTOTAL DEL CLIENTE EN ESTE CONTENEDOR -->
            <div style="background: #f8fafc; border-top: 1px solid #bae6fd; padding: 12px 20px; display: flex; justify-content: flex-end; align-items: center; flex-wrap: wrap; gap: 10px;">
              <span style="font-size: 13px; color: #475569; margin-right: auto;">
                Subtotal del cliente: <strong>{{ grupo.totalFacturasCliente }}</strong> factura(s)
              </span>
              <span style="font-size: 13px; font-weight: bold; color: #075985; background: #e0f2fe; border: 1px solid #7dd3fc; padding: 6px 14px; border-radius: 20px;">
                📦 Total cajas esperadas: {{ grupo.totalEsperadasCliente }}
              </span>
              <span style="font-size: 13px; font-weight: bold; color: #166534; background: #dcfce7; border: 1px solid #86efac; padding: 6px 14px; border-radius: 20px;">
                ✅ Total cajas recibidas: {{ grupo.totalRecibidasCliente }}
              </span>
              <span style="font-size: 13px; font-weight: bold; color: #0e7490; background: #ecfeff; border: 1px solid #a5f3fc; padding: 6px 14px; border-radius: 20px;">
                {{ grupo.totalCbmCliente.toFixed(3) }} m³
              </span>
              <span
                style="font-size: 13px; font-weight: bold; color: #92400e; background: #fef3c7; border: 1px solid #fcd34d; padding: 6px 14px; border-radius: 20px;"
                title="Suma de los kg de todas las facturas del cliente en este contenedor"
              >
                ⚖️ Total kg: {{ grupo.totalPesoCliente.toFixed(2) }} kg
              </span>
            </div>
          </div>

          <div v-if="Object.keys(facturasAgrupadasContenedor).length === 0" class="empty-state" style="min-height: auto; padding: 20px;">
            <p v-if="filtroFacturasContenedorDebounced">No se encontraron facturas que coincidan con la búsqueda.</p>
            <p v-else>No hay facturas registradas en este contenedor.</p>
          </div>
        </div>
      </div>
    </div>

    <!-- VISTA 3: PANTALLA DE IMPORTACIÓN EXCEL INCRUSTADA -->
    <ImportarExcel 
      v-if="mostrarImportacion"
      :backend-url="backendUrl" 
      @cerrar="mostrarImportacion = false" 
      @recargar="manejarRecargaDesdeImportacion" 
    />

    <!-- MODAL GALERÍA HUÉRFANAS -->
    <div v-if="modalHuerfanasAbierto" class="modal-overlay" @click="cerrarGaleriaHuerfanas">
      <div class="modal-content form-modal" @click.stop style="width: 1000px; max-width: 95%; max-height: 90vh; overflow-y: auto; background: #f1f5f9;">
        <button class="modal-close" @click="cerrarGaleriaHuerfanas">✖</button>
        <div style="background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.05); margin-bottom: 20px; width: 100%;">
          <h2 style="margin: 0; color:#0f172a;">🖼️ Galería de Fotos Huérfanas</h2>
          <p class="text-slate" style="margin: 5px 0 0 0;">Haz clic en cualquier foto para ampliarla con zoom, mira el número y selecciona a qué factura pertenece.</p>
        </div>

        <div v-if="cargandoHuerfanas" style="text-align:center; padding: 30px; font-weight: bold; color: #64748b; width: 100%;">
          ⏳ Cargando galería...
        </div>
        <div v-else-if="listaHuerfanas.length === 0" style="text-align:center; padding: 40px; background: white; border-radius: 8px; width: 100%;">
          <span style="font-size: 40px;">🎉</span>
          <h3 style="color: #059669; margin-top: 10px;">¡No hay fotos huérfanas pendientes!</h3>
          <p style="color: #64748b;">Todas las fotos han sido asignadas correctamente.</p>
        </div>
        <div v-else style="display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 20px; width: 100%;">
          <div v-for="h in listaHuerfanas" :key="`${h.id}-${h.ruta_foto}`" style="background: white; border: 1px solid #cbd5e1; padding: 15px; border-radius: 12px; box-shadow: 0 4px 6px rgba(0,0,0,0.05);">
            <img 
              :src="getArchivoUrl(h.ruta_foto)" 
              alt="huérfana" 
              class="huerfana-thumb"
              @click.stop="ampliarFotoHuerfana(h.ruta_foto)" 
              title="Clic para ampliar con Zoom" 
            />
            
            <div style="margin-top: 12px; font-size: 13px; color: #475569; display: flex; justify-content: space-between;">
              <span>OCR: <strong>{{ h.numero_ocr || 'Ilegible' }}</strong></span>
              <span>Fila: {{ h.fila_excel }}</span>
            </div>
            
            <div style="margin-top: 12px;">
              <label style="font-size: 12px; font-weight: bold; color: #0f172a; margin-bottom:4px; display:block;">Asignar a Factura:</label>
              <select v-model="seleccionFactura[h.id]" class="text-input" style="padding: 8px; font-size: 13px; font-weight: bold;">
                <option value="" disabled>-- Selecciona la Factura --</option>
                <option v-for="fac in (contenedorActual?.facturas || [])" :key="fac.id" :value="fac.id">
                  {{ fac.numero_factura }} ({{ fac.cliente }})
                </option>
              </select>
            </div>

            <div style="display: flex; gap: 8px; margin-top: 15px;">
              <button v-if="permisos.editar" class="btn-success" style="flex: 1; padding: 10px;" @click="asignarHuerfanaGlobal(h.id)" :disabled="!seleccionFactura[h.id]">
                ✅ Asignar
              </button>
              <button v-if="permisos.eliminar" class="btn-danger" style="padding: 10px 15px;" @click="descartarHuerfanaGlobal(h.id)" title="Descartar basura/error">
                🗑️
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- MODAL CREAR CONTENEDOR -->
    <div v-if="modalContenedorAbierto" class="modal-overlay" @click="cerrarModalContenedor">
      <div class="modal-content form-modal" @click.stop style="width: 400px; max-width: 95%;">
        <button class="modal-close" @click="cerrarModalContenedor">✖</button>
        <h3 style="margin-top: 0; border-bottom: 2px solid #f1f5f9; padding-bottom: 10px;">➕ Nuevo Contenedor</h3>
        <form @submit.prevent="guardarContenedor" style="display: flex; flex-direction: column; gap: 15px; margin-top: 15px;">
          <div><label>N° Contenedor Interno *</label><input type="text" v-model="formContenedor.numero_interno" required class="text-input" placeholder="Ej: 245" /></div>
          <div><label>N° Contenedor (China)</label><input type="text" v-model="formContenedor.serial" class="text-input" placeholder="Ej: MSMU4055158" /></div>
          <div><label>Estado</label><select v-model="formContenedor.estado" class="text-input"><option value="En Tránsito">En Tránsito</option><option value="Recibida">Recibida</option></select></div>
          <button type="submit" class="btn-primary w-full mt-10" style="padding: 12px;">💾 Guardar Contenedor</button>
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
import ImportarExcel from './ImportarExcel.vue';
import Paginador from './Paginador.vue';

const data = useDataStore();
const {
  contenedores: listaContenedores,
  contenedoresTotal,
  contenedoresPagina,
  contenedoresPorPagina,
  cargandoContenedores
} = storeToRefs(data);

const props = defineProps({
  backendUrl: String,
  permisos: { type: Object, default: () => ({}) }
});

const emit = defineEmits(['recargar', 'ir-cliente', 'ir-contenedor', 'abrir-modal', 'volver-contenedores']);

const getDescargaUrl = (rutaRelativa) => {
  return `${props.backendUrl}${rutaRelativa}`;
};

const getArchivoUrl = (ruta) => {
  if (!ruta) return '';
  const rutaLimpia = String(ruta).replace(/^\/+/, '').replace(/^archivos\//, '');
  return `${props.backendUrl}/archivos/${rutaLimpia}`;
};

// ESTADOS PRINCIPALES
const filtroContenedores = ref(data.contenedoresFiltros.q || '');
const filtroContenedoresDebounced = useDebouncedValue(filtroContenedores, 250);
const filtroFacturasContenedor = ref('');
const filtroFacturasContenedorDebounced = useDebouncedValue(filtroFacturasContenedor, 250);
const contenedorActual = ref(null);
const contenedorEditando = ref(false);
const datosEdicionContenedor = ref({ id: null, numero_interno: '', serial: '', estado: '' });
const subVistaContenedor = ref('detalle');
const mostrarImportacion = ref(false);

const modalContenedorAbierto = ref(false);
const formContenedor = ref({ numero_interno: '', serial: '', estado: 'En Tránsito' });

// Tablas separadas por el primer carácter del número de contenedor. La de
// "otros" solo se muestra cuando existe algún contenedor fuera de 1 y 2.
const gruposVisibles = computed(() => {
  const grupos = [
    {
      clave: '1',
      titulo: '📦 Yiwu',
      vacio: 'No hay contenedores de Yiwu con ese filtro.'
    },
    {
      clave: '2',
      titulo: '📦 Enping',
      vacio: 'No hay contenedores de Enping con ese filtro.'
    }
  ];
  if ((contenedoresTotal.value.otros || 0) > 0) {
    grupos.push({
      clave: 'otros',
      titulo: '📦 Otros contenedores',
      vacio: 'No hay otros contenedores con ese filtro.'
    });
  }
  return grupos;
});

const recargarTodos = (page = 1) => {
  return data.cargarContenedores({
    page,
    q: filtroContenedores.value
  }).catch((error) => {
    console.error('Error cargando contenedores:', error);
  });
};

const recargarGrupo = (grupo, page) => {
  return data.cargarContenedores({
    grupo,
    page,
    q: filtroContenedores.value
  }).catch((error) => {
    console.error('Error cargando contenedores:', error);
  });
};

watch(filtroContenedoresDebounced, () => {
  recargarTodos(1);
});

onMounted(() => {
  if (!data.contenedoresCargados) recargarTodos(1);
});

const facturasExpandidas = ref([]);

const toggleFactura = (id) => {
  const index = facturasExpandidas.value.indexOf(id);
  if (index > -1) facturasExpandidas.value.splice(index, 1);
  else facturasExpandidas.value.push(id);
};

// Kg de una factura; usa peso_total y cae a peso_unitario × cantidad si falta.
const pesoFacturaKg = (fac) => {
  const items = Array.isArray(fac.items) ? fac.items : [];
  return items.reduce((total, item) => {
    const pesoTotal = Number(item.peso_total) || 0;
    if (pesoTotal > 0) return total + pesoTotal;
    return total + (Number(item.peso_unitario) || 0) * (Number(item.cantidad) || 0);
  }, 0);
};

// Agrupa las facturas del contenedor por cliente y calcula sus subtotales.
const facturasAgrupadasContenedor = computed(() => {
  const grupos = {};
  const q = filtroFacturasContenedorDebounced.value.trim().toLowerCase();

  (contenedorActual.value?.facturas || []).forEach(fac => {
    const clave = `${fac.cliente} (${fac.codigo_cliente})`;
    if (!grupos[clave]) {
      grupos[clave] = {
        cliente: fac.cliente,
        codigo_cliente: fac.codigo_cliente,
        facturas: [],
        totalFacturasCliente: 0,
        totalEsperadasCliente: 0,
        totalRecibidasCliente: 0,
        totalCbmCliente: 0,
        totalPesoCliente: 0
      };
    }

    const grupo = grupos[clave];

    // Los totales siempre consideran todas las facturas del cliente en el contenedor.
    grupo.totalFacturasCliente += 1;
    grupo.totalEsperadasCliente += fac.cantidad_esperada || 0;
    grupo.totalRecibidasCliente += fac.cantidad_recibida || 0;
    grupo.totalCbmCliente += fac.cbm_total || 0;
    grupo.totalPesoCliente += pesoFacturaKg(fac);

    if (q) {
      const coincideFactura = String(fac.numero_factura || '').toLowerCase().includes(q);
      const coincideCliente = String(fac.cliente || '').toLowerCase().includes(q);
      const coincideCodigo = String(fac.codigo_cliente || '').toLowerCase().includes(q);
      const items = Array.isArray(fac.items) ? fac.items : [];
      const coincideDescripcion = items.some(item =>
        String(item.descripcion_traducida || '').toLowerCase().includes(q) ||
        String(item.descripcion_original || '').toLowerCase().includes(q)
      );

      if (!coincideFactura && !coincideCliente && !coincideCodigo && !coincideDescripcion) {
        return;
      }
    }

    grupo.facturas.push(fac);
  });

  // Ocultar clientes que no tengan ninguna factura que coincida con la búsqueda.
  Object.keys(grupos).forEach(clave => {
    if (grupos[clave].facturas.length === 0) {
      delete grupos[clave];
    }
  });

  return grupos;
});

const refrescarDatosPadre = async () => {
  emit('recargar');
  const numActual = contenedorActual.value?.contenedor?.numero_interno;
  if (numActual) {
    try {
      const response = await axios.get(`${props.backendUrl}/api/inventario/contenedor/${numActual}`);
      contenedorActual.value = response.data;
    } catch (err) {
      console.error("Error al refrescar contenedor:", err);
    }
  }
};

const manejarRecargaDesdeImportacion = () => {
  mostrarImportacion.value = false;
  emit('recargar');
};

const cerrarPerfilContenedor = () => { 
  contenedorActual.value = null; 
  contenedorEditando.value = false; 
  subVistaContenedor.value = 'detalle'; 
  facturasExpandidas.value = []; 
  filtroFacturasContenedor.value = '';
  filtroFacturasContenedorDebounced.value = '';
  mostrarImportacion.value = false;
  modalHuerfanasAbierto.value = false;
};

const irAContenedor = async (numero) => { 
  if (!numero || numero === 'S/N') return; 
  cerrarPerfilContenedor(); 
  try { 
    const response = await axios.get(`${props.backendUrl}/api/inventario/contenedor/${numero}`); 
    contenedorActual.value = response.data; 
    subVistaContenedor.value = 'detalle'; 
  } catch (err) { alert("Error al cargar contenedor."); } 
};

defineExpose({ irAContenedor, cerrarPerfilContenedor });

const abrirCrearContenedor = () => { formContenedor.value = { numero_interno: '', serial: '', estado: 'En Tránsito' }; modalContenedorAbierto.value = true; };
const cerrarModalContenedor = () => { modalContenedorAbierto.value = false; };
const guardarContenedor = async () => { 
  try { 
    await axios.post(`${props.backendUrl}/api/inventario/contenedor/`, formContenedor.value); 
    modalContenedorAbierto.value = false; 
    emit('recargar'); 
  } catch (err) { alert(err.response?.data?.detail || "Error al crear el contenedor"); } 
};

const iniciarEdicionContenedor = (cont) => { 
  contenedorEditando.value = true; 
  datosEdicionContenedor.value = { id: cont.id, numero_interno: cont.numero_interno, serial: cont.serial || '', estado: cont.estado || 'En Tránsito' }; 
};
const guardarEdicionContenedor = async () => { 
  try { 
    await axios.put(`${props.backendUrl}/api/inventario/contenedor/${datosEdicionContenedor.value.id}`, datosEdicionContenedor.value); 
    contenedorEditando.value = false; 
    emit('recargar'); 
    await irAContenedor(datosEdicionContenedor.value.numero_interno); 
  } catch (err) { alert(err.response?.data?.detail || "Error al actualizar contenedor"); } 
};

const eliminarContenedor = async (id) => { 
  if (confirm("🚨 ¡PELIGRO EXTREMO! ¿Eliminar este Contenedor? Se borrarán TODAS las facturas, cajas y fotos. Esta acción NO se puede deshacer.")) { 
    try { 
      await axios.delete(`${props.backendUrl}/api/inventario/contenedor/${id}`); 
      contenedorEditando.value = false; 
      cerrarPerfilContenedor(); 
      emit('recargar'); 
    } catch (err) { alert("Error al eliminar."); } 
  } 
};

// ============================================
// LÓGICA DE GALERÍA DE FOTOS HUÉRFANAS
// ============================================
const modalHuerfanasAbierto = ref(false);
const listaHuerfanas = ref([]);
const cargandoHuerfanas = ref(false);
const seleccionFactura = ref({}); 

const ampliarFotoHuerfana = (ruta) => {
  emit('abrir-modal', ruta);
};

const abrirGaleriaHuerfanas = async () => {
  if (!contenedorActual.value?.contenedor?.numero_interno) return;
  modalHuerfanasAbierto.value = true;
  cargandoHuerfanas.value = true;
  listaHuerfanas.value = [];
  seleccionFactura.value = {};
  try {
    const res = await axios.get(`${props.backendUrl}/api/inventario/contenedor/${contenedorActual.value.contenedor.numero_interno}/fotos-huerfanas`);
    listaHuerfanas.value = res.data;
  } catch (e) {
    alert("Error al cargar la galería de fotos huérfanas.");
  } finally {
    cargandoHuerfanas.value = false;
  }
};

const cerrarGaleriaHuerfanas = () => { modalHuerfanasAbierto.value = false; };

const asignarHuerfanaGlobal = async (huerfana_id) => {
  const factura_id = seleccionFactura.value[huerfana_id];
  if (!factura_id) {
    alert("Debes seleccionar una factura en la lista desplegable antes de asignar.");
    return;
  }
  
  try {
    await axios.put(`${props.backendUrl}/api/inventario/factura/${factura_id}/asignar-huerfana/${huerfana_id}`);
    delete seleccionFactura.value[huerfana_id];
    
    // Recarga inmediata de huérfanas sin tumbar contenedorActual
    const numCont = contenedorActual.value?.contenedor?.numero_interno;
    if (numCont) {
      const res = await axios.get(`${props.backendUrl}/api/inventario/contenedor/${numCont}/fotos-huerfanas`);
      listaHuerfanas.value = res.data;
    }
    await refrescarDatosPadre();
  } catch (e) {
    alert(e.response?.data?.detail || "Error al asignar la foto.");
  }
};

const descartarHuerfanaGlobal = async (huerfana_id) => {
  if (!confirm("¿Seguro que deseas eliminar esta foto basura? Se borrará permanentemente.")) return;
  try {
    await axios.delete(`${props.backendUrl}/api/inventario/factura-huerfana/${huerfana_id}`);
    delete seleccionFactura.value[huerfana_id];
    listaHuerfanas.value = listaHuerfanas.value.filter(h => h.id !== huerfana_id);
  } catch (e) {
    alert("Error al eliminar la foto.");
  }
};
</script>

<style scoped>
.grupo-contenedores {
  margin-bottom: 30px;
}
.grupo-contenedores:last-child {
  margin-bottom: 0;
}
.grupo-titulo {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin: 0 0 10px 0;
  color: #0f172a;
  font-size: 17px;
}

.huerfana-thumb {
  width: 100%;
  height: 220px;
  object-fit: contain;
  background: #f8fafc;
  border-radius: 6px;
  cursor: zoom-in;
  border: 1px solid #e2e8f0;
  transition: transform 0.2s ease, border-color 0.2s ease;
}
.huerfana-thumb:hover {
  transform: scale(1.02);
  border-color: #0ea5e9;
}
</style>