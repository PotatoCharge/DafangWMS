<template>
  <form @submit.prevent="enviar" class="manual-form">
    <div v-if="error" class="alert error fade-in" style="margin-bottom: 15px;">{{ error }}</div>

    <div class="form-section">
      <h4 class="section-title">1. Datos Principales</h4>
      <div class="grid-3">
        <div><label>N° Contenedor Interno *</label><input v-model="form.contenedor" required class="text-input" placeholder="Ej: LCL-01" /></div>
        <div><label>Número de Factura *</label><input v-model="form.numero_factura" required class="text-input" placeholder="Ej: 9942" /></div>
        <div><label>Foto de la Factura</label><input type="file" @change="e => form.foto_factura = e.target.files[0]" class="text-input" style="padding: 6px;" accept="image/*" /></div>
      </div>

      <div v-if="!clienteFijo" class="grid-3 mt-10">
        <div><label>Código del Cliente *</label><input v-model="form.codigo_cliente" required class="text-input highlight-blue font-bold" placeholder="Ej: 63218" /></div>
        <div><label>Nombre del Cliente *</label><input v-model="form.nombre_cliente" required class="text-input" placeholder="Nombre completo" /></div>
        <div><label>Teléfono</label><input v-model="form.telefono_cliente" class="text-input" placeholder="Ej: 0412-1234567" /></div>
      </div>

      <div class="grid-3 mt-10">
        <div><label>Deuda Total ($)</label><input type="number" step="0.01" v-model="form.monto_mercancia" class="text-input" /></div>
        <div><label>CBM Total (m³)</label><input type="number" step="0.0001" v-model="form.cbm_total" class="text-input" /></div>
      </div>
    </div>

    <div class="form-section mt-20">
      <h4 class="section-title">2. Artículos / Cajas</h4>
      <div v-for="(item, index) in form.items" :key="index" class="item-row fade-in">
        <div class="item-header">
          <strong>Caja #{{ index + 1 }}</strong>
          <button type="button" v-if="form.items.length > 1" @click="form.items.splice(index, 1)" class="btn-danger btn-sm">🗑️ Eliminar</button>
        </div>
        <div class="grid-4">
          <div style="grid-column: span 2;"><label>Descripción *</label><input v-model="item.descripcion" required class="text-input" /></div>
          <div><label>Cant. Cajas *</label><input type="number" v-model.number="item.cantidad" @input="recalcularPeso(item)" required min="1" class="text-input" /></div>
          <div><label>Medidas</label><input v-model="item.medidas" class="text-input" placeholder="Ej: 50*40*30" /></div>
        </div>
        <div class="grid-4 mt-10">
          <div><label>Peso/Caja (kg)</label><input type="number" step="0.01" v-model.number="item.peso_unitario" @input="recalcularPeso(item)" class="text-input" placeholder="Ej: 14.2" /></div>
          <div><label>Peso Total (kg)</label><input type="number" step="0.01" v-model.number="item.peso_total" class="text-input" placeholder="Ej: 284" /></div>
          <div><label>CBM Total Caja(s)</label><input type="number" step="0.0001" v-model="item.cbm" class="text-input" /></div>
          <div><label>Foto de la Caja</label><input type="file" @change="e => item.foto = e.target.files[0]" class="text-input" style="padding: 6px;" accept="image/*" /></div>
        </div>
      </div>
      <button type="button" class="btn-outline mt-15 w-full" style="padding: 10px;" @click="agregarItem">➕ Añadir Otra Caja</button>
    </div>

    <div class="action-area mt-20" style="border-top: 1px solid #e2e8f0; padding-top: 20px;">
      <button type="submit" class="btn-primary" style="font-size: 16px; padding: 12px 30px;" :disabled="guardando">
        {{ guardando ? 'Guardando...' : '💾 Guardar Factura Manual' }}
      </button>
    </div>
  </form>
</template>

<script setup>
import { ref, watch } from 'vue';
import axios from 'axios';
import { useDataStore } from '../stores/data';

const props = defineProps({
  backendUrl: { type: String, required: true },
  clienteFijo: { type: Object, default: null }
});

const emit = defineEmits(['guardado']);

const data = useDataStore();
const guardando = ref(false);
const error = ref('');

const crearItem = () => ({
  descripcion: '',
  cantidad: 1,
  medidas: '',
  cbm: null,
  peso_unitario: null,
  peso_total: null,
  foto: null
});

const form = ref({
  contenedor: '',
  numero_factura: '',
  monto_mercancia: null,
  cbm_total: null,
  foto_factura: null,
  codigo_cliente: '',
  nombre_cliente: '',
  telefono_cliente: '',
  items: [crearItem()]
});

const aplicarClienteFijo = (cliente) => {
  if (!cliente) return;
  form.value.codigo_cliente = cliente.codigo || '';
  form.value.nombre_cliente = cliente.nombre || '';
  form.value.telefono_cliente = cliente.telefono || '';
};

watch(() => props.clienteFijo, aplicarClienteFijo, { immediate: true });

// Autocompletado puntual: ya no depende de la lista completa de clientes.
let timerCliente = null;
let seqCliente = 0;
watch(() => form.value.codigo_cliente, (codigo) => {
  if (props.clienteFijo) return;
  const texto = String(codigo || '').trim();
  clearTimeout(timerCliente);
  if (texto.length < 2) return;

  timerCliente = setTimeout(async () => {
    const seq = ++seqCliente;
    try {
      const encontrados = await data.buscarClientes(texto, 5);
      if (seq !== seqCliente) return;
      const exacto = encontrados.find(c => String(c.codigo) === texto);
      if (exacto) {
        form.value.nombre_cliente = exacto.nombre;
        form.value.telefono_cliente = exacto.telefono || '';
      }
    } catch {
      // Si la búsqueda falla, el usuario puede completar nombre y teléfono a mano.
    }
  }, 350);
});

const recalcularPeso = (item) => {
  const cantidad = Number(item.cantidad) || 0;
  const pesoUnitario = Number(item.peso_unitario) || 0;
  if (cantidad > 0 && pesoUnitario > 0) {
    item.peso_total = Math.round(cantidad * pesoUnitario * 100) / 100;
  }
};

const agregarItem = () => form.value.items.push(crearItem());

const enviar = async () => {
  error.value = '';
  guardando.value = true;
  try {
    const formData = new FormData();
    const datos = {
      contenedor: form.value.contenedor,
      cliente: {
        codigo: form.value.codigo_cliente,
        nombre: form.value.nombre_cliente,
        telefono: form.value.telefono_cliente
      },
      factura: {
        numero: form.value.numero_factura,
        monto: form.value.monto_mercancia,
        cbm: form.value.cbm_total
      },
      items: form.value.items.map(i => ({
        descripcion: i.descripcion,
        cantidad: i.cantidad,
        medidas: i.medidas,
        cbm: i.cbm,
        peso_unitario: i.peso_unitario,
        peso_total: i.peso_total
      }))
    };

    formData.append('datos', JSON.stringify(datos));
    if (form.value.foto_factura) formData.append('foto_factura', form.value.foto_factura);
    form.value.items.forEach((item, index) => {
      if (item.foto) formData.append(`foto_item_${index}`, item.foto);
    });

    const res = await axios.post(`${props.backendUrl}/api/inventario/factura-manual/`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' }
    });
    emit('guardado', res.data);
  } catch (err) {
    error.value = err.response?.data?.detail || 'Error al guardar la factura.';
  } finally {
    guardando.value = false;
  }
};
</script>
