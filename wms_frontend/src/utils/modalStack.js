const stack = []
let nextId = 1

const zStack = []
let nextZId = 1

function manejarKeydown(e) {
  if (e.key !== 'Escape' || stack.length === 0) return
  const superior = stack[stack.length - 1]
  superior?.onEscape?.(e)
}

/**
 * Registra un modal en la pila global de Escape.
 * Solo el modal más reciente (superior) recibe la pulsación de Escape.
 */
export function registrarModalEscape(onEscape) {
  const id = nextId++
  stack.push({ id, onEscape })
  if (stack.length === 1 && typeof window !== 'undefined') {
    window.addEventListener('keydown', manejarKeydown)
  }

  let activo = true
  return function desregistrar() {
    if (!activo) return
    activo = false
    const idx = stack.findIndex((item) => item.id === id)
    if (idx !== -1) {
      stack.splice(idx, 1)
    }
    if (stack.length === 0 && typeof window !== 'undefined') {
      window.removeEventListener('keydown', manejarKeydown)
    }
  }
}

/**
 * Reserva un z-index incremental para un modal abierto (evita colisiones por orden DOM en Teleport).
 */
export function reservarZIndexModal(base = 50, max = 68) {
  const id = nextZId++
  const zIndex = zStack.length === 0 ? base : Math.min(max, zStack[zStack.length - 1].z + 1)
  zStack.push({ id, z: zIndex })

  let activo = true
  return {
    zIndex,
    liberar() {
      if (!activo) return
      activo = false
      const idx = zStack.findIndex((item) => item.id === id)
      if (idx !== -1) {
        zStack.splice(idx, 1)
      }
    },
  }
}
