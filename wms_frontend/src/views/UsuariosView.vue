<script setup>
import { onMounted, ref } from 'vue'
import { authService } from '../services/authService'
import { useAuthStore } from '../stores/auth'
import { obtenerEtiquetasPermisos } from '../composables/permisos'
import { useToast } from '../composables/useToast'
import { useConfirm } from '../composables/useConfirm'
import AppButton from '../components/ui/AppButton.vue'
import StatusBadge from '../components/ui/StatusBadge.vue'
import EmptyState from '../components/ui/EmptyState.vue'
import UsuarioFormModal from '../components/usuarios/UsuarioFormModal.vue'
import HorarioVisoresCard from '../components/usuarios/HorarioVisoresCard.vue'

const auth = useAuthStore()
const { toastSuccess, toastCatch } = useToast()
const { confirmarEliminar } = useConfirm()

const usuarios = ref([])
const cargando = ref(false)
const horarioVisores = ref(null)
const cargandoHorario = ref(false)
const modalAbierto = ref(false)
const modo = ref('crear')
const usuarioEditando = ref(null)
const guardando = ref(false)

async function cargarUsuarios() {
  cargando.value = true
  try {
    const res = await authService.listarUsuarios()
    usuarios.value = Array.isArray(res) ? res : []
  } catch (err) {
    toastCatch(err, 'No se pudo cargar la lista de usuarios.')
  } finally {
    cargando.value = false
  }
}

async function cargarHorario() {
  if (!auth.esAdmin) return
  cargandoHorario.value = true
  try {
    horarioVisores.value = await authService.obtenerHorarioVisores()
  } catch (err) {
    toastCatch(err, 'No se pudo cargar la configuración de horario.')
  } finally {
    cargandoHorario.value = false
  }
}

function abrirCrear() {
  modo.value = 'crear'
  usuarioEditando.value = null
  modalAbierto.value = true
}

function abrirEditar(u) {
  modo.value = 'editar'
  usuarioEditando.value = u
  modalAbierto.value = true
}

async function guardarUsuario(payload) {
  guardando.value = true
  try {
    if (modo.value === 'crear') {
      await authService.crearUsuario(payload)
      toastSuccess(`Usuario "${payload.username}" creado`)
    } else {
      const res = await authService.actualizarUsuario(payload.id, payload)
      if (res?.sesion_actualizada) {
        auth.username = res.username || payload.username
        if (res.csrf_token) {
          auth.csrfToken = res.csrf_token
        }
      }
      toastSuccess(`Usuario "${payload.username}" actualizado`)
    }
    modalAbierto.value = false
    await cargarUsuarios()
  } catch (err) {
    toastCatch(err, 'No se pudo guardar el usuario.')
  } finally {
    guardando.value = false
  }
}

async function eliminarUsuario(u) {
  const ok = await confirmarEliminar({
    titulo: `Eliminar usuario "${u.username}"`,
    mensaje: 'El usuario perderá el acceso al sistema de inmediato.',
    confirmarTexto: 'Eliminar usuario',
  })
  if (!ok) return
  try {
    await authService.eliminarUsuario(u.id)
    toastSuccess(`Usuario "${u.username}" eliminado`)
    await cargarUsuarios()
  } catch (err) {
    toastCatch(err, 'No se pudo eliminar el usuario.')
  }
}

function etiquetaRol(rol) {
  if (rol === 'admin') {
    return {
      label: 'Admin Total',
      cls: 'bg-violet-50 text-violet-700 border-violet-200 dark:bg-violet-500/12 dark:text-violet-300 dark:border-violet-500/35',
    }
  }
  if (rol === 'visor') {
    return {
      label: 'Operador / Visor',
      cls: 'bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-500/12 dark:text-amber-300 dark:border-amber-500/35',
    }
  }
  return {
    label: 'Cliente / Broker',
    cls: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-500/12 dark:text-emerald-300 dark:border-emerald-500/35',
  }
}

onMounted(() => {
  cargarUsuarios()
  if (auth.esAdmin) {
    cargarHorario()
  }
})
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div>
        <h2 class="text-lg sm:text-xl font-extrabold wms-text tracking-tight">
          Usuarios y Permisos Modulares
        </h2>
        <p class="text-xs sm:text-sm wms-text-muted">
          Administra accesos por módulo, horarios para visores y cuentas de clientes o brokers
        </p>
      </div>
      <AppButton variant="primary" icon="plus" @click="abrirCrear">
        Nuevo usuario
      </AppButton>
    </div>

    <HorarioVisoresCard
      v-if="auth.esAdmin"
      :horario="horarioVisores"
      :cargando="cargandoHorario"
      @actualizado="horarioVisores = $event"
    />

    <div v-if="cargando && usuarios.length === 0" class="wms-card p-10 text-center text-sm wms-text-muted">
      Cargando usuarios...
    </div>

    <EmptyState
      v-else-if="usuarios.length === 0"
      icon="usuarios"
      title="Sin usuarios registrados"
      description="Crea una cuenta para operadores o clientes."
    />

    <div v-else class="wms-card overflow-hidden">
      <!-- Desktop Table -->
      <div class="hidden lg:block overflow-x-auto">
        <table class="min-w-full wms-divide-y text-sm">
          <thead class="wms-thead">
            <tr>
              <th class="px-4 py-3 text-left w-16">ID</th>
              <th class="px-4 py-3 text-left">Usuario</th>
              <th class="px-4 py-3 text-left">Rol Base</th>
              <th class="px-4 py-3 text-left">Permisos Activos</th>
              <th class="px-4 py-3 text-left">Clientes / Brokers</th>
              <th class="px-4 py-3 text-center">Estado</th>
              <th class="px-4 py-3 text-right">Acciones</th>
            </tr>
          </thead>
          <tbody class="wms-divide-y">
            <tr v-for="u in usuarios" :key="u.id" class="wms-row-hover">
              <td class="px-4 py-3.5 font-bold wms-text-muted tabular-nums">{{ u.id }}</td>
              <td class="px-4 py-3.5 font-extrabold text-[var(--wms-accent-text)]">{{ u.username }}</td>
              <td class="px-4 py-3.5">
                <div class="flex flex-col items-start gap-1">
                  <span :class="['inline-flex whitespace-nowrap px-2.5 py-1 rounded-full border text-xs font-bold', etiquetaRol(u.rol).cls]">
                    {{ etiquetaRol(u.rol).label }}
                  </span>
                  <span
                    v-if="u.rol === 'visor' && u.exceptuar_horario"
                    class="inline-flex whitespace-nowrap px-2 py-0.5 rounded-full border text-[11px] font-bold bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-500/12 dark:text-sky-300 dark:border-sky-500/35"
                  >
                    Sin límite horario
                  </span>
                  <span
                    v-else-if="u.rol === 'visor' && horarioVisores?.bloqueo_total"
                    class="inline-flex whitespace-nowrap px-2 py-0.5 rounded-full border text-[11px] font-bold bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-500/12 dark:text-rose-300 dark:border-rose-500/35"
                  >
                    Acceso bloqueado
                  </span>
                  <span
                    v-else-if="u.rol === 'visor' && horarioVisores?.habilitado"
                    class="inline-flex whitespace-nowrap px-2 py-0.5 rounded-full border text-[11px] font-semibold bg-[var(--wms-surface-2)] text-[var(--wms-text-muted)] border-[var(--wms-border)]"
                  >
                    Con horario
                  </span>
                </div>
              </td>
              <td class="px-4 py-3.5">
                <span v-if="u.rol === 'admin'" class="text-xs font-bold text-violet-700 dark:text-violet-300">
                  Todos los permisos
                </span>
                <div v-else class="flex flex-wrap gap-1 max-w-xs">
                  <span
                    v-for="et in obtenerEtiquetasPermisos(u.permisos)"
                    :key="et"
                    class="px-2 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border)] wms-text-secondary text-[11px] font-semibold"
                  >
                    {{ et }}
                  </span>
                </div>
              </td>
              <td class="px-4 py-3.5">
                <div v-if="u.codigo_cliente_asignado" class="flex flex-wrap gap-1 max-w-xs">
                  <span
                    v-for="cod in u.codigo_cliente_asignado.split(',')"
                    :key="cod"
                    class="px-2 py-0.5 rounded-full wms-pill-accent text-[11px] font-bold"
                  >
                    {{ cod.trim() }}
                  </span>
                </div>
                <span v-else class="text-xs wms-text-subtle">Acceso global</span>
              </td>
              <td class="px-4 py-3.5 text-center">
                <StatusBadge :status="u.activo ? 'Activo' : 'Inactivo'" size="xs" />
              </td>
              <td class="px-4 py-3.5 text-right whitespace-nowrap">
                <div class="inline-flex items-center gap-1.5">
                  <AppButton variant="secondary" size="xs" icon="edit" @click="abrirEditar(u)">
                    Configurar
                  </AppButton>
                  <AppButton variant="danger-soft" size="xs" icon="trash" @click="eliminarUsuario(u)" />
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Mobile Cards -->
      <div class="lg:hidden wms-divide-y">
        <div v-for="u in usuarios" :key="`mob-${u.id}`" class="p-4 space-y-3">
          <div class="flex items-start justify-between gap-2">
            <div>
              <div class="flex flex-wrap items-center gap-2">
                <span class="text-base font-extrabold wms-text">{{ u.username }}</span>
                <span :class="['inline-flex whitespace-nowrap px-2 py-0.5 rounded-full border text-[11px] font-bold', etiquetaRol(u.rol).cls]">
                  {{ etiquetaRol(u.rol).label }}
                </span>
                <span
                  v-if="u.rol === 'visor' && u.exceptuar_horario"
                  class="inline-flex whitespace-nowrap px-2 py-0.5 rounded-full border text-[11px] font-bold bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-500/12 dark:text-sky-300 dark:border-sky-500/35"
                >
                  Sin límite horario
                </span>
                <span
                  v-else-if="u.rol === 'visor' && horarioVisores?.bloqueo_total"
                  class="inline-flex whitespace-nowrap px-2 py-0.5 rounded-full border text-[11px] font-bold bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-500/12 dark:text-rose-300 dark:border-rose-500/35"
                >
                  Acceso bloqueado
                </span>
                <span
                  v-else-if="u.rol === 'visor' && horarioVisores?.habilitado"
                  class="inline-flex whitespace-nowrap px-2 py-0.5 rounded-full border text-[11px] font-semibold bg-[var(--wms-surface-2)] text-[var(--wms-text-muted)] border-[var(--wms-border)]"
                >
                  Con horario
                </span>
              </div>
              <p class="text-xs wms-text-muted mt-0.5">ID #{{ u.id }}</p>
            </div>
            <StatusBadge :status="u.activo ? 'Activo' : 'Inactivo'" size="xs" />
          </div>

          <div v-if="u.codigo_cliente_asignado" class="flex flex-wrap gap-1.5">
            <span
              v-for="cod in u.codigo_cliente_asignado.split(',')"
              :key="`mc-${cod}`"
              class="px-2.5 py-0.5 rounded-full wms-pill-accent text-xs font-bold"
            >
              Cliente: {{ cod.trim() }}
            </span>
          </div>

          <div v-if="u.rol !== 'admin'" class="flex flex-wrap gap-1">
            <span
              v-for="et in obtenerEtiquetasPermisos(u.permisos)"
              :key="`mp-${et}`"
              class="px-2 py-0.5 rounded-md bg-[var(--wms-surface-2)] border border-[var(--wms-border)] wms-text-secondary text-[11px] font-semibold"
            >
              {{ et }}
            </span>
          </div>
          <p v-else class="text-xs font-bold text-violet-700 dark:text-violet-300">Todos los permisos habilitados</p>

          <div class="flex items-center gap-2 pt-1">
            <AppButton variant="secondary" size="sm" icon="edit" class="flex-1" @click="abrirEditar(u)">
              Configurar
            </AppButton>
            <AppButton variant="danger-soft" size="sm" icon="trash" @click="eliminarUsuario(u)" />
          </div>
        </div>
      </div>
    </div>

    <UsuarioFormModal
      v-model="modalAbierto"
      :modo="modo"
      :usuario="usuarioEditando"
      :guardando="guardando"
      @guardar="guardarUsuario"
    />
  </div>
</template>
