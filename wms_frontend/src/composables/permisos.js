export const crearPermisosDefault = () => ({
  mod_facturas: true,
  mod_faltantes: false,
  mod_inventario: false,
  mod_clientes: false,
  mod_contenedores: false,
  mod_despachos: false,
  mod_legacy: false,
  mod_usuarios: false,
  ver_foto_factura: true,
  ver_foto_item: true,
  ver_firmas: false,
  crear: false,
  editar: false,
  eliminar: false,
});

export const NOMBRES_PERMISOS = {
  mod_facturas: '🧾 Facturas',
  mod_faltantes: '⚠️ Faltantes',
  mod_inventario: '📦 Recepción / Conteo',
  mod_clientes: '👥 Clientes',
  mod_contenedores: '🚢 Contenedores',
  mod_despachos: '🚚 Salidas',
  mod_legacy: '🏛️ Legacy',
  mod_usuarios: '🔐 Usuarios',
  ver_foto_factura: '📷 Foto Fact.',
  ver_foto_item: '🖼️ Foto Caja',
  ver_firmas: '✍️ Firmas',
  crear: '➕ Crear',
  editar: '✏️ Editar',
  eliminar: '🗑️ Eliminar',
};

export const obtenerEtiquetasPermisos = (permisosObj) => {
  if (!permisosObj) return [];
  return Object.keys(NOMBRES_PERMISOS)
    .filter((clave) => permisosObj[clave])
    .map((clave) => NOMBRES_PERMISOS[clave]);
};

export const permisosPlantilla = (tipo) => {
  if (tipo === 'almacen') {
    return {
      ...crearPermisosDefault(),
      mod_facturas: true,
      mod_faltantes: true,
      mod_inventario: true,
      mod_contenedores: true,
      mod_despachos: true,
      ver_foto_factura: true,
      ver_foto_item: true,
      ver_firmas: true,
      crear: true,
      editar: true,
    };
  }
  return {
    ...crearPermisosDefault(),
    mod_facturas: true,
    ver_foto_factura: true,
    ver_foto_item: true,
  };
};

export const permisosParaRol = (rol) => {
  if (rol === 'cliente') {
    return {
      ...crearPermisosDefault(),
      mod_facturas: true,
      ver_foto_factura: true,
      ver_foto_item: true,
      ver_firmas: false,
    };
  }
  return crearPermisosDefault();
};
