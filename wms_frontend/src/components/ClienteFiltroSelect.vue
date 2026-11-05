<template>
  <div ref="raiz" style="position: relative;">
    <div style="display: flex; gap: 6px; align-items: center;">
      <input
        ref="inputRef"
        v-model="texto"
        type="text"
        class="text-input"
        autocomplete="off"
        :placeholder="placeholder"
        @focus="alEnfocar"
        @input="alEscribir"
        @keydown.down.prevent="mover(1)"
        @keydown.up.prevent="mover(-1)"
        @keydown.enter.prevent="elegirActual"
        @keydown.esc.prevent="cerrar"
        @keydown.tab="cerrar"
      />
      <button
        v-if="modelValue"
        type="button"
        class="btn-outline"
        style="padding: 6px 9px;"
        title="Quitar filtro de cliente"
        @click="limpiar"
      >
        ✖
      </button>
    </div>

    <div v-if="abierto" class="search-dropdown" style="max-height: 260px;">
      <div
        v-if="filtrados.length === 0"
        class="search-dropdown-item"
        style="color: #94a3b8; cursor: default;"
      >
        Sin resultados
      </div>
      <div
        v-for="(cliente, indice) in filtrados"
        :key="cliente.codigo"
        class="search-dropdown-item"
        :style="indice === indiceActivo ? 'background: #f0f9ff;' : ''"
        @mouseenter="indiceActivo = indice"
        @click="seleccionar(cliente)"
      >
        <strong>{{ cliente.codigo }}</strong> — {{ cliente.nombre }}
      </div>
      <div
        v-if="clientes.length > 100 && filtrados.length === 100"
        class="search-dropdown-item"
        style="color: #94a3b8; cursor: default; font-size: 12px;"
      >
        Refina la búsqueda para ver más clientes
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';

const props = defineProps({
  modelValue: { type: String, default: '' },
  clientes: { type: Array, default: () => [] },
  placeholder: { type: String, default: '🔍 Buscar cliente por código o nombre...' }
});

const emit = defineEmits(['update:modelValue']);

const raiz = ref(null);
const inputRef = ref(null);
const texto = ref('');
const abierto = ref(false);
const indiceActivo = ref(-1);

const etiquetaCliente = (cliente) => {
  if (!cliente) return '';
  return `${cliente.codigo} — ${cliente.nombre}`;
};

const actualizarTexto = () => {
  if (!props.modelValue) {
    texto.value = '';
    return;
  }
  const seleccionado = props.clientes.find(cliente => cliente.codigo === props.modelValue);
  texto.value = seleccionado ? etiquetaCliente(seleccionado) : props.modelValue;
};

const filtrados = computed(() => {
  const seleccionado = props.clientes.find(cliente => cliente.codigo === props.modelValue);
  const etiqueta = seleccionado ? etiquetaCliente(seleccionado).toLowerCase() : '';
  const consulta = texto.value.trim().toLowerCase();
  // Al enfocar un cliente ya elegido se muestran todas las opciones; al
  // escribir, el texto deja de coincidir con la etiqueta y filtra.
  const busqueda = consulta === etiqueta ? '' : consulta;
  if (!busqueda) return props.clientes.slice(0, 100);
  return props.clientes
    .filter(cliente => `${cliente.codigo} ${cliente.nombre}`.toLowerCase().includes(busqueda))
    .slice(0, 100);
});

const abrir = () => {
  abierto.value = true;
  const indiceSeleccionado = filtrados.value.findIndex(
    cliente => cliente.codigo === props.modelValue
  );
  if (indiceSeleccionado >= 0) {
    indiceActivo.value = indiceSeleccionado;
  } else {
    indiceActivo.value = (props.modelValue || filtrados.value.length === 0) ? -1 : 0;
  }
};

const alEnfocar = (event) => {
  event.target.select();
  abrir();
};

const alEscribir = () => {
  abierto.value = true;
  indiceActivo.value = props.clientes.length > 0 ? 0 : -1;
};

const mover = (direccion) => {
  if (!abierto.value) {
    abrir();
    return;
  }
  const total = filtrados.value.length;
  if (!total) return;
  if (indiceActivo.value < 0) {
    indiceActivo.value = direccion > 0 ? 0 : total - 1;
    return;
  }
  indiceActivo.value = (indiceActivo.value + direccion + total) % total;
};

const elegirActual = () => {
  if (!abierto.value) return;
  const cliente = filtrados.value[indiceActivo.value];
  if (cliente) seleccionar(cliente);
};

const seleccionar = (cliente) => {
  texto.value = etiquetaCliente(cliente);
  abierto.value = false;
  emit('update:modelValue', cliente.codigo);
  // Si la selección vino por teclado, el input sigue enfocado: deja el texto
  // seleccionado para que la próxima tecla reemplace la etiqueta. Si vino por
  // clic, no lo enfoques de nuevo para no reabrir el desplegable.
  nextTick(() => {
    if (document.activeElement === inputRef.value) inputRef.value.select();
  });
};

const limpiar = () => {
  texto.value = '';
  abierto.value = false;
  emit('update:modelValue', '');
};

const cerrar = () => {
  abierto.value = false;
  actualizarTexto();
};

const alClicFuera = (event) => {
  if (raiz.value && !raiz.value.contains(event.target)) cerrar();
};

watch([() => props.modelValue, () => props.clientes], () => {
  if (!abierto.value) actualizarTexto();
}, { immediate: true });

onMounted(() => document.addEventListener('pointerdown', alClicFuera));
onBeforeUnmount(() => document.removeEventListener('pointerdown', alClicFuera));
</script>
