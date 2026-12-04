<script setup>
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { useDataStore } from '../stores/data'
import { useUiStore } from '../stores/ui'
import AppIcon from '../components/ui/AppIcon.vue'
import BaseModal from '../components/ui/BaseModal.vue'
import AppButton from '../components/ui/AppButton.vue'
import ThemeToggle from '../components/ui/ThemeToggle.vue'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const dataStore = useDataStore()
const ui = useUiStore()

const MODULOS = computed(() => [
  {
    key: 'facturas',
    label: 'Facturas',
    shortLabel: 'Facturas',
    to: '/facturas',
    icon: 'facturas',
    permiso: 'mod_facturas',
    subtitle: 'Control de guías, facturas y notas de almacén',
    mobilePriority: 1,
  },
  {
    key: 'faltantes',
    label: 'Faltantes',
    shortLabel: 'Faltantes',
    to: '/faltantes',
    icon: 'alert',
    permiso: 'mod_faltantes',
    subtitle: 'Facturas incompletas, llegada parcial y no recibidas',
    mobilePriority: 5,
  },
  {
    key: 'clientes',
    label: 'Clientes',
    shortLabel: 'Clientes',
    to: '/clientes',
    icon: 'clientes',
    permiso: 'mod_clientes',
    subtitle: 'Directorio de clientes y cuenta corriente',
    mobilePriority: 2,
  },
  {
    key: 'contenedores',
    label: 'Contenedores',
    shortLabel: 'Contenedores',
    to: '/contenedores',
    icon: 'contenedores',
    permisos: ['mod_contenedores', 'mod_inventario'],
    subtitle: auth.tienePermiso('mod_inventario')
      ? 'Cargas Yiwu, Enping, manifiesto y recepción física por contenedor'
      : 'Cargas Yiwu, Enping y manifiestos de carga por contenedor',
    mobilePriority: 3,
  },
  {
    key: 'despachos',
    label: 'Despachos',
    shortLabel: 'Despachos',
    to: '/despachos',
    icon: 'despachos',
    permiso: 'mod_despachos',
    subtitle: 'Hojas de ruta, choferes y captura de firmas',
    mobilePriority: 4,
  },
  {
    key: 'legacy',
    label: 'Histórico Legacy',
    shortLabel: 'Legacy',
    to: '/legacy',
    icon: 'legacy',
    permiso: 'mod_legacy',
    subtitle: 'Archivo histórico de entregas y firmas',
    mobilePriority: 5,
  },
  {
    key: 'usuarios',
    label: 'Usuarios',
    shortLabel: 'Usuarios',
    to: '/usuarios',
    icon: 'usuarios',
    permiso: 'mod_usuarios',
    subtitle: 'Gestión de accesos, roles y permisos granulares',
    mobilePriority: 6,
  },
  {
    key: 'respaldos',
    label: 'Respaldos',
    shortLabel: 'Respaldos',
    to: '/respaldos',
    icon: 'cloud',
    onlyAdmin: true,
    subtitle: 'Copias de seguridad de BD, Google Drive y programación automática',
    mobilePriority: 7,
  },
])

const modulosPermitidos = computed(() =>
  MODULOS.value.filter((m) => {
    if (m.onlyAdmin) return auth.esAdmin
    return m.permisos ? m.permisos.some((p) => auth.tienePermiso(p)) : auth.tienePermiso(m.permiso)
  }),
)

const moduloActivo = computed(() => {
  const path = route.path
  return (
    modulosPermitidos.value.find((m) => path === m.to || path.startsWith(`${m.to}/`)) ||
    modulosPermitidos.value[0] ||
    null
  )
})

const usaDrawerMas = computed(() => modulosPermitidos.value.length > 4)

const tabsMovil = computed(() => {
  if (!usaDrawerMas.value) return modulosPermitidos.value
  return [...modulosPermitidos.value]
    .sort((a, b) => a.mobilePriority - b.mobilePriority)
    .slice(0, 4)
})

const modulosEnDrawerMas = computed(() => {
  const primarios = new Set(tabsMovil.value.map((t) => t.key))
  return modulosPermitidos.value.filter((m) => !primarios.has(m.key))
})

const estaEnSecundarioMovil = computed(() => {
  if (!usaDrawerMas.value || !moduloActivo.value) return false
  return modulosEnDrawerMas.value.some((m) => m.key === moduloActivo.value.key)
})

const inicialesUsuario = computed(() => {
  const u = (auth.username || 'U').trim()
  return u.slice(0, 2).toUpperCase()
})

const etiquetaRol = computed(() => {
  if (auth.rol === 'admin') return 'Administrador'
  if (auth.rol === 'cliente') return auth.codigoCliente ? `Cliente · ${auth.codigoCliente}` : 'Cliente'
  return 'Operador Almacén'
})

function esRutaActiva(modulo) {
  return moduloActivo.value?.key === modulo.key
}

function navegar(to) {
  ui.cerrarDrawerMas()
  ui.notificarResetNavegacion()
  if (route.path !== to) {
    router.push(to)
  }
}

async function cerrarSesion() {
  ui.cerrarDrawerMas()
  await auth.logout()
  dataStore.limpiar()
  router.replace({ name: 'login' })
}
</script>

<template>
  <div class="min-h-screen flex bg-[var(--wms-bg)] text-[var(--wms-text)]">
    <!-- Desktop Collapsible Sidebar -->
    <aside
      :class="[
        'hidden md:flex flex-col shrink-0 bg-[var(--wms-chrome)] text-[var(--wms-text)] border-r border-[var(--wms-border)] sticky top-0 h-screen transition-all duration-200 z-20',
        ui.sidebarColapsado ? 'w-[78px]' : 'w-[252px]',
      ]"
    >
      <!-- Sidebar Brand -->
      <div class="h-16 px-4 flex items-center justify-between border-b border-[var(--wms-border)] shrink-0">
        <div v-if="!ui.sidebarColapsado" class="flex items-center gap-2.5 min-w-0">
          <div class="w-9 h-9 rounded-xl bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] flex items-center justify-center shadow-xs shrink-0">
            <AppIcon name="ship" :size="19" />
          </div>
          <div class="min-w-0">
            <p class="text-sm font-extrabold tracking-tight wms-text truncate">Dafang WMS</p>
            <p class="text-[11px] font-medium wms-text-muted truncate">Control Logístico</p>
          </div>
        </div>
        <div v-else class="w-full flex justify-center">
          <button
            type="button"
            @click="ui.toggleSidebar()"
            class="w-9 h-9 rounded-xl bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] flex items-center justify-center shadow-xs cursor-pointer"
            title="Expandir menú"
          >
            <AppIcon name="ship" :size="19" />
          </button>
        </div>

        <button
          v-if="!ui.sidebarColapsado"
          type="button"
          @click="ui.toggleSidebar()"
          class="p-2 rounded-xl wms-text-muted hover:text-[var(--wms-text)] hover:bg-[var(--wms-surface-3)] transition cursor-pointer"
          title="Contraer menú"
        >
          <AppIcon name="panel" :size="17" />
        </button>
      </div>

      <!-- Sidebar Nav Links -->
      <nav class="flex-1 overflow-y-auto px-3 py-4 space-y-1.5" aria-label="Navegación principal">
        <button
          v-for="mod in modulosPermitidos"
          :key="mod.key"
          type="button"
          @click="navegar(mod.to)"
          :title="ui.sidebarColapsado ? mod.label : ''"
          :class="[
            'w-full flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-semibold transition cursor-pointer border',
            ui.sidebarColapsado ? 'justify-center px-0' : '',
            esRutaActiva(mod)
              ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] border-transparent shadow-xs'
              : 'text-[var(--wms-text-muted)] border-transparent hover:bg-[var(--wms-surface-3)] hover:text-[var(--wms-text)]',
          ]"
        >
          <AppIcon :name="mod.icon" :size="19" />
          <span v-if="!ui.sidebarColapsado" class="truncate">{{ mod.label }}</span>
        </button>
      </nav>

      <!-- Sidebar User Card -->
      <div class="p-3 border-t border-[var(--wms-border)] space-y-2 shrink-0">
        <div
          :class="[
            'flex items-center gap-2.5 rounded-xl bg-[var(--wms-surface-2)] border border-[var(--wms-border)] p-2.5',
            ui.sidebarColapsado ? 'justify-center' : '',
          ]"
        >
          <div class="w-9 h-9 rounded-xl wms-pill-accent flex items-center justify-center text-xs font-extrabold shrink-0">
            {{ inicialesUsuario }}
          </div>
          <div v-if="!ui.sidebarColapsado" class="min-w-0 flex-1">
            <p class="text-xs font-bold wms-text truncate">{{ auth.username }}</p>
            <p class="text-[11px] wms-text-muted truncate">{{ etiquetaRol }}</p>
          </div>
        </div>

        <button
          type="button"
          @click="cerrarSesion"
          :title="ui.sidebarColapsado ? 'Cerrar sesión' : ''"
          :class="[
            'w-full flex items-center gap-2.5 rounded-xl px-3 py-2 text-xs font-semibold wms-text-muted hover:text-rose-600 dark:hover:text-rose-300 hover:bg-rose-500/12 transition cursor-pointer',
            ui.sidebarColapsado ? 'justify-center px-0' : '',
          ]"
        >
          <AppIcon name="logout" :size="16" />
          <span v-if="!ui.sidebarColapsado">Cerrar sesión</span>
        </button>
      </div>
    </aside>

    <!-- Main Area -->
    <div class="flex-1 min-w-0 flex flex-col">
      <!-- Desktop Top Header -->
      <header class="hidden md:flex sticky top-0 z-10 h-16 bg-[var(--wms-chrome-blur)] backdrop-blur-md border-b border-[var(--wms-border)] px-6 items-center justify-between gap-4">
        <div class="min-w-0">
          <h1 class="text-lg font-extrabold wms-text tracking-tight truncate">
            {{ moduloActivo?.label || 'Dafang WMS' }}
          </h1>
          <p v-if="moduloActivo?.subtitle" class="text-xs wms-text-subtle truncate">
            {{ moduloActivo.subtitle }}
          </p>
        </div>

        <div class="flex items-center gap-2.5 shrink-0">
          <div
            v-if="auth.codigoCliente"
            class="px-3 py-1 rounded-full wms-pill-accent text-xs font-bold"
          >
            Códigos: {{ auth.codigoCliente }}
          </div>
          <ThemeToggle />
          <div class="flex items-center gap-2 px-3 py-1.5 rounded-xl bg-[var(--wms-surface-2)] border border-[var(--wms-border)] text-xs font-semibold wms-text-secondary">
            <span class="w-2 h-2 rounded-full bg-emerald-500" />
            <span>{{ auth.username }}</span>
            <span class="wms-text-subtle">·</span>
            <span class="wms-text-muted capitalize">{{ auth.rol }}</span>
          </div>
        </div>
      </header>

      <!-- Mobile Sticky Header -->
      <header class="md:hidden sticky top-0 z-20 bg-[var(--wms-chrome-blur)] backdrop-blur-md border-b border-[var(--wms-border)] px-3.5 py-2.5 pt-safe flex items-center justify-between gap-2">
        <div class="flex items-center gap-2.5 min-w-0">
          <div class="w-8 h-8 rounded-xl bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] flex items-center justify-center shadow-xs shrink-0">
            <AppIcon :name="moduloActivo?.icon || 'ship'" :size="17" />
          </div>
          <div class="min-w-0">
            <h1 class="text-sm font-extrabold wms-text leading-tight truncate">
              {{ moduloActivo?.label || 'Dafang WMS' }}
            </h1>
            <p class="text-[11px] wms-text-muted leading-tight truncate">
              {{ auth.username }} · {{ etiquetaRol }}
            </p>
          </div>
        </div>

        <div class="flex items-center gap-1.5 shrink-0">
          <ThemeToggle compact />
          <button
            type="button"
            @click="cerrarSesion"
            class="w-9 h-9 rounded-xl border border-[var(--wms-border-strong)] bg-[var(--wms-surface-2)] text-[var(--wms-text-muted)] hover:text-rose-600 dark:hover:text-rose-300 hover:bg-rose-500/12 hover:border-rose-500/40 flex items-center justify-center shrink-0 cursor-pointer transition"
            title="Cerrar sesión"
            aria-label="Cerrar sesión"
          >
            <AppIcon name="logout" :size="17" />
          </button>
        </div>
      </header>

      <!-- Workspace Content -->
      <main class="flex-1 px-3.5 py-4 sm:px-6 sm:py-6 pb-24 md:pb-8 max-w-[1440px] w-full mx-auto">
        <RouterView />
      </main>
    </div>

    <!-- Mobile Fixed Bottom Navigation Bar -->
    <nav
      class="md:hidden fixed bottom-0 inset-x-0 z-30 bg-[var(--wms-chrome-blur)] backdrop-blur-lg border-t border-[var(--wms-border)] shadow-[0_-4px_20px_rgba(28,25,23,0.06)] dark:shadow-[0_-8px_24px_rgba(0,0,0,0.4)] pb-safe"
      aria-label="Navegación móvil"
    >
      <div
        class="grid h-15"
        :style="{ gridTemplateColumns: `repeat(${tabsMovil.length + (usaDrawerMas ? 1 : 0)}, minmax(0, 1fr))` }"
      >
        <button
          v-for="tab in tabsMovil"
          :key="tab.key"
          type="button"
          @click="navegar(tab.to)"
          :class="[
            'flex flex-col items-center justify-center gap-0.5 px-1 text-[11px] font-semibold transition cursor-pointer',
            esRutaActiva(tab)
              ? 'text-[var(--wms-accent-text)]'
              : 'text-[var(--wms-text-muted)] hover:text-[var(--wms-text)]',
          ]"
        >
          <span
            :class="[
              'px-3 py-1 rounded-full transition border',
              esRutaActiva(tab) ? 'bg-[var(--wms-accent-soft)] text-[var(--wms-accent-text)] border-[var(--wms-accent-border)]' : 'border-transparent',
            ]"
          >
            <AppIcon :name="tab.icon" :size="19" />
          </span>
          <span class="truncate max-w-full leading-none">{{ tab.shortLabel }}</span>
        </button>

        <button
          v-if="usaDrawerMas"
          type="button"
          @click="ui.abrirDrawerMas()"
          :class="[
            'flex flex-col items-center justify-center gap-0.5 px-1 text-[11px] font-semibold transition cursor-pointer',
            estaEnSecundarioMovil || ui.drawerMasAbierto
              ? 'text-[var(--wms-accent-text)]'
              : 'text-[var(--wms-text-muted)] hover:text-[var(--wms-text)]',
          ]"
        >
          <span
            :class="[
              'px-3 py-1 rounded-full transition border',
              estaEnSecundarioMovil || ui.drawerMasAbierto ? 'bg-[var(--wms-accent-soft)] text-[var(--wms-accent-text)] border-[var(--wms-accent-border)]' : 'border-transparent',
            ]"
          >
            <AppIcon name="menu" :size="19" />
          </span>
          <span class="truncate max-w-full leading-none">Más</span>
        </button>
      </div>
    </nav>

    <!-- Mobile "Más" Sheet -->
    <BaseModal
      :model-value="ui.drawerMasAbierto"
      title="Menú de módulos"
      :subtitle="`${auth.username} · ${etiquetaRol}`"
      @update:model-value="(val) => { if (!val) ui.cerrarDrawerMas() }"
    >
      <div class="space-y-4">
        <div class="grid grid-cols-2 gap-2.5">
          <button
            v-for="mod in modulosPermitidos"
            :key="mod.key"
            type="button"
            @click="navegar(mod.to)"
            :class="[
              'flex items-center gap-3 p-3.5 rounded-2xl border text-left transition cursor-pointer',
              esRutaActiva(mod)
                ? 'wms-pill-accent shadow-xs'
                : 'bg-[var(--wms-surface-2)] border-[var(--wms-border)] wms-text-secondary hover:bg-[var(--wms-surface-3)] hover:border-[var(--wms-border-strong)]',
            ]"
          >
            <div
              :class="[
                'w-10 h-10 rounded-xl flex items-center justify-center shrink-0 border',
                esRutaActiva(mod)
                  ? 'bg-[var(--wms-accent)] text-[var(--wms-accent-fg)] border-transparent'
                  : 'bg-[var(--wms-surface)] text-[var(--wms-accent-text)] border-[var(--wms-border)]',
              ]"
            >
              <AppIcon :name="mod.icon" :size="19" />
            </div>
            <div class="min-w-0">
              <p class="text-sm font-bold leading-tight truncate">{{ mod.shortLabel }}</p>
              <p class="text-[11px] opacity-80 truncate">
                {{ esRutaActiva(mod) ? 'Abierto' : 'Ir al módulo' }}
              </p>
            </div>
          </button>
        </div>

        <div class="pt-3 border-t border-[var(--wms-divider)] flex flex-col gap-2.5">
          <div class="flex items-center justify-between gap-3 px-1">
            <span class="text-xs font-semibold wms-text-muted">Apariencia de pantalla</span>
            <ThemeToggle />
          </div>
          <AppButton variant="danger-soft" icon="logout" block @click="cerrarSesion">
            Cerrar sesión ({{ auth.username }})
          </AppButton>
        </div>
      </div>
    </BaseModal>
  </div>
</template>
