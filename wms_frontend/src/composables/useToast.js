import { storeToRefs } from 'pinia'
import { useUiStore } from '../stores/ui'

export function extraerMensajeError(err, fallback = 'Ocurrió un error inesperado') {
  if (!err) return fallback
  if (!err?.response) {
    return 'Sin conexión con el servidor. Verifica tu red e intenta de nuevo.'
  }
  const detail = err?.response?.data?.detail
  if (typeof detail === 'string' && detail.trim()) {
    return detail
  }
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((item) => item?.msg || (typeof item === 'string' ? item : JSON.stringify(item)))
      .join(', ')
  }
  const message = err?.response?.data?.message || err?.message
  if (typeof message === 'string' && message.trim() && !message.startsWith('Request failed')) {
    return message
  }
  const status = err?.response?.status
  if (status >= 500) {
    return `El servidor no respondió correctamente (HTTP ${status}).`
  }
  return fallback
}

export function useToast() {
  const ui = useUiStore()
  const { toasts } = storeToRefs(ui)

  function mostrarToast(mensaje, tipo = 'info', titulo = '', duracion = 4000) {
    return ui.agregarToast(mensaje, tipo, titulo, duracion)
  }

  function toastSuccess(mensaje, titulo = '') {
    return ui.agregarToast(mensaje, 'success', titulo, 3500)
  }

  function toastError(mensaje, titulo = '') {
    return ui.agregarToast(mensaje, 'error', titulo, 5200)
  }

  function toastWarning(mensaje, titulo = '') {
    return ui.agregarToast(mensaje, 'warning', titulo, 4500)
  }

  function toastInfo(mensaje, titulo = '') {
    return ui.agregarToast(mensaje, 'info', titulo, 3500)
  }

  function toastCatch(err, fallback = 'No se pudo completar la operación') {
    if (err?._toastMostrado) return null
    return toastError(extraerMensajeError(err, fallback))
  }

  return {
    toasts,
    cerrarToast: ui.cerrarToast,
    mostrarToast,
    toastSuccess,
    toastError,
    toastWarning,
    toastInfo,
    toastCatch,
  }
}
