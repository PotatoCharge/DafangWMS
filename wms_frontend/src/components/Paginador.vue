<template>
  <div v-if="total > 0" class="paginador">
    <button
      type="button"
      class="btn-outline"
      :disabled="pagina <= 1 || cargando"
      @click="ir(pagina - 1)"
    >
      ⬅️ Anterior
    </button>

    <span class="paginador-info">
      Página {{ pagina }} de {{ totalPaginas }}
      <small>(Mostrando {{ cantidad }} de {{ total }} resultados)</small>
    </span>

    <button
      type="button"
      class="btn-outline"
      :disabled="pagina >= totalPaginas || cargando"
      @click="ir(pagina + 1)"
    >
      Siguiente ➡️
    </button>
  </div>
</template>

<script setup>
import { computed } from 'vue';

const props = defineProps({
  pagina: { type: Number, default: 1 },
  total: { type: Number, default: 0 },
  porPagina: { type: Number, default: 20 },
  cantidad: { type: Number, default: 0 },
  cargando: { type: Boolean, default: false },
  // Con varias tablas en la misma vista conviene no saltar al inicio de la página.
  desplazarArriba: { type: Boolean, default: true }
});

const emit = defineEmits(['cambiar']);

const totalPaginas = computed(() => Math.max(1, Math.ceil(props.total / Math.max(1, props.porPagina))));

const ir = (pagina) => {
  if (props.cargando) return;
  if (pagina < 1 || pagina > totalPaginas.value) return;
  // Al cambiar de página, volver arriba para que el usuario no quede al final del listado.
  if (props.desplazarArriba) {
    window.scrollTo({ top: 0, behavior: 'auto' });
  }
  emit('cambiar', pagina);
};
</script>

<style scoped>
.paginador {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 15px;
  background: white;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  margin-top: 20px;
  flex-wrap: wrap;
}

.paginador-info {
  font-weight: 600;
  color: #475569;
  text-align: center;
}

.paginador-info small {
  display: block;
  font-size: 12px;
  color: #94a3b8;
}
</style>
