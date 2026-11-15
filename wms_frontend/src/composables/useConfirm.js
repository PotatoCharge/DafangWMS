import { useUiStore } from '../stores/ui'

export function useConfirm() {
  const ui = useUiStore()

  function confirm(opciones) {
    return ui.pedirConfirmacion(opciones)
  }

  function confirmarEliminar({
    titulo = 'Confirmar eliminación',
    mensaje = 'Esta acción no se puede deshacer. ¿Deseas continuar?',
    confirmarTexto = 'Eliminar',
    cancelarTexto = 'Cancelar',
  } = {}) {
    return ui.pedirConfirmacion({
      titulo,
      mensaje,
      confirmarTexto,
      cancelarTexto,
      variante: 'danger',
    })
  }

  return {
    confirm,
    confirmarEliminar,
  }
}
