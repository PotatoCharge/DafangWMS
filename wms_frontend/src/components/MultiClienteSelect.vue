<template>
  <div class="fade-in" style="background: #f0f9ff; border: 1px solid #bae6fd; padding: 12px; border-radius: 8px;">
    <label style="color: #0369a1;">Clientes / Brokers Asociados *</label>

    <div v-if="modelValue.length > 0" style="display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px;">
      <span
        v-for="(cod, i) in modelValue"
        :key="cod"
        style="background: #0284c7; color: white; padding: 4px 10px; border-radius: 20px; font-size: 13px; font-weight: bold; display: flex; align-items: center; gap: 6px;"
      >
        Cód: {{ cod }}
        <button
          type="button"
          @click="removerCliente(i)"
          style="background: transparent; border: none; color: #bae6fd; cursor: pointer; font-size: 12px; padding: 0;"
          title="Quitar"
        >✖</button>
      </span>
    </div>

    <div style="position: relative;">
      <input
        type="text"
        v-model="buscadorCliente"
        class="text-input"
        placeholder="🔍 Buscar y agregar código o nombre (Ej: 32608)..."
        @focus="mostrarSugerencias = true"
      />
      <div v-if="mostrarSugerencias && clientesSugeridos.length > 0" class="search-dropdown" style="max-height: 150px;">
        <div
          v-for="c in clientesSugeridos"
          :key="c.id"
          class="search-dropdown-item"
          @click="agregarCliente(c.codigo)"
        >
          <strong>{{ c.codigo }}</strong> — {{ c.nombre }}
        </div>
      </div>
    </div>
    <small style="color: #0284c7; display: block; margin-top: 6px; font-size: 12px;">
      Puedes asignar múltiples clientes a este usuario. Verá las facturas de todos ellos.
    </small>
  </div>
</template>

<script setup>
import { ref, watch } from 'vue';
import { useDataStore } from '../stores/data';

const props = defineProps({
  modelValue: { type: Array, default: () => [] }
});

const emit = defineEmits(['update:modelValue']);

const data = useDataStore();
const buscadorCliente = ref('');
const mostrarSugerencias = ref(false);
const clientesSugeridos = ref([]);
let seqSugerencias = 0;
let timerSugerencias = null;

const cargarSugerencias = async (texto) => {
  const seq = ++seqSugerencias;
  try {
    const items = await data.buscarClientes(texto, 10);
    if (seq === seqSugerencias) clientesSugeridos.value = items;
  } catch {
    if (seq === seqSugerencias) clientesSugeridos.value = [];
  }
};

watch(mostrarSugerencias, (abierto) => {
  if (!abierto) return;
  clearTimeout(timerSugerencias);
  cargarSugerencias(buscadorCliente.value);
});

watch(buscadorCliente, (texto) => {
  if (!mostrarSugerencias.value) return;
  clearTimeout(timerSugerencias);
  timerSugerencias = setTimeout(() => cargarSugerencias(texto), 250);
});

const agregarCliente = (codigo) => {
  const codeStr = String(codigo).trim();
  if (!codeStr) return;
  if (!props.modelValue.includes(codeStr)) {
    emit('update:modelValue', [...props.modelValue, codeStr]);
  }
  buscadorCliente.value = '';
  mostrarSugerencias.value = false;
};

const removerCliente = (index) => {
  emit('update:modelValue', props.modelValue.filter((_, i) => i !== index));
};
</script>
