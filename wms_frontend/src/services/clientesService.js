import { api } from './http'

export const clientesService = {
  async listar(params = {}) {
    const { data } = await api.get('/api/inventario/clientes', { params })
    return data
  },

  async obtenerDetalle(codigo) {
    const { data } = await api.get(`/api/inventario/cliente/${encodeURIComponent(codigo)}`)
    return data
  },

  async crear(payload) {
    const { data } = await api.post('/api/inventario/cliente/', payload)
    return data
  },

  async actualizar(id, payload) {
    const { data } = await api.put(`/api/inventario/cliente/${id}`, payload)
    return data
  },

  async eliminar(id) {
    const { data } = await api.delete(`/api/inventario/cliente/${id}`)
    return data
  },
}
