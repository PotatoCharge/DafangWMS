<script setup>
import { useRouter } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { useDataStore } from '../stores/data'
import AppButton from '../components/ui/AppButton.vue'
import AppIcon from '../components/ui/AppIcon.vue'

const router = useRouter()
const auth = useAuthStore()
const dataStore = useDataStore()

async function salir() {
  await auth.logout()
  dataStore.limpiar()
  await router.replace('/login')
}
</script>

<template>
  <div class="max-w-lg mx-auto py-12 px-4">
    <div class="wms-card p-6 sm:p-8 text-center space-y-4">
      <div class="w-12 h-12 mx-auto rounded-2xl bg-amber-100 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300 flex items-center justify-center">
        <AppIcon name="alert" :size="24" />
      </div>
      <div class="space-y-1.5">
        <h2 class="text-lg font-extrabold wms-text">Sin módulos asignados</h2>
        <p class="text-sm wms-text-muted leading-relaxed">
          Tu cuenta (<strong class="wms-text">{{ auth.username }}</strong>) está activa, pero actualmente no tiene ningún módulo habilitado. Solicita a un administrador que configure tus permisos.
        </p>
      </div>
      <div class="pt-2 flex justify-center">
        <AppButton variant="secondary" icon="logout" @click="salir">
          Cerrar sesión
        </AppButton>
      </div>
    </div>
  </div>
</template>
