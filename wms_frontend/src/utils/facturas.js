/**
 * Utilidades compartidas para cálculo y agrupación de facturas dentro de contenedores.
 */

export function pesoFacturaKg(fac) {
  return (fac?.items || []).reduce(
    (sum, item) =>
      sum +
      (Number(item.peso_total) || (Number(item.peso_unitario) || 0) * (Number(item.cantidad) || 0)),
    0,
  )
}

export function coincideFiltroFactura(fac, qNormalizado) {
  if (!qNormalizado) return true
  return (
    String(fac.numero_factura || '').toLowerCase().includes(qNormalizado) ||
    String(fac.cliente || '').toLowerCase().includes(qNormalizado) ||
    String(fac.codigo_cliente || '').toLowerCase().includes(qNormalizado) ||
    (fac.items || []).some(
      (item) =>
        String(item.descripcion_traducida || '').toLowerCase().includes(qNormalizado) ||
        String(item.descripcion_original || '').toLowerCase().includes(qNormalizado),
    )
  )
}

export function agruparFacturasPorCliente(
  facturas = [],
  { filtroTexto = '', soloPendientes = false } = {},
) {
  const mapa = {}
  const q = String(filtroTexto || '').trim().toLowerCase()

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
