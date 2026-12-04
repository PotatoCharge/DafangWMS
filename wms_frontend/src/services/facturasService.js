import { api } from './http'

export const facturasService = {
  async listar(params = {}) {
    const { data } = await api.get('/api/inventario/facturas', { params })
    return data
  },

  async resumenFaltantes(params = {}) {
    const { data } = await api.get('/api/inventario/facturas/faltantes/resumen', { params })
    return data
  },

  async obtenerOpciones() {
    const { data } = await api.get('/api/inventario/facturas/opciones')
    return data
  },

  async obtenerDetalle(id) {
    const { data } = await api.get(`/api/inventario/factura/${id}`)
    return data
  },

  async actualizar(id, formData) {
    const { data } = await api.put(`/api/inventario/factura/${id}`, formData)
    return data
  },

  async eliminar(id) {
    const { data } = await api.delete(`/api/inventario/factura/${id}`)
    return data
  },

  async eliminarFoto(id) {
    const { data } = await api.delete(`/api/inventario/factura/${id}/foto`)
    return data
  },

  async guardarNota(id, nota) {
    const { data } = await api.put(`/api/inventario/factura/${id}/nota`, { nota })
    return data
  },

  async marcarNoRecibido(id) {
    const { data } = await api.put(`/api/inventario/factura/${id}/no-recibido`)
    return data
  },

  async listarFotosHuerfanas(id) {
    const { data } = await api.get(`/api/inventario/factura/${id}/fotos-huerfanas`)
    return data
  },

  async asignarHuerfana(facturaId, huerfanaId) {
    const { data } = await api.put(`/api/inventario/factura/${facturaId}/asignar-huerfana/${huerfanaId}`)
    return data
  },

  async eliminarHuerfana(huerfanaId) {
    const { data } = await api.delete(`/api/inventario/factura-huerfana/${huerfanaId}`)
    return data
  },

  async recepcionMasiva(facturaIds) {
    const { data } = await api.put('/api/inventario/facturas/recepcion-masiva', {
      factura_ids: facturaIds,
    })
    return data
  },

  async revertirMasiva(facturaIds) {
    const { data } = await api.put('/api/inventario/facturas/revertir-masiva', {
      factura_ids: facturaIds,
    })
    return data
  },

  async crearItem(facturaId, formData) {
    const { data } = await api.post(`/api/inventario/factura/${facturaId}/item`, formData)
    return data
  },

  async actualizarItem(itemId, formData) {
    const { data } = await api.put(`/api/inventario/item/${itemId}`, formData)
    return data
  },

  async eliminarItem(itemId) {
    const { data } = await api.delete(`/api/inventario/item/${itemId}`)
    return data
  },

  async eliminarFotoItem(itemId) {
    const { data } = await api.delete(`/api/inventario/item/${itemId}/foto`)
    return data
  },

  async recibirItem(itemId, cantidadRecibida) {
    const { data } = await api.put(`/api/inventario/item/${itemId}/recibir`, {
      cantidad_recibida: cantidadRecibida,
    })
    return data
  },

  async recibirFactura(facturaId, cantidadARecibir) {
    const { data } = await api.put(`/api/inventario/factura/${facturaId}/recibir`, {
      cantidad_a_recibir: cantidadARecibir,
    })
    return data
  },

  async crearManual(formData) {
    const { data } = await api.post('/api/inventario/factura-manual/', formData)
    return data
  },
}
