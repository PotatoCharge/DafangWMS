export function formatearBytes(bytes) {
  if (bytes === null || bytes === undefined || Number.isNaN(Number(bytes))) return '—'
  const val = Number(bytes)
  if (val === 0) return '0 B'
  const unidades = ['B', 'KB', 'MB', 'GB', 'TB']
  let idx = 0
  let num = val
  while (num >= 1024 && idx < unidades.length - 1) {
    num /= 1024
    idx += 1
  }
  const decimales = idx === 0 ? 0 : num >= 100 ? 0 : num >= 10 ? 1 : 2
  return `${num.toFixed(decimales)} ${unidades[idx]}`
}

export function formatearDuracion(segundos) {
  if (segundos === null || segundos === undefined || Number.isNaN(Number(segundos))) return '—'
  const total = Math.max(0, Math.round(Number(segundos)))
  if (total < 60) return `${total}s`
  const min = Math.floor(total / 60)
  const seg = total % 60
  if (min < 60) return seg ? `${min}m ${seg}s` : `${min}m`
  const hrs = Math.floor(min / 60)
  const remMin = min % 60
  return remMin ? `${hrs}h ${remMin}m` : `${hrs}h`
}

export function formatearFechaHora(isoUtc) {
  if (!isoUtc) return '—'
  const d = new Date(isoUtc)
  if (Number.isNaN(d.getTime())) return isoUtc
  return d.toLocaleString('es-VE', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: true,
  })
}

export function badgeEstadoRespaldo(estado) {
  switch (estado) {
    case 'completado':
      return { tone: 'success', label: 'Completado' }
    case 'en_progreso':
      return { tone: 'info', label: 'En curso' }
    case 'parcial':
      return { tone: 'warning', label: 'Con avisos' }
    case 'cancelado':
      return { tone: 'neutral', label: 'Cancelado' }
    case 'interrumpido':
      return { tone: 'warning', label: 'Interrumpido' }
    case 'error':
      return { tone: 'danger', label: 'Error' }
    default:
      return { tone: 'neutral', label: estado || 'Desconocido' }
  }
}
