import { ref, watch, onUnmounted } from 'vue';

/**
 * Devuelve un ref que se actualiza `delay` ms después del último cambio de `source`.
 * Se usa para que los buscadores no recalculen en cada tecla.
 */
export function useDebouncedValue(source, delay = 250) {
  const debounced = ref(source.value);
  let timer = null;

  watch(source, (value) => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => {
      debounced.value = value;
      timer = null;
    }, delay);
  });

  onUnmounted(() => {
    if (timer) clearTimeout(timer);
  });

  return debounced;
}
