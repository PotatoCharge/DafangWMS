<template>
  <div class="card fade-in">
    <div style="display: flex; justify-content: space-between; border-bottom: 2px solid #e2e8f0; padding-bottom: 15px; margin-bottom: 20px; flex-wrap: wrap; gap: 10px;">
      <h2 style="margin: 0;">🚚 Gestión de Despachos</h2>
      <div style="display: flex; gap: 10px; flex-wrap: wrap;">
        <button class="btn-outline" :class="{'btn-primary': subVistaDespachos === 'historial', 'text-white': subVistaDespachos === 'historial'}" @click="subVistaDespachos = 'historial'">📜 Historial</button>
        <button v-if="permisos.crear" class="btn-outline" :class="{'btn-primary': subVistaDespachos === 'nuevo', 'text-white': subVistaDespachos === 'nuevo'}" @click="iniciarNuevoDespacho">➕ Nuevo Viaje</button>
        <button class="btn-outline" :class="{'btn-primary': subVistaDespachos === 'choferes', 'text-white': subVistaDespachos === 'choferes'}" @click="subVistaDespachos = 'choferes'">👥 Choferes</button>
        <button class="btn-outline" :class="{'btn-primary': subVistaDespachos === 'balance', 'text-white': subVistaDespachos === 'balance'}" @click="subVistaDespachos = 'balance'">📊 Cierre Diario</button>
        
        <a v-if="permisos.ver_firmas" :href="getDescargaUrl('/api/despachos/excel-firmas-global/todos')" target="_blank" class="btn-success pulse-btn" style="text-decoration:none; padding: 6px 12px; font-weight: bold; border-radius: 6px; box-shadow: 0 4px 10px rgba(16, 185, 129, 0.3);">
          📊 Excel Firmas
        </a>
      </div>
    </div>

    <!-- SUB-VISTA: HISTORIAL -->
    <div v-if="subVistaDespachos === 'historial'" class="fade-in">
      <div class="historial-filtros">
        <div class="filtros-fecha">
          <button class="btn-outline" title="Día anterior" @click="moverDia(-1)">◀</button>
          <CalendarioSelector v-model="fechaHistorial" />
          <button class="btn-outline" title="Día siguiente" @click="moverDia(1)">▶</button>
          <button class="btn-outline" @click="fechaHistorial = obtenerFechaLocalHoy()">Hoy</button>
          <button v-if="fechaHistorial" class="btn-outline" @click="fechaHistorial = ''">Ver todos</button>
        </div>
        <div class="filtros-busqueda">
          <input type="text" v-model="filtroHistorialDespachos" placeholder="🔍 Buscar N° Factura, Código o Cliente..." class="text-input" style="width: 100%; border-color: #0ea5e9; font-weight: 500;" />
          <button v-if="filtroHistorialDespachos" @click="filtroHistorialDespachos = ''" class="btn-link" style="position: absolute; right: 10px; top: 50%; transform: translateY(-50%); color: #ef4444; font-size: 18px;">✖</button>
        </div>
      </div>
      <p class="resumen-historial">
        {{ fechaHistorial ? `Mostrando despachos del ${fechaHistorialTexto}` : 'Mostrando todos los despachos' }}
        <span v-if="historialTotal" class="text-muted">· {{ historialTotal }} registro(s)</span>
      </p>
      
      <div class="table-responsive">
        <table class="items-table mobile-card-table">
          <thead><tr><th>Código Despacho</th><th>Fecha</th><th>Responsable / Chofer</th><th>Cajas Movidas</th><th>Estado</th><th>Acciones</th></tr></thead>
          <tbody>
            <tr v-for="despacho in historialDespachosFiltrado" :key="despacho.id">
              <td data-label="Código Despacho" class="font-bold highlight-blue">
                <span class="clickable-text" @click="irADetalleDespacho(despacho.codigo_despacho, false)" style="display: block;">{{ despacho.codigo_despacho }}</span>
                
                <!-- ETIQUETAS DE BÚSQUEDA INTERACTIVA (FACTURA / CLIENTE) -->
                <div v-if="despacho.info_busqueda && (despacho.info_busqueda.facturas.length > 0 || despacho.info_busqueda.clientes.length > 0)" style="font-size: 11px; color: #059669; margin-top: 5px; font-weight: 600; background: #ecfdf5; padding: 4px 8px; border-radius: 4px; display: inline-block; border: 1px solid #a7f3d0;">
                  <span v-if="despacho.info_busqueda.facturas.length > 0">
                    ✔️ Factura: {{ despacho.info_busqueda.facturas.join(', ') }}
                  </span>
                  <span v-if="despacho.info_busqueda.clientes.length > 0" :style="despacho.info_busqueda.facturas.length > 0 ? 'margin-left: 8px;' : ''">
                    ✔️ Cliente: {{ despacho.info_busqueda.clientes.join(', ') }}
                  </span>
                </div>
              </td>
              <td data-label="Fecha">{{ formatearFecha(despacho.fecha) }} <span class="text-muted">{{ despacho.hora }}</span></td>
              <td data-label="Responsable"><span class="badge badge-info">{{ despacho.responsable }}</span></td>
              <td data-label="Cajas Movidas" class="font-bold text-center text-emerald text-lg">{{ despacho.total_cajas }}</td>
              <td data-label="Estado">
                <span :class="despacho.estado === 'Confirmado' ? 'badge badge-success' : 'badge badge-warning'">
                  {{ despacho.estado === 'Confirmado' ? '✅ Confirmado' : '🟡 En Carga' }}
                </span>
              </td>
              <td data-label="Acciones" style="white-space: nowrap;">
                <button class="btn-outline btn-sm" style="margin-right:5px; border-color:#0ea5e9; color:#0284c7;" @click="irADetalleDespacho(despacho.codigo_despacho, false)">
                  {{ despacho.estado === 'En Carga' ? '🛠️ Continuar Armado' : '👁️ Ver Detalle' }}
                </button>
                <button v-if="permisos.eliminar" class="btn-danger btn-sm" @click="eliminarDespachoCompleto(despacho.codigo_despacho)" title="Eliminar todo el despacho">🗑️</button>
              </td>
            </tr>
            <tr v-if="historialDespachosFiltrado.length === 0">
              <td colspan="6" class="text-center text-muted" style="padding: 20px;">
                {{ fechaHistorial ? `No hay despachos para el ${fechaHistorialTexto}.` : 'No hay despachos registrados o que coincidan con la búsqueda.' }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <Paginador
        :pagina="historialPagina"
        :total="historialTotal"
        :por-pagina="historialPorPagina"
        :cantidad="historialDespachosFiltrado.length"
        :cargando="cargandoHistorial"
        @cambiar="recargarHistorial"
      />
    </div>
    <div v-if="subVistaDespachos === 'nuevo'" class="fade-in">
      <div style="background: #f8fafc; padding: 20px; border-radius: 8px; border: 1px solid #e2e8f0; max-width: 800px; margin: 0 auto;">
        <h3 style="margin-top: 0; color: #0f172a; text-align: center;">1. Configurar Nuevo Viaje (Borrador)</h3>
        <p style="text-align: center; color: #64748b; margin-bottom: 25px;">Selecciona el chofer y la fecha. Luego podrás empezar a meter facturas libremente al camión.</p>
        
        <div class="grid-3" style="margin-bottom: 25px;">
          <div>
            <label>¿Quién retira? *</label>
            <select v-model="formDespacho.chofer_id" class="text-input" style="font-weight: bold;">
              <option value="" disabled>Seleccione un chofer...</option>
              <option v-for="c in listaChoferes" :key="c.id" :value="c.id">{{ c.nombre }}</option>
            </select>
          </div>
          <div>
            <label>Fecha de Salida *</label>
            <input type="date" v-model="formDespacho.fecha" required class="text-input" style="font-weight: bold; color: #0369a1;" />
          </div>
          <div>
            <label>Ruta / Destino (Opcional)</label>
            <input type="text" v-model="formDespacho.ruta" class="text-input" placeholder="Ej: Caracas - Valencia" />
          </div>
        </div>

        <button class="btn-success pulse-btn w-full" style="padding: 15px; font-size: 16px;" @click="procesarCrearDespacho" :disabled="cargandoDespacho || formDespacho.chofer_id === '' || !formDespacho.fecha">
          {{ cargandoDespacho ? '⏳ Creando Borrador...' : '🚚 CREAR CAMIÓN Y EMPEZAR A CARGAR' }}
        </button>
      </div>
    </div>

    <!-- SUB-VISTA: DETALLE Y MESA DE TRABAJO -->
    <div v-if="subVistaDespachos === 'detalle_despacho' && detalleDespachoActual" class="fade-in">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 15px; flex-wrap: wrap; gap: 10px;">
        <button class="btn-outline" @click="subVistaDespachos = 'historial'">⬅️ Volver al Historial</button>
        <span :class="detalleDespachoActual.estado === 'Confirmado' ? 'badge badge-success' : 'badge badge-warning'" style="font-size: 16px; padding: 6px 12px;">
          {{ detalleDespachoActual.estado === 'Confirmado' ? '✅ VIAJE CONFIRMADO Y CERRADO' : '🟡 CAMIÓN EN CARGA (BORRADOR)' }}
        </span>
      </div>
      
      <!-- CABECERA DEL DESPACHO -->
      <div style="background: #f0f9ff; padding: 20px; border-radius: 8px; border: 1px solid #bae6fd; margin-bottom: 20px;">
        <div v-if="editandoDatosDespacho" class="fade-in">
          <div class="grid-4">
            <div><label>Fecha</label><input type="date" v-model="formEditarDespacho.fecha" class="text-input" /></div>
            <div>
              <label>Hora de salida</label>
              <div style="display: flex; gap: 6px;">
                <input type="time" v-model="formEditarDespacho.hora" class="text-input" />
                <button type="button" class="btn-outline" title="Sincronizar con la hora del PC" @click="sincronizarHoraPc" style="white-space: nowrap; padding: 0 10px;">🕒 Ahora</button>
              </div>
            </div>
            <div>
              <label>Responsable</label>
              <select v-model="formEditarDespacho.chofer_id" class="text-input">
                <option v-for="c in listaChoferes" :key="c.id" :value="c.id">{{ c.nombre }}</option>
              </select>
            </div>
            <div><label>Ruta</label><input type="text" v-model="formEditarDespacho.ruta" class="text-input" /></div>
          </div>
          <div style="margin-top: 15px;">
            <button class="btn-success" @click="guardarEdicionDespacho">💾 Guardar Cambios</button>
            <button class="btn-outline" @click="editandoDatosDespacho = false" style="margin-left: 10px;">❌ Cancelar</button>
          </div>
        </div>
        <div v-else style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 15px;">
          <div>
            <div style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap;">
              <h2 style="margin: 0; color: #0369a1;">{{ detalleDespachoActual.codigo_despacho }}</h2>
              <button v-if="permisos.editar && detalleDespachoActual.estado === 'En Carga'" class="btn-outline btn-sm" style="background: white; border-color: #0ea5e9; color: #0284c7;" @click="iniciarEdicionDatosDespacho">
                ✏️ Editar Info Viaje
              </button>
            </div>
            <p style="margin: 6px 0 0 0; color: #0c4a6e;">
              Resp: <strong>{{ detalleDespachoActual.responsable }}</strong> | Ruta: <strong>{{ detalleDespachoActual.ruta || 'N/A' }}</strong> | Fecha: <strong>{{ formatearFecha(detalleDespachoActual.fecha) }}</strong><template v-if="detalleDespachoActual.hora"> ({{ detalleDespachoActual.hora }})</template>
            </p>
            <div style="display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px;">
              <span class="badge cbm-camion">📦 CBM: {{ cbmDespacho }} m³</span>
              <span class="badge peso-camion">⚖️ Peso: {{ pesoDespacho }} kg</span>
            </div>
          </div>
          <div style="display: flex; gap: 10px; flex-wrap: wrap;">
            <template v-if="detalleDespachoActual.estado === 'Confirmado'">
              <button v-if="permisos.editar" class="btn-outline" style="border-color: #f59e0b; color: #d97706; background: white;" @click="cambiarEstadoDespacho('En Carga')" title="Si el cliente canceló el viaje o faltó algo, reábrelo.">🔄 Reabrir Viaje</button>
              <a :href="getDescargaUrl(`/api/despachos/${detalleDespachoActual.codigo_despacho}/pdf`)" target="_blank" class="btn-primary" style="text-decoration:none;">📄 Imprimir Guía PDF</a>
              <a :href="getDescargaUrl(`/api/despachos/${detalleDespachoActual.codigo_despacho}/excel`)" target="_blank" class="btn-outline" style="text-decoration:none; background: white;">📊 Excel</a>
            </template>
            <template v-else>
              <button v-if="permisos.editar || permisos.crear" class="btn-success pulse-btn" style="box-shadow: 0 4px 10px rgba(16, 185, 129, 0.4);" @click="cambiarEstadoDespacho('Confirmado')">✅ CONFIRMAR Y CERRAR CAMIÓN</button>
            </template>
          </div>
        </div>
      </div>

      <!-- BUSCADOR PARA AGREGAR FACTURAS (SOLO SI ESTÁ EN CARGA) -->
      <div v-if="(permisos.editar || permisos.crear) && detalleDespachoActual.estado === 'En Carga'" style="background: #f8fafc; border: 2px dashed #94a3b8; padding: 15px 20px; border-radius: 8px; margin-bottom: 20px;">
        <h4 style="margin: 0 0 10px 0; color: #0f172a;">➕ Agregar Factura al Camión</h4>
        <div style="display: flex; gap: 12px; align-items: flex-end; flex-wrap: wrap;">
          <div ref="buscadorFacturaContainerRef" style="position: relative; flex: 1; min-width: 260px; max-width: 680px;">
            <label style="font-size: 12px;">Buscar Factura o Cliente (Recibida o Por Recibir):</label>
            <input 
              type="text" 
              v-model="buscarFacturaAgregarDetalle" 
              class="text-input" 
              placeholder="🔍 Escribe N° de factura, código o nombre de cliente..." 
              @focus="mostrarDropdownAgregar = true"
              @click="mostrarDropdownAgregar = true"
              @input="mostrarDropdownAgregar = true"
              @keydown.esc="mostrarDropdownAgregar = false"
            />
            <div v-if="mostrarDropdownAgregar && buscarFacturaAgregarDetalle && facturasDisponiblesParaAgregarDetalle.length > 0" class="search-dropdown despacho-search-dropdown">
              <div
                v-for="fac in facturasDisponiblesParaAgregarDetalle"
                :key="fac.id"
                class="search-dropdown-item despacho-dropdown-item"
                @click="seleccionarFacturaParaAgregarDetalle(fac)"
              >
                <div class="despacho-item-info">
                  <div>
                    <strong>{{ fac.numero_factura }}</strong>
                    <span class="text-slate"> (Cont: {{ fac.contenedor }} | Cód: <strong style="color: #0284c7;">{{ fac.codigo_cliente }}</strong> - {{ fac.cliente }})</span>
                  </div>
                  <div class="despacho-item-meta">
                    <span v-if="disponibleFactura(fac) > 0" class="text-emerald font-bold">
                      ✅ Disp: {{ disponibleFactura(fac) }} cajas
                    </span>
                    <template v-if="puedeRecibirFactura(fac)">
                      <span
                        class="badge"
                        :style="getBadgeEstadoStyle(fac.estado_llegada)"
                      >
                        {{ fac.estado_llegada }}
                      </span>
                      <span class="text-slate" style="font-size: 12px;">
                        Rec: {{ fac.cantidad_recibida || 0 }} / Esp: {{ fac.cantidad_esperada || 0 }}
                      </span>
                    </template>
                  </div>
                </div>

                <div v-if="puedeRecibirFactura(fac)" class="despacho-item-actions">
                  <button
                    type="button"
                    class="btn-success btn-sm"
                    :disabled="recibiendoDesdeDespacho"
                    @click.stop="recibirFacturaDesdeDespacho(fac)"
                  >
                    {{
                      recibiendoDesdeDespacho
                        ? '⏳...'
                        : (disponibleFactura(fac) > 0
                            ? `✔️ Recibir Todo (${fac.cantidad_esperada})`
                            : `✔️ Recibir (${fac.cantidad_esperada} cajas)`)
                    }}
                  </button>
                </div>
              </div>
            </div>
            <div v-if="mostrarDropdownAgregar && buscarFacturaAgregarDetalle && !buscandoFacturasAgregar && facturasDisponiblesParaAgregarDetalle.length === 0" class="search-dropdown">
              <div class="search-dropdown-item text-muted">No hay facturas disponibles ni pendientes con ese código o número.</div>
            </div>
          </div>
          <template v-if="facturaSeleccionadaParaAgregar">
            <div style="width: 150px;">
              <label style="font-size: 11px;">A Enviar (Máx {{ facturaSeleccionadaParaAgregar.disponible }}):</label>
              <input type="number" v-model.number="facturaSeleccionadaParaAgregar.a_enviar" :max="facturaSeleccionadaParaAgregar.disponible" min="1" class="text-input" style="text-align: center; font-weight: bold;" />
            </div>
            <button class="btn-primary" style="height: 42px;" @click="confirmarAgregarFacturaADespacho" :disabled="agregandoFacturaDetalle">
              {{ agregandoFacturaDetalle ? '⏳...' : '✔️ Subir al Camión' }}
            </button>
            <button class="btn-outline" style="height: 42px;" @click="facturaSeleccionadaParaAgregar = null">✖</button>
          </template>
        </div>
      </div>

      <!-- TABLA DE FACTURAS EN EL VIAJE -->
      <div style="display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px;">
        <h3 style="margin: 0; color:#0f172a;">Facturas en este viaje ({{ detalleDespachoActual.detalles.length }})</h3>
        <span class="badge" :class="firmasPendientes === 0 ? 'badge-success' : 'badge-warning'">
          ✍️ Firmas: {{ firmasFirmadas }}/{{ detalleDespachoActual.detalles.length }}
        </span>
      </div>
      <div v-if="mensajeFirma" class="firma-msg" :class="mensajeFirmaError ? 'err' : 'ok'">{{ mensajeFirma }}</div>
      <div class="table-responsive">
        <table class="items-table mobile-card-table">
          <thead><tr><th>Cliente</th><th>Factura</th><th>Contenedor</th><th>Cajas Enviadas</th><th>Acciones de Viaje</th><th v-if="detalleDespachoActual.estado === 'En Carga'">Eliminar</th></tr></thead>
          <tbody>
            <template v-for="det in detalleDespachoActual.detalles" :key="det.detalle_id">
              <tr :class="{ 'fila-firmada': Boolean(det.tiene_firma || det.foto_firma) }">
                <td data-label="Cliente" class="font-bold highlight-blue clickable-text" @click="$emit('ir-cliente', det.codigo_cliente || det.cliente)">
                  {{ det.cliente }} <span v-if="det.codigo_cliente" style="font-size: 12px; color: #0284c7;">(Cód: {{ det.codigo_cliente }})</span>
                </td>
                <td data-label="Factura" class="font-bold">
                  <span class="clickable-text highlight-blue" @click="toggleFactura(det.factura_id)">
                    {{ det.numero_factura }} <span style="font-size:10px; color:#64748b; margin-left: 4px;">{{ facturasExpandidas.includes(det.factura_id) ? '▼' : '▶' }}</span>
                  </span>
                  <div v-if="det.notas_faltante" style="font-size: 11px; background:#fef08a; padding: 3px; border-radius: 4px; margin-top:4px;">⚠️ {{ det.notas_faltante }}</div>
                </td>
                <td data-label="Contenedor">{{ det.contenedor }}</td>
                <td data-label="Cajas Enviadas">
                  <div v-if="permisos.editar && detalleDespachoActual.estado === 'En Carga'" style="display: flex; align-items: center; gap: 8px; justify-content: flex-end;">
                    <input type="number" v-model.number="det.cajas_enviadas" :max="det.max_disponible" min="1" class="text-input mini-input" style="text-align: center;" />
                    <button class="btn-success btn-sm" @click="actualizarCantidadDetalle(det.detalle_id, det.cajas_enviadas)">💾</button>
                  </div>
                  <strong v-else class="text-lg text-emerald">{{ det.cajas_enviadas }}</strong>
                </td>
                <td data-label="Acciones de Viaje">
                  <span class="badge firma-chip" :class="(det.tiene_firma || det.foto_firma) ? 'badge-success' : 'badge-warning'">
                    {{ subiendoFirmaId === det.detalle_id ? '⏳ Subiendo…' : ((det.tiene_firma || det.foto_firma) ? '✅ Firmada' : '⏳ Pendiente') }}
                  </span>
                  <button
                    v-if="permisos.editar"
                    class="btn-firmar-camara"
                    :disabled="subiendoFirmaId !== null"
                    title="Abrir la cámara y tomar la foto de la firma"
                    @click="firmarConCamara(det)"
                  >
                    {{ subiendoFirmaId === det.detalle_id ? '⏳ Subiendo…' : ((det.tiene_firma || det.foto_firma) ? '🔄 Reemplazar' : '📸 Firmar') }}
                  </button>
                  <button
                    v-if="permisos.editar"
                    class="btn-firmar-galeria"
                    :disabled="subiendoFirmaId !== null"
                    title="Elegir una foto de la galería"
                    @click="firmarConGaleria(det)"
                  >
                    🖼️
                  </button>
                  <button v-if="permisos.editar" class="btn-outline btn-sm" style="background:#f1f5f9; border-color:#cbd5e1; margin-right: 5px;" @click="abrirModalNota(det.factura_id, det.numero_factura, det.notas_faltante)">📝 Nota</button>
                  <button v-if="det.foto_firma && permisos.ver_firmas" class="btn-outline btn-sm" @click="$emit('abrir-modal', det.foto_firma)">📷 Ver Firma</button>
                </td>
                <td v-if="detalleDespachoActual.estado === 'En Carga'" data-label="Eliminar">
                  <button v-if="permisos.eliminar" class="btn-danger btn-sm" title="Quitar del camión" @click="eliminarDetalleDespacho(det.detalle_id)">🗑️ Quitar</button>
                </td>
              </tr>
              <tr v-if="facturasExpandidas.includes(det.factura_id)">
                <td :colspan="detalleDespachoActual.estado === 'En Carga' ? 6 : 5" style="padding:0; background:#f1f5f9;">
                  <div style="padding:20px; border-left:4px solid #0ea5e9;">
                    <TarjetaFactura 
                      v-if="obtenerFacturaCompleta(det.factura_id)"
                      :factura="obtenerFacturaCompleta(det.factura_id)" 
                      :backend-url="backendUrl" 
                      :puede-editar="Boolean(permisos.editar)"
                      :puede-eliminar="Boolean(permisos.eliminar)"
                      @recargar="refrescarDatosPadre" 
                      @abrir-modal="$emit('abrir-modal',$event)" 
                      @ir-cliente="$emit('ir-cliente',$event)"
                      @ir-contenedor="$emit('ir-contenedor',$event)"
                    />
                    <div v-else class="text-center text-muted" style="padding: 20px; border: 1px dashed #cbd5e1; border-radius: 8px;">
                      {{ cargandoFacturasDetalle ? 'Cargando factura...' : 'No se pudo cargar la factura.' }}
                    </div>
                  </div>
                </td>
              </tr>
            </template>
            <tr v-if="detalleDespachoActual.detalles.length === 0">
              <td colspan="6" class="text-center text-muted" style="padding: 20px;">El camión está vacío. Agrega facturas desde el buscador superior.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- LAS SUB-VISTAS DE CHOFERES, BALANCE Y MODALES -->
    <div v-if="subVistaDespachos === 'choferes'" class="fade-in">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px;">
        <p class="text-slate">Administra los choferes o camiones frecuentes.</p>
        <button v-if="permisos.crear" class="btn-primary" @click="abrirModalCrearChofer">➕ Registrar Chofer</button>
      </div>
      <div class="table-responsive">
        <table class="items-table mobile-card-table">
          <thead><tr><th>ID</th><th>Nombre</th><th>Cédula o Placa</th><th>Acción</th></tr></thead>
          <tbody>
            <tr v-for="chofer in listaChoferes" :key="chofer.id">
              <td data-label="ID" class="font-bold">{{ chofer.id === 0 ? '-' : chofer.id }}</td>
              <td data-label="Nombre" :class="{'font-bold text-emerald': chofer.id === 0}">{{ chofer.nombre }}</td>
              <td data-label="Placa">{{ chofer.cedula_placa || 'No registrada' }}</td>
              <td data-label="Acción" style="white-space: nowrap;">
                <template v-if="chofer.id !== 0">
                  <button v-if="permisos.editar" class="btn-outline btn-sm" style="margin-right: 6px;" @click="abrirModalEditarChofer(chofer)">✏️ Editar</button>
                  <button v-if="permisos.eliminar" class="btn-danger btn-sm" @click="eliminarChofer(chofer.id)">🗑️ Eliminar</button>
                </template>
                <span v-else class="text-muted">Opción fija</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div v-if="subVistaDespachos === 'balance'" class="fade-in">
      <div style="background: #f8fafc; border: 1px dashed #cbd5e1; padding: 30px; border-radius: 12px; text-align: center; max-width: 600px; margin: 0 auto;">
        <h3 style="margin-top: 0; color: #0f172a;">Generar Cierre y Balance del Día</h3>
        <div style="margin-bottom: 15px;">
          <CalendarioSelector v-model="fechaBalance" texto-vacio="Elegir fecha" />
        </div>
        <a v-if="fechaBalance" :href="getDescargaUrl(`/api/despachos/balance/${fechaBalance}/excel`)" target="_blank" class="btn-success w-full" style="padding: 12px 20px; text-decoration: none; display: inline-block;">📊 Exportar Excel de Cierre</a>
      </div>
    </div>

    <!-- MODALES: Chofer, Firma, Nota -->
    <div v-if="modalChoferAbierto" class="modal-overlay" @click="modalChoferAbierto = false">
      <div class="modal-content form-modal" @click.stop style="width: 400px; max-width: 95%;">
        <button class="modal-close" @click="modalChoferAbierto = false">✖</button>
        <h3 style="margin-top: 0; border-bottom: 2px solid #f1f5f9; padding-bottom: 10px;">{{ modoChofer === 'crear' ? '➕ Registrar Chofer' : '✏️ Editar Chofer' }}</h3>
        <form @submit.prevent="guardarChofer" style="display: flex; flex-direction: column; gap: 15px; margin-top: 15px;">
          <div><label>Nombre *</label><input type="text" v-model="formChofer.nombre" required class="text-input" /></div>
          <div><label>Cédula o Placa</label><input type="text" v-model="formChofer.cedula_placa" class="text-input" /></div>
          <button type="submit" class="btn-primary w-full mt-10" style="padding: 12px;">💾 Guardar</button>
        </form>
      </div>
    </div>

    <!-- Inputs reales para la firma: uno abre la cámara y otro la galería.
         Van ocultos visualmente (no con display:none, porque iOS no abre la
         cámara desde un input que no se renderiza). El destino se fija al
         pulsar el botón de cada factura. -->
    <input ref="inputCamara" class="input-oculto" type="file" accept="image/*" capture="environment" @change="onArchivoElegido">
    <input ref="inputGaleria" class="input-oculto" type="file" accept="image/*" @change="onArchivoElegido">

    <div v-if="modalNotaAbierto" class="modal-overlay" @click="cerrarModalNota">
      <div class="modal-content form-modal" @click.stop style="width: 400px; max-width: 95%;">
        <button class="modal-close" @click="cerrarModalNota">✖</button>
        <h3 style="margin-top: 0; color:#0f172a;">📝 Nota / Observación</h3>
        <p class="text-slate">Factura: <strong>{{ notaActualNumero }}</strong></p>
        <textarea v-model="notaActualTexto" class="text-input mt-10" rows="4" placeholder="Ej: Faltan 2 cajas, vinieron rotas..."></textarea>
        <button class="btn-primary w-full mt-15" @click="guardarNotaFactura">💾 Guardar Nota</button>
      </div>
    </div>

  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue';
import { storeToRefs } from 'pinia';
import { useDataStore } from '../stores/data';
import { useDebouncedValue } from '../composables/useDebouncedValue';
import axios from 'axios';
import TarjetaFactura from './TarjetaFactura.vue'; 
import Paginador from './Paginador.vue';
import CalendarioSelector from './CalendarioSelector.vue';

const data = useDataStore();
const {
  choferes: listaChoferes,
  historial: listaHistorialDespachos,
  historialTotal,
  historialPagina,
  historialPorPagina,
  cargandoHistorial
} = storeToRefs(data);

const props = defineProps({
  backendUrl: String,
  permisos: { type: Object, default: () => ({}) }
});

const emit = defineEmits(['recargar', 'abrir-modal', 'ir-cliente', 'ir-contenedor']);

const getDescargaUrl = (rutaRelativa) => {
  return `${props.backendUrl}${rutaRelativa}`;
};

const obtenerFechaLocalHoy = () => {
  const hoy = new Date();
  return `${hoy.getFullYear()}-${String(hoy.getMonth() + 1).padStart(2, '0')}-${String(hoy.getDate()).padStart(2, '0')}`;
};

const subVistaDespachos = ref('historial'); 
const filtroHistorialDespachos = ref(data.historialFiltros.q || '');
const filtroHistorialDespachosDebounced = useDebouncedValue(filtroHistorialDespachos, 250);
const fechaHistorial = ref(data.historialFiltros.fecha || '');

const formatearFecha = (fechaISO) => {
  if (!fechaISO || fechaISO === 'N/A') return fechaISO || 'N/A';
  const [anio, mes, dia] = fechaISO.split('-');
  return `${dia}/${mes}/${anio}`;
};

const fechaHistorialTexto = computed(() => formatearFecha(fechaHistorial.value));

const fijarFechaHistorial = (fecha) => {
  if (!fecha) return;
  // Sincroniza el store antes de que el padre recargue para evitar que una
  // petición con el filtro anterior sobrescriba la lista.
  data.actualizarFechaHistorial(fecha);
  fechaHistorial.value = fecha;
};

const moverDia = (delta) => {
  const base = fechaHistorial.value
    ? (() => {
        const [anio, mes, dia] = fechaHistorial.value.split('-').map(Number);
        return new Date(anio, mes - 1, dia);
      })()
    : new Date();

  base.setDate(base.getDate() + delta);
  fechaHistorial.value = `${base.getFullYear()}-${String(base.getMonth() + 1).padStart(2, '0')}-${String(base.getDate()).padStart(2, '0')}`;
};

const recargarHistorial = (page = historialPagina.value) => {
  return data.cargarHistorial({
    page,
    q: filtroHistorialDespachos.value,
    fecha: fechaHistorial.value
  }).catch((error) => {
    console.error('Error cargando historial de despachos:', error);
  });
};

watch(filtroHistorialDespachosDebounced, () => {
  recargarHistorial(1);
});

watch(fechaHistorial, () => {
  recargarHistorial(1);
});

onMounted(() => {
  document.addEventListener('pointerdown', cerrarDropdownAgregarSiClickAfuera);
  if (!data.historialCargado) {
    data.cargarDespachos().catch((error) => {
      console.error('Error cargando despachos:', error);
    });
  }
});

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', cerrarDropdownAgregarSiClickAfuera);
});

// El servidor ya filtró; aquí solo se calculan las etiquetas de coincidencia.
const historialDespachosFiltrado = computed(() => {
  const q = filtroHistorialDespachosDebounced.value.toLowerCase().trim();
  return listaHistorialDespachos.value.map(d => {
    if (!q) return { ...d, info_busqueda: null };

    const facturasMatch = (d.facturas || []).filter(f => String(f).toLowerCase().includes(q));
    const clientesMatch = (d.clientes || []).filter(c => String(c).toLowerCase().includes(q));

    return {
      ...d,
      info_busqueda: {
        facturas: facturasMatch,
        clientes: clientesMatch
      }
    };
  });
});

const buscadorFacturaContainerRef = ref(null);
const mostrarDropdownAgregar = ref(false);
const buscandoFacturasAgregar = ref(false);
const buscarFacturaAgregarDetalle = ref('');
const facturaSeleccionadaParaAgregar = ref(null);
const agregandoFacturaDetalle = ref(false);
const recibiendoDesdeDespacho = ref(false);

const cerrarDropdownAgregarSiClickAfuera = (event) => {
  if (buscadorFacturaContainerRef.value && !buscadorFacturaContainerRef.value.contains(event.target)) {
    mostrarDropdownAgregar.value = false;
  }
};

const buscarFacturaNuevoDespacho = ref('');
const cajasADespachar = ref([]); 
const detalleDespachoActual = ref(null);
const fechaBalance = ref(obtenerFechaLocalHoy());

// ESTADO DE EDICIÓN DE DATOS DEL DESPACHO
const editandoDatosDespacho = ref(false);
const guardandoEdicionDespacho = ref(false);
const formEditarDespacho = ref({ fecha: '', hora: '', chofer_id: '', ruta: '' });

// ESTADO DEL ACORDEÓN DE FACTURAS
const facturasExpandidas = ref([]);

// ESTADO DE CHOFERES Y MODALES
const modalChoferAbierto = ref(false);
const modoChofer = ref('crear');
const formChofer = ref({ id: null, nombre: '', cedula_placa: '' });

const modalExitoDespacho = ref(false);
const codigoDespachoGenerado = ref('');
const cargandoDespacho = ref(false);
const formDespacho = ref({ chofer_id: '', ruta: '', retiro_cliente: false, fecha: obtenerFechaLocalHoy() });

const mensajeFirma = ref('');
const mensajeFirmaError = ref(false);
const subiendoFirmaId = ref(null);          // detalle_id que se está subiendo
const firmaObjetivoDetalleId = ref(null);   // factura a la que apunta la foto elegida
const inputCamara = ref(null);
const inputGaleria = ref(null);
let temporizadorMensajeFirma = null;

const firmasFirmadas = computed(() =>
  (detalleDespachoActual.value?.detalles || []).filter(d => d.tiene_firma || d.foto_firma).length
);

// CBM y peso de lo que lleva el camión (lo calcula el backend).
const cbmDespacho = computed(() => Number(detalleDespachoActual.value?.total_cbm || 0).toFixed(2));
const pesoDespacho = computed(() => Number(detalleDespachoActual.value?.total_peso || 0).toFixed(2));
const firmasPendientes = computed(() =>
  (detalleDespachoActual.value?.detalles || []).length - firmasFirmadas.value
);

const modalNotaAbierto = ref(false);
const notaActualId = ref(null);
const notaActualNumero = ref('');
const notaActualTexto = ref('');

// --- ACORDEÓN ---
const facturasDetalle = ref({});
const cargandoFacturasDetalle = ref(false);

const toggleFactura = (factura_id) => {
  const index = facturasExpandidas.value.indexOf(factura_id);
  if (index > -1) facturasExpandidas.value.splice(index, 1);
  else facturasExpandidas.value.push(factura_id);
};

const obtenerFacturaCompleta = (id) => {
  return facturasDetalle.value[id];
};

const refrescarDatosPadre = () => {
  (detalleDespachoActual.value?.detalles || []).forEach(det => {
    data.invalidarFactura(det.factura_id);
  });
  emit('recargar');
  if (detalleDespachoActual.value) {
    irADetalleDespacho(detalleDespachoActual.value.codigo_despacho, false);
  }
};

const resultadosNuevoDespacho = ref([]);
const resultadosAgregarDetalle = ref([]);
const buscarNuevoDebounced = useDebouncedValue(buscarFacturaNuevoDespacho, 250);
const buscarAgregarDebounced = useDebouncedValue(buscarFacturaAgregarDetalle, 250);
let seqNuevoDespacho = 0;
let seqAgregarDetalle = 0;

const facturasParaDespachoBusqueda = computed(() => resultadosNuevoDespacho.value);
const facturasDisponiblesParaAgregarDetalle = computed(() =>
  resultadosAgregarDetalle.value.filter(fac => !esFacturaEnTransito(fac))
);

const disponibleFactura = (fac) => Math.max(0, (fac?.cantidad_recibida || 0) - (fac?.cantidad_despachada || 0));

const esFacturaEnTransito = (fac) => (
  fac?.estado_llegada === 'En Tránsito' || fac?.estado_contenedor === 'En Tránsito'
);

const puedeRecibirFactura = (fac) => {
  if (!fac || esFacturaEnTransito(fac)) return false;
  if ((fac.cantidad_esperada || 0) <= 0) return false;
  return (
    ['Por Confirmar', 'Llegada Parcial', 'No Recibido'].includes(fac.estado_llegada) ||
    (fac.cantidad_recibida || 0) < (fac.cantidad_esperada || 0)
  );
};

const getBadgeEstadoStyle = (estado) => {
  if (estado === 'Por Confirmar') return 'background-color: #bae6fd; color: #075985; padding: 3px 8px; border-radius: 14px; font-size: 11px; font-weight: bold;';
  if (estado === 'Llegada Parcial') return 'background-color: #ffedd5; color: #c2410c; padding: 3px 8px; border-radius: 14px; font-size: 11px; font-weight: bold;';
  if (estado === 'No Recibido') return 'background-color: #fee2e2; color: #991b1b; padding: 3px 8px; border-radius: 14px; font-size: 11px; font-weight: bold; border: 1px solid #f87171;';
  return 'background-color: #e2e8f0; color: #475569; padding: 3px 8px; border-radius: 14px; font-size: 11px; font-weight: bold;';
};

watch(buscarNuevoDebounced, async (texto) => {
  const q = (texto || '').trim();
  const seq = ++seqNuevoDespacho;
  if (!q) {
    resultadosNuevoDespacho.value = [];
    return;
  }
  try {
    const facturas = await data.buscarFacturasDisponibles(q, 20);
    if (seq === seqNuevoDespacho) resultadosNuevoDespacho.value = facturas;
  } catch (error) {
    if (seq === seqNuevoDespacho) resultadosNuevoDespacho.value = [];
    console.error('Error buscando facturas disponibles:', error);
  }
});

watch(buscarFacturaAgregarDetalle, (texto) => {
  if (!(texto || '').trim()) {
    buscandoFacturasAgregar.value = false;
    resultadosAgregarDetalle.value = [];
  } else {
    buscandoFacturasAgregar.value = true;
  }
});

watch(buscarAgregarDebounced, async (texto) => {
  const q = (texto || '').trim();
  const seq = ++seqAgregarDetalle;
  if (!q) {
    buscandoFacturasAgregar.value = false;
    resultadosAgregarDetalle.value = [];
    return;
  }
  buscandoFacturasAgregar.value = true;
  try {
    const facturas = await data.buscarFacturasParaDespacho(q, 20);
    if (seq === seqAgregarDetalle) resultadosAgregarDetalle.value = facturas;
  } catch (error) {
    if (seq === seqAgregarDetalle) resultadosAgregarDetalle.value = [];
    console.error('Error buscando facturas para despacho:', error);
  } finally {
    if (seq === seqAgregarDetalle) buscandoFacturasAgregar.value = false;
  }
});

const abrirModalNota = (id, numero, texto_actual) => {
  notaActualId.value = id;
  notaActualNumero.value = numero;
  notaActualTexto.value = texto_actual || '';
  modalNotaAbierto.value = true;
};
const cerrarModalNota = () => { modalNotaAbierto.value = false; };

const guardarNotaFactura = async () => {
  try {
    await axios.put(`${props.backendUrl}/api/inventario/factura/${notaActualId.value}/nota`, { nota: notaActualTexto.value });
    alert("¡Nota guardada!");
    cerrarModalNota();
    emit('recargar');
    if (subVistaDespachos.value === 'detalle_despacho') await irADetalleDespacho(detalleDespachoActual.value.codigo_despacho, false);
  } catch (err) { alert("Error al guardar la nota."); }
};

// --- GESTIÓN DE CHOFERES ---
const abrirModalCrearChofer = () => {
  modoChofer.value = 'crear';
  formChofer.value = { id: null, nombre: '', cedula_placa: '' };
  modalChoferAbierto.value = true;
};

const abrirModalEditarChofer = (chofer) => {
  if (chofer.id === 0) return;
  modoChofer.value = 'editar';
  formChofer.value = { id: chofer.id, nombre: chofer.nombre, cedula_placa: chofer.cedula_placa || '' };
  modalChoferAbierto.value = true;
};

const guardarChofer = async () => { 
  try { 
    if (modoChofer.value === 'crear') {
      await axios.post(`${props.backendUrl}/api/despachos/choferes`, { nombre: formChofer.value.nombre, cedula_placa: formChofer.value.cedula_placa });
    } else {
      await axios.put(`${props.backendUrl}/api/despachos/choferes/${formChofer.value.id}`, { nombre: formChofer.value.nombre, cedula_placa: formChofer.value.cedula_placa });
    }
    modalChoferAbierto.value = false; emit('recargar'); 
  } catch (e) { alert(e.response?.data?.detail || "Error al guardar chofer."); } 
};

const eliminarChofer = async (id) => { 
  if (confirm("¿Eliminar este chofer?")) { 
    try { await axios.delete(`${props.backendUrl}/api/despachos/choferes/${id}`); emit('recargar'); } 
    catch (e) { alert(e.response?.data?.detail || "Error al eliminar"); } 
  } 
};

// --- CREAR NUEVO DESPACHO ---
const iniciarNuevoDespacho = () => { 
  subVistaDespachos.value = 'nuevo'; 
  formDespacho.value = { chofer_id: '', ruta: '', retiro_cliente: false, fecha: obtenerFechaLocalHoy() };
  cajasADespachar.value = [];
  buscarFacturaNuevoDespacho.value = '';
};

const agregarFacturaACarrito = (fac) => {
  if (cajasADespachar.value.find(c => c.id === fac.id)) { buscarFacturaNuevoDespacho.value = ''; return; }
  const disp = fac.cantidad_recibida - (fac.cantidad_despachada || 0);
  
  if (disp <= 0) { 
    alert("Error: No hay inventario físico disponible en el almacén para esta factura."); 
    return; 
  }
  cajasADespachar.value.push({ id: fac.id, numero_factura: fac.numero_factura, contenedor: fac.contenedor, disponible: disp, a_enviar: disp });
  buscarFacturaNuevoDespacho.value = '';
};

const procesarCrearDespacho = async () => {
  cargandoDespacho.value = true;
  try {
    const esRetiro = formDespacho.value.chofer_id === 0;
    const resCrear = await axios.post(`${props.backendUrl}/api/despachos/crear`, {
      ruta: formDespacho.value.ruta,
      retiro_cliente: esRetiro,
      chofer_id: esRetiro ? null : formDespacho.value.chofer_id,
      fecha: formDespacho.value.fecha
    });
    const codigo = resCrear.data.codigo_despacho;
    
    if (cajasADespachar.value.length > 0) {
      await axios.post(`${props.backendUrl}/api/despachos/${codigo}/cargar`, {
        detalles: cajasADespachar.value.map(f => ({ numero_factura: f.numero_factura, contenedor_interno: f.contenedor, cajas_a_enviar: f.a_enviar || 0 }))
      });
    }

    cajasADespachar.value = [];
    // Al volver al historial, mostrar el día del viaje recién creado.
    fijarFechaHistorial(formDespacho.value.fecha);
    await irADetalleDespacho(codigo, false);
    emit('recargar');
  } catch (err) {
    alert(err.response?.data?.detail || "Error procesando el despacho.");
  } finally {
    cargandoDespacho.value = false;
  }
};

const cerrarExitoDespacho = () => { modalExitoDespacho.value = false; codigoDespachoGenerado.value = ''; };

// --- DETALLE, EDICIÓN Y ESTADOS DE DESPACHO ---
const irADetalleDespacho = async (codigo, abrirEnEdicion = false) => {
  try {
    const res = await axios.get(`${props.backendUrl}/api/despachos/detalle/${codigo}`);
    detalleDespachoActual.value = res.data;
    subVistaDespachos.value = 'detalle_despacho';
    facturasExpandidas.value = [];
    buscarFacturaAgregarDetalle.value = '';
    mostrarDropdownAgregar.value = false;
    facturaSeleccionadaParaAgregar.value = null;
    facturasDetalle.value = {};
    cargandoFacturasDetalle.value = true;

    const ids = [...new Set((res.data.detalles || []).map(det => det.factura_id))];
    Promise.all(ids.map(async (id) => {
      try {
        facturasDetalle.value[id] = await data.obtenerFactura(id, { forzar: true });
      } catch {
        // La fila mostrará el aviso de factura no disponible.
      }
    })).finally(() => {
      cargandoFacturasDetalle.value = false;
    });

    if (abrirEnEdicion) iniciarEdicionDatosDespacho();
    else editandoDatosDespacho.value = false;
  } catch (e) { alert("Error al cargar el detalle del despacho."); }
};

const cambiarEstadoDespacho = async (nuevoEstado) => {
  if (!detalleDespachoActual.value) return;
  if (nuevoEstado === 'Confirmado' && detalleDespachoActual.value.detalles.length === 0) {
    alert("No puedes confirmar un camión vacío. Agrega al menos una factura.");
    return;
  }
  if (nuevoEstado === 'En Carga' && !confirm("¿Seguro que deseas REABRIR este camión? Podrás quitar o agregar facturas nuevamente.")) return;

  try {
    await axios.put(`${props.backendUrl}/api/despachos/${detalleDespachoActual.value.codigo_despacho}/estado`, { estado: nuevoEstado });
    await irADetalleDespacho(detalleDespachoActual.value.codigo_despacho, false);
    emit('recargar');
  } catch (err) {
    alert(err.response?.data?.detail || "Error al cambiar el estado del despacho.");
  }
};

const iniciarEdicionDatosDespacho = () => {
  if (!detalleDespachoActual.value) return;
  formEditarDespacho.value = {
    fecha: detalleDespachoActual.value.fecha !== 'N/A' ? detalleDespachoActual.value.fecha : obtenerFechaLocalHoy(),
    hora: horaParaInput(detalleDespachoActual.value.hora),
    chofer_id: detalleDespachoActual.value.retiro_cliente ? 0 : (detalleDespachoActual.value.chofer_id || 0),
    ruta: detalleDespachoActual.value.ruta || ''
  };
  editandoDatosDespacho.value = true;
};

// Convierte "08:30 AM" (registros viejos) o "08:30" al valor de <input type="time">.
const horaParaInput = (hora) => {
  const texto = String(hora || '').trim();
  const coincidencia = texto.match(/^(\d{1,2}):(\d{2})\s*([AaPp])\.?[Mm]\.?$/);
  if (coincidencia) {
    let horas = parseInt(coincidencia[1], 10) % 12;
    if (coincidencia[3].toUpperCase() === 'P') horas += 12;
    return `${String(horas).padStart(2, '0')}:${coincidencia[2]}`;
  }
  return /^\d{1,2}:\d{2}$/.test(texto) ? texto.padStart(5, '0') : '';
};

const sincronizarHoraPc = () => {
  const ahora = new Date();
  formEditarDespacho.value.hora =
    `${String(ahora.getHours()).padStart(2, '0')}:${String(ahora.getMinutes()).padStart(2, '0')}`;
};

const guardarEdicionDespacho = async () => {
  if (!detalleDespachoActual.value) return;
  guardandoEdicionDespacho.value = true;
  try {
    const esRetiro = formEditarDespacho.value.chofer_id === 0;
    await axios.put(`${props.backendUrl}/api/despachos/${detalleDespachoActual.value.codigo_despacho}`, {
      fecha: formEditarDespacho.value.fecha,
      hora: formEditarDespacho.value.hora,
      ruta: formEditarDespacho.value.ruta,
      retiro_cliente: esRetiro,
      chofer_id: esRetiro ? null : formEditarDespacho.value.chofer_id
    });
    editandoDatosDespacho.value = false;
    // Si cambió la fecha, el historial debe quedar en el nuevo día.
    fijarFechaHistorial(formEditarDespacho.value.fecha);
    await irADetalleDespacho(detalleDespachoActual.value.codigo_despacho, false);
    emit('recargar');
  } catch (err) { alert(err.response?.data?.detail || "Error al actualizar los datos del despacho."); } 
  finally { guardandoEdicionDespacho.value = false; }
};

const recibirFacturaDesdeDespacho = async (fac) => {
  if (!fac || recibiendoDesdeDespacho.value) return;

  if (esFacturaEnTransito(fac)) {
    alert(
      `El contenedor ${fac.contenedor || ''} figura "En Tránsito". ` +
      `Debes marcarlo primero como "Recibida" en el módulo de Contenedores.`
    );
    return;
  }

  const esParcial = fac.estado_llegada === 'Llegada Parcial' ||
    ((fac.cantidad_recibida || 0) > 0 && (fac.cantidad_recibida || 0) < (fac.cantidad_esperada || 0));

  const mensajeConfirm = esParcial
    ? `⚠️ Atención: la factura ${fac.numero_factura} ya tiene recepción parcial registrada.\n\n` +
      `Si continúas, sus cantidades recibidas se sobreescribirán al 100% de la cantidad esperada (${fac.cantidad_esperada}). ¿Deseas continuar?`
    : `¿Confirmas que contaste y recibiste físicamente en el almacén las ${fac.cantidad_esperada} cajas de la factura ${fac.numero_factura}?`;

  if (!confirm(mensajeConfirm)) return;

  const habiaUnSoloResultado = facturasDisponiblesParaAgregarDetalle.value.length === 1;
  const queryActual = (buscarFacturaAgregarDetalle.value || '').trim();

  recibiendoDesdeDespacho.value = true;
  try {
    await axios.put(`${props.backendUrl}/api/inventario/facturas/recepcion-masiva`, { factura_ids: [fac.id] });
    data.invalidarFactura(fac.id);

    const estaEnViaje = (detalleDespachoActual.value?.detalles || []).some(d => d.factura_id === fac.id);
    if (estaEnViaje && detalleDespachoActual.value) {
      await irADetalleDespacho(detalleDespachoActual.value.codigo_despacho, false);
    }

    const disp = Math.max(0, (fac.cantidad_esperada || 0) - (fac.cantidad_despachada || 0));
    if (disp > 0) {
      facturaSeleccionadaParaAgregar.value = {
        id: fac.id,
        numero_factura: fac.numero_factura,
        contenedor: fac.contenedor,
        disponible: disp,
        a_enviar: disp
      };
    }

    mostrarDropdownAgregar.value = false;
    if (habiaUnSoloResultado) {
      buscarFacturaAgregarDetalle.value = '';
      resultadosAgregarDetalle.value = [];
    } else if (queryActual) {
      resultadosAgregarDetalle.value = await data.buscarFacturasParaDespacho(queryActual, 20);
    }

    emit('recargar');
  } catch (err) {
    alert(err.response?.data?.detail || "Error procesando la recepción en inventario.");
  } finally {
    recibiendoDesdeDespacho.value = false;
  }
};

const seleccionarFacturaParaAgregarDetalle = (fac) => {
  if (esFacturaEnTransito(fac)) {
    alert(`El contenedor ${fac.contenedor || ''} figura "En Tránsito". Márcalo como "Recibida" primero en el módulo de Contenedores.`);
    return;
  }
  const disp = disponibleFactura(fac);
  if (disp <= 0) {
    if (puedeRecibirFactura(fac)) {
      recibirFacturaDesdeDespacho(fac);
      return;
    }
    alert("Esta factura no tiene cajas recibidas disponibles.");
    return;
  }
  facturaSeleccionadaParaAgregar.value = { id: fac.id, numero_factura: fac.numero_factura, contenedor: fac.contenedor, disponible: disp, a_enviar: disp };
  buscarFacturaAgregarDetalle.value = '';
  mostrarDropdownAgregar.value = false;
};

const confirmarAgregarFacturaADespacho = async () => {
  if (!facturaSeleccionadaParaAgregar.value || !detalleDespachoActual.value) return;
  agregandoFacturaDetalle.value = true;
  try {
    await axios.post(`${props.backendUrl}/api/despachos/${detalleDespachoActual.value.codigo_despacho}/cargar`, {
      detalles: [{
        numero_factura: facturaSeleccionadaParaAgregar.value.numero_factura,
        contenedor_interno: facturaSeleccionadaParaAgregar.value.contenedor,
        cajas_a_enviar: facturaSeleccionadaParaAgregar.value.a_enviar || 1
      }]
    });
    facturaSeleccionadaParaAgregar.value = null;
    await irADetalleDespacho(detalleDespachoActual.value.codigo_despacho, false);
    emit('recargar');
  } catch (err) { alert(err.response?.data?.detail || "Error al agregar la factura al despacho."); } 
  finally { agregandoFacturaDetalle.value = false; }
};

const actualizarCantidadDetalle = async (detalle_id, nueva_cantidad) => {
  try {
    await axios.put(`${props.backendUrl}/api/despachos/detalle/${detalle_id}/cantidad`, { nueva_cantidad });
    alert("¡Cantidad actualizada correctamente!");
    await irADetalleDespacho(detalleDespachoActual.value.codigo_despacho, false);
    emit('recargar');
  } catch (err) { alert(err.response?.data?.detail || "Error al actualizar cantidad."); }
};

const eliminarDetalleDespacho = async (detalle_id) => {
  if (confirm("¿Seguro que deseas sacar esta factura del camión? Las cajas volverán al almacén.")) {
    try {
      await axios.delete(`${props.backendUrl}/api/despachos/detalle/${detalle_id}`);
      await irADetalleDespacho(detalleDespachoActual.value.codigo_despacho, false); 
      emit('recargar');
    } catch (e) { alert("Error al revertir."); }
  }
};

const eliminarDespachoCompleto = async (codigo) => {
  if (confirm(`⚠️ ¿ESTÁS SEGURO DE ELIMINAR EL DESPACHO ${codigo}?\n\nTodas las facturas asociadas regresarán al inventario del galpón.`)) {
    try {
      await axios.delete(`${props.backendUrl}/api/despachos/${codigo}`);
      alert("Despacho eliminado con éxito.");
      subVistaDespachos.value = 'historial';
      emit('recargar');
    } catch (e) { alert("Error al eliminar el despacho."); }
  }
};

// La firma se sube desde la propia fila: un toque abre la cámara y el botón
// de la galería queda al lado, sin pantallas intermedias.
const mostrarMensajeFirma = (texto, esError) => {
  clearTimeout(temporizadorMensajeFirma);
  mensajeFirma.value = texto;
  mensajeFirmaError.value = Boolean(esError);
  temporizadorMensajeFirma = setTimeout(() => {
    mensajeFirma.value = '';
    mensajeFirmaError.value = false;
  }, esError ? 9000 : 5000);
};

const iniciarFirma = (det, entrada) => {
  if (!det || subiendoFirmaId.value !== null) return;
  firmaObjetivoDetalleId.value = det.detalle_id;
  // Abrir el selector dentro del mismo gesto del usuario: obligatorio en iOS.
  entrada.value?.click();
};

const firmarConCamara = (det) => iniciarFirma(det, inputCamara);
const firmarConGaleria = (det) => iniciarFirma(det, inputGaleria);

const onArchivoElegido = (event) => {
  const archivo = event.target.files?.[0];
  // Se limpia siempre: sin esto, reintentar con la misma foto no dispara @change.
  event.target.value = '';
  const detalleId = firmaObjetivoDetalleId.value;
  firmaObjetivoDetalleId.value = null;
  if (!archivo || !detalleId) return;
  subirFirma(detalleId, archivo);
};

const subirFirma = async (detalleId, archivo) => {
  if (!archivo || !detalleId || subiendoFirmaId.value !== null) return;

  subiendoFirmaId.value = detalleId;
  const formData = new FormData();
  formData.append('file', archivo);
  try {
    const res = await axios.post(
      `${props.backendUrl}/api/despachos/subir-firma-detalle/${detalleId}`,
      formData,
      { headers: { 'Content-Type': 'multipart/form-data' } }
    );

    // Actualización en sitio: la fila se pinta verde sin recargar el despacho.
    const detalle = (detalleDespachoActual.value?.detalles || []).find(d => d.detalle_id === detalleId);
    if (detalle) {
      detalle.tiene_firma = true;
      detalle.foto_firma = res.data?.ruta_foto || detalle.foto_firma;
      mostrarMensajeFirma(`✅ Firma guardada en la factura ${detalle.numero_factura}.`, false);
    } else {
      mostrarMensajeFirma('✅ Firma guardada.', false);
    }
    emit('recargar');
  } catch (err) {
    mostrarMensajeFirma(
      err.response?.data?.detail || 'No se pudo subir la firma. Revisa la conexión e inténtalo otra vez.',
      true
    );
  } finally {
    subiendoFirmaId.value = null;
  }
};
</script>

<style scoped>
.historial-filtros {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}

.filtros-fecha {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.filtros-busqueda {
  flex: 1;
  min-width: 260px;
  max-width: 420px;
  position: relative;
}

.resumen-historial {
  margin: 0 0 12px 0;
  color: #475569;
  font-size: 13px;
  font-weight: 600;
}

/* --- Firma desde el celular, directamente en la fila --- */
.btn-firmar-camara {
  background: #fef08a;
  border: 1px solid #eab308;
  color: #0f172a;
  padding: 6px 12px;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  margin-right: 5px;
  white-space: nowrap;
}
.btn-firmar-camara:hover:not(:disabled) { background: #fde047; }
.btn-firmar-camara:disabled { opacity: 0.6; cursor: not-allowed; }

.btn-firmar-galeria {
  background: #e0f2fe;
  border: 1px solid #7dd3fc;
  color: #075985;
  padding: 6px 10px;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  margin-right: 5px;
  white-space: nowrap;
}
.btn-firmar-galeria:hover:not(:disabled) { background: #bae6fd; }
.btn-firmar-galeria:disabled { opacity: 0.6; cursor: not-allowed; }

/* Factura ya firmada: solo contorno verde, sin rellenar la fila.
   Escritorio: línea superior e inferior + barra verde a la izquierda.
   Móvil: borde completo cuando la tabla se vuelve tarjeta. */
.fila-firmada td {
  border-top: 1px solid #10b981;
  border-bottom: 1px solid #10b981;
}
.fila-firmada td:first-child {
  box-shadow: inset 4px 0 0 #10b981;
}
.fila-firmada td:last-child {
  border-right: 1px solid #10b981;
}

.input-oculto {
  position: absolute;
  width: 1px;
  height: 1px;
  opacity: 0;
  overflow: hidden;
  pointer-events: none;
}

.firma-msg {
  margin: 0 0 12px 0;
  padding: 10px 12px;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 600;
}
.firma-msg.ok { background: #ecfdf5; color: #065f46; border: 1px solid #a7f3d0; }
.firma-msg.err { background: #fef2f2; color: #991b1b; border: 1px solid #fecaca; }

.firma-chip {
  font-size: 11px;
  font-weight: 700;
  margin-right: 6px;
  white-space: nowrap;
}

/* Totales de carga en la cabecera del camión */
.cbm-camion {
  background: #e0f2fe;
  color: #075985;
  border: 1px solid #7dd3fc;
  font-size: 12px;
  padding: 5px 12px;
}

.peso-camion {
  background: #fef3c7;
  color: #92400e;
  border: 1px solid #fcd34d;
  font-size: 12px;
  padding: 5px 12px;
}

.despacho-search-dropdown {
  max-height: 340px;
  z-index: 30;
}

.despacho-dropdown-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.despacho-item-info {
  flex: 1;
  min-width: 200px;
}

.despacho-item-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 4px;
}

.despacho-item-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}

@media (max-width: 768px) {
  /* Cada fila es una tarjeta: solo el borde verde, el interior queda blanco. */
  .mobile-card-table tr.fila-firmada {
    border: 2px solid #10b981;
    box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.12);
  }
  .mobile-card-table tr.fila-firmada td {
    border-top: none;
    border-right: none;
    border-left: none;
    border-bottom: 1px dashed #e2e8f0;
    box-shadow: none;
  }
  .mobile-card-table tr.fila-firmada td:last-child {
    border-bottom: none;
    border-right: none;
  }

  .btn-firmar-camara,
  .btn-firmar-galeria {
    min-height: 42px;
    font-size: 15px;
  }
}

@media (max-width: 768px) {
  .filtros-busqueda {
    max-width: none;
    width: 100%;
  }
}
</style>
