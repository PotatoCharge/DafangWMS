import { api } from './http'

export const authService = {
  async login(username, password) {
    const formData = new FormData()
    formData.append('username', username)
    formData.append('password', password)
    const { data } = await api.post('/api/auth/login', formData)
    return data
  },

  async me(config = {}) {
    const { data } = await api.get('/api/auth/me', config)
    return data
  },

  async refresh(config = {}) {
    const { data } = await api.post('/api/auth/refresh', null, config)
    return data
  },

  async logout() {
    const { data } = await api.post('/api/auth/logout')
    return data
  },

  async listarUsuarios() {
    const { data } = await api.get('/api/auth/usuarios')
    return data
  },

  async crearUsuario(payload) {
    const { data } = await api.post('/api/auth/usuarios', payload)
    return data
  },

  async actualizarUsuario(id, payload) {
    const { data } = await api.put(`/api/auth/usuarios/${id}`, payload)
    return data
  },

  async eliminarUsuario(id) {
    const { data } = await api.delete(`/api/auth/usuarios/${id}`)
    return data
  },

  async obtenerHorarioVisores() {
    const { data } = await api.get('/api/auth/horario-visores')
    return data
  },

  async actualizarHorarioVisores(payload) {
    const { data } = await api.put('/api/auth/horario-visores', payload)
    return data
  },

  async actualizarBloqueoTotalVisores(bloqueoTotal) {
    const { data } = await api.patch('/api/auth/horario-visores/bloqueo-total', {
      bloqueo_total: Boolean(bloqueoTotal),
    })
    return data
  },
}
