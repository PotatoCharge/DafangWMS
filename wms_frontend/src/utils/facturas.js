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
  const suma = (fac?.items || []).reduce(
    (sum, item) =>
      sum +
      (Number(item.peso_total) || (Number(item.peso_unitario) || 0) * (Number(item.cantidad) || 0)),
    0,
  )
  return Math.round(suma * 100) / 100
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
