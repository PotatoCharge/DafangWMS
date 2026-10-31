<template>
  <div class="card fade-in">
    <!-- CABECERA -->
    <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #e2e8f0; padding-bottom: 15px; margin-bottom: 20px; flex-wrap: wrap; gap: 10px;">
      <div>
        <h2 style="margin: 0;">🏛️ Archivo Histórico (Legacy)</h2>
        <p class="text-slate" style="margin: 4px 0 0 0; font-size: 13px;">
          Consulta histórica desde la base de datos principal (<code>legacy_*</code>) y fotos en <code>static/Facturas_Firmadas</code>.
        </p>
      </div>
      <div style="display: flex; gap: 10px; flex-wrap: wrap; align-items: center;">
        <button
          v-if="puedeSubirFirma"
          class="btn-outline"
          @click="sincronizarDesdeSqlite"
          :disabled="sincronizando || cargando"
          title="Importar / actualizar datos desde gestor_despachos.db a la BD principal"
        >
          {{ sincronizando ? '⏳ Sincronizando...' : '📥 Sincronizar SQLite' }}
        </button>
        <button class="btn-outline" @click="recargarTodo" :disabled="cargando">
          🔄 {{ cargando ? 'Actualizando...' : 'Actualizar' }}
        </button>
        <a
          v-if="permisos.ver_firmas"
          :href="getDescargaUrl('/api/legacy/excel-firmas-global')"
          target="_blank"
          class="btn-success pulse-btn"
          style="text-decoration: none; padding: 8px 14px; font-weight: bold; border-radius: 6px; box-shadow: 0 4px 10px rgba(16, 185, 129, 0.3);"
        >
          📊 Excel Firmas Global
        </a>
      </div>
    </div>

    <!-- TARJETAS DE RESUMEN (CLICKABLES PARA FILTRAR) -->
    <div class="legacy-stats-grid" style="margin-bottom: 20px;">
      <div class="stat-box" @click="filtroFirma = ''; limpiarFiltros()" style="cursor: pointer;" title="Ver todas las facturas">
        <span class="stat-label">🧾 Total Facturas</span>
        <strong class="stat-value">{{ resumen.total_facturas }}</strong>
        <small class="stat-sub">{{ resumen.total_clientes }} clientes • {{ resumen.total_contenedores }} contenedores</small>
      </div>

      <div class="stat-box">
        <span class="stat-label">🚚 Total Despachos</span>
        <strong class="stat-value" style="color: #0284c7;">{{ resumen.total_despachos }}</strong>
        <small class="stat-sub">Salidas históricas registradas</small>
      </div>

      <div
        class="stat-box"
        :class="{ 'stat-active-green': filtroFirma === 'con_firma' }"
        @click="alternarFiltroFirma('con_firma')"
        style="cursor: pointer;"
        title="Haz clic para filtrar facturas con firma"
      >
        <span class="stat-label">✅ Con Foto de Firma</span>
        <strong class="stat-value" style="color: #059669;">{{ resumen.facturas_con_firma }}</strong>
        <small class="stat-sub">Clic para filtrar firmadas</small>
      </div>

      <div
        class="stat-box"
        :class="{ 'stat-active-amber': filtroFirma === 'sin_firma' }"
        @click="alternarFiltroFirma('sin_firma')"
        style="cursor: pointer;"
        title="Haz clic para ver facturas pendientes de firma"
      >
        <span class="stat-label">⏳ Pendientes de Firma</span>
        <strong class="stat-value" style="color: #d97706;">{{ resumen.facturas_sin_firma }}</strong>
        <small class="stat-sub">Clic para ver faltantes</small>
      </div>
    </div>

    <!-- PANEL DE FILTROS -->
    <div class="filter-panel" style="background: #f8fafc; border: 1px solid #e2e8f0; padding: 15px; border-radius: 8px; margin-bottom: 20px; display: flex; gap: 12px; flex-wrap: wrap; align-items: flex-end;">
      <div style="flex: 1; min-width: 210px;">
        <label style="font-size: 12px; color: #64748b; font-weight: bold; margin-bottom: 5px; display: block;">Búsqueda Rápida:</label>
        <input
          type="text"
          v-model="filtroBusqueda"
          placeholder="🔍 N° Factura (ej: 8270), Cliente, Contenedor o Fecha..."
          class="text-input"
        />
      </div>

      <div style="width: 150px;">
        <label style="font-size: 12px; color: #64748b; font-weight: bold; margin-bottom: 5px; display: block;">Cliente:</label>
        <select v-model="filtroCliente" class="text-input">
          <option value="">Todos ({{ opcionesClientes.length }})</option>
          <option v-for="cli in opcionesClientes" :key="cli" :value="cli">{{ cli }}</option>
        </select>
      </div>

      <div style="width: 145px;">
        <label style="font-size: 12px; color: #64748b; font-weight: bold; margin-bottom: 5px; display: block;">Contenedor:</label>
        <select v-model="filtroContenedor" class="text-input">
          <option value="">Todos</option>
          <option v-for="cont in opcionesContenedores" :key="cont" :value="cont">🚢 {{ cont }}</option>
        </select>
      </div>

      <div style="width: 185px;">
        <label style="font-size: 12px; color: #64748b; font-weight: bold; margin-bottom: 5px; display: block;">Estado de Firma:</label>
        <select v-model="filtroFirma" class="text-input">
          <option value="">Todas las facturas</option>
          <option value="con_firma">✅ Con foto de firma</option>
          <option value="sin_firma">⏳ Sin foto (Pendientes)</option>
        </select>
      </div>

      <button
        v-if="hayFiltrosActivos"
        class="btn-outline"
        @click="limpiarFiltros"
        style="height: 42px;"
      >
        🧹 Limpiar
      </button>
    </div>

    <!-- MENSAJE DE FEEDBACK AL SUBIR FIRMA -->
    <div v-if="mensajeExito" class="alert success" style="margin-bottom: 15px; display: flex; justify-content: space-between; align-items: center;">
      <span>✅ {{ mensajeExito }}</span>
      <button class="btn-link" @click="mensajeExito = ''" style="color: inherit;">✕</button>
    </div>
    <div v-if="mensajeError" class="alert error" style="margin-bottom: 15px; display: flex; justify-content: space-between; align-items: center;">
      <span>❌ {{ mensajeError }}</span>
      <button class="btn-link" @click="mensajeError = ''" style="color: inherit;">✕</button>
    </div>

    <!-- INPUT OCULTO PARA SUBIR FOTO DE FIRMA -->
    <input
      ref="inputArchivoFirma"
      type="file"
      accept="image/jpeg,image/png,image/webp"
      style="display: none;"
      @change="procesarArchivoFirma"
    />

    <!-- TABLA DE FACTURAS LEGACY -->
    <div v-if="facturas.length > 0" class="table-responsive">
      <table class="items-table mobile-card-table">
        <thead>
          <tr>
            <th>Cliente</th>
            <th>N° Factura</th>
            <th>Monto Total</th>
            <th>Contenedor</th>
            <th>Despachos Registrados</th>
            <th>Firma Digitalizada</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="fac in facturas" :key="fac.id">
            <td data-label="Cliente">
              <span
                class="badge badge-info"
                style="cursor: pointer; font-size: 13px; padding: 5px 10px;"
                title="Filtrar por este cliente"
                @click="filtroCliente = fac.cliente_codigo"
              >
                👤 {{ fac.cliente_codigo }}
              </span>
            </td>

            <td data-label="N° Factura" class="font-bold highlight-blue">
              {{ fac.numero_factura }}
              <div v-if="fac.hora_registro" style="font-size: 11px; color: #64748b; font-weight: normal;">
                🕒 {{ fac.hora_registro }}
              </div>
            </td>

            <td data-label="Monto Total" class="font-bold">
              ${{ Number(fac.monto_total || 0).toFixed(2) }}
            </td>

            <td data-label="Contenedor">
              <div style="display: flex; gap: 4px; flex-wrap: wrap;">
                <span
                  v-for="cont in (fac.contenedores.length ? fac.contenedores : [fac.container || 'S/N'])"
                  :key="cont"
                  class="badge"
                  style="background: #e0f2fe; color: #0369a1; cursor: pointer;"
                  title="Filtrar por este contenedor"
                  @click="filtroContenedor = String(cont)"
                >
                  🚢 {{ cont }}
                </span>
              </div>
            </td>

            <td data-label="Despachos Registrados">
              <div v-if="fac.despachos && fac.despachos.length > 0" style="display: flex; flex-direction: column; gap: 6px;">
                <div
                  v-for="d in fac.despachos"
                  :key="d.id"
                  style="display: flex; align-items: center; justify-content: space-between; gap: 8px; background: #f8fafc; border: 1px solid #e2e8f0; padding: 5px 9px; border-radius: 6px; font-size: 12.5px;"
                >
                  <div>
                    <strong v-if="fac.despachos.length > 1" style="color: #0369a1;">#{{ d.numero_orden }}: </strong>
                    <span>📅 {{ d.fecha_despacho || 'Sin fecha' }}</span>
                    <span style="margin-left: 8px; font-weight: bold; color: #059669;">📦 {{ d.cantidad }} cajas</span>
                    <span v-if="fac.despachos.length > 1 && d.container" style="margin-left: 6px; color: #64748b;">
                      (Cont. {{ d.container }})
                    </span>
                  </div>

                  <!-- Si la factura tiene múltiples despachos, acciones individuales por despacho -->
                  <div v-if="fac.despachos.length > 1" style="display: flex; gap: 4px; align-items: center;">
                    <button
                      v-if="d.foto_firma_url && permisos.ver_firmas"
                      type="button"
                      class="btn-outline btn-sm"
                      style="padding: 3px 7px; font-size: 11px; border-color: #0284c7; color: #0284c7;"
                      @click="$emit('abrir-modal', d.foto_firma_url)"
                    >
                      📷 Ver
                    </button>
                    <button
                      v-if="puedeSubirFirma"
                      type="button"
                      class="btn-outline btn-sm"
                      style="padding: 3px 7px; font-size: 11px;"
                      :disabled="subiendoFacturaId === fac.id"
                      @click="seleccionarArchivoFirma(fac, d.id)"
                      :title="d.foto_firma_url ? 'Reemplazar firma de este despacho' : 'Subir firma para este despacho'"
                    >
                      {{ d.foto_firma_url ? '🔄' : '📤 Subir' }}
                    </button>
                  </div>
                </div>
              </div>
              <span v-else class="text-muted" style="font-size: 12px;">Sin despachos</span>
            </td>

            <td data-label="Firma Digitalizada">
              <div style="display: flex; gap: 6px; flex-wrap: wrap; align-items: center;">
                <template v-if="fac.tiene_firma">
                  <template v-if="permisos.ver_firmas">
                    <button
                      v-for="(fUrl, idx) in fac.fotos_firma"
                      :key="fUrl"
                      type="button"
                      class="btn-primary btn-sm"
                      style="background: #0284c7; padding: 6px 10px; font-size: 12px;"
                      @click="$emit('abrir-modal', fUrl)"
                    >
                      📷 {{ fac.fotos_firma.length > 1 ? `Ver Firma (${idx + 1})` : 'Ver Firma' }}
                    </button>
                  </template>
                  <span v-else class="badge badge-success">✅ Con Firma</span>
                </template>
                <span v-else class="badge badge-warning" style="background: #fef3c7; color: #b45309;">
                  ⏳ Sin Firma
                </span>

                <button
                  v-if="puedeSubirFirma"
                  type="button"
                  class="btn-outline btn-sm"
                  style="padding: 5px 10px; font-size: 12px;"
                  :disabled="subiendoFacturaId === fac.id"
                  @click="seleccionarArchivoFirma(fac, null)"
                >
                  <template v-if="subiendoFacturaId === fac.id">⏳ Subiendo...</template>
                  <template v-else>{{ fac.tiene_firma ? '🔄 Reemplazar' : '📤 Subir Firma' }}</template>
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>

      <Paginador
        :pagina="pagina"
        :total="total"
        :por-pagina="porPagina"
        :cantidad="facturas.length"
        :cargando="cargando"
        @cambiar="cargarPagina"
      />
    </div>

    <div v-else-if="cargando" class="alert empty-alert">Cargando datos históricos de Legacy...</div>
    <div v-else class="alert empty-alert">No se encontraron facturas en el archivo histórico con estos filtros.</div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue';
import axios from 'axios';
import { useDebouncedValue } from '../composables/useDebouncedValue';
import Paginador from './Paginador.vue';

const props = defineProps({
  backendUrl: { type: String, default: '' },
  permisos: { type: Object, default: () => ({}) }
});

defineEmits(['abrir-modal']);

const resumen = ref({
  disponible: true,
  total_clientes: 0,
  total_facturas: 0,
  total_despachos: 0,
  total_contenedores: 0,
  facturas_con_firma: 0,
  facturas_sin_firma: 0
});

const opcionesClientes = ref([]);
const opcionesContenedores = ref([]);

const facturas = ref([]);
const total = ref(0);
const pagina = ref(1);
const porPagina = ref(50);
const cargando = ref(false);

const filtroBusqueda = ref('');
const filtroCliente = ref('');
const filtroContenedor = ref('');
const filtroFirma = ref('');
const filtroBusquedaDebounced = useDebouncedValue(filtroBusqueda, 250);

const mensajeExito = ref('');
const mensajeError = ref('');
const inputArchivoFirma = ref(null);
const facturaObjetivoSubida = ref(null);
const despachoObjetivoSubida = ref(null);
const subiendoFacturaId = ref(null);
const sincronizando = ref(false);

const puedeSubirFirma = computed(() => Boolean(props.permisos?.editar || props.permisos?.crear));

const hayFiltrosActivos = computed(() => Boolean(
  filtroBusqueda.value || filtroCliente.value || filtroContenedor.value || filtroFirma.value
));

const getDescargaUrl = (rutaRelativa) => `${props.backendUrl}${rutaRelativa}`;

const aplicarResumen = (datos) => {
  if (datos) resumen.value = datos;
};

const aplicarFiltros = (datos) => {
  if (!datos) return;
  opcionesClientes.value = datos.clientes || [];
  opcionesContenedores.value = datos.contenedores || [];
};

const construirParams = (nuevaPagina) => {
  const params = {
    offset: (nuevaPagina - 1) * porPagina.value,
    limit: porPagina.value
  };
  if (filtroBusqueda.value.trim()) params.q = filtroBusqueda.value.trim();
  if (filtroCliente.value) params.cliente = filtroCliente.value;
  if (filtroContenedor.value) params.container = filtroContenedor.value;
  if (filtroFirma.value) params.estado_firma = filtroFirma.value;
  return params;
};

// Evita que una respuesta lenta pise los resultados de una búsqueda más reciente.
let solicitudSeq = 0;

const cargarPagina = async (nuevaPagina = 1) => {
  const seq = ++solicitudSeq;
  cargando.value = true;
  pagina.value = nuevaPagina;

  try {
    const { data } = await axios.get(`${props.backendUrl}/api/legacy/facturas`, {
      params: construirParams(nuevaPagina)
    });
    if (seq !== solicitudSeq) return;
    facturas.value = data.items || [];
    total.value = data.total || 0;
  } catch (err) {
    if (seq === solicitudSeq) console.error('Error cargando facturas legacy:', err);
  } finally {
    if (seq === solicitudSeq) cargando.value = false;
  }
};

const cargarPanel = async (nuevaPagina = 1) => {
  const seq = ++solicitudSeq;
  cargando.value = true;
  pagina.value = nuevaPagina;

  try {
    const { data } = await axios.get(`${props.backendUrl}/api/legacy/panel`, {
      params: construirParams(nuevaPagina)
    });
    // Resumen y filtros son globales: se aplican aunque otra petición más
    // reciente haya ganado la carrera por la tabla.
    aplicarResumen(data.resumen);
    aplicarFiltros(data.filtros);
    if (seq !== solicitudSeq) return;
    facturas.value = data.facturas?.items || [];
    total.value = data.facturas?.total || 0;
  } catch (err) {
    if (seq === solicitudSeq) console.error('Error cargando panel legacy:', err);
  } finally {
    if (seq === solicitudSeq) cargando.value = false;
  }
};

const recargarTodo = async () => {
  await cargarPanel(pagina.value);
};

const sincronizarDesdeSqlite = async () => {
  sincronizando.value = true;
  mensajeExito.value = '';
  mensajeError.value = '';
  try {
    const { data } = await axios.post(`${props.backendUrl}/api/legacy/sincronizar-sqlite?forzar=true`);
    mensajeExito.value = `${data.detalle} (${data.clientes} clientes, ${data.facturas} facturas, ${data.despachos} despachos).`;
    await recargarTodo();
  } catch (err) {
    mensajeError.value = err.response?.data?.detail || 'No se pudo sincronizar desde gestor_despachos.db.';
  } finally {
    sincronizando.value = false;
  }
};

const limpiarFiltros = () => {
  filtroBusqueda.value = '';
  filtroCliente.value = '';
  filtroContenedor.value = '';
  filtroFirma.value = '';
};

const alternarFiltroFirma = (valor) => {
  filtroFirma.value = filtroFirma.value === valor ? '' : valor;
};

watch([filtroBusquedaDebounced, filtroCliente, filtroContenedor, filtroFirma], () => {
  cargarPagina(1);
});

const seleccionarArchivoFirma = (factura, despachoId = null) => {
  mensajeExito.value = '';
  mensajeError.value = '';
  facturaObjetivoSubida.value = factura;
  despachoObjetivoSubida.value = despachoId;
  if (inputArchivoFirma.value) {
    inputArchivoFirma.value.value = '';
    inputArchivoFirma.value.click();
  }
};

const procesarArchivoFirma = async (event) => {
  const file = event.target?.files?.[0];
  const factura = facturaObjetivoSubida.value;
  if (!file || !factura) return;

  subiendoFacturaId.value = factura.id;
  mensajeExito.value = '';
  mensajeError.value = '';

  try {
    const formData = new FormData();
    formData.append('foto', file);
    if (despachoObjetivoSubida.value !== null && despachoObjetivoSubida.value !== undefined) {
      formData.append('despacho_id', String(despachoObjetivoSubida.value));
    }

    const { data } = await axios.post(
      `${props.backendUrl}/api/legacy/facturas/${factura.id}/firma`,
      formData
    );

    if (data && data.factura) {
      const idx = facturas.value.findIndex((f) => f.id === factura.id);
      if (idx !== -1) {
        facturas.value[idx] = data.factura;
      }
    }
    mensajeExito.value = `Firma de ${factura.numero_factura} (Cliente ${factura.cliente_codigo}) guardada correctamente.`;
    // Refresca resumen, filtros y la página actual con una sola petición.
    await recargarTodo();
  } catch (err) {
    mensajeError.value = err.response?.data?.detail || 'No se pudo subir la foto de firma.';
  } finally {
    subiendoFacturaId.value = null;
    facturaObjetivoSubida.value = null;
    despachoObjetivoSubida.value = null;
  }
};

onMounted(() => {
  recargarTodo();
});

defineExpose({ recargar: recargarTodo });
</script>

<style scoped>
.legacy-stats-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 14px;
}

.stat-box {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  transition: all 0.15s ease;
}

.stat-box:hover {
  border-color: #94a3b8;
  transform: translateY(-1px);
}

.stat-active-green {
  background: #ecfdf5;
  border-color: #10b981;
  box-shadow: 0 0 0 2px rgba(16, 185, 129, 0.2);
}

.stat-active-amber {
  background: #fffbeb;
  border-color: #f59e0b;
  box-shadow: 0 0 0 2px rgba(245, 158, 11, 0.2);
}

.stat-label {
  font-size: 12px;
  font-weight: 700;
  color: #475569;
  text-transform: uppercase;
}

.stat-value {
  font-size: 24px;
  line-height: 1.1;
  color: #0f172a;
}

.stat-sub {
  font-size: 12px;
  color: #64748b;
}
</style>
