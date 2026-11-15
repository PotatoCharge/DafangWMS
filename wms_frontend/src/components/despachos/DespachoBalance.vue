<script setup>
import { ref } from 'vue'
import { despachosService } from '../../services/despachosService'
import AppIcon from '../ui/AppIcon.vue'
import CalendarioSelector from '../ui/CalendarioSelector.vue'

function hoyISO() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

const fechaBalance = ref(hoyISO())
</script>

<template>
  <div class="max-w-lg mx-auto">
    <section class="wms-card p-6 sm:p-8 text-center space-y-5">
      <div class="w-14 h-14 mx-auto rounded-2xl bg-emerald-50 border border-emerald-200 text-emerald-600 dark:bg-emerald-500/12 dark:border-emerald-500/35 dark:text-emerald-400 flex items-center justify-center">
        <AppIcon name="download" :size="26" />
      </div>

      <div>
        <h3 class="text-lg font-extrabold wms-text">Generar Cierre y Balance del Día</h3>
        <p class="text-xs sm:text-sm wms-text-muted mt-1">
          Selecciona la fecha de operación para descargar el consolidado de cajas despachadas en Excel.
        </p>
      </div>

      <div class="flex justify-center">
        <CalendarioSelector v-model="fechaBalance" :allow-clear="false" />
      </div>

      <a
        v-if="fechaBalance"
        :href="despachosService.urlBalanceExcel(fechaBalance)"
        target="_blank"
        rel="noopener"
        class="wms-btn-export w-full min-h-[46px] text-sm"
      >
        <AppIcon name="download" :size="18" class="text-emerald-600 dark:text-emerald-400" />
        <span>Exportar Excel del {{ fechaBalance }}</span>
      </a>
    </section>
  </div>
</template>
