<script setup>
import { watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from './stores/auth'
import { useDataStore } from './stores/data'
import { useSesionActiva } from './composables/useSesionActiva'
import ToastContainer from './components/ui/ToastContainer.vue'
import ConfirmDialog from './components/ui/ConfirmDialog.vue'
import ImageViewerModal from './components/ui/ImageViewerModal.vue'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const dataStore = useDataStore()

useSesionActiva({
  alExpirar: () => {
    if (!auth.motivoBloqueo) {
      auth.limpiar({ motivo: '' })
    }
    dataStore.limpiar()
  },
})

watch(
  () => auth.autenticado,
  (autenticado) => {
    if (!autenticado) {
      dataStore.limpiar()
      if (route.name !== 'login') {
        router.replace({ name: 'login' })
      }
    }
  },
)
</script>

<template>
  <RouterView />
  <ToastContainer />
  <ConfirmDialog />
  <ImageViewerModal />
</template>
