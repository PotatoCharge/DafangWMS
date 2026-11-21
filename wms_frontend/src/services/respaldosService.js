import { api } from './http'
import { API_URL } from '../config'

export const respaldosService = {
  async obtenerResumen(forzarEscaneo = false) {
    const { data } = await api.get('/api/respaldos/resumen', {
      params: forzarEscaneo ? { forzar_escaneo: true } : undefined,
    })
    return data
  },

  async obtenerEstado() {
    const { data } = await api.get('/api/respaldos/estado', { silencioso: true })
    return data
  },

  async guardarConfig(payload) {
    const { data } = await api.put('/api/respaldos/config', payload)
    return data
  },

  async guardarCredencialesGDrive(payload) {
    const { data } = await api.put('/api/respaldos/gdrive/credenciales', payload)
    return data
  },

  async iniciarOAuthGDrive(origin) {
    const { data } = await api.post('/api/respaldos/gdrive/oauth/iniciar', { origin })
    return data
  },

  async probarGDrive() {
    const { data } = await api.post('/api/respaldos/gdrive/probar')
    return data
  },

  async desconectarGDrive() {
    const { data } = await api.post('/api/respaldos/gdrive/desconectar')
    return data
  },

  async reiniciarIndiceSync() {
    const { data } = await api.post('/api/respaldos/sync/reiniciar-indice')
    return data
  },

  async ejecutarRespaldo(payload = {}) {
    const { data } = await api.post('/api/respaldos/ejecutar', payload)
    return data
  },

  async cancelarRespaldo() {
    const { data } = await api.post('/api/respaldos/cancelar')
    return data
  },

  async listarHistorial(limit = 25, offset = 0) {
    const { data } = await api.get('/api/respaldos/historial', {
      params: { limit, offset },
    })
    return data
  },

  urlDescarga(respaldoId) {
    const base = (API_URL || '').replace(/\/+$/, '')
    return `${base}/api/respaldos/historial/${respaldoId}/descargar`
  },

  async eliminarRespaldo(respaldoId, eliminarEnDrive = false) {
    const { data } = await api.delete(`/api/respaldos/historial/${respaldoId}`, {
      params: eliminarEnDrive ? { eliminar_en_drive: true } : undefined,
    })
    return data
  },
}
