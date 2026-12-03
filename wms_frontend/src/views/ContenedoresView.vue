<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { contenedoresService } from '../services/contenedoresService'
import { useAuthStore } from '../stores/auth'
import { useDataStore } from '../stores/data'
import { useUiStore } from '../stores/ui'
import { useToast } from '../composables/useToast'
import { useConfirm } from '../composables/useConfirm'
import { useDebouncedValue } from '../composables/useDebouncedValue'
import {
  invalidarCachesRelacionadasContenedor,
  pesoFacturaKg,
} from '../utils/facturas'
import AppIcon from '../components/ui/AppIcon.vue'
import AppButton from '../components/ui/AppButton.vue'
import StatusBadge from '../components/ui/StatusBadge.vue'
import EmptyState from '../components/ui/EmptyState.vue'
import BaseModal from '../components/ui/BaseModal.vue'
import Paginador from '../components/ui/Paginador.vue'
import ImportarExcel from '../components/contenedores/ImportarExcel.vue'
import ContenedorGaleriaHuerfanas from '../components/contenedores/ContenedorGaleriaHuerfanas.vue'
import ContenedorResumen from '../components/contenedores/ContenedorResumen.vue'
import ContenedorRecepcion from '../components/contenedores/ContenedorRecepcion.vue'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const dataStore = useDataStore()
const ui = useUiStore()
const { toastSuccess, toastCatch } = useToast()
const { confirmarEliminar } = useConfirm()

// Permisos: Admin pasa siempre por auth.tienePermiso(...)
const puedeGestionContenedores = computed(() => auth.tienePermiso('mod_contenedores'))
const puedeRecepcionConteo = computed(() => auth.tienePermiso('mod_inventario'))
const puedeCrear = computed(() => auth.tienePermiso('crear'))
const puedeEditar = computed(() => auth.tienePermiso('editar'))
const puedeEliminar = computed(() => auth.tienePermiso('eliminar'))

// Estado de navegación Nivel 1 vs Nivel 2
const numeroRuta = computed(() => String(route.params.numero || ''))
const tabDetalle = ref('resumen') // Por defecto SIEMPRE 'resumen' ('Manifiesto / Resumen')
const mostrarImportacion = ref(false)

// Estado Nivel 1: Directorio agrupado Yiwu / Enping / Otros
const busqueda = ref(dataStore.contenedores['1'].q || '')
const busquedaDebounced = useDebouncedValue(busqueda, 280)

const modalNuevoAbierto = ref(false)
const guardandoNuevo = ref(false)
const formNuevo = ref({
  numero_interno: '',
  serial: '',
  estado: 'En Tránsito',
})

// Estado Nivel 2: Detalle unificado del contenedor
const contenedorActual = ref(null)
const cargandoDetalle = ref(false)
const errorDetalle = ref('')
const editandoContenedor = ref(false)
const guardandoEdicion = ref(false)
const datosEdicion = ref({
  id: null,
  numero_interno: '',
  serial: '',
  estado: 'En Tránsito',
})
const filtroFacturasContenedor = ref('')
const galeriaHuerfanasAbierta = ref(false)
let seqDetalle = 0

function resolverTabSegunRuta() {
  if (route.query.tab === 'recepcion' && puedeRecepcionConteo.value) {
    return 'recepcion'
  }
  return 'resumen'
}

watch(
  [numeroRuta, () => route.query.tab, puedeRecepcionConteo],
  ([num, queryTab, permitido]) => {
    tabDetalle.value = resolverTabSegunRuta()
    if (num && queryTab === 'recepcion' && !permitido) {
      router.replace({ path: `/contenedores/${encodeURIComponent(num)}` })
    }
  },
  { immediate: true },
)

watch(
  [puedeGestionContenedores, puedeCrear, puedeEditar],
  ([gestion, crear, editar]) => {
    if (mostrarImportacion.value && (!gestion || !crear)) {
      mostrarImportacion.value = false
    }
    if (editandoContenedor.value && (!gestion || !editar)) {
      editandoContenedor.value = false
    }
  },
)

watch(
  () => ui.resetNavegacionKey,
  () => {
    mostrarImportacion.value = false
    editandoContenedor.value = false
    galeriaHuerfanasAbierta.value = false
  },
)

const DEFINICIONES_GRUPOS = [
  {
    clave: '1',
    titulo: 'Yiwu',
    subtitulo: 'Contenedores serie 1xx',
    vacio: 'No hay contenedores de Yiwu con ese filtro.',
    bordeTop: 'border-t-4 border-t-[var(--wms-accent)]',
    iconoCls: 'wms-pill-accent',
    badgeCls: 'wms-pill-accent',
  },
  {
    clave: '2',
    titulo: 'Enping',
    subtitulo: 'Contenedores serie 2xx',
    vacio: 'No hay contenedores de Enping con ese filtro.',
    bordeTop: 'border-t-4 border-t-stone-400 dark:border-t-stone-500',
    iconoCls: 'bg-[var(--wms-surface-3)] border border-[var(--wms-border-strong)] wms-text-secondary',
    badgeCls: 'bg-[var(--wms-surface-3)] border border-[var(--wms-border-strong)] wms-text-secondary',
  },
  {
    clave: 'otros',
    titulo: 'Otros contenedores',
    subtitulo: 'Numeración especial o LCL',
    vacio: 'No hay otros contenedores con ese filtro.',
    bordeTop: 'border-t-4 border-t-emerald-500',
    iconoCls:
      'bg-emerald-50 border border-emerald-200 text-emerald-700 dark:bg-emerald-500/12 dark:border-emerald-500/35 dark:text-emerald-300',
    badgeCls:
      'bg-emerald-50 border border-emerald-200 text-emerald-700 dark:bg-emerald-500/12 dark:border-emerald-500/35 dark:text-emerald-300',
  },
]

const gruposVisibles = computed(() =>
  DEFINICIONES_GRUPOS.filter((def) => {
    if (def.clave !== 'otros') return true
    const st = dataStore.contenedores.otros
    return (st?.total || 0) > 0 || (st?.items?.length || 0) > 0
  }).map((def) => {
    const st = dataStore.contenedores[def.clave]
    return {
      ...def,
      estado: st,
      items: st?.items || [],
      total: st?.total || 0,
      skip: st?.skip || 0,
      limit: st?.limit || 30,
      loading: Boolean(st?.loading),
    }
  }),
)

const resumenContenedor = computed(() => {
  const facturas = contenedorActual.value?.facturas || []
  const c = contenedorActual.value?.contenedor || {}
  let bultos = 0
  let recibidos = 0
  let cbm = 0
  let peso = 0
  for (const fac of facturas) {
    bultos += Number(fac.cantidad_esperada) || 0
    recibidos += Number(fac.cantidad_recibida) || 0
    cbm += Number(fac.cbm_total) || 0
    peso += pesoFacturaKg(fac)
  }
  if (facturas.length === 0 && c.total_bultos) {
    bultos = Number(c.total_bultos) || 0
    recibidos = Number(c.total_recibidas) || 0
    cbm = Number(c.total_cbm) || 0
  }
  const porcentaje = bultos > 0 ? Math.min(100, Math.round((recibidos / bultos) * 100)) : 0
  return {
    facturas: facturas.length,
    bultos,
    recibidos,
    porcentaje,
    cbm: cbm.toFixed(3),
    peso: peso.toFixed(2),
  }
})

async function cargarTodosGrupos({ forzar = false, q = busquedaDebounced.value } = {}) {
  const grupos = ['1', '2', 'otros']
  try {
    await Promise.all(
      grupos.map((g) => {
        const st = dataStore.contenedores[g]
        if (!forzar && st.loaded && st.q === q) return Promise.resolve()
        return dataStore.cargarContenedores(g, {
          skip: q !== st.q ? 0 : st.skip,
          q,
          forzar: true,
        })
      }),
    )
  } catch (err) {
    toastCatch(err, 'No se pudieron cargar los contenedores')
  }
}

async function cambiarPaginaGrupo(clave, nuevoSkip) {
  try {
    await dataStore.cargarContenedores(clave, {
      skip: nuevoSkip,
      q: busquedaDebounced.value,
      forzar: true,
    })
  } catch (err) {
    toastCatch(err, 'No se pudo cambiar de página')
  }
}

async function cargarDetalle(numero) {
  if (!numero) {
    contenedorActual.value = null
    errorDetalle.value = ''
    return
  }

  const seq = ++seqDetalle
  cargandoDetalle.value = true
  errorDetalle.value = ''
  try {
    const data = await contenedoresService.obtenerDetalle(numero)
    if (seq !== seqDetalle) return
    contenedorActual.value = data
  } catch (err) {
    if (seq !== seqDetalle) return
    contenedorActual.value = null
    errorDetalle.value =
      err?.response?.status === 404
        ? `No se encontró el contenedor "${numero}".`
        : 'No se pudo cargar el detalle del contenedor.'
  } finally {
    if (seq === seqDetalle) {
      cargandoDetalle.value = false
    }
  }
}

watch(
  numeroRuta,
  async (num) => {
    editandoContenedor.value = false
    filtroFacturasContenedor.value = ''
    galeriaHuerfanasAbierta.value = false
    if (num) {
      mostrarImportacion.value = false
      await Promise.all([
        cargarDetalle(num),
        dataStore.cargarOpcionesContenedores(),
      ])
    } else {
      contenedorActual.value = null
      errorDetalle.value = ''
      cargarTodosGrupos({ forzar: false })
    }
  },
  { immediate: true },
)

watch(busquedaDebounced, (nuevoQ) => {
  if (!numeroRuta.value) {
    cargarTodosGrupos({ forzar: true, q: nuevoQ })
  }
})

onMounted(() => {
  if (!numeroRuta.value) {
    cargarTodosGrupos({ forzar: false })
  }
})

function irAContenedor(numero, tab = 'resumen') {
  if (!numero) return
  const basePath = `/contenedores/${encodeURIComponent(numero)}`
  if (tab === 'recepcion' && puedeRecepcionConteo.value) {
    router.push({ path: basePath, query: { tab: 'recepcion' } })
  } else {
    router.push(basePath)
  }
}

function cambiarTabDetalle(tab) {
  if (tab === 'recepcion' && !puedeRecepcionConteo.value) return
  tabDetalle.value = tab
  if (!numeroRuta.value) return
  router.replace({
    path: `/contenedores/${encodeURIComponent(numeroRuta.value)}`,
    query: tab === 'recepcion' ? { tab: 'recepcion' } : {},
  })
}

function volverDirectorio() {
  router.push('/contenedores')
}

async function recargarTodoTrasCambio() {
  invalidarCachesRelacionadasContenedor(dataStore, contenedorActual.value?.facturas || [])
  if (numeroRuta.value) {
    await Promise.all([
      cargarDetalle(numeroRuta.value),
      dataStore.cargarOpcionesContenedores(true),
    ])
  } else {
    await Promise.all([
      cargarTodosGrupos({ forzar: true }),
      dataStore.cargarOpcionesContenedores(true),
    ])
  }
}

async function alImportarExcel() {
  invalidarCachesRelacionadasContenedor(dataStore)
  await Promise.all([
    cargarTodosGrupos({ forzar: true }),
    dataStore.cargarOpcionesContenedores(true),
  ])
}

function abrirCrear() {
  formNuevo.value = { numero_interno: '', serial: '', estado: 'En Tránsito' }
  modalNuevoAbierto.value = true
}

async function guardarNuevo() {
  if (guardandoNuevo.value) return
  guardandoNuevo.value = true
  try {
    const numero = formNuevo.value.numero_interno.trim().toUpperCase()
    await contenedoresService.crear({
      numero_interno: numero,
      serial: formNuevo.value.serial.trim() || null,
      estado: formNuevo.value.estado,
    })
    modalNuevoAbierto.value = false
    toastSuccess(`Contenedor #${numero} registrado`)
    invalidarCachesRelacionadasContenedor(dataStore)
    await dataStore.cargarOpcionesContenedores(true)
    irAContenedor(numero, 'resumen')
  } catch (err) {
    toastCatch(err, 'No se pudo crear el contenedor')
  } finally {
    guardandoNuevo.value = false
  }
}

function iniciarEdicion() {
  const cont = contenedorActual.value?.contenedor
  if (!cont) return
  datosEdicion.value = {
    id: cont.id,
    numero_interno: cont.numero_interno || '',
    serial: cont.serial || '',
    estado: cont.estado || 'En Tránsito',
  }
  editandoContenedor.value = true
}

async function guardarEdicion() {
  if (guardandoEdicion.value) return
  guardandoEdicion.value = true
  try {
    const nuevoNum = datosEdicion.value.numero_interno.trim().toUpperCase()
    await contenedoresService.actualizar(datosEdicion.value.id, {
      numero_interno: nuevoNum,
      serial: datosEdicion.value.serial.trim() || null,
      estado: datosEdicion.value.estado,
    })
    editandoContenedor.value = false
    toastSuccess('Contenedor actualizado')
    invalidarCachesRelacionadasContenedor(dataStore, contenedorActual.value?.facturas || [])
    await dataStore.cargarOpcionesContenedores(true)
    if (nuevoNum && nuevoNum !== numeroRuta.value) {
      await router.replace({
        path: `/contenedores/${encodeURIComponent(nuevoNum)}`,
        query: tabDetalle.value === 'recepcion' && puedeRecepcionConteo.value ? { tab: 'recepcion' } : {},
      })
    } else {
      await cargarDetalle(numeroRuta.value)
    }
  } catch (err) {
    toastCatch(err, 'No se pudo actualizar el contenedor')
  } finally {
    guardandoEdicion.value = false
  }
}

async function eliminarContenedor() {
  const cont = contenedorActual.value?.contenedor
  if (!cont) return
  const ok = await confirmarEliminar({
    titulo: `Eliminar contenedor #${cont.numero_interno}`,
    mensaje:
      'Se eliminará este contenedor y todas sus facturas asociadas de forma permanente. ¿Deseas continuar?',
    confirmarTexto: 'Eliminar contenedor completo',
  })
  if (!ok) return

  try {
    await contenedoresService.eliminar(cont.id)
    toastSuccess(`Contenedor #${cont.numero_interno} eliminado`)
    invalidarCachesRelacionadasContenedor(dataStore, contenedorActual.value?.facturas || [])
    await dataStore.cargarOpcionesContenedores(true)
    volverDirectorio()
  } catch (err) {
    toastCatch(err, 'No se pudo eliminar el contenedor')
  }
}

function progresoBarra(c) {
  if (!c?.total_bultos) return 0
  return Math.min(100, Math.round(((c.total_recibidas || 0) / c.total_bultos) * 100))
}
</script>

<template>
  <div class="space-y-5">
    <!-- Importador ZIP -->
    <ImportarExcel
      v-if="mostrarImportacion"
      @cerrar="mostrarImportacion = false"
      @recargar="alImportarExcel"
    />

    <!-- NIVEL 1: Directorio unificado de contenedores -->
    <template v-else-if="!numeroRuta">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 class="text-lg sm:text-xl font-extrabold wms-text tracking-tight">
            Contenedores
          </h2>
          <p class="text-xs sm:text-sm wms-text-muted">
            {{
              puedeRecepcionConteo
                ? 'Control de embarques (Yiwu / Enping), manifiesto y recepción física por contenedor'
                : 'Control de embarques (Yiwu / Enping) y manifiesto de facturas por contenedor'
            }}
          </p>
        </div>

        <div v-if="puedeGestionContenedores && puedeCrear" class="flex flex-wrap items-center gap-2">
          <AppButton variant="secondary" size="sm" icon="upload" @click="mostrarImportacion = true">
            Importar paquete ZIP
          </AppButton>
          <AppButton variant="primary" size="sm" icon="plus" @click="abrirCrear">
            Nuevo contenedor
          </AppButton>
        </div>
      </div>

      <!-- Buscador directorio -->
      <section class="wms-card p-3.5 sm:p-4">
        <div class="relative">
          <AppIcon
            name="search"
            :size="17"
            class="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--wms-text-muted)] pointer-events-none"
          />
          <input
            v-model="busqueda"
            type="text"
            class="wms-input pl-10 pr-9"
            placeholder="Buscar contenedor por número interno o serial..."
          />
          <button
            v-if="busqueda"
            type="button"
            @click="busqueda = ''"
            class="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 rounded-lg wms-text-muted hover:text-[var(--wms-text)] cursor-pointer"
            title="Limpiar búsqueda"
          >
            <AppIcon name="x" :size="15" />
          </button>
        </div>
      </section>

      <!-- Grupos Yiwu / Enping / Otros -->
      <div class="space-y-6">
        <section
          v-for="g in gruposVisibles"
          :key="g.clave"
          :class="['wms-card overflow-hidden', g.bordeTop]"
        >
          <div class="px-4 sm:px-6 py-4 bg-[var(--wms-surface-2)] border-b border-[var(--wms-divider)] flex items-center justify-between gap-3">
            <div class="flex items-center gap-3">
              <div :class="['w-9 h-9 rounded-xl flex items-center justify-center', g.iconoCls]">
                <AppIcon name="ship" :size="18" />
              </div>
              <div>
                <h3 class="text-sm sm:text-base font-extrabold wms-text">{{ g.titulo }}</h3>
                <p class="text-xs wms-text-muted">{{ g.subtitulo }}</p>
              </div>
            </div>
            <span :class="['px-3 py-1 rounded-full text-xs font-extrabold tabular-nums', g.badgeCls]">
              {{ g.total }}
            </span>
          </div>

          <div v-if="g.loading && !g.items.length" class="p-8 text-center text-sm wms-text-muted">
            Cargando contenedores...
          </div>

          <div v-else-if="!g.items.length" class="p-8 text-center text-sm wms-text-muted">
            {{ g.vacio }}
          </div>

          <template v-else>
            <!-- Tabla Desktop -->
            <div class="hidden md:block overflow-x-auto">
              <table class="min-w-full wms-divide-y text-sm">
                <thead class="wms-thead">
                  <tr>
                    <th class="px-5 py-3 text-left">Contenedor</th>
                    <th class="px-5 py-3 text-center">Facturas</th>
                    <th class="px-5 py-3 text-center">Avance Recepción</th>
                    <th class="px-5 py-3 text-right">CBM Total</th>
                    <th class="px-5 py-3 text-center">Estado</th>
                    <th class="px-5 py-3 text-right w-44">Acción</th>
                  </tr>
                </thead>
                <tbody class="wms-divide-y">
                  <tr
                    v-for="c in g.items"
                    :key="c.id"
                    class="wms-row-hover transition cursor-pointer"
                    @click="irAContenedor(c.numero_interno, 'resumen')"
                  >
                    <td class="px-5 py-3.5">
                      <div class="flex items-center gap-2">
                        <span class="font-extrabold text-[var(--wms-accent-text)]">#{{ c.numero_interno }}</span>
                        <span v-if="c.serial" class="text-xs wms-text-subtle">{{ c.serial }}</span>
                        <span
                          v-if="(c.huerfanas_count || 0) > 0 && puedeGestionContenedores"
                          class="px-2 py-0.5 rounded-full bg-amber-50 border border-amber-200 text-amber-800 dark:bg-amber-500/15 dark:border-amber-500/35 dark:text-amber-300 text-[11px] font-bold"
                        >
                          {{ c.huerfanas_count }} huérf.
                        </span>
                      </div>
                    </td>
                    <td class="px-5 py-3.5 text-center font-bold wms-text tabular-nums">{{ c.total_facturas }}</td>
                    <td class="px-5 py-3.5 text-center">
                      <div class="inline-flex flex-col items-center gap-1 min-w-[110px]">
                        <span class="text-xs font-bold tabular-nums wms-text-secondary">
                          <strong
                            :class="
                              (c.total_recibidas || 0) >= (c.total_bultos || 0) && c.total_bultos > 0
                                ? 'text-emerald-600 dark:text-emerald-400'
                                : 'wms-text'
                            "
                          >
                            {{ c.total_recibidas || 0 }}
                          </strong>
                          / {{ c.total_bultos || 0 }} cj
                        </span>
                        <div class="w-full h-1.5 rounded-full bg-[var(--wms-surface-3)] overflow-hidden">
                          <div
                            class="h-full rounded-full transition-all duration-300"
                            :class="progresoBarra(c) >= 100 ? 'bg-emerald-500' : 'bg-[var(--wms-accent)]'"
                            :style="{ width: `${progresoBarra(c)}%` }"
                          />
                        </div>
                      </div>
                    </td>
                    <td class="px-5 py-3.5 text-right font-semibold wms-text-secondary tabular-nums">
                      {{ c.total_cbm }} m³
                    </td>
                    <td class="px-5 py-3.5 text-center">
                      <StatusBadge :status="c.estado" size="xs" />
                    </td>
                    <td class="px-5 py-3.5 text-right">
                      <div class="inline-flex items-center gap-1.5" @click.stop>
                        <AppButton
                          variant="primary"
                          size="xs"
                          icon="facturas"
                          @click="irAContenedor(c.numero_interno, 'resumen')"
                        >
                          Resumen
                        </AppButton>
                        <AppButton
                          v-if="puedeRecepcionConteo"
                          variant="secondary"
                          size="xs"
                          icon="inventario"
                          @click="irAContenedor(c.numero_interno, 'recepcion')"
                        >
                          Contar
                        </AppButton>
                      </div>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>

            <!-- Tarjetas móviles -->
            <div class="md:hidden wms-divide-y">
              <button
                v-for="c in g.items"
                :key="`mob-${c.id}`"
                type="button"
                @click="irAContenedor(c.numero_interno, 'resumen')"
                class="w-full text-left p-4 flex items-center justify-between gap-3 hover:bg-[var(--wms-surface-2)] transition cursor-pointer"
              >
                <div class="min-w-0 space-y-1.5 flex-1">
                  <div class="flex items-center gap-2 flex-wrap">
                    <span class="text-base font-extrabold text-[var(--wms-accent-text)]">#{{ c.numero_interno }}</span>
                    <StatusBadge :status="c.estado" size="xs" />
                    <span
                      v-if="(c.huerfanas_count || 0) > 0 && puedeGestionContenedores"
                      class="px-2 py-0.5 rounded-full bg-amber-50 border border-amber-200 text-amber-800 dark:bg-amber-500/15 dark:border-amber-500/35 dark:text-amber-300 text-[10px] font-bold"
                    >
                      {{ c.huerfanas_count }} huérf.
                    </span>
                  </div>
                  <p class="text-xs wms-text-muted tabular-nums">
                    {{ c.total_facturas }} fact. · {{ c.total_recibidas || 0 }}/{{ c.total_bultos || 0 }} cj ·
                    <span class="font-semibold wms-text-secondary">{{ c.total_cbm }} m³</span>
                  </p>
                  <div class="w-full max-w-[200px] h-1.5 rounded-full bg-[var(--wms-surface-3)] overflow-hidden">
                    <div
                      class="h-full rounded-full"
                      :class="progresoBarra(c) >= 100 ? 'bg-emerald-500' : 'bg-[var(--wms-accent)]'"
                      :style="{ width: `${progresoBarra(c)}%` }"
                    />
                  </div>
                </div>
                <AppIcon name="chevron-right" :size="18" class="text-[var(--wms-text-subtle)] shrink-0" />
              </button>
            </div>

            <div class="px-4 sm:px-6 pb-4">
              <Paginador
                :total="g.total"
                :skip="g.skip"
                :limit="g.limit"
                :loading="g.loading"
                @change="(nuevoSkip) => cambiarPaginaGrupo(g.clave, nuevoSkip)"
              />
            </div>
          </template>
        </section>
      </div>
    </template>

    <!-- NIVEL 2: Perfil unificado de contenedor (Manifiesto + Recepción) -->
    <template v-else>
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
        <AppButton variant="secondary" size="sm" icon="arrow-left" @click="volverDirectorio">
          Volver a contenedores
        </AppButton>

        <div class="flex items-center gap-2">
          <label for="switch-container" class="text-xs font-bold wms-text-muted whitespace-nowrap">
            Cambiar contenedor:
          </label>
          <select
            id="switch-container"
            :value="numeroRuta"
            @change="irAContenedor($event.target.value, 'resumen')"
            class="wms-input-sm w-auto min-w-[210px] font-bold text-[var(--wms-accent-text)]"
          >
            <option v-if="!dataStore.opcionesContenedores.some((o) => o.numero_interno === numeroRuta)" :value="numeroRuta">
              #{{ numeroRuta }}
            </option>
            <option
              v-for="c in dataStore.opcionesContenedores"
              :key="`sw-${c.id}`"
              :value="c.numero_interno"
            >
              #{{ c.numero_interno }} ({{ c.estado }})
            </option>
          </select>
        </div>
      </div>

      <div v-if="cargandoDetalle && !contenedorActual" class="wms-card p-10 text-center text-sm wms-text-muted">
        Cargando detalle del contenedor #{{ numeroRuta }}...
      </div>

      <EmptyState
        v-else-if="errorDetalle && !contenedorActual"
        icon="alert"
        title="No se pudo abrir el contenedor"
        :description="errorDetalle"
      >
        <AppButton variant="secondary" size="sm" icon="arrow-left" @click="volverDirectorio">
          Volver a contenedores
        </AppButton>
      </EmptyState>

      <template v-else-if="contenedorActual">
        <!-- Hero Card -->
        <section class="wms-card rounded-3xl p-5 sm:p-6 space-y-4">
          <div v-if="editandoContenedor && puedeGestionContenedores" class="space-y-4">
            <h3 class="text-base font-extrabold text-[var(--wms-accent-text)]">Editar contenedor</h3>
            <div class="grid grid-cols-1 sm:grid-cols-3 gap-3.5">
              <div>
                <label class="wms-label">N° Interno *</label>
                <input v-model="datosEdicion.numero_interno" class="wms-input" />
              </div>
              <div>
                <label class="wms-label">Serial (China)</label>
                <input v-model="datosEdicion.serial" class="wms-input" placeholder="Ej: MSMU4055158" />
              </div>
              <div>
                <label class="wms-label">Estado Global</label>
                <select v-model="datosEdicion.estado" class="wms-input">
                  <option value="En Tránsito">En Tránsito</option>
                  <option value="Recibida">Recibida</option>
                </select>
              </div>
            </div>

            <div class="flex flex-col-reverse sm:flex-row sm:items-center justify-between gap-2.5 pt-2 border-t border-[var(--wms-divider)]">
              <AppButton v-if="puedeEliminar" variant="danger" size="sm" icon="trash" @click="eliminarContenedor">
                Eliminar contenedor completo
              </AppButton>
              <div class="flex items-center gap-2 sm:ml-auto">
                <AppButton variant="secondary" size="sm" @click="editandoContenedor = false">Cancelar</AppButton>
                <AppButton
                  variant="success"
                  size="sm"
                  icon="check"
                  :loading="guardandoEdicion"
                  @click="guardarEdicion"
                >
                  Guardar cambios
                </AppButton>
              </div>
            </div>
          </div>

          <div v-else class="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
            <div class="space-y-1">
              <div class="flex flex-wrap items-center gap-2.5">
                <h2 class="text-xl sm:text-2xl font-extrabold tracking-tight wms-text">
                  Contenedor <span class="text-[var(--wms-accent-text)]">#{{ contenedorActual.contenedor.numero_interno }}</span>
                </h2>
                <StatusBadge :status="contenedorActual.contenedor.estado" />
              </div>
              <p class="text-xs sm:text-sm wms-text-muted">
                Serial China:
                <strong class="wms-text-secondary">{{ contenedorActual.contenedor.serial || 'No registrado' }}</strong>
              </p>
            </div>

            <div v-if="puedeGestionContenedores" class="flex flex-wrap items-center gap-2">
              <AppButton
                v-if="puedeEditar"
                variant="secondary"
                size="sm"
                icon="edit"
                @click="iniciarEdicion"
              >
                Editar / Estado
              </AppButton>
              <AppButton
                v-if="puedeEditar || puedeEliminar"
                variant="secondary"
                size="sm"
                icon="photo"
                @click="galeriaHuerfanasAbierta = true"
              >
                <span>Galería huérfanas</span>
                <span
                  v-if="(contenedorActual.contenedor.huerfanas_count || 0) > 0"
                  class="ml-0.5 px-1.5 py-0.5 rounded-full bg-amber-500 text-stone-950 text-[10px] font-extrabold leading-none"
                >
                  {{ contenedorActual.contenedor.huerfanas_count }}
                </span>
              </AppButton>
              <a
                :href="contenedoresService.urlExportarExcel(contenedorActual.contenedor.numero_interno)"
                target="_blank"
                rel="noopener"
                class="wms-btn-export"
              >
                <AppIcon name="download" :size="15" class="text-emerald-600 dark:text-emerald-400" />
                <span>Exportar Excel</span>
              </a>
            </div>
          </div>
        </section>

        <!-- KPIs de resumen -->
        <section class="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <div class="wms-stat-box p-4">
            <p class="text-xs font-bold uppercase tracking-wide wms-text-muted">Facturas</p>
            <p class="mt-1 text-xl font-extrabold wms-text tabular-nums">{{ resumenContenedor.facturas }}</p>
          </div>
          <div class="wms-stat-box p-4 space-y-1.5">
            <div class="flex items-center justify-between gap-2">
              <p class="text-xs font-bold uppercase tracking-wide wms-text-muted">Cajas (Rec / Esp)</p>
              <span class="text-[11px] font-extrabold text-[var(--wms-accent-text)] tabular-nums">
                {{ resumenContenedor.porcentaje }}%
              </span>
            </div>
            <p class="text-xl font-extrabold text-emerald-600 dark:text-emerald-400 tabular-nums">
              {{ resumenContenedor.recibidos }}
              <span class="text-sm font-semibold wms-text-subtle">/ {{ resumenContenedor.bultos }}</span>
            </p>
            <div class="w-full h-1.5 rounded-full bg-[var(--wms-surface-3)] overflow-hidden">
              <div
                class="h-full rounded-full transition-all duration-300"
                :class="resumenContenedor.porcentaje >= 100 ? 'bg-emerald-500' : 'bg-[var(--wms-accent)]'"
                :style="{ width: `${resumenContenedor.porcentaje}%` }"
              />
            </div>
          </div>
          <div class="wms-stat-box p-4">
            <p class="text-xs font-bold uppercase tracking-wide wms-text-muted">Volumen Total</p>
            <p class="mt-1 text-xl font-extrabold wms-text tabular-nums">{{ resumenContenedor.cbm }} m³</p>
          </div>
          <div class="wms-stat-box p-4">
            <p class="text-xs font-bold uppercase tracking-wide wms-text-muted">Peso Total</p>
            <p class="mt-1 text-xl font-extrabold text-amber-700 dark:text-amber-300 tabular-nums">
              {{ resumenContenedor.peso }} kg
            </p>
          </div>
        </section>

        <!-- Sub-pestañas + filtro de facturas (Recepción / Conteo solo visible si tiene permiso mod_inventario o es admin) -->
        <section class="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
          <div
            v-if="puedeRecepcionConteo"
            class="flex items-center gap-1 bg-[var(--wms-surface)] p-1 rounded-2xl border border-[var(--wms-border)] shadow-2xs w-full lg:w-auto"
          >
            <button
              type="button"
              @click="cambiarTabDetalle('resumen')"
              :class="[
                'flex-1 lg:flex-initial whitespace-nowrap inline-flex items-center justify-center gap-2 px-4 py-2 rounded-xl text-xs sm:text-sm font-bold cursor-pointer transition border',
                tabDetalle === 'resumen'
                  ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] border-transparent shadow-xs'
                  : 'text-[var(--wms-text-muted)] border-transparent hover:bg-[var(--wms-surface-2)] hover:text-[var(--wms-text)]',
              ]"
            >
              <AppIcon name="facturas" :size="16" />
              <span>Manifiesto / Resumen</span>
            </button>

            <button
              type="button"
              @click="cambiarTabDetalle('recepcion')"
              :class="[
                'flex-1 lg:flex-initial whitespace-nowrap inline-flex items-center justify-center gap-2 px-4 py-2 rounded-xl text-xs sm:text-sm font-bold cursor-pointer transition border',
                tabDetalle === 'recepcion'
                  ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] border-transparent shadow-xs'
                  : 'text-[var(--wms-text-muted)] border-transparent hover:bg-[var(--wms-surface-2)] hover:text-[var(--wms-text)]',
              ]"
            >
              <AppIcon name="inventario" :size="16" />
              <span>Recepción / Conteo</span>
            </button>
          </div>

          <div class="relative flex-1 lg:max-w-md">
            <AppIcon
              name="search"
              :size="17"
              class="absolute left-3.5 top-1/2 -translate-y-1/2 text-[var(--wms-text-muted)] pointer-events-none"
            />
            <input
              v-model="filtroFacturasContenedor"
              type="text"
              class="wms-input pl-10 pr-9"
              placeholder="Filtrar por factura, cliente, código o descripción..."
            />
            <button
              v-if="filtroFacturasContenedor"
              type="button"
              @click="filtroFacturasContenedor = ''"
              class="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 rounded-lg wms-text-muted hover:text-[var(--wms-text)] cursor-pointer"
              title="Limpiar filtro"
            >
              <AppIcon name="x" :size="15" />
            </button>
          </div>
        </section>

        <!-- Vista activa (Manifiesto / Resumen por defecto) -->
        <ContenedorRecepcion
          v-if="tabDetalle === 'recepcion' && puedeRecepcionConteo"
          :contenedor-detalle="contenedorActual"
          :filtro-texto="filtroFacturasContenedor"
          @recargar="recargarTodoTrasCambio"
        />

        <ContenedorResumen
          v-else
          :contenedor-detalle="contenedorActual"
          :filtro-texto="filtroFacturasContenedor"
          @recargar="recargarTodoTrasCambio"
        />

        <ContenedorGaleriaHuerfanas
          v-if="puedeGestionContenedores && (puedeEditar || puedeEliminar)"
          v-model="galeriaHuerfanasAbierta"
          :numero-contenedor="contenedorActual.contenedor.numero_interno"
          :facturas="contenedorActual.facturas || []"
          :puede-eliminar="puedeEliminar"
          @recargar="recargarTodoTrasCambio"
        />
      </template>
    </template>

    <!-- Modal Nuevo Contenedor -->
    <BaseModal
      v-model="modalNuevoAbierto"
      title="Registrar Nuevo Contenedor"
      subtitle="Ingresa la identificación y estado inicial del embarque"
      size="sm"
    >
      <form id="nuevo-contenedor-form" @submit.prevent="guardarNuevo" class="space-y-3.5">
        <div>
          <label class="wms-label">N° Contenedor Interno *</label>
          <input v-model="formNuevo.numero_interno" required class="wms-input font-bold" placeholder="Ej: 114" />
        </div>
        <div>
          <label class="wms-label">N° Contenedor (China / Serial)</label>
          <input v-model="formNuevo.serial" class="wms-input" placeholder="Ej: MSMU4055158" />
        </div>
        <div>
          <label class="wms-label">Estado Inicial</label>
          <select v-model="formNuevo.estado" class="wms-input">
            <option value="En Tránsito">En Tránsito</option>
            <option value="Recibida">Recibida</option>
          </select>
        </div>
      </form>

      <template #footer>
        <AppButton variant="secondary" @click="modalNuevoAbierto = false">Cancelar</AppButton>
        <AppButton type="submit" form="nuevo-contenedor-form" variant="primary" :loading="guardandoNuevo">
          Crear contenedor
        </AppButton>
      </template>
    </BaseModal>
  </div>
</template>
