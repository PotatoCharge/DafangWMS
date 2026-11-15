import { API_URL } from '../config'
import { api } from './http'

export const despachosService = {
  async listarChoferes() {
    const { data } = await api.get('/api/despachos/choferes')
    return data
  },

  async crearChofer(payload) {
    const { data } = await api.post('/api/despachos/choferes', payload)
    return data
  },

  async actualizarChofer(id, payload) {
    const { data } = await api.put(`/api/despachos/choferes/${id}`, payload)
    return data
  },

  async eliminarChofer(id) {
    const { data } = await api.delete(`/api/despachos/choferes/${id}`)
    return data
  },

  async listarHistorial(params = {}) {
    const { data } = await api.get('/api/despachos/historial', { params })
    return data
  },

  async obtenerDetalle(codigo) {
    const { data } = await api.get(`/api/despachos/detalle/${encodeURIComponent(codigo)}`)
    return data
  },

  async crear(payload) {
    const { data } = await api.post('/api/despachos/crear', payload)
    return data
  },

  async actualizar(codigo, payload) {
    const { data } = await api.put(`/api/despachos/${encodeURIComponent(codigo)}`, payload)
    return data
  },

  async cambiarEstado(codigo, estado) {
    const { data } = await api.put(`/api/despachos/${encodeURIComponent(codigo)}/estado`, { estado })
    return data
  },

  async eliminar(codigo) {
    const { data } = await api.delete(`/api/despachos/${encodeURIComponent(codigo)}`)
    return data
  },

  async cargarFacturas(codigo, detalles) {
    const { data } = await api.post(`/api/despachos/${encodeURIComponent(codigo)}/cargar`, { detalles })
    return data
  },

  async actualizarCantidadDetalle(detalleId, nuevaCantidad) {
    const { data } = await api.put(`/api/despachos/detalle/${detalleId}/cantidad`, {
      nueva_cantidad: nuevaCantidad,
    })
    return data
  },

  async eliminarDetalle(detalleId) {
    const { data } = await api.delete(`/api/despachos/detalle/${detalleId}`)
    return data
  },

  async subirFirmaDetalle(detalleId, formData) {
    const { data } = await api.post(`/api/despachos/subir-firma-detalle/${detalleId}`, formData)
    return data
  },

  urlExcelFirmasGlobal() {
    return `${API_URL}/api/despachos/excel-firmas-global/todos`
  },

  urlPdf(codigo) {
    return `${API_URL}/api/despachos/${encodeURIComponent(codigo)}/pdf`
  },

  urlExcel(codigo) {
    return `${API_URL}/api/despachos/${encodeURIComponent(codigo)}/excel`
  },

  urlBalanceExcel(fecha) {
    return `${API_URL}/api/despachos/balance/${encodeURIComponent(fecha)}/excel`
  },
}
