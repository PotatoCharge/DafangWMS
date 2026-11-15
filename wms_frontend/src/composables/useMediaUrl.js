import { API_URL } from '../config'

export function obtenerUrlMedia(ruta) {
  if (!ruta) return ''
  const texto = String(ruta).trim()
  if (texto.startsWith('http://') || texto.startsWith('https://') || texto.startsWith('blob:') || texto.startsWith('data:')) {
    return texto
  }
  const rutaLimpia = texto.replace(/^\/+/, '').replace(/^archivos\//, '')
  return `${API_URL}/archivos/${rutaLimpia}`
}

export function useMediaUrl() {
  return { obtenerUrlMedia }
}
