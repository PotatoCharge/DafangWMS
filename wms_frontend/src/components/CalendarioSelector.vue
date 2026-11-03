<template>
  <div class="calendario-selector" ref="root">
    <button
      type="button"
      class="btn-outline calendario-boton"
      :class="{ 'calendario-boton-activo': abierto }"
      :aria-expanded="abierto"
      aria-haspopup="dialog"
      @click="alternar"
    >
      📅 {{ texto }}
    </button>

    <div v-if="abierto" class="calendario-popover" role="dialog" aria-label="Seleccionar fecha">
      <div class="calendario-nav">
        <button type="button" class="calendario-flecha" title="Mes anterior" @click="cambiarMes(-1)">‹</button>
        <strong class="calendario-mes">{{ nombreMes }} {{ anio }}</strong>
        <button type="button" class="calendario-flecha" title="Mes siguiente" @click="cambiarMes(1)">›</button>
      </div>

      <div class="calendario-semana">
        <span v-for="dia in diasSemana" :key="dia">{{ dia }}</span>
      </div>

      <div class="calendario-grid">
        <button
          v-for="celda in celdas"
          :key="celda.key"
          type="button"
          class="calendario-dia"
          :class="{
            'calendario-dia-vacia': celda.vacia,
            'calendario-dia-hoy': celda.iso === hoyISO(),
            'calendario-dia-seleccionado': celda.iso === modelValue
          }"
          :disabled="celda.vacia"
          @click="seleccionar(celda)"
        >
          {{ celda.dia }}
        </button>
      </div>

      <div class="calendario-footer">
        <button type="button" class="btn-link" @click="seleccionarHoy">Hoy</button>
        <button v-if="modelValue" type="button" class="btn-link" @click="limpiar">Ver todos</button>
        <button type="button" class="btn-link calendario-cerrar" @click="abierto = false">Cerrar</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue';

const props = defineProps({
  modelValue: { type: String, default: '' },
  textoVacio: { type: String, default: 'Todas las fechas' }
});

const emit = defineEmits(['update:modelValue']);

const diasSemana = ['L', 'M', 'X', 'J', 'V', 'S', 'D'];
const abierto = ref(false);
const root = ref(null);

const hoy = new Date();
const anio = ref(hoy.getFullYear());
const mes = ref(hoy.getMonth());

function aISO(fecha) {
  return `${fecha.getFullYear()}-${String(fecha.getMonth() + 1).padStart(2, '0')}-${String(fecha.getDate()).padStart(2, '0')}`;
}

function hoyISO() {
  return aISO(new Date());
}

function desdeISO(iso) {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(y, m - 1, d);
}

const texto = computed(() => {
  if (!props.modelValue) return props.textoVacio;
  const fecha = desdeISO(props.modelValue);
  return `${String(fecha.getDate()).padStart(2, '0')}/${String(fecha.getMonth() + 1).padStart(2, '0')}/${fecha.getFullYear()}`;
});

const nombreMes = computed(() => {
  const nombre = new Date(anio.value, mes.value, 1).toLocaleDateString('es-ES', { month: 'long' });
  return nombre.charAt(0).toUpperCase() + nombre.slice(1);
});

const celdas = computed(() => {
  const primerDia = new Date(anio.value, mes.value, 1);
  const offset = (primerDia.getDay() + 6) % 7; // Lunes primero
  const totalDias = new Date(anio.value, mes.value + 1, 0).getDate();
  const resultado = [];

  for (let i = 0; i < offset; i++) {
    resultado.push({ key: `vacia-${anio.value}-${mes.value}-${i}`, vacia: true });
  }
  for (let dia = 1; dia <= totalDias; dia++) {
    const iso = aISO(new Date(anio.value, mes.value, dia));
    resultado.push({ key: iso, dia, iso, vacia: false });
  }
  return resultado;
});

function sincronizarMes() {
  const fecha = props.modelValue ? desdeISO(props.modelValue) : new Date();
  anio.value = fecha.getFullYear();
  mes.value = fecha.getMonth();
}

function alternar() {
  if (!abierto.value) sincronizarMes();
  abierto.value = !abierto.value;
}

function cambiarMes(delta) {
  const fecha = new Date(anio.value, mes.value + delta, 1);
  anio.value = fecha.getFullYear();
  mes.value = fecha.getMonth();
}

function seleccionar(celda) {
  if (celda.vacia) return;
  emit('update:modelValue', celda.iso);
  abierto.value = false;
}

function seleccionarHoy() {
  emit('update:modelValue', hoyISO());
  abierto.value = false;
}

function limpiar() {
  emit('update:modelValue', '');
  abierto.value = false;
}

function cerrarFuera(evento) {
  if (root.value && !root.value.contains(evento.target)) abierto.value = false;
}

function cerrarConEscape(evento) {
  if (evento.key === 'Escape') abierto.value = false;
}

watch(() => props.modelValue, sincronizarMes, { immediate: true });

onMounted(() => {
  document.addEventListener('click', cerrarFuera);
  document.addEventListener('keydown', cerrarConEscape);
});

onBeforeUnmount(() => {
  document.removeEventListener('click', cerrarFuera);
  document.removeEventListener('keydown', cerrarConEscape);
});
</script>

<style scoped>
.calendario-selector {
  position: relative;
  display: inline-block;
}

.calendario-boton {
  white-space: nowrap;
}

.calendario-boton-activo {
  border-color: #0ea5e9;
  color: #0369a1;
  background: #f0f9ff;
}

.calendario-popover {
  position: absolute;
  top: calc(100% + 6px);
  left: 0;
  z-index: 60;
  width: 300px;
  max-width: calc(100vw - 30px);
  padding: 12px;
  background: white;
  border: 1px solid #cbd5e1;
  border-radius: 10px;
  box-shadow: 0 14px 30px rgba(15, 23, 42, 0.18);
}

.calendario-nav {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}

.calendario-mes {
  color: #0f172a;
  font-size: 14px;
  text-align: center;
}

.calendario-flecha {
  width: 30px;
  height: 30px;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  background: white;
  color: #0f172a;
  font-size: 20px;
  line-height: 1;
  cursor: pointer;
}

.calendario-flecha:hover {
  background: #f1f5f9;
  border-color: #94a3b8;
}

.calendario-semana,
.calendario-grid {
  display: grid;
  grid-template-columns: repeat(7, 1fr);
  gap: 3px;
}

.calendario-semana {
  margin-bottom: 4px;
  color: #64748b;
  font-size: 11px;
  font-weight: 700;
  text-align: center;
}

.calendario-dia {
  width: 100%;
  aspect-ratio: 1;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: #0f172a;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}

.calendario-dia:hover:not(:disabled) {
  background: #e0f2fe;
}

.calendario-dia-vacia {
  cursor: default;
}

.calendario-dia-hoy {
  border-color: #0ea5e9;
  color: #0369a1;
}

.calendario-dia-seleccionado {
  background: #0ea5e9;
  border-color: #0ea5e9;
  color: white;
}

.calendario-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px solid #e2e8f0;
}

.calendario-footer .btn-link {
  font-size: 12px;
}

.calendario-cerrar {
  margin-left: auto;
  color: #64748b;
}

@media (max-width: 500px) {
  .calendario-popover {
    position: fixed;
    top: 50%;
    left: 50%;
    transform: translate(-50%, -50%);
    width: calc(100vw - 30px);
    max-width: 340px;
  }
}
</style>
