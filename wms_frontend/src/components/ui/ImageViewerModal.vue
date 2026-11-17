<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useUiStore } from '../../stores/ui'
import AppIcon from './AppIcon.vue'

const ui = useUiStore()
const visor = computed(() => ui.visor)

const zoom = ref(1)
const panX = ref(0)
const panY = ref(0)
const rotacion = ref(0)
const cargando = ref(false)
const errorCarga = ref(false)

let arrastrando = false
let inicioX = 0
let inicioY = 0
let basePanX = 0
let basePanY = 0

let touchDistInicial = 0
let touchZoomInicial = 1
let swipeStartY = 0
let swipeDeltaY = 0
let ultimoTapTs = 0
let ultimoTapX = 0
let ultimoTapY = 0
let tuvoArrastre = false
let tuvoPinch = false

function resetVista() {
  zoom.value = 1
  panX.value = 0
  panY.value = 0
  rotacion.value = 0
}

function zoomIn() {
  zoom.value = Math.min(5, +(zoom.value + 0.35).toFixed(2))
}

function zoomOut() {
  const nuevo = Math.max(0.5, +(zoom.value - 0.35).toFixed(2))
  zoom.value = nuevo
  if (nuevo <= 1) {
    panX.value = 0
    panY.value = 0
  }
}

function rotar() {
  rotacion.value = (rotacion.value + 90) % 360
}

function toggleDobleClick() {
  if (zoom.value > 1.2) {
    zoom.value = 1
    panX.value = 0
    panY.value = 0
  } else {
    zoom.value = 2.2
  }
}

function onWheel(e) {
  e.preventDefault()
  if (e.deltaY < 0) zoomIn()
  else zoomOut()
}

function onPointerDown(e) {
  if (e.pointerType === 'touch') return
  arrastrando = true
  inicioX = e.clientX
  inicioY = e.clientY
  basePanX = panX.value
  basePanY = panY.value
}

function onPointerMove(e) {
  if (!arrastrando) return
  panX.value = basePanX + (e.clientX - inicioX)
  panY.value = basePanY + (e.clientY - inicioY)
}

function onPointerUp() {
  arrastrando = false
}

function distanciaTouches(t1, t2) {
  const dx = t1.clientX - t2.clientX
  const dy = t1.clientY - t2.clientY
  return Math.hypot(dx, dy)
}

function onTouchStart(e) {
  if (e.touches.length === 2) {
    tuvoArrastre = true
    tuvoPinch = true
    touchDistInicial = distanciaTouches(e.touches[0], e.touches[1])
    touchZoomInicial = zoom.value
  } else if (e.touches.length === 1) {
    tuvoArrastre = false
    tuvoPinch = false
    inicioX = e.touches[0].clientX
    inicioY = e.touches[0].clientY
    basePanX = panX.value
    basePanY = panY.value
    swipeStartY = e.touches[0].clientY
    swipeDeltaY = 0
  }
}

function onTouchMove(e) {
  if (e.touches.length === 2 && touchDistInicial > 0) {
    tuvoArrastre = true
    tuvoPinch = true
    e.preventDefault()
    const actual = distanciaTouches(e.touches[0], e.touches[1])
    const factor = actual / touchDistInicial
    const nuevoZoom = Math.min(5, Math.max(0.75, +(touchZoomInicial * factor).toFixed(2)))
    zoom.value = nuevoZoom
    if (nuevoZoom <= 1) {
      panX.value = 0
      panY.value = 0
    }
  } else if (e.touches.length === 1) {
    const dy = e.touches[0].clientY - inicioY
    const dx = e.touches[0].clientX - inicioX
    if (Math.hypot(dx, dy) > 8) {
      tuvoArrastre = true
    }
    if (zoom.value > 1.05) {
      e.preventDefault()
      panX.value = basePanX + dx
      panY.value = basePanY + dy
    } else if (!tuvoPinch) {
      swipeDeltaY = e.touches[0].clientY - swipeStartY
    }
  }
}

function onTouchEnd(e) {
  if (e.touches.length === 1) {
    // Recalibrar referencia de arrastre al soltar uno de los dos dedos del pellizco.
    inicioX = e.touches[0].clientX
    inicioY = e.touches[0].clientY
    basePanX = panX.value
    basePanY = panY.value
    swipeStartY = e.touches[0].clientY
    swipeDeltaY = 0
  }
  if (e.touches.length === 0) {
    if (zoom.value <= 1.05 && !tuvoPinch && swipeDeltaY > 110) {
      ui.cerrarVisor()
      touchDistInicial = 0
      tuvoPinch = false
      return
    }
    if (!tuvoArrastre && !tuvoPinch && touchDistInicial === 0 && e.changedTouches.length === 1) {
      const toque = e.changedTouches[0]
      const ahora = Date.now()
      const distanciaTap = Math.hypot(toque.clientX - ultimoTapX, toque.clientY - ultimoTapY)
      if (ahora - ultimoTapTs <= 280 && distanciaTap < 28) {
        if (e.cancelable) e.preventDefault()
        toggleDobleClick()
        ultimoTapTs = 0
      } else {
        ultimoTapTs = ahora
        ultimoTapX = toque.clientX
        ultimoTapY = toque.clientY
      }
    }
    tuvoPinch = false
  }
  if (e.touches.length < 2) {
    touchDistInicial = 0
  }
}

function onKeydown(e) {
  if (!visor.value.visible) return
  if (e.key === 'Escape') ui.cerrarVisor()
  else if (e.key === '+' || e.key === '=') zoomIn()
  else if (e.key === '-') zoomOut()
  else if (e.key === 'r' || e.key === 'R') rotar()
  else if (e.key === '0') resetVista()
}

watch(
  () => visor.value.visible,
  (abierto) => {
    if (abierto) {
      resetVista()
      cargando.value = true
      errorCarga.value = false
      window.addEventListener('keydown', onKeydown)
      document.body.style.overflow = 'hidden'
    } else {
      window.removeEventListener('keydown', onKeydown)
      if (!Number(document.body.dataset.modalLocks || 0)) {
        document.body.style.overflow = ''
      }
    }
  },
)

watch(
  () => visor.value.src,
  () => {
    if (visor.value.visible) {
      resetVista()
      cargando.value = true
      errorCarga.value = false
    }
  },
)

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <Teleport to="body">
    <Transition name="fade">
      <div
        v-if="visor.visible"
        class="fixed inset-0 z-[70] bg-stone-950/95 backdrop-blur-sm flex flex-col select-none"
        role="dialog"
        aria-modal="true"
      >
        <!-- Top bar -->
        <div class="flex items-center justify-between gap-3 px-4 py-3 bg-stone-900/90 border-b border-white/10 text-white shrink-0 pt-safe">
          <div class="min-w-0 flex-1">
            <p class="text-sm font-semibold truncate">
              {{ visor.titulo || 'Vista de imagen' }}
            </p>
            <p class="text-[11px] text-stone-400">
              {{ Math.round(zoom * 100) }}% · Rueda o pellizco para zoom · Doble clic para ajustar
            </p>
          </div>
          <button
            type="button"
            @click="ui.cerrarVisor()"
            class="w-10 h-10 rounded-xl bg-red-950/60 hover:bg-red-900/75 border border-red-500/50 flex items-center justify-center text-red-500 hover:text-red-400 transition cursor-pointer"
            aria-label="Cerrar visor"
          >
            <AppIcon name="x" :size="22" />
          </button>
        </div>

        <!-- Viewport -->
        <div
          data-visor-fotos-canvas
          class="relative flex-1 overflow-hidden flex items-center justify-center touch-none cursor-grab active:cursor-grabbing"
          @click.self="ui.cerrarVisor()"
          @wheel="onWheel"
          @pointerdown="onPointerDown"
          @pointermove="onPointerMove"
          @pointerup="onPointerUp"
          @pointercancel="onPointerUp"
          @touchstart="onTouchStart"
          @touchmove="onTouchMove"
          @touchend="onTouchEnd"
          @dblclick="toggleDobleClick"
        >
          <div
            v-if="cargando && !errorCarga"
            class="absolute inset-0 flex items-center justify-center pointer-events-none"
          >
            <div class="px-4 py-2.5 rounded-xl bg-stone-900/85 text-white text-sm font-medium border border-white/10">
              Cargando imagen...
            </div>
          </div>

          <div
            v-if="errorCarga"
            class="px-5 py-4 rounded-2xl bg-stone-900 text-stone-200 border border-white/10 text-center max-w-sm"
          >
            <AppIcon name="alert" :size="28" class="mx-auto mb-2 text-amber-400" />
            <p class="text-sm font-semibold">No se pudo cargar la imagen</p>
            <p class="text-xs text-stone-400 mt-1 break-all">{{ visor.src }}</p>
          </div>

          <img
            v-show="!errorCarga"
            :src="visor.src"
            :alt="visor.titulo || 'Imagen'"
            draggable="false"
            @load="cargando = false"
            @error="cargando = false; errorCarga = true"
            :style="{
              transform: `translate(${panX}px, ${panY}px) scale(${zoom}) rotate(${rotacion}deg)`,
            }"
            class="max-w-[92vw] max-h-[75dvh] md:max-h-[80vh] object-contain rounded-lg shadow-2xl transition-transform duration-75"
          />
        </div>

        <!-- Bottom Controls -->
        <div class="flex items-center justify-center gap-2 px-4 py-3 bg-stone-900/85 border-t border-white/10 shrink-0 pb-safe">
          <button
            type="button"
            @click="zoomOut"
            class="h-10 px-3 rounded-xl bg-white/10 hover:bg-white/20 text-white flex items-center gap-1.5 text-xs font-semibold cursor-pointer transition"
          >
            <AppIcon name="zoom-out" :size="17" />
            <span class="hidden sm:inline">Alejar</span>
          </button>
          <span class="min-w-[54px] text-center text-xs font-bold text-stone-200 tabular-nums">
            {{ Math.round(zoom * 100) }}%
          </span>
          <button
            type="button"
            @click="zoomIn"
            class="h-10 px-3 rounded-xl bg-white/10 hover:bg-white/20 text-white flex items-center gap-1.5 text-xs font-semibold cursor-pointer transition"
          >
            <AppIcon name="zoom-in" :size="17" />
            <span class="hidden sm:inline">Acercar</span>
          </button>
          <button
            type="button"
            @click="rotar"
            class="h-10 px-3 rounded-xl bg-white/10 hover:bg-white/20 text-white flex items-center gap-1.5 text-xs font-semibold cursor-pointer transition"
          >
            <AppIcon name="rotate-cw" :size="17" />
            <span class="hidden sm:inline">Rotar</span>
          </button>
          <button
            type="button"
            @click="resetVista"
            class="h-10 px-3 rounded-xl bg-white/10 hover:bg-white/20 text-white flex items-center gap-1.5 text-xs font-semibold cursor-pointer transition"
          >
            <AppIcon name="refresh" :size="16" />
            <span class="hidden sm:inline">Restablecer</span>
          </button>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
