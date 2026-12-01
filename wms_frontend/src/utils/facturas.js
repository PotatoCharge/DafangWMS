/**
 * Utilidades compartidas para cálculo, búsqueda sin acentos y agrupación de facturas.
 */

export function normalizarTextoBusqueda(valor) {
  return String(valor || '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .trim()
}

export function pesoFacturaKg(fac) {
  if (Array.isArray(fac?.partes) && fac.partes.length > 0) {
    const sumaPartes = fac.partes.reduce((sum, parte) => sum + pesoFacturaKg(parte), 0)
    return Math.round(sumaPartes * 100) / 100
  }
  const suma = (fac?.items || []).reduce(
    (sum, item) =>
      sum +
      (Number(item.peso_total) || (Number(item.peso_unitario) || 0) * (Number(item.cantidad) || 0)),
    0,
  )
  return Math.round(suma * 100) / 100
}

export function claveOrdenContenedor(numero) {
  const texto = String(numero || '').trim()
  const match = texto.match(/\d+/)
  if (match) {
    return [0, Number(match[0]), texto.toLowerCase()]
  }
  return [1, 0, texto.toLowerCase()]
}

export function compararContenedores(a, b) {
  const ka = claveOrdenContenedor(a)
  const kb = claveOrdenContenedor(b)
  if (ka[0] !== kb[0]) return ka[0] - kb[0]
  if (ka[1] !== kb[1]) return ka[1] - kb[1]
  return ka[2].localeCompare(kb[2])
}

export function formatearResumenEstados(estadosResumen = {}) {
  const entradas = Object.entries(estadosResumen || {}).filter(([, c]) => Number(c) > 0)
  if (entradas.length <= 1) return ''
  return entradas.map(([estado, count]) => `${count} ${estado}`).join(' · ')
}

export function agruparFacturasPorNumero(facturas = [], { contenedorFiltro = '' } = {}) {
  const mapa = new Map()

  for (const fac of facturas || []) {
    const numero = String(fac.numero_factura || '').trim()
    const clave = `${fac.codigo_cliente || 'SIN'}::${numero}`
    if (!mapa.has(clave)) {
      mapa.set(clave, [])
    }
    mapa.get(clave).push(fac)
  }

  const resultado = []
  for (const [clave, todasPartes] of mapa.entries()) {
    const filtradas = contenedorFiltro
      ? todasPartes.filter((p) => p.contenedor === contenedorFiltro)
      : todasPartes
    if (filtradas.length === 0) continue

    const partes = [...filtradas].sort(
      (a, b) => compararContenedores(a.contenedor, b.contenedor) || (a.id - b.id),
    )

    const estadosResumen = {}
    for (const p of partes) {
      const est = p.estado_llegada || 'En Tránsito'
      estadosResumen[est] = (estadosResumen[est] || 0) + 1
    }
    const estadosUnicos = Object.keys(estadosResumen)
    const estadoConsolidado = estadosUnicos.length === 1 ? estadosUnicos[0] : 'Mixto'

    const contenedores = partes.map((p) => p.contenedor || 'S/N')
    const firmas = partes.flatMap((p) => p.firmas || [])
    const primera = partes[0]

    resultado.push({
      clave_grupo: clave,
      id: primera.id,
      numero_factura: primera.numero_factura,
      cliente: primera.cliente,
      codigo_cliente: primera.codigo_cliente,
      contenedor: contenedores.length === 1 ? contenedores[0] : contenedores.join(', '),
      contenedores,
      cantidad_partes: partes.length,
      total_partes_factura: todasPartes.length,
      es_unificada: partes.length > 1,
      estado_llegada: estadoConsolidado,
      estados_resumen: estadosResumen,
      cantidad_esperada: partes.reduce((s, p) => s + (Number(p.cantidad_esperada) || 0), 0),
      cantidad_recibida: partes.reduce((s, p) => s + (Number(p.cantidad_recibida) || 0), 0),
      cantidad_despachada: partes.reduce((s, p) => s + (Number(p.cantidad_despachada) || 0), 0),
      monto_mercancia: Math.round(
        partes.reduce((s, p) => s + (Number(p.monto_mercancia) || 0), 0) * 100,
      ) / 100,
      cbm_total: Math.round(
        partes.reduce((s, p) => s + (Number(p.cbm_total) || 0), 0) * 10000,
      ) / 10000,
      total_items: partes.reduce((s, p) => s + (p.items?.length || 0), 0),
      tiene_foto_factura: partes.some((p) => Boolean(p.foto_factura_url)),
      tiene_firma: partes.some((p) => Boolean(p.foto_guia_firmada_url || (p.firmas && p.firmas.length > 0))),
      tiene_notas: partes.some((p) => Boolean(p.notas_faltante && p.notas_faltante.trim())),
      foto_factura_url:
        partes.length === 1
          ? primera.foto_factura_url
          : partes.find((p) => p.foto_factura_url)?.foto_factura_url || null,
      foto_guia_firmada_url: partes.length === 1 ? primera.foto_guia_firmada_url : null,
      firmas,
      notas_faltante: partes.length === 1 ? primera.notas_faltante : null,
      items: partes.length === 1 ? primera.items || [] : [],
      partes,
    })
  }

  return resultado
}

export function coincideFiltroFactura(fac, qNormalizado) {
  const q = normalizarTextoBusqueda(qNormalizado)
  if (!q) return true
  return (
    normalizarTextoBusqueda(fac.numero_factura).includes(q) ||
    normalizarTextoBusqueda(fac.cliente).includes(q) ||
    normalizarTextoBusqueda(fac.codigo_cliente).includes(q) ||
    (fac.items || []).some(
      (item) =>
        normalizarTextoBusqueda(item.descripcion_traducida).includes(q) ||
        normalizarTextoBusqueda(item.descripcion_original).includes(q),
    )
  )
}

export function agruparFacturasPorCliente(
  facturas = [],
  { filtroTexto = '', soloPendientes = false } = {},
) {
  const mapa = {}
  const q = normalizarTextoBusqueda(filtroTexto)

  for (const fac of facturas) {
    const clave = `${fac.codigo_cliente || 'SIN'}::${fac.cliente || 'Sin nombre'}`
    if (!mapa[clave]) {
      mapa[clave] = {
        clave,
        cliente: fac.cliente || 'Sin nombre',
        codigo_cliente: fac.codigo_cliente || '',
        facturas: [],
        pendientesIds: [],
        totalFacturas: 0,
        totalEsperadas: 0,
        totalRecibidas: 0,
        totalCbm: 0,
        totalPeso: 0,
      }
    }

    const g = mapa[clave]
    g.totalFacturas += 1
    g.totalEsperadas += Number(fac.cantidad_esperada) || 0
    g.totalRecibidas += Number(fac.cantidad_recibida) || 0
    g.totalCbm += Number(fac.cbm_total) || 0
    g.totalPeso += pesoFacturaKg(fac)

    if (
      soloPendientes &&
      !['En Tránsito', 'Por Confirmar', 'Llegada Parcial'].includes(fac.estado_llegada)
    ) {
      continue
    }

    if (!coincideFiltroFactura(fac, q)) {
      continue
    }

    g.facturas.push(fac)
    if (['En Tránsito', 'Por Confirmar', 'Llegada Parcial'].includes(fac.estado_llegada)) {
      g.pendientesIds.push(fac.id)
    }
  }

  return Object.values(mapa).filter((g) => g.facturas.length > 0)
}

export function invalidarCachesRelacionadasContenedor(dataStore, facturas = []) {
  if (!dataStore) return
  for (const clave of ['1', '2', 'otros']) {
    if (dataStore.contenedores?.[clave]) {
      dataStore.contenedores[clave].loaded = false
    }
  }
  dataStore.opcionesContenedoresLoaded = false
  dataStore.facturasLoaded = false
  dataStore.clientesLoaded = false
  if (dataStore.opcionesFacturas) {
    dataStore.opcionesFacturas.loaded = false
  }
  for (const fac of facturas) {
    if (fac?.id != null) {
      dataStore.invalidarFactura(fac.id)
    }
  }
}
