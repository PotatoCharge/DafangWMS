<template>
  <!-- PANTALLA DE LOGIN (Si no ha iniciado sesión) -->
  <div v-if="!autenticado" class="login-wrapper fade-in">
    <div class="login-card">
      <div class="login-header">
        <h1>DafangWMS</h1>
        <p>Inicia sesión para acceder al panel</p>
        <h1>🚛</h1>
      </div>
      <form @submit.prevent="iniciarSesion" class="login-form">
        <div>
          <label>Usuario</label>
          <input 
            type="text" 
            v-model="loginForm.username" 
            required 
            class="text-input" 
            placeholder="Ingresa tu usuario" 
            autocomplete="username"
          />
        </div>
        <div>
          <label>Contraseña</label>
          <input 
            type="password" 
            v-model="loginForm.password" 
            required 
            class="text-input" 
            placeholder="••••••••" 
            autocomplete="current-password"
          />
        </div>
        <div v-if="errorLogin" class="alert error" style="margin-top: 0; padding: 10px; font-size: 13px;">
          ❌ {{ errorLogin }}
        </div>
        <button type="submit" class="btn-primary w-full" style="padding: 12px; font-size: 16px;" :disabled="cargandoLogin">
          {{ cargandoLogin ? '⏳ Verificando...' : '🔐 Ingresar al Sistema' }}
        </button>
      </form>
    </div>
  </div>

  <!-- SISTEMA PRINCIPAL (Si está autenticado) -->
  <div v-else class="app-container">
    
    <!-- ENCABEZADO -->
    <header class="main-header">
      <div class="header-titles">
        <h1>🚛 DAFANG WMS - Panel de Control</h1>
        <p>Sistema de Gestión Logística</p>
      </div>
      <div style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap;">
        <span class="badge" :class="esAdmin ? 'badge-info' : 'badge-warning'" style="font-size: 13px; padding: 6px 12px;">
          👤 {{ usuarioNombre }} 
          <template v-if="esAdmin">(Administrador)</template>
          <template v-else-if="usuarioCodigoCliente">(Cliente Cód: {{ usuarioCodigoCliente }})</template>
          <template v-else>(Solo Lectura)</template>
        </span>
        <button class="btn-danger btn-sm" @click="cerrarSesion" style="padding: 8px 14px;">
          🚪 Salir
        </button>
      </div>
    </header>

    <!-- NAVEGACIÓN MODULAR (Basada en Permisos) -->
    <nav class="top-nav">
      <button v-if="tienePermiso('mod_facturas')" :class="{ active: vistaActual === 'facturas' }" @click="irA('facturas')">🧾 Facturas</button>
      <button v-if="tienePermiso('mod_inventario')" :class="{ active: vistaActual === 'inventario' }" @click="irA('inventario')">📦 Inventario</button>
      <button v-if="tienePermiso('mod_clientes')" :class="{ active: vistaActual === 'clientes' }" @click="cambiarAClientes">👥 Clientes</button>
      <button v-if="tienePermiso('mod_contenedores')" :class="{ active: vistaActual === 'contenedores' }" @click="cambiarAContenedores">🚢 Contenedores</button>
      <button v-if="tienePermiso('mod_despachos')" :class="{ active: vistaActual === 'despachos' }" @click="irA('despachos')">🚚 Salidas</button>
      <button v-if="tienePermiso('mod_legacy')" :class="{ active: vistaActual === 'legacy' }" @click="irA('legacy')">🏛️ Legacy</button>
      <button v-if="tienePermiso('mod_usuarios')" :class="{ active: vistaActual === 'usuarios' }" @click="irA('usuarios')">🔐 Usuarios</button>
    </nav>

    <!-- CARGA DE MÓDULOS -->
    <main>
      <FacturasModulo 
        v-if="tienePermiso('mod_facturas') && modulosVisitados.has('facturas')"
        v-show="vistaActual === 'facturas'" 
        :backend-url="backendUrl"
        :es-admin="tienePermiso('crear')"
        :permisos="permisosUsuario"
        @recargar="() => { cargarDatos('facturas'); data.cargarOpcionesFacturas(); }"
        @abrir-modal="abrirModal"
        @ir-cliente="navegarACliente"
        @ir-contenedor="navegarAContenedor"
      />

      <InventarioModulo 
        v-if="tienePermiso('mod_inventario') && modulosVisitados.has('inventario')"
        v-show="vistaActual === 'inventario'"
        ref="inventarioRef"
        :backend-url="backendUrl"
        :permisos="permisosUsuario"
        @recargar="() => inventarioRef?.recargar()"
        @abrir-modal="abrirModal"
        @ir-cliente="navegarACliente"
      />

      <ClientesModulo 
        v-if="tienePermiso('mod_clientes') && modulosVisitados.has('clientes')"
        ref="clientesRef"
        v-show="vistaActual === 'clientes'" 
        :backend-url="backendUrl"
        :permisos="permisosUsuario"
        @recargar="() => cargarDatos('clientes')"
        @abrir-modal="abrirModal"
        @ir-contenedor="navegarAContenedor"
        @ir-cliente="navegarACliente"
        @volver-clientes="cambiarAClientes"
      />

      <ContenedoresModulo 
        v-if="tienePermiso('mod_contenedores') && modulosVisitados.has('contenedores')"
        ref="contenedoresRef"
        v-show="vistaActual === 'contenedores'" 
        :backend-url="backendUrl"
        :permisos="permisosUsuario"
        @recargar="() => { cargarDatos('contenedores'); data.cargarOpcionesContenedores(); }"
        @ir-cliente="navegarACliente"
        @ir-contenedor="navegarAContenedor"
        @volver-contenedores="cambiarAContenedores"
        @abrir-modal="abrirModal"
      />

      <DespachosModulo
        v-if="tienePermiso('mod_despachos') && modulosVisitados.has('despachos')"
        v-show="vistaActual === 'despachos'"
        :backend-url="backendUrl"
        :permisos="permisosUsuario"
        @recargar="() => {
          cargarDatos('despachos');
          if (data.facturasCargadas) cargarFacturas();
          if (modulosVisitados.has('inventario')) inventarioRef?.recargar();
        }"
        @abrir-modal="abrirModal"
        @ir-cliente="navegarACliente"
      />

      <LegacyModulo
        v-if="tienePermiso('mod_legacy') && modulosVisitados.has('legacy')"
        v-show="vistaActual === 'legacy'"
        :backend-url="backendUrl"
        :permisos="permisosUsuario"
        @abrir-modal="abrirModal"
      />

      <UsuariosModulo
        v-if="tienePermiso('mod_usuarios') && modulosVisitados.has('usuarios')"
        v-show="vistaActual === 'usuarios'"
        :backend-url="backendUrl"
      />
    </main>

    <!-- VISOR GLOBAL DE FOTOS CON ZOOM INTERACTIVO, PANEO Y ROTACIÓN -->
    <div 
      v-if="modalAbierto" 
      class="modal-overlay viewer-overlay" 
      @click="cerrarModal"
      @mousemove="moverArrastre"
      @mouseup="detenerArrastre"
      @mouseleave="detenerArrastre"
    >
      <div class="zoom-toolbar" @click.stop>
        <button type="button" class="zoom-btn" @click="cambiarZoom(-0.25)" title="Alejar">➖</button>
        <span class="zoom-level">{{ Math.round(zoomScale * 100) }}%</span>
        <button type="button" class="zoom-btn" @click="cambiarZoom(0.25)" title="Acercar">➕</button>
        <button type="button" class="zoom-btn" @click="resetearZoom" title="Tamaño original (1:1)">🔄 1:1</button>
        <button type="button" class="zoom-btn" @click="rotarImagen" title="Rotar 90°">↻ Rotar</button>
        <button type="button" class="zoom-btn zoom-close" @click="cerrarModal" title="Cerrar (Esc)">✖ Cerrar</button>
      </div>

      <div class="viewer-stage" @click.stop @wheel.prevent="manejarRuedaZoom">
        <img 
          :src="imagenModalUrl" 
          class="viewer-image"
          :style="{
            transform: `translate(${panX}px, ${panY}px) scale(${zoomScale}) rotate(${rotacionGrados}deg)`,
            cursor: zoomScale > 1 ? (arrastrando ? 'grabbing' : 'grab') : 'zoom-in',
            transition: arrastrando ? 'none' : 'transform 0.15s ease-out'
          }"
          draggable="false"
          @mousedown.prevent="iniciarArrastre"
          @dblclick.stop="alternarZoomDobleClic"
          @touchstart="iniciarArrastreTouch"
          @touchmove.prevent="moverArrastreTouch"
          @touchend="detenerArrastre"
        />
      </div>

      <div class="viewer-hint" @click.stop>
        💡 Usa la rueda del ratón o pellizca para Zoom • Arrastra para moverte • Desliza rápido para cerrar
      </div>
    </div>

  </div>

  <!-- TOASTS GLOBALES -->
  <div class="toast-container">
    <div v-for="t in toasts" :key="t.id" :class="['toast', 'toast-' + t.tipo]">
      <span>{{ t.mensaje }}</span>
      <button class="toast-close" @click="cerrarToast(t.id)" aria-label="Cerrar">✕</button>
    </div>
  </div>
</template>

<script setup>
import FacturasModulo from './components/FacturasModulo.vue';
import InventarioModulo from './components/InventarioModulo.vue'; 
import ClientesModulo from './components/ClientesModulo.vue';
import ContenedoresModulo from './components/ContenedoresModulo.vue';
import DespachosModulo from './components/DespachosModulo.vue';
import LegacyModulo from './components/LegacyModulo.vue';
import UsuariosModulo from './components/UsuariosModulo.vue';
import { ref, computed, watch, onMounted, onUnmounted, nextTick } from 'vue'; 
import { useRoute, useRouter } from 'vue-router';
import { storeToRefs } from 'pinia';
import axios from 'axios';
import { API_URL } from './config';
import { useAuthStore } from './stores/auth';
import { useDataStore } from './stores/data';
import { useSesionActiva } from './composables/useSesionActiva';

const backendUrl = API_URL;
const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const data = useDataStore();

const {
  autenticado,
  rol: usuarioRol,
  username: usuarioNombre,
  codigoCliente: usuarioCodigoCliente,
  permisos: permisosUsuario,
  esAdmin
} = storeToRefs(auth);

const vistaActual = computed(() => route.meta?.vista || 'facturas');

const tienePermiso = (clave) => auth.tienePermiso(clave);

const loginForm = ref({ username: '', password: '' });
const errorLogin = ref('');
const cargandoLogin = ref(false);

// --- TOASTS GLOBALES ---
const toasts = ref([]);
let toastSeq = 0;
const mostrarToast = (mensaje, tipo = 'error', duracion = 5000) => {
  if (!mensaje) return;
  if (toasts.value.some(t => t.mensaje === String(mensaje) && t.tipo === tipo)) return;
  const id = ++toastSeq;
  toasts.value.push({ id, mensaje: String(mensaje), tipo });
  setTimeout(() => { toasts.value = toasts.value.filter(t => t.id !== id); }, duracion);
};
const cerrarToast = (id) => { toasts.value = toasts.value.filter(t => t.id !== id); };

// --- SESIÓN POR COOKIE HTTPONLY Y CSRF ---
const esRutaAuth = (url = '') => (
  url.includes('/api/auth/login') ||
  url.includes('/api/auth/refresh') ||
  url.includes('/api/auth/me') ||
  url.includes('/api/auth/logout')
);

axios.interceptors.request.use((config) => {
  const metodo = (config.method || 'get').toLowerCase();
  if (!['get', 'head', 'options'].includes(metodo) && auth.csrfToken) {
    config.headers = config.headers || {};
    config.headers['X-CSRF-Token'] = auth.csrfToken;
  }
  return config;
});

let promesaRefresh = null;

axios.interceptors.response.use(
  response => response,
  async error => {
    const originalRequest = error.config || {};
    const url = originalRequest.url || '';
    const esRutaArchivo = url.includes('/archivos/') || url.includes('/api/auth/visor-firmas');
    const status = error.response && error.response.status;

    if (status === 401 && auth.autenticado && !esRutaAuth(url) && !originalRequest._retry) {
      originalRequest._retry = true;
      try {
        if (!promesaRefresh) {
          promesaRefresh = auth.refrescar().finally(() => {
            promesaRefresh = null;
          });
        }
        await promesaRefresh;
        return axios(originalRequest);
      } catch (refreshErr) {
        // Solo se cierra la sesión si el servidor rechazó el refresh. Un
        // corte de red no debe botar al usuario a mitad del trabajo.
        if (refreshErr.response?.status === 401) {
          expirarSesion();
        }
        return Promise.reject(refreshErr);
      }
    }

    // Si el token CSRF se desincronizó, se renueva la sesión y se reintenta una vez.
    if (
      status === 403 &&
      auth.autenticado &&
      !originalRequest._csrfRetry &&
      String(error.response?.data?.detail || '').includes('CSRF')
    ) {
      originalRequest._csrfRetry = true;
      try {
        await auth.refrescar();
        return axios(originalRequest);
      } catch {
        // Continúa con el manejo normal del error.
      }
    }

    if (!esRutaAuth(url) && !esRutaArchivo && !originalRequest._toastMostrado) {
      if (status === 403) {
        originalRequest._toastMostrado = true;
        const detalle = error.response?.data?.detail;
        mostrarToast(typeof detalle === 'string' ? detalle : 'No tienes permiso para esta acción.', 'error');
      } else if (status >= 500) {
        originalRequest._toastMostrado = true;
        mostrarToast('Error del servidor. Intenta nuevamente.', 'error');
      } else if (!error.response) {
        originalRequest._toastMostrado = true;
        mostrarToast('Sin conexión con el servidor.', 'error');
      }
    }

    return Promise.reject(error);
  }
);

const iniciarSesion = async () => {
  cargandoLogin.value = true;
  errorLogin.value = '';
  try {
    const formData = new FormData();
    formData.append('username', loginForm.value.username.trim());
    formData.append('password', loginForm.value.password);

    const res = await axios.post(`${backendUrl}/api/auth/login`, formData);

    auth.setSession(res.data);
    loginForm.value = { username: '', password: '' };

    const redirect = typeof route.query.redirect === 'string' && route.query.redirect.startsWith('/')
      ? route.query.redirect
      : `/${auth.primeraVista}`;
    await router.push(redirect);
  } catch (err) {
    errorLogin.value = err.response?.data?.detail || 'Usuario o contraseña incorrectos.';
  } finally {
    cargandoLogin.value = false;
  }
};

const expirarSesion = () => {
  auth.limpiar();
  data.limpiar();
  modulosVisitados.value.clear();
  router.push('/login').catch(() => {});
};

const cerrarSesion = async () => {
  await auth.logout();
  data.limpiar();
  modulosVisitados.value.clear();
  router.push('/login').catch(() => {});
};

// Mantiene la sesión renovándose mientras el usuario trabaja; tras una hora
// sin actividad, la siguiente renovación devuelve 401 y se vuelve al login.
useSesionActiva({ alExpirar: expirarSesion });

// --- NAVEGACIÓN Y VISTAS ---
const modulosVisitados = ref(new Set());
const clientesRef = ref(null);
const contenedoresRef = ref(null);
const inventarioRef = ref(null);

const irA = (nombre) => {
  if (!tienePermiso(`mod_${nombre}`)) return;
  router.push({ name: nombre });
};

const cambiarAClientes = () => { 
  if (!tienePermiso('mod_clientes')) return;
  if (clientesRef.value) clientesRef.value.cerrarPerfilCliente(); 
  router.push({ name: 'clientes' });
};

const cambiarAContenedores = () => { 
  if (!tienePermiso('mod_contenedores')) return;
  if (contenedoresRef.value) contenedoresRef.value.cerrarPerfilContenedor(); 
  router.push({ name: 'contenedores' });
};

const navegarACliente = (codigo) => {
  if (!tienePermiso('mod_clientes')) return;
  router.push({ name: 'clientes', params: { codigo: String(codigo) } });
};

const navegarAContenedor = (numero) => {
  if (!tienePermiso('mod_contenedores')) return;
  router.push({ name: 'contenedores', params: { numero: String(numero) } });
};

// =====================================================
// VISOR GLOBAL DE IMÁGENES CON ZOOM, ARRASTRE Y ROTACIÓN
// =====================================================
const modalAbierto = ref(false); 
const imagenModalUrl = ref('');
const zoomScale = ref(1);
const panX = ref(0);
const panY = ref(0);
const rotacionGrados = ref(0);
const arrastrando = ref(false);
const inicioDragX = ref(0);
const inicioDragY = ref(0);

// REFS PARA GESTOS TÁCTILES
const distanciaInicialPinch = ref(0);
const zoomInicialPinch = ref(1);
const swipeStart = ref(0);
const swipeOffset = ref(0);

const getImageUrl = (path) => {
  if (!path) return null;
  if (path.startsWith('http://') || path.startsWith('https://')) return path;
  const rutaLimpia = path.replace(/^\/+/, '').replace(/^archivos\//, '');
  // La cookie HttpOnly autentica /archivos; ya no se añade ?token=.
  return `${backendUrl}/archivos/${rutaLimpia}`;
};

const resetearZoom = () => {
  zoomScale.value = 1;
  panX.value = 0;
  panY.value = 0;
  rotacionGrados.value = 0;
  arrastrando.value = false;
};

const abrirModal = (ruta) => { 
  if (!ruta) return;
  resetearZoom();
  imagenModalUrl.value = getImageUrl(ruta); 
  modalAbierto.value = true; 
};

const cerrarModal = () => { 
  modalAbierto.value = false; 
  imagenModalUrl.value = ''; 
  resetearZoom();
};

const cambiarZoom = (delta) => {
  const nuevo = Math.min(5, Math.max(0.5, Number((zoomScale.value + delta).toFixed(2))));
  zoomScale.value = nuevo;
  if (nuevo <= 1) {
    panX.value = 0;
    panY.value = 0;
  }
};

const manejarRuedaZoom = (event) => {
  const delta = event.deltaY < 0 ? 0.25 : -0.25;
  cambiarZoom(delta);
};

const alternarZoomDobleClic = () => {
  if (zoomScale.value > 1) {
    resetearZoom();
  } else {
    zoomScale.value = 2.5;
  }
};

const rotarImagen = () => {
  rotacionGrados.value = (rotacionGrados.value + 90) % 360;
};

const iniciarArrastre = (event) => {
  if (zoomScale.value <= 1) return;
  arrastrando.value = true;
  inicioDragX.value = event.clientX - panX.value;
  inicioDragY.value = event.clientY - panY.value;
};

const moverArrastre = (event) => {
  if (!arrastrando.value) return;
  panX.value = event.clientX - inicioDragX.value;
  panY.value = event.clientY - inicioDragY.value;
};

// --- LÓGICA TÁCTIL (Pinch & Swipe) ---
const iniciarArrastreTouch = (event) => {
  if (event.touches.length === 2) {
    distanciaInicialPinch.value = Math.hypot(
      event.touches[0].clientX - event.touches[1].clientX,
      event.touches[0].clientY - event.touches[1].clientY
    );
    zoomInicialPinch.value = zoomScale.value;
    arrastrando.value = false;
  } else if (event.touches.length === 1) {
    if (zoomScale.value <= 1) {
      swipeStart.value = event.touches[0].clientY;
      swipeOffset.value = 0;
      arrastrando.value = false;
    } else {
      arrastrando.value = true;
      inicioDragX.value = event.touches[0].clientX - panX.value;
      inicioDragY.value = event.touches[0].clientY - panY.value;
    }
  }
};

const moverArrastreTouch = (event) => {
  if (event.touches.length === 2) {
    const dist = Math.hypot(
      event.touches[0].clientX - event.touches[1].clientX,
      event.touches[0].clientY - event.touches[1].clientY
    );
    const scale = dist / distanciaInicialPinch.value;
    const nuevoZoom = Math.min(5, Math.max(0.5, zoomInicialPinch.value * scale));
    zoomScale.value = Number(nuevoZoom.toFixed(2));
  } else if (event.touches.length === 1) {
    if (zoomScale.value <= 1) {
      swipeOffset.value = event.touches[0].clientY - swipeStart.value;
      panY.value = swipeOffset.value;
    } else if (arrastrando.value) {
      panX.value = event.touches[0].clientX - inicioDragX.value;
      panY.value = event.touches[0].clientY - inicioDragY.value;
    }
  }
};

const detenerArrastre = () => {
  arrastrando.value = false;
  if (zoomScale.value <= 1 && Math.abs(swipeOffset.value) > 120) {
    cerrarModal();
  } else if (zoomScale.value <= 1) {
    panY.value = 0;
    panX.value = 0;
    swipeOffset.value = 0;
  }
};

const manejarTeclaEsc = (e) => {
  if (e.key === 'Escape' && modalAbierto.value) {
    cerrarModal();
  }
};

onMounted(() => window.addEventListener('keydown', manejarTeclaEsc));
onUnmounted(() => window.removeEventListener('keydown', manejarTeclaEsc));

// ESTADO GLOBAL DE DATOS (Pinia)
const cargarClientes = async () => {
  if (!tienePermiso('mod_clientes')) return;
  try {
    await data.cargarClientes();
  } catch (e) { console.error("Error cargando clientes:", e); }
};

const cargarFacturas = async () => {
  if (!tienePermiso('mod_facturas') && !tienePermiso('mod_inventario') && !tienePermiso('mod_despachos')) return;
  try {
    await data.cargarFacturas();
  } catch (e) { console.error("Error cargando facturas:", e); }
};

const cargarContenedores = async () => {
  if (!tienePermiso('mod_contenedores') && !tienePermiso('mod_inventario')) return;
  try {
    await data.cargarContenedores();
  } catch (e) { console.error("Error cargando contenedores:", e); }
};

const cargarDespachos = async () => {
  if (!tienePermiso('mod_despachos')) return;
  try {
    await data.cargarDespachos();
  } catch (e) { console.error("Error cargando despachos:", e); }
};

const cargarDatos = async (entidad = 'todas') => {
  if (!autenticado.value) return;
  if (entidad === 'clientes') await cargarClientes();
  else if (entidad === 'facturas') await cargarFacturas();
  else if (entidad === 'contenedores') await cargarContenedores();
  else if (entidad === 'despachos') await cargarDespachos();
  else if (entidad === 'inventario') {
    await data.cargarOpcionesContenedores();
    inventarioRef.value?.recargar();
  } else if (entidad === 'todas') {
    await cargarFacturas();
    await Promise.all([cargarClientes(), cargarContenedores(), cargarDespachos()]);
  }
};

watch(
  () => route.fullPath,
  async () => {
    if (!autenticado.value || route.name === 'login') return;

    const vista = vistaActual.value;
    modulosVisitados.value.add(vista);
    await nextTick();
    // Cada módulo carga su primera página al montarse; aquí solo se resuelven
    // los deep links de clientes y contenedores.

    if (vista === 'clientes' && clientesRef.value) {
      if (route.params.codigo) await clientesRef.value.irACliente(String(route.params.codigo));
      else clientesRef.value.cerrarPerfilCliente();
    }

    if (vista === 'contenedores' && contenedoresRef.value) {
      if (route.params.numero) await contenedoresRef.value.irAContenedor(String(route.params.numero));
      else contenedoresRef.value.cerrarPerfilContenedor();
    }
  },
  { immediate: true }
);
</script>

<style>
/* Layout y estilos propios de App.vue (el resto vive en assets/styles/global.css) */
.app-container { width: 100%; max-width: 1400px; margin: 0 auto; padding: 20px; padding-bottom: 100px; }

/* ESTILOS DE PANTALLA DE LOGIN */
.login-wrapper { min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 20px; background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%); }
.login-card { background: white; width: 100%; max-width: 400px; padding: 35px 30px; border-radius: 14px; box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.3); }
.login-header { text-align: center; margin-bottom: 25px; }
.login-header h1 { margin: 0; font-size: 1.6rem; color: #0f172a; }
.login-header p { margin: 6px 0 0 0; color: #64748b; font-size: 0.95rem; }
.login-form { display: flex; flex-direction: column; gap: 18px; }

/* ENCABEZADOS Y NAVEGACIÓN */
.main-header { display: flex; align-items: center; justify-content: space-between; gap: 25px; background-color: #0f172a; color: white; padding: 20px 25px; border-radius: 12px; margin-bottom: 20px; flex-wrap: wrap; }
.header-titles h1 { margin: 0; font-size: clamp(1.2rem, 3vw, 1.5rem); }
.header-titles p { margin: 5px 0 0 0; color: #94a3b8; font-size: 0.9rem; }

.top-nav { display: flex; gap: 10px; margin-bottom: 25px; flex-wrap: wrap; }
.top-nav button { flex: 1 1 auto; min-width: 120px; padding: 12px 15px; background-color: #e2e8f0; color: #475569; border: none; border-radius: 8px; font-size: 15px; font-weight: bold; cursor: pointer; transition: all 0.2s; }
.top-nav button:hover { background-color: #cbd5e1; }
.top-nav button.active { background-color: #2563eb; color: white; box-shadow: 0 4px 6px -1px rgba(37, 99, 235, 0.4); }

/* VISOR INTERACTIVO DE IMÁGENES CON ZOOM (SIEMPRE AL FRENTE z-index: 3000) */
.viewer-overlay {
  z-index: 3000 !important;
  flex-direction: column;
  justify-content: space-between;
  padding: 15px;
  user-select: none;
}
.zoom-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  background: rgba(15, 23, 42, 0.92);
  border: 1px solid #334155;
  padding: 8px 14px;
  border-radius: 30px;
  box-shadow: 0 10px 25px rgba(0, 0, 0, 0.5);
  z-index: 3010;
  flex-wrap: wrap;
  justify-content: center;
}
.zoom-btn {
  background: #1e293b;
  color: #f8fafc;
  border: 1px solid #475569;
  padding: 6px 12px;
  border-radius: 20px;
  font-size: 13px;
  font-weight: bold;
  cursor: pointer;
  transition: all 0.15s;
}
.zoom-btn:hover {
  background: #0ea5e9;
  border-color: #38bdf8;
  color: white;
}
.zoom-close {
  background: #ef4444;
  border-color: #f87171;
}
.zoom-close:hover {
  background: #dc2626;
}
.zoom-level {
  color: #38bdf8;
  font-weight: bold;
  font-size: 14px;
  min-width: 52px;
  text-align: center;
}
.viewer-stage {
  flex: 1;
  width: 100%;
  display: flex;
  justify-content: center;
  align-items: center;
  overflow: hidden;
  position: relative;
}
.viewer-image {
  max-width: 90vw;
  max-height: 78vh;
  object-fit: contain;
  border-radius: 6px;
  box-shadow: 0 15px 35px rgba(0, 0, 0, 0.6);
  transform-origin: center center;
}
.viewer-hint {
  color: #cbd5e1;
  background: rgba(15, 23, 42, 0.75);
  padding: 6px 16px;
  border-radius: 20px;
  font-size: 12px;
  text-align: center;
  z-index: 3010;
}

/* RESPONSIVE DEL LAYOUT Y DEL VISOR */
@media (max-width: 768px) {
  .main-header { flex-direction: column; text-align: center; gap: 10px; padding: 15px; }
  .header-titles h1 { font-size: 1.3rem; }

  .top-nav {
    position: fixed;
    bottom: 0;
    left: 0;
    width: 100%;
    background: white;
    margin: 0;
    padding: 10px 5px;
    box-shadow: 0 -4px 10px rgba(0,0,0,0.1);
    z-index: 1000;
    display: flex;
    justify-content: space-around;
    gap: 4px;
    border-top: 1px solid #e2e8f0;
  }
  .top-nav button {
    flex: 1;
    padding: 10px 2px;
    font-size: 11px;
    border-radius: 8px;
    min-width: 0;
  }
  .app-container {
    padding-bottom: 90px !important;
  }

  /* Botonera del Visor de Fotos Ergonómica abajo */
  .zoom-toolbar {
    position: fixed;
    bottom: 25px;
    top: auto;
    left: 50%;
    transform: translateX(-50%);
    width: 90%;
    justify-content: space-between;
    padding: 10px 15px;
    border-radius: 12px;
  }
  .zoom-btn { padding: 12px 15px; font-size: 16px; }
  .zoom-level { font-size: 16px; }
}

@media (max-width: 500px) {
  .app-container { padding: 10px; }
}

/* TOASTS GLOBALES */
.toast-container { position: fixed; right: 20px; bottom: 20px; display: flex; flex-direction: column; gap: 10px; z-index: 9999; max-width: 380px; }
.toast { display: flex; align-items: flex-start; gap: 10px; padding: 12px 14px; border-radius: 8px; color: #fff; font-size: 14px; box-shadow: 0 10px 25px rgba(0,0,0,0.2); animation: toast-in 0.2s ease-out; }
.toast-error { background: #dc2626; }
.toast-success { background: #059669; }
.toast-info { background: #0284c7; }
.toast-close { background: none; border: none; color: inherit; cursor: pointer; font-weight: bold; margin-left: auto; padding: 0 0 0 8px; }
@keyframes toast-in { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: translateY(0); } }
@media (max-width: 500px) { .toast-container { left: 10px; right: 10px; bottom: 10px; max-width: none; } }
</style>