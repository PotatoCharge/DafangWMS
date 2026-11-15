<script setup>
import { computed, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useAuthStore } from '../../stores/auth'
import { useDataStore } from '../../stores/data'
import { despachosService } from '../../services/despachosService'
import { useToast } from '../../composables/useToast'
import { useConfirm } from '../../composables/useConfirm'
import AppButton from '../ui/AppButton.vue'
import BaseModal from '../ui/BaseModal.vue'

const auth = useAuthStore()
const dataStore = useDataStore()
const { choferes, choferesLoading } = storeToRefs(dataStore)
const { toastSuccess, toastCatch } = useToast()
const { confirmarEliminar } = useConfirm()

const puedeCrear = computed(() => auth.tienePermiso('crear'))
const puedeEditar = computed(() => auth.tienePermiso('editar'))
const puedeEliminar = computed(() => auth.tienePermiso('eliminar'))

const modalAbierto = ref(false)
const modo = ref('crear')
const guardando = ref(false)
const form = ref({ id: null, nombre: '', cedula_placa: '' })

function abrirCrear() {
  modo.value = 'crear'
  form.value = { id: null, nombre: '', cedula_placa: '' }
  modalAbierto.value = true
}

function abrirEditar(chofer) {
  modo.value = 'editar'
  form.value = {
    id: chofer.id,
    nombre: chofer.nombre || '',
    cedula_placa: chofer.cedula_placa || '',
  }
  modalAbierto.value = true
}

async function guardar() {
  guardando.value = true
  try {
    const payload = {
      nombre: form.value.nombre.trim(),
      cedula_placa: form.value.cedula_placa.trim(),
    }
    if (modo.value === 'crear') {
      await despachosService.crearChofer(payload)
      toastSuccess('Chofer registrado')
    } else {
      await despachosService.actualizarChofer(form.value.id, payload)
      toastSuccess('Datos del chofer actualizados')
    }
    modalAbierto.value = false
    await dataStore.cargarChoferes(true)
  } catch (err) {
    toastCatch(err, 'No se pudo guardar el chofer.')
  } finally {
    guardando.value = false
  }
}

async function eliminar(chofer) {
  const ok = await confirmarEliminar({
    titulo: `Eliminar chofer "${chofer.nombre}"`,
    mensaje: 'Se eliminará este chofer de la lista de opciones disponibles.',
    confirmarTexto: 'Eliminar chofer',
  })
  if (!ok) return
  try {
    await despachosService.eliminarChofer(chofer.id)
    toastSuccess('Chofer eliminado')
    await dataStore.cargarChoferes(true)
  } catch (err) {
    toastCatch(err, 'No se pudo eliminar el chofer.')
  }
}
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <p class="text-sm wms-text-muted">
        Administra los transportistas, choferes y camiones disponibles para despacho.
      </p>
      <AppButton v-if="puedeCrear" variant="primary" size="sm" icon="plus" @click="abrirCrear">
        Registrar chofer
      </AppButton>
    </div>

    <div v-if="choferesLoading && choferes.length === 0" class="wms-card p-8 text-center text-sm wms-text-muted">
      Cargando choferes...
    </div>

    <div v-else class="wms-card overflow-hidden">
      <!-- Desktop Table -->
      <div class="hidden md:block overflow-x-auto">
        <table class="min-w-full wms-divide-y text-sm">
          <thead class="wms-thead">
            <tr>
              <th class="px-5 py-3 text-left w-20">ID</th>
              <th class="px-5 py-3 text-left">Nombre / Transporte</th>
              <th class="px-5 py-3 text-left">Cédula o Placa</th>
              <th class="px-5 py-3 text-right w-48">Acciones</th>
            </tr>
          </thead>
          <tbody class="wms-divide-y">
            <tr v-for="c in choferes" :key="c.id" class="wms-row-hover">
              <td class="px-5 py-3.5 font-bold wms-text-muted tabular-nums">{{ c.id === 0 ? '—' : c.id }}</td>
              <td class="px-5 py-3.5 font-bold" :class="c.id === 0 ? 'text-emerald-600 dark:text-emerald-400' : 'wms-text'">
                {{ c.nombre }}
              </td>
              <td class="px-5 py-3.5 wms-text-secondary">{{ c.cedula_placa || 'No registrada' }}</td>
              <td class="px-5 py-3.5 text-right">
                <div v-if="c.id !== 0" class="inline-flex items-center gap-1.5">
                  <AppButton v-if="puedeEditar" variant="secondary" size="xs" icon="edit" @click="abrirEditar(c)">
                    Editar
                  </AppButton>
                  <AppButton v-if="puedeEliminar" variant="danger-soft" size="xs" icon="trash" @click="eliminar(c)" />
                </div>
                <span v-else class="text-xs wms-text-subtle italic">Opción fija</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Mobile Cards -->
      <div class="md:hidden wms-divide-y">
        <div v-for="c in choferes" :key="`mob-${c.id}`" class="p-4 flex items-center justify-between gap-3">
          <div class="min-w-0">
            <p class="text-sm font-extrabold" :class="c.id === 0 ? 'text-emerald-600 dark:text-emerald-400' : 'wms-text'">
              {{ c.nombre }}
            </p>
            <p class="text-xs wms-text-muted mt-0.5">{{ c.cedula_placa || 'Sin cédula/placa' }}</p>
          </div>
          <div v-if="c.id !== 0" class="flex items-center gap-1.5 shrink-0">
            <AppButton v-if="puedeEditar" variant="secondary" size="xs" icon="edit" @click="abrirEditar(c)" />
            <AppButton v-if="puedeEliminar" variant="danger-soft" size="xs" icon="trash" @click="eliminar(c)" />
          </div>
          <span v-else class="text-[11px] font-semibold wms-text-subtle">Fijo</span>
        </div>
      </div>
    </div>

    <BaseModal
      v-model="modalAbierto"
      :title="modo === 'crear' ? 'Registrar Chofer' : 'Editar Chofer'"
      size="sm"
    >
      <form id="chofer-form" @submit.prevent="guardar" class="space-y-3.5">
        <div>
          <label class="wms-label">Nombre completo *</label>
          <input v-model="form.nombre" required class="wms-input" placeholder="Ej: Carlos Pérez" />
        </div>
        <div>
          <label class="wms-label">Cédula o Placa del camión</label>
          <input v-model="form.cedula_placa" class="wms-input" placeholder="Ej: V-18442910 / A12BC3D" />
        </div>
      </form>
      <template #footer>
        <AppButton variant="secondary" @click="modalAbierto = false">Cancelar</AppButton>
        <AppButton type="submit" form="chofer-form" variant="primary" :loading="guardando">Guardar</AppButton>
      </template>
    </BaseModal>
  </div>
</template>
