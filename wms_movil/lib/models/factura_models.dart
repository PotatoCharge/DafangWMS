class UserSession {
  final String username;
  final String rol;
  final String? codigoClienteAsignado;
  final String accessToken;
  final String csrfToken;
  final Map<String, bool> permisos;

  const UserSession({
    required this.username,
    required this.rol,
    this.codigoClienteAsignado,
    required this.accessToken,
    required this.csrfToken,
    required this.permisos,
  });

  bool get esAdmin => rol == 'admin';

  bool tienePermiso(String clave) {
    if (esAdmin) return true;
    return permisos[clave] == true;
  }

  factory UserSession.fromJson(
    Map<String, dynamic> json, {
    String? fallbackAccessToken,
    String? fallbackCsrfToken,
  }) {
    final rawPermisos = json['permisos'];
    final Map<String, bool> permisosParsed = {
      'mod_facturas': true,
      'mod_inventario': false,
      'mod_clientes': false,
      'mod_contenedores': false,
      'mod_despachos': false,
      'mod_usuarios': false,
      'ver_foto_factura': true,
      'ver_foto_item': true,
      'ver_firmas': false,
      'crear': false,
      'editar': false,
      'eliminar': false,
    };
    if (rawPermisos is Map) {
      rawPermisos.forEach((key, value) {
        permisosParsed[key.toString()] = value == true;
      });
    }
    if (json['puede_ver_firmas'] == true) {
      permisosParsed['ver_firmas'] = true;
    }

    return UserSession(
      username: (json['username'] ?? '').toString(),
      rol: (json['rol'] ?? '').toString(),
      codigoClienteAsignado: json['codigo_cliente_asignado']?.toString(),
      accessToken:
          (json['access_token'] ?? fallbackAccessToken ?? '').toString(),
      csrfToken: (json['csrf_token'] ?? fallbackCsrfToken ?? '').toString(),
      permisos: permisosParsed,
    );
  }
}

class ItemFacturaModel {
  final int id;
  final int cantidad;
  final int cantidadRecibida;
  final String descripcionTraducida;
  final String descripcionOriginal;
  final String medidasCaja;
  final double cbmCaja;
  final double pesoUnitario;
  final double pesoTotal;
  final String? fotoArticuloUrl;

  const ItemFacturaModel({
    required this.id,
    required this.cantidad,
    required this.cantidadRecibida,
    required this.descripcionTraducida,
    required this.descripcionOriginal,
    required this.medidasCaja,
    required this.cbmCaja,
    required this.pesoUnitario,
    required this.pesoTotal,
    this.fotoArticuloUrl,
  });

  factory ItemFacturaModel.fromJson(Map<String, dynamic> json) {
    return ItemFacturaModel(
      id: _toInt(json['id']),
      cantidad: _toInt(json['cantidad']),
      cantidadRecibida: _toInt(json['cantidad_recibida']),
      descripcionTraducida: (json['descripcion_traducida'] ?? '').toString(),
      descripcionOriginal: (json['descripcion_original'] ?? '').toString(),
      medidasCaja: (json['medidas_caja'] ?? '').toString(),
      cbmCaja: _toDouble(json['cbm_caja']),
      pesoUnitario: _toDouble(json['peso_unitario']),
      pesoTotal: _toDouble(json['peso_total']),
      fotoArticuloUrl: _cleanNullableString(json['foto_articulo_url']),
    );
  }
}

class FacturaModel {
  final int id;
  final String numeroFactura;
  final String estadoLlegada;
  final String estadoPago;
  final String codigoCliente;
  final String cliente;
  final String contenedor;
  final int cantidadEsperada;
  final int cantidadRecibida;
  final int cantidadDespachada;
  final double montoMercancia;
  final double cbmTotal;
  final String? fotoFacturaUrl;
  final String? fotoGuiaFirmadaUrl;
  final List<String> firmas;
  final String? notasFaltante;
  final List<ItemFacturaModel> items;

  const FacturaModel({
    required this.id,
    required this.numeroFactura,
    required this.estadoLlegada,
    required this.estadoPago,
    required this.codigoCliente,
    required this.cliente,
    required this.contenedor,
    required this.cantidadEsperada,
    required this.cantidadRecibida,
    required this.cantidadDespachada,
    required this.montoMercancia,
    required this.cbmTotal,
    this.fotoFacturaUrl,
    this.fotoGuiaFirmadaUrl,
    required this.firmas,
    this.notasFaltante,
    required this.items,
  });

  /// Calcula el peso total de la factura sumando peso_total de sus ítems (igual a TarjetaFactura.vue)
  double get pesoTotalFactura {
    if (items.isEmpty) return 0;
    final suma = items.fold<double>(0.0, (acc, it) => acc + it.pesoTotal);
    return (suma * 100).roundToDouble() / 100;
  }

  int get cajasSobrantes =>
      cantidadRecibida > cantidadEsperada ? cantidadRecibida - cantidadEsperada : 0;

  bool get tieneNota =>
      notasFaltante != null && notasFaltante!.trim().isNotEmpty;

  FacturaModel copyWith({
    String? notasFaltante,
  }) {
    return FacturaModel(
      id: id,
      numeroFactura: numeroFactura,
      estadoLlegada: estadoLlegada,
      estadoPago: estadoPago,
      codigoCliente: codigoCliente,
      cliente: cliente,
      contenedor: contenedor,
      cantidadEsperada: cantidadEsperada,
      cantidadRecibida: cantidadRecibida,
      cantidadDespachada: cantidadDespachada,
      montoMercancia: montoMercancia,
      cbmTotal: cbmTotal,
      fotoFacturaUrl: fotoFacturaUrl,
      fotoGuiaFirmadaUrl: fotoGuiaFirmadaUrl,
      firmas: firmas,
      notasFaltante: notasFaltante ?? this.notasFaltante,
      items: items,
    );
  }

  factory FacturaModel.fromJson(Map<String, dynamic> json) {
    final rawFirmas = json['firmas'];
    final List<String> listaFirmas = [];
    if (rawFirmas is List) {
      for (final f in rawFirmas) {
        final s = _cleanNullableString(f);
        if (s != null) listaFirmas.add(s);
      }
    }

    final rawItems = json['items'];
    final List<ItemFacturaModel> listaItems = [];
    if (rawItems is List) {
      for (final item in rawItems) {
        if (item is Map<String, dynamic>) {
          listaItems.add(ItemFacturaModel.fromJson(item));
        } else if (item is Map) {
          listaItems.add(
            ItemFacturaModel.fromJson(Map<String, dynamic>.from(item)),
          );
        }
      }
    }

    return FacturaModel(
      id: _toInt(json['id']),
      numeroFactura: (json['numero_factura'] ?? '').toString(),
      estadoLlegada: (json['estado_llegada'] ?? 'En Tránsito').toString(),
      estadoPago: (json['estado_pago'] ?? 'Pendiente').toString(),
      codigoCliente: (json['codigo_cliente'] ?? 'N/A').toString(),
      cliente: (json['cliente'] ?? 'Desconocido').toString(),
      contenedor: (json['contenedor'] ?? 'S/N').toString(),
      cantidadEsperada: _toInt(json['cantidad_esperada']),
      cantidadRecibida: _toInt(json['cantidad_recibida']),
      cantidadDespachada: _toInt(json['cantidad_despachada']),
      montoMercancia: _toDouble(json['monto_mercancia']),
      cbmTotal: _toDouble(json['cbm_total']),
      fotoFacturaUrl: _cleanNullableString(json['foto_factura_url']),
      fotoGuiaFirmadaUrl: _cleanNullableString(json['foto_guia_firmada_url']),
      firmas: listaFirmas,
      notasFaltante: _cleanNullableString(json['notas_faltante']),
      items: listaItems,
    );
  }
}

class PaginatedFacturas {
  final List<FacturaModel> items;
  final int total;
  final int skip;
  final int limit;

  const PaginatedFacturas({
    required this.items,
    required this.total,
    required this.skip,
    required this.limit,
  });

  /// Replica respuestaPaginada(data, limite) de stores/data.js
  factory PaginatedFacturas.fromDynamic(dynamic data, int defaultLimit) {
    if (data is List) {
      final parsed = data
          .whereType<Map>()
          .map((e) => FacturaModel.fromJson(Map<String, dynamic>.from(e)))
          .toList();
      return PaginatedFacturas(
        items: parsed,
        total: parsed.length,
        skip: 0,
        limit: parsed.isNotEmpty ? parsed.length : defaultLimit,
      );
    }
    if (data is Map) {
      final rawItems = data['items'];
      final List<FacturaModel> parsed = [];
      if (rawItems is List) {
        for (final e in rawItems) {
          if (e is Map) {
            parsed.add(FacturaModel.fromJson(Map<String, dynamic>.from(e)));
          }
        }
      }
      final limitVal = _toInt(data['limit']);
      return PaginatedFacturas(
        items: parsed,
        total: _toInt(data['total']),
        skip: _toInt(data['skip']),
        limit: limitVal > 0 ? limitVal : defaultLimit,
      );
    }
    return PaginatedFacturas(
      items: const [],
      total: 0,
      skip: 0,
      limit: defaultLimit,
    );
  }
}

class FotoHuerfanaModel {
  final int id;
  final String rutaFoto;
  final String? numeroOcr;
  final int? filaExcel;

  const FotoHuerfanaModel({
    required this.id,
    required this.rutaFoto,
    this.numeroOcr,
    this.filaExcel,
  });

  factory FotoHuerfanaModel.fromJson(Map<String, dynamic> json) {
    return FotoHuerfanaModel(
      id: _toInt(json['id']),
      rutaFoto: (json['ruta_foto'] ?? '').toString(),
      numeroOcr: _cleanNullableString(json['numero_ocr']),
      filaExcel: json['fila_excel'] != null ? _toInt(json['fila_excel']) : null,
    );
  }
}

class ClienteSimpleModel {
  final String codigo;
  final String nombre;
  final String telefono;

  const ClienteSimpleModel({
    required this.codigo,
    required this.nombre,
    required this.telefono,
  });

  factory ClienteSimpleModel.fromJson(Map<String, dynamic> json) {
    return ClienteSimpleModel(
      codigo: (json['codigo'] ?? json['codigo_cliente'] ?? '').toString(),
      nombre: (json['nombre'] ?? '').toString(),
      telefono: (json['telefono'] ?? '').toString(),
    );
  }
}

int _toInt(dynamic value) {
  if (value == null) return 0;
  if (value is int) return value;
  if (value is num) return value.toInt();
  return int.tryParse(value.toString()) ??
      double.tryParse(value.toString())?.toInt() ??
      0;
}

double _toDouble(dynamic value) {
  if (value == null) return 0.0;
  if (value is double) return value;
  if (value is num) return value.toDouble();
  return double.tryParse(value.toString()) ?? 0.0;
}

String? _cleanNullableString(dynamic value) {
  if (value == null) return null;
  final str = value.toString().trim();
  return str.isEmpty ? null : str;
}
