import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { useUiStore } from '../stores/ui'
import AppShell from '../layouts/AppShell.vue'

const LoginView = () => import('../views/LoginView.vue')
const FacturasView = () => import('../views/FacturasView.vue')
const FaltantesView = () => import('../views/FaltantesView.vue')
const ClientesView = () => import('../views/ClientesView.vue')
const ContenedoresView = () => import('../views/ContenedoresView.vue')
const DespachosView = () => import('../views/DespachosView.vue')
const LegacyView = () => import('../views/LegacyView.vue')
const UsuariosView = () => import('../views/UsuariosView.vue')
const RespaldosView = () => import('../views/RespaldosView.vue')
const SinAccesoView = () => import('../views/SinAccesoView.vue')

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: LoginView,
      meta: { guestOnly: true, title: 'Iniciar sesión' },
    },
    {
      path: '/',
      component: AppShell,
      meta: { requiresAuth: true },
      children: [
        {
          path: '',
          name: 'home',
          redirect: () => {
            const auth = useAuthStore()
            return auth.rutaInicial
          },
        },
        {
          path: 'sin-acceso',
          name: 'sin-acceso',
          component: SinAccesoView,
          meta: { requiresAuth: true, title: 'Sin módulos asignados' },
        },
        {
          path: 'facturas',
          name: 'facturas',
          component: FacturasView,
          meta: { requiresAuth: true, permiso: 'mod_facturas', title: 'Facturas' },
        },
        {
          path: 'faltantes',
          name: 'faltantes',
          component: FaltantesView,
          meta: {
            requiresAuth: true,
            permiso: 'mod_faltantes',
            title: 'Faltantes',
          },
        },
        {
          path: 'inventario',
          name: 'inventario',
          redirect: '/contenedores',
        },
        {
          path: 'clientes/:codigo?',
          name: 'clientes',
          component: ClientesView,
          meta: { requiresAuth: true, permiso: 'mod_clientes', title: 'Clientes' },
        },
        {
          path: 'contenedores/:numero?',
          name: 'contenedores',
          component: ContenedoresView,
          meta: {
            requiresAuth: true,
            permisos: ['mod_contenedores', 'mod_inventario'],
            title: 'Contenedores',
          },
        },
        {
          path: 'despachos',
          name: 'despachos',
          component: DespachosView,
          meta: { requiresAuth: true, permiso: 'mod_despachos', title: 'Despachos' },
        },
        {
          path: 'legacy',
          name: 'legacy',
          component: LegacyView,
          meta: { requiresAuth: true, permiso: 'mod_legacy', title: 'Histórico Legacy' },
        },
        {
          path: 'usuarios',
          name: 'usuarios',
          component: UsuariosView,
          meta: { requiresAuth: true, permiso: 'mod_usuarios', title: 'Usuarios' },
        },
        {
          path: 'respaldos',
          name: 'respaldos',
          component: RespaldosView,
          meta: { requiresAuth: true, requiresAdmin: true, title: 'Respaldos' },
        },
      ],
    },
    {
      path: '/:pathMatch(.*)*',
      redirect: '/',
    },
  ],
  scrollBehavior() {
    return { top: 0 }
  },
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (!auth.listo) {
    await auth.bootstrap()
  }

  if (to.meta.guestOnly) {
    if (auth.autenticado) {
      return auth.rutaInicial
    }
    return true
  }

  if (to.meta.requiresAuth && !auth.autenticado) {
    return {
      name: 'login',
      query: to.fullPath && to.fullPath !== '/' ? { redirect: to.fullPath } : undefined,
    }
  }

  if (to.name === 'sin-acceso') {
    return auth.primeraVista ? auth.rutaInicial : true
  }

  if (to.meta.requiresAdmin && !auth.esAdmin) {
    return auth.rutaInicial
  }

  const permitido = to.meta.permisos
    ? to.meta.permisos.some((p) => auth.tienePermiso(p))
    : to.meta.permiso
      ? auth.tienePermiso(to.meta.permiso)
      : true

  if (!permitido) {
    return auth.rutaInicial
  }

  return true
})

router.afterEach((to) => {
  const ui = useUiStore()
  ui.cerrarDrawerMas()
  if (to.meta?.title) {
    document.title = `${to.meta.title} · Dafang WMS`
  } else {
    document.title = 'Dafang WMS'
  }
})

export default router
