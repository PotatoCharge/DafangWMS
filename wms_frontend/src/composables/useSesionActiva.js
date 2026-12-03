import { onMounted, onUnmounted, watch } from 'vue';
import { useAuthStore } from '../stores/auth';

// La ventana del backend es de 1 hora. Se renueva cada 5 minutos si hubo
// actividad en los últimos 3: así la última renovación queda pegada a la
// última actividad y la expiración real ronda la hora (no se estira a 80
// minutos como pasaría con un umbral de actividad demasiado amplio).
const INTERVALO_LATIDO_MS = 60 * 1000;
const INTERVALO_RENOVACION_MS = 5 * 60 * 1000;
const VENTANA_ACTIVIDAD_MS = 3 * 60 * 1000;
// Debe coincidir con REFRESH_TOKEN_TTL_SECONDS del backend.
const VENTANA_INACTIVIDAD_MS = 60 * 60 * 1000;
const INTERVALO_COMPROBACION_MS = 5 * 60 * 1000;
const INTERVALO_COMPROBACION_HORARIO_MS = 2 * 60 * 1000;

const EVENTOS_ACTIVIDAD = ['pointerdown', 'pointermove', 'keydown', 'wheel', 'touchstart'];

/**
 * Mantiene viva la sesión mientras el usuario trabaja.
 *
 * Renueva el token cada 5 minutos si hubo actividad en los últimos 3, de
 * modo que una hora sin actividad ni peticiones hace caducar la sesión. Al
 * volver a la pestaña también se evalúa; si el refresh responde 401 se avisa
 * a `alExpirar`, y pasada una hora de inactividad se comprueba la sesión
 * contra el servidor para volver al login sin esperar a la próxima acción.
 *
 * Para visores con restricción horaria, también programa la verificación
 * exacta al llegar a la hora de cierre y valida cambios de horario cada 2 min.
 */
export function useSesionActiva({ alExpirar } = {}) {
  const auth = useAuthStore();

  let ultimaActividad = Date.now();
  let ultimoIntento = Date.now();
  let ultimaComprobacion = 0;
  let ultimaComprobacionHorario = 0;
  let temporizador = null;
  let temporizadorHorario = null;
  let renovando = false;

  const marcarActividad = () => {
    ultimaActividad = Date.now();
  };

  const verificarHorarioEnServidor = async () => {
    if (!auth.autenticado || (!auth.horarioRestringido && !auth.esVisorControlado)) return;
    try {
      await auth.comprobarSesion();
    } catch (error) {
      if (error?.response?.status === 401 && !auth.motivoBloqueo) {
        alExpirar?.();
      }
    }
  };

  const programarCierreHorario = () => {
    if (temporizadorHorario) {
      window.clearTimeout(temporizadorHorario);
      temporizadorHorario = null;
    }
    if (!auth.autenticado || !auth.horarioRestringido || !auth.horarioFinTimestamp) {
      return;
    }
    const restante = auth.horarioFinTimestamp - Date.now() + 1000;
    const delay = Math.min(Math.max(1000, restante), 24 * 60 * 60 * 1000);
    temporizadorHorario = window.setTimeout(() => {
      temporizadorHorario = null;
      verificarHorarioEnServidor();
    }, delay);
  };

  const renovarSiCorresponde = async () => {
    if (!auth.autenticado || renovando) return;
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;

    const ahora = Date.now();

    if (auth.horarioRestringido || auth.esVisorControlado) {
      if (auth.horarioRestringido && auth.horarioFinTimestamp > 0 && ahora >= auth.horarioFinTimestamp) {
        ultimaComprobacionHorario = ahora;
        await verificarHorarioEnServidor();
        return;
      }
      if (ahora - ultimaComprobacionHorario >= INTERVALO_COMPROBACION_HORARIO_MS) {
        ultimaComprobacionHorario = ahora;
        await verificarHorarioEnServidor();
        if (!auth.autenticado) return;
      }
    }

    // Pasada la ventana de inactividad se consulta al servidor en lugar de
    // asumir que la sesión murió: otra pestaña pudo haberla renovado.
    if (ahora - ultimaActividad >= VENTANA_INACTIVIDAD_MS) {
      if (ahora - ultimaComprobacion < INTERVALO_COMPROBACION_MS) return;
      ultimaComprobacion = ahora;
      try {
        await auth.comprobarSesion();
      } catch (error) {
        if (error?.response?.status === 401 && !auth.motivoBloqueo) {
          alExpirar?.();
        }
      }
      return;
    }

    if (ahora - ultimaActividad > VENTANA_ACTIVIDAD_MS) return;
    if (ahora - ultimoIntento < INTERVALO_RENOVACION_MS) return;

    ultimoIntento = ahora;
    renovando = true;
    try {
      const renovado = await auth.refrescar();
      // Si refrescar() devuelve false y cerró sesión por 401 sin bloqueo horario,
      // notificamos expiración; errores de red/5xx mantienen auth.autenticado = true.
      if (!renovado && !auth.autenticado && !auth.motivoBloqueo) {
        alExpirar?.();
      }
    } finally {
      renovando = false;
    }
  };

  const alCambiarVisibilidad = () => {
    if (typeof document === 'undefined' || document.visibilityState !== 'visible') return;
    // Volver a la pestaña cuenta como actividad: si aún queda ventana, se
    // renueva; si ya venció, el refresh devolverá 401 y se cierra la sesión.
    marcarActividad();
    if (auth.esVisorControlado) {
      ultimaComprobacionHorario = 0;
    }
    renovarSiCorresponde();
  };

  // Tras un login nuevo, el contador arranca desde cero.
  watch(() => auth.autenticado, (activo) => {
    if (activo) {
      ultimaActividad = Date.now();
      ultimoIntento = Date.now();
      ultimaComprobacion = 0;
      ultimaComprobacionHorario = Date.now();
    }
  });

  watch(
    () => [auth.autenticado, auth.horarioRestringido, auth.horarioFinTimestamp],
    () => {
      programarCierreHorario();
    },
    { immediate: true },
  );

  onMounted(() => {
    EVENTOS_ACTIVIDAD.forEach((evento) => {
      window.addEventListener(evento, marcarActividad, { passive: true });
    });
    document.addEventListener('scroll', marcarActividad, true);
    document.addEventListener('visibilitychange', alCambiarVisibilidad);
    temporizador = window.setInterval(renovarSiCorresponde, INTERVALO_LATIDO_MS);
  });

  onUnmounted(() => {
    EVENTOS_ACTIVIDAD.forEach((evento) => {
      window.removeEventListener(evento, marcarActividad);
    });
    document.removeEventListener('scroll', marcarActividad, true);
    document.removeEventListener('visibilitychange', alCambiarVisibilidad);
    if (temporizador) {
      window.clearInterval(temporizador);
      temporizador = null;
    }
    if (temporizadorHorario) {
      window.clearTimeout(temporizadorHorario);
      temporizadorHorario = null;
    }
  });

  return { marcarActividad, renovarSiCorresponde };
}
