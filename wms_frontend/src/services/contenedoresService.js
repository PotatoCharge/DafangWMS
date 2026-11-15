import { API_URL } from '../config'
import { api } from './http'

export const contenedoresService = {
  async listar(params = {}) {
    const { data } = await api.get('/api/inventario/contenedores', { params })
    return data
  },

  async obtenerOpciones() {
    const { data } = await api.get('/api/inventario/contenedores/opciones')
    return data
  },

  async obtenerDetalle(numero) {
    const { data } = await api.get(`/api/inventario/contenedor/${encodeURIComponent(numero)}`)
    return data
  },

  async crear(payload) {
    const { data } = await api.post('/api/inventario/contenedor/', payload)
    return data
  },

  async actualizar(id, payload) {
    const { data } = await api.put(`/api/inventario/contenedor/${id}`, payload)
    return data
  },

  async eliminar(id) {
    const { data } = await api.delete(`/api/inventario/contenedor/${id}`)
    return data
  },

  async listarFotosHuerfanas(numero) {
    const { data } = await api.get(`/api/inventario/contenedor/${encodeURIComponent(numero)}/fotos-huerfanas`)
    return data
  },

  urlExportarExcel(numero) {
    return `${API_URL}/api/inventario/contenedor/${encodeURIComponent(numero)}/exportar-excel`
  },
}
