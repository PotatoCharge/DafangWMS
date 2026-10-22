<template>
  <div class="factura-card fade-in flat-card" style="margin-bottom: 20px;">
    
    <!-- ENCABEZADO DE LA FACTURA -->
    <div class="factura-header">
      <div class="header-title-group">
        <h3>Factura: {{ factura.numero_factura }}</h3>
        <button v-if="factura.foto_factura_url" @click="$emit('abrir-modal', factura.foto_factura_url)" class="btn-outline">📷 Ver Foto</button>
        
        <!-- Renderizar múltiples firmas si existen (Despachos Parciales) -->
        <template v-if="factura.firmas && factura.firmas.length > 0">
          <button 
            v-for="(firma, idx) in factura.firmas" 
            :key="'firma-'+idx" 
            @click="$emit('abrir-modal', firma)" 
            class="btn-outline" 
            style="background:#fef08a;"
          >
            ✍️ Firma {{ factura.firmas.length > 1 ? (idx + 1) : '' }}
          </button>
        </template>
        <!-- Fallback para facturas viejas que solo tengan la foto global -->
        <button v-else-if="factura.foto_guia_firmada_url" @click="$emit('abrir-modal', factura.foto_guia_firmada_url)" class="btn-outline" style="background:#fef08a;">✍️ Ver Firma</button>
      </div>
      <span class="badge" :style="{
        'En Tránsito': 'background-color: #fef08a; color: #854d0e;',
        'Por Confirmar': 'background-color: #bae6fd; color: #075985;',
        'Llegada Parcial': 'background-color: #ffedd5; color: #c2410c;',
        'No Recibido': 'background-color: #fee2e2; color: #991b1b; border: 1px solid #f87171;',
        'Recibida': 'background-color: #bbf7d0; color: #166534;',
        'En Carga': 'background-color: #fef3c7; color: #b45309; border: 1px solid #f59e0b;',
        'Entregado': 'background-color: #bbf7d0; color: #166534;',
        'Despacho Parcial': 'background-color: #f3e8ff; color: #7e22ce;'
      }[factura.estado_llegada] || 'background-color: #e2e8f0; color: #475569;'">
        {{ factura.estado_llegada === 'En Carga' ? '🟡 En Carga' : factura.estado_llegada }}
      </span>
    </div>
    
    <div class="factura-info">
      <!-- MODO EDICIÓN DE FACTURA -->
      <div v-if="isEditing && puedeEditar" class="edit-box" style="grid-column: 1 / -1;">
        <h4 style="margin-top:0; color:#0c4a6e; border-bottom: 1px solid #bae6fd; padding-bottom: 5px;">Editar Datos Principales</h4>
        <div class="grid-4" style="width: 100%;">
          <div><label>N° Factura:</label><input type="text" v-model="datosEdicion.numero_factura" class="text-input" /></div>
          <div><label>N° Contenedor Interno:</label><input type="text" v-model="datosEdicion.contenedor" class="text-input" /></div>
          <div><label>Cód. Cliente:</label><input type="text" v-model="datosEdicion.cliente" class="text-input" /></div>
          <div><label>Deuda ($):</label><input type="number" v-model="datosEdicion.monto" step="0.01" class="text-input" /></div>
          
          <div><label>Cajas Esperadas (China):</label><input type="number" v-model="datosEdicion.bultos" class="text-input" /></div>
          <div><label style="color: #0284c7;">Cajas Recibidas (Reales):</label><input type="number" v-model="datosEdicion.recibidas" class="text-input" style="border-color: #0ea5e9; background-color: #f0f9ff;" /></div>
          
          <div><label>CBM Total:</label><input type="number" v-model="datosEdicion.cbm" step="0.0001" class="text-input" /></div>
          <div>
            <label>Estado:</label>
            <select v-model="datosEdicion.estado" class="text-input">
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
          <div>
            <label>Foto Factura:</label>
            <div style="display:flex; gap:5px;">
              <input type="file" @change="e => datosEdicion.foto = e.target.files[0]" class="text-input" style="padding: 6px;" accept="image/*" />
              <button v-if="factura.foto_factura_url && puedeEliminar" @click.prevent="eliminarFotoFactura" class="btn-danger" style="padding: 6px 10px;" title="Borrar foto permanentemente">🗑️</button>
            </div>
          </div>
          <div style="grid-column: 1 / -1; margin-top: 5px;">
            <label style="color: #b45309; font-weight: bold;">Nota / Observación (Faltantes):</label>
            <textarea v-model="datosEdicion.notas_faltante" class="text-input" rows="2" placeholder="Ej: Faltan 2 cajas, vinieron rotas..."></textarea>
          </div>
        </div>
        <div class="edit-actions mt-15" style="border-top: 1px dashed #bae6fd; padding-top: 15px;">
          <button class="btn-success" @click="guardarEdicion">💾 Guardar Cambios</button>
          <button class="btn-outline" @click="isEditing = false">❌ Cancelar</button>
          <button v-if="puedeEliminar" class="btn-danger" style="margin-left: auto;" @click="eliminarFactura">🗑️ Eliminar Factura</button>
        </div>
      </div>

      <!-- MODO VISTA DE FACTURA -->
      <template v-else>
        <div class="info-block">
          <p>
            <strong>Cliente:</strong> 
            <span 
              :class="puedeEditar ? 'highlight-blue clickable-text' : 'highlight-blue font-bold'" 
              @click="puedeEditar && $emit('ir-cliente', factura.codigo_cliente)" 
              :title="puedeEditar ? 'Ver Perfil' : ''"
            >
              {{ factura.cliente }} (Cod: {{ factura.codigo_cliente }})
            </span>
          </p>
          <p style="margin-top: 10px;">
            <strong>N° Contenedor Interno:</strong> 
            <span 
              :class="puedeEditar ? 'highlight-blue clickable-text' : 'highlight-blue font-bold'" 
              @click="puedeEditar && $emit('ir-contenedor', factura.contenedor)" 
              :title="puedeEditar ? 'Ver Contenedor' : ''"
            >
              {{ factura.contenedor }}
            </span>
          </p>
        </div>
        <div class="info-block">
          <div style="background: #f8fafc; border: 1px solid #e2e8f0; padding: 10px; border-radius: 6px; margin-bottom: 10px;">
            <p style="margin: 0; font-size: 13px;">
              <strong>Cajas:</strong> 
              {{ factura.cantidad_esperada }} Esperadas
              <span style="color:#0284c7; font-weight:bold; margin-left: 6px;">| {{ factura.cantidad_recibida || 0 }} Recibidas</span>
              
              <span v-if="factura.cantidad_recibida > factura.cantidad_esperada" style="color:#d97706; font-weight:bold; margin-left: 6px;">
                | {{ factura.cantidad_recibida - factura.cantidad_esperada }} Sobrantes
              </span>

              <span style="color:#059669; font-weight:bold; margin-left: 6px;">| {{ factura.cantidad_despachada || 0 }} Despachadas</span>
            </p>
          </div>

          <p>
            <strong>Deuda Flete:</strong> ${{ factura.monto_mercancia }}
            <span class="cbm-text">(CBM: {{ factura.cbm_total || 0 }} m³)</span>
            <span v-if="pesoTotalFactura > 0" class="cbm-text" style="color: #0369a1; font-weight: 600;">
              | ⚖️ Peso Total: {{ pesoTotalFactura }} kg
            </span>
          </p>
          <button v-if="puedeEditar" class="btn-outline" style="margin-top: 10px;" @click="iniciarEdicion">✏️ Editar Información</button>
        </div>
        
        <!-- CAJA DE NOTAS -->
        <div v-if="factura.notas_faltante && factura.notas_faltante.trim() !== ''" style="grid-column: 1 / -1; background-color: #fef08a; color: #854d0e; padding: 10px 15px; border-radius: 6px; border: 1px solid #eab308; margin-top: 5px; display: flex; justify-content: space-between; align-items: center; gap: 10px;">
          <span><strong>⚠️ Nota / Faltante:</strong> {{ factura.notas_faltante }}</span>
          <button v-if="puedeEditar" @click="borrarNotaRapida" class="btn-outline btn-sm" style="background: white; border-color: #d97706; color: #d97706; padding: 4px 10px;">✖ Borrar Nota</button>
        </div>
      </template>
    </div>
    
    <!-- MODAL: FOTOS HUÉRFANAS DEL CONTENEDOR -->
    <div v-if="modalHuerfanasAbierto && puedeEditar" class="modal-overlay" @click="cerrarHuerfanas">
      <div class="modal-content form-modal" @click.stop style="width: 900px; max-width: 95%; max-height: 85vh; overflow-y: auto;">
        <button class="modal-close" @click="cerrarHuerfanas">✖</button>
        <h3 style="margin-top: 0; color:#0f172a;">🖼️ Fotos huérfanas del contenedor {{ factura.contenedor }}</h3>
        <p class="text-slate" style="margin-bottom:15px;">
          Estas son las fotos-comprobante que el OCR no pudo asignar automáticamente.
          Selecciona la que corresponde a la factura <strong>{{ factura.numero_factura }}</strong>.
        </p>
        <div v-if="cargandoHuerfanas" style="text-align:center; padding: 30px; color: #64748b;">Cargando fotos...</div>
        <div v-else-if="huerfanas.length === 0" style="text-align:center; padding: 30px; color: #64748b;">✅ No hay fotos huérfanas en este contenedor.</div>
        <div v-else style="display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 15px;">
          <div v-for="h in huerfanas" :key="h.id" style="border: 2px solid #e2e8f0; padding: 10px; border-radius: 8px; text-align: center; background: #fff;">
            <img :src="getArchivoUrl(h.ruta_foto)" alt="huérfana" style="width: 100%; height: 200px; object-fit: contain; background: #f8fafc; border-radius: 4px; cursor: zoom-in;" @click="$emit('abrir-modal', h.ruta_foto)" />
            <div style="margin-top: 8px; font-size: 12px; color: #475569;"><div>OCR detectó: <strong>{{ h.numero_ocr || '—' }}</strong></div><div>Fila Excel: {{ h.fila_excel }}</div></div>
            <button class="btn-success btn-sm" style="margin-top: 8px; width: 100%;" @click="asignarHuerfana(h.id)">✅ Asignar a esta factura</button>
            <button v-if="puedeEliminar" class="btn-danger btn-sm" style="margin-top: 4px; width: 100%; font-size: 11px;" @click="descartarHuerfana(h.id)">🗑️ Descartar (no pertenece)</button>
          </div>
        </div>
      </div>
    </div>

    <!-- TABLA DE ÍTEMS / CAJAS -->
    <div class="table-responsive">
      <table class="items-table">
        <thead>
          <tr>
            <th class="col-cant">Cant.</th>
            <th class="col-medidas">Medidas</th>
            <th style="width: 105px;">Peso/Caja</th>
            <th style="width: 105px;">Peso Total</th>
            <th class="col-cbm">CBM</th>
            <th class="col-foto">Foto</th>
            <th>Descripción</th>
            <th v-if="puedeEditar" class="col-original">Acción</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in factura.items" :key="item.id">
            <!-- MODO EDICIÓN DEL ÍTEM -->
            <template v-if="itemEditandoId === item.id && puedeEditar">
              <td><input type="number" v-model.number="datosItem.cantidad" @input="recalcularPesoTotalEdicion" class="text-input mini-input" /></td>
              <td><input type="text" v-model="datosItem.medidas" class="text-input mini-input" /></td>
              <td><input type="number" step="0.01" v-model.number="datosItem.peso_unitario" @input="recalcularPesoTotalEdicion" class="text-input mini-input" placeholder="kg/caja" /></td>
              <td><input type="number" step="0.01" v-model.number="datosItem.peso_total" class="text-input mini-input" placeholder="kg total" /></td>
              <td><input type="number" step="0.0001" v-model.number="datosItem.cbm" class="text-input mini-input" /></td>
              <td>
                <div style="display:flex; gap:2px; align-items:center;">
                  <input type="file" @change="e => datosItem.foto = e.target.files[0]" class="text-input mini-input" style="padding: 2px;" accept="image/*"/>
                  <button v-if="item.foto_articulo_url && puedeEliminar" @click.prevent="eliminarFotoItem(item.id)" class="btn-danger btn-sm" title="Borrar foto">🗑️</button>
                </div>
              </td>
              <td><input type="text" v-model="datosItem.descripcion" class="text-input w-full" /></td>
              <td style="white-space: nowrap;">
                <button class="btn-success btn-sm" @click="guardarEdicionItem(item.id)">💾</button>
                <button class="btn-outline btn-sm" style="margin-left: 5px;" @click="itemEditandoId = null">❌</button>
                <button v-if="puedeEliminar" class="btn-danger btn-sm" style="margin-left: 5px;" @click="eliminarItem(item.id)">🗑️</button>
              </td>
            </template>
            <!-- MODO VISTA DEL ÍTEM -->
            <template v-else>
              <td class="text-center font-bold text-lg">{{ item.cantidad }}</td>
              <td class="text-center text-slate">{{ item.medidas_caja || '-' }}</td>
              <td class="text-center text-slate">{{ item.peso_unitario ? item.peso_unitario + ' kg' : '-' }}</td>
              <td class="text-center font-bold" style="color: #0369a1;">{{ item.peso_total ? item.peso_total + ' kg' : '-' }}</td>
              <td class="text-center text-emerald font-bold">{{ item.cbm_caja ? item.cbm_caja + ' m³' : '-' }}</td>
              <td><button v-if="item.foto_articulo_url" @click="$emit('abrir-modal', item.foto_articulo_url)" class="thumbnail-link">📷 Ver</button><span v-else class="text-muted">Sin Foto</span></td>
              <td>{{ item.descripcion_traducida }} <br><span class="text-muted">{{ item.descripcion_original }}</span></td>
              <td v-if="puedeEditar"><button class="btn-outline btn-sm" @click="iniciarEdicionItem(item)">✏️ Editar</button></td>
            </template>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch } from 'vue'; 
import axios from 'axios';

const props = defineProps({
  factura: { type: Object, required: true },
  backendUrl: { type: String, required: true },
  abrirEnEdicion: { type: Boolean, default: false },
  abrirItemEdicion: { type: Number, default: null },
  puedeEditar: { type: Boolean, default: true },
  puedeEliminar: { type: Boolean, default: true }
});

const emit = defineEmits(['recargar', 'abrir-modal', 'ir-cliente', 'ir-contenedor']);

const getArchivoUrl = (ruta) => {
  if (!ruta) return '';
  const rutaLimpia = String(ruta).replace(/^\/+/, '').replace(/^archivos\//, '');
  return `${props.backendUrl}/archivos/${rutaLimpia}`;
};

const pesoTotalFactura = computed(() => {
  if (!props.factura.items || props.factura.items.length === 0) return 0;
  const suma = props.factura.items.reduce((acc, it) => acc + (Number(it.peso_total) || 0), 0);
  return Math.round(suma * 100) / 100;
});

// ESTADO DE EDICIÓN DE FACTURA
const isEditing = ref(false);
const datosEdicion = ref({ numero_factura: '', contenedor: '', cliente: '', bultos: 0, recibidas: 0, monto: 0, cbm: 0, estado: '', foto: null, notas_faltante: '' });

const iniciarEdicion = () => { 
  if (!props.puedeEditar) return;
  isEditing.value = true;
  datosEdicion.value = { 
    numero_factura: props.factura.numero_factura, 
    contenedor: props.factura.contenedor, 
    cliente: props.factura.codigo_cliente, 
    bultos: props.factura.cantidad_esperada, 
    recibidas: props.factura.cantidad_recibida || 0, 
    monto: props.factura.monto_mercancia, 
    cbm: props.factura.cbm_total, 
    estado: props.factura.estado_llegada || 'En Tránsito', 
    foto: null, 
    notas_faltante: props.factura.notas_faltante || '' 
  }; 
};

// ESTADO DE EDICIÓN DE ÍTEMS
const itemEditandoId = ref(null); 
const datosItem = ref({ descripcion: '', cantidad: 0, medidas: '', cbm: 0, peso_unitario: 0, peso_total: 0, foto: null });

const iniciarEdicionItem = (item) => { 
  if (!props.puedeEditar) return;
  itemEditandoId.value = item.id; 
  datosItem.value = { 
    descripcion: item.descripcion_traducida, 
    cantidad: item.cantidad, 
    medidas: item.medidas_caja || '', 
    cbm: item.cbm_caja || 0,
    peso_unitario: item.peso_unitario || 0,
    peso_total: item.peso_total || 0,
    foto: null 
  }; 
};

const recalcularPesoTotalEdicion = () => {
  const cant = Number(datosItem.value.cantidad) || 0;
  const pu = Number(datosItem.value.peso_unitario) || 0;
  if (cant > 0 && pu > 0) {
    datosItem.value.peso_total = Math.round(cant * pu * 100) / 100;
  }
};

watch(() => props.abrirEnEdicion, (newVal) => {
  if (props.abrirItemEdicion) return;
  if (newVal && props.puedeEditar) {
    itemEditandoId.value = null;
    iniciarEdicion();
  }
}, { immediate: true });

watch(() => props.abrirItemEdicion, (newVal) => {
  if (!newVal && props.abrirEnEdicion) return;
  if (newVal && props.puedeEditar) {
    isEditing.value = false;
    const item = (props.factura.items || []).find(i => i.id === newVal);
    if (item) iniciarEdicionItem(item);
  }
}, { immediate: true });

// --- MÉTODOS CRUD ---
const borrarNotaRapida = async () => {
  if (!confirm("¿Seguro que deseas borrar esta nota?")) return;
  try {
    await axios.put(`${props.backendUrl}/api/inventario/factura/${props.factura.id}/nota`, { nota: "" });
    props.factura.notas_faltante = "";
  } catch (err) {
    alert("Error al borrar la nota.");
  }
};

const guardarEdicion = async () => { 
  const formData = new FormData(); 
  formData.append('numero_factura', datosEdicion.value.numero_factura || ''); 
  formData.append('contenedor_numero', datosEdicion.value.contenedor || ''); 
  formData.append('codigo_cliente', datosEdicion.value.cliente || ''); 
  formData.append('monto_mercancia', datosEdicion.value.monto || 0); 
  formData.append('cbm_total', datosEdicion.value.cbm || 0); 
  formData.append('cantidad_esperada', datosEdicion.value.bultos || 0); 
  formData.append('cantidad_recibida', datosEdicion.value.recibidas || 0); 
  formData.append('estado_llegada', datosEdicion.value.estado || 'En Tránsito'); 
  formData.append('notas_faltante', (datosEdicion.value.notas_faltante || '').trim()); 
  
  if (datosEdicion.value.foto) formData.append('foto', datosEdicion.value.foto); 
  
  try { 
    await axios.put(`${props.backendUrl}/api/inventario/factura/${props.factura.id}`, formData, { headers: { 'Content-Type': 'multipart/form-data' }}); 
    isEditing.value = false; 
    emit('recargar'); 
  } catch (error) { alert("Error al actualizar la factura."); } 
};

const eliminarFactura = async () => { 
  if (confirm("⚠️ ¿Eliminar factura de forma permanente? Se borrarán sus artículos y fotos asociadas.")) { 
    try { 
      await axios.delete(`${props.backendUrl}/api/inventario/factura/${props.factura.id}`); 
      isEditing.value = false; 
      emit('recargar'); 
    } catch (error) { alert("Error al eliminar."); } 
  } 
};

const eliminarFotoFactura = async () => {
  if(confirm("¿Seguro que deseas eliminar la foto de esta factura permanentemente?")) {
    try {
      await axios.delete(`${props.backendUrl}/api/inventario/factura/${props.factura.id}/foto`);
      emit('recargar');
      alert("Foto eliminada con éxito.");
    } catch(e) { alert("Error al eliminar la foto."); }
  }
};

const guardarEdicionItem = async (id) => { 
  const formData = new FormData(); 
  formData.append('descripcion', datosItem.value.descripcion || ''); 
  formData.append('cantidad', datosItem.value.cantidad || 0); 
  formData.append('medidas', datosItem.value.medidas || ''); 
  formData.append('cbm', datosItem.value.cbm || 0);
  formData.append('peso_unitario', datosItem.value.peso_unitario || 0);
  formData.append('peso_total', datosItem.value.peso_total || 0);
  if (datosItem.value.foto) formData.append('foto', datosItem.value.foto); 
  
  try { 
    await axios.put(`${props.backendUrl}/api/inventario/item/${id}`, formData, { headers: { 'Content-Type': 'multipart/form-data' }}); 
    itemEditandoId.value = null; 
    emit('recargar'); 
  } catch (error) { alert("Error al actualizar."); } 
};

const eliminarItem = async (id) => { 
  if (confirm("¿Eliminar este artículo/caja?")) { 
    try { 
      await axios.delete(`${props.backendUrl}/api/inventario/item/${id}`); 
      itemEditandoId.value = null; 
      emit('recargar'); 
    } catch (error) { alert("Error al eliminar."); } 
  } 
};

const eliminarFotoItem = async (id) => {
  if(confirm("¿Seguro que deseas eliminar la foto de este artículo permanentemente?")) {
    try {
      await axios.delete(`${props.backendUrl}/api/inventario/item/${id}/foto`);
      emit('recargar');
      alert("Foto de artículo eliminada.");
    } catch(e) { alert("Error al eliminar la foto."); }
  }
};

// GESTIÓN DE FOTOS-COMPROBANTE HUÉRFANAS
const modalHuerfanasAbierto = ref(false);
const huerfanas = ref([]);
const cargandoHuerfanas = ref(false);

const abrirHuerfanas = async () => {
  modalHuerfanasAbierto.value = true;
  cargandoHuerfanas.value = true;
  huerfanas.value = [];
  try {
    const res = await axios.get(`${props.backendUrl}/api/inventario/factura/${props.factura.id}/fotos-huerfanas`);
    huerfanas.value = res.data;
  } catch (e) {
    alert("Error al cargar las fotos huérfanas.");
  } finally {
    cargandoHuerfanas.value = false;
  }
};

const cerrarHuerfanas = () => { modalHuerfanasAbierto.value = false; };

const asignarHuerfana = async (huerfana_id) => {
  try {
    await axios.put(`${props.backendUrl}/api/inventario/factura/${props.factura.id}/asignar-huerfana/${huerfana_id}`);
    const res = await axios.get(`${props.backendUrl}/api/inventario/factura/${props.factura.id}/fotos-huerfanas`);
    huerfanas.value = res.data;
    if (huerfanas.value.length === 0) {
      cerrarHuerfanas();
    }
    emit('recargar');
  } catch (e) {
    alert(e.response?.data?.detail || "Error al asignar la foto.");
  }
};

const descartarHuerfana = async (huerfana_id) => {
  if (!confirm("¿Descartar esta foto? Se eliminará del contenedor.")) return;
  try {
    await axios.delete(`${props.backendUrl}/api/inventario/factura-huerfana/${huerfana_id}`);
    huerfanas.value = huerfanas.value.filter(h => h.id !== huerfana_id);
  } catch (e) {
    alert("Error al descartar la foto.");
  }
};
</script>