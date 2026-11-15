import { api } from './http'

export const importacionService = {
  async subirPaquete(formData) {
    const { data } = await api.post('/api/inventario/upload-paquete/', formData, {
      timeout: 5 * 60 * 1000,
    })
    return data
  },

  async subirExcel(formData) {
    const { data } = await api.post('/api/inventario/upload-excel/', formData, {
      timeout: 10 * 60 * 1000,
    })
    return data
  },
}
