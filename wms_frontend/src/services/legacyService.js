import { API_URL } from '../config'
import { api } from './http'

export const legacyService = {
  async obtenerPanel(params = {}) {
    const { data } = await api.get('/api/legacy/panel', { params })
    return data
  },

  async listarFacturas(params = {}) {
    const { data } = await api.get('/api/legacy/facturas', { params })
    return data
  },

  async subirFirma(facturaId, formData) {
    const { data } = await api.post(`/api/legacy/facturas/${facturaId}/firma`, formData)
    return data
  },

  async sincronizarSqlite(forzar = true) {
    const { data } = await api.post(`/api/legacy/sincronizar-sqlite?forzar=${forzar ? 'true' : 'false'}`)
    return data
  },

  urlExcelFirmasGlobal() {
    return `${API_URL}/api/legacy/excel-firmas-global`
  },
}
