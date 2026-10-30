import { createRouter, createWebHistory } from 'vue-router';
import { pinia } from '../stores';
import { useAuthStore } from '../stores/auth';

const EmptyView = { name: 'EmptyView', render: () => null };

const routes = [
  { path: '/', redirect: '/facturas' },
  { path: '/login', name: 'login', component: EmptyView },
  { path: '/facturas', name: 'facturas', component: EmptyView, meta: { vista: 'facturas', permiso: 'mod_facturas' } },
  { path: '/inventario', name: 'inventario', component: EmptyView, meta: { vista: 'inventario', permiso: 'mod_inventario' } },
  { path: '/clientes/:codigo?', name: 'clientes', component: EmptyView, meta: { vista: 'clientes', permiso: 'mod_clientes' } },
  { path: '/contenedores/:numero?', name: 'contenedores', component: EmptyView, meta: { vista: 'contenedores', permiso: 'mod_contenedores' } },
  { path: '/despachos', name: 'despachos', component: EmptyView, meta: { vista: 'despachos', permiso: 'mod_despachos' } },
  { path: '/legacy', name: 'legacy', component: EmptyView, meta: { vista: 'legacy', permiso: 'mod_legacy' } },
  { path: '/usuarios', name: 'usuarios', component: EmptyView, meta: { vista: 'usuarios', permiso: 'mod_usuarios' } },
  { path: '/:pathMatch(.*)*', redirect: '/facturas' }
];

const router = createRouter({
  history: createWebHistory(),
  routes
});

router.beforeEach((to) => {
  const auth = useAuthStore(pinia);

  if (!auth.autenticado) {
    return to.name === 'login' ? true : { name: 'login', query: { redirect: to.fullPath } };
  }

  if (to.name === 'login') {
    return { name: auth.primeraVista };
  }

  if (to.meta.permiso && !auth.tienePermiso(to.meta.permiso)) {
    const destino = auth.primeraVista;
    return destino === to.name ? true : { name: destino };
  }

  return true;
});

export default router;
