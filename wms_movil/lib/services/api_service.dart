import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import '../config.dart';
import '../models/factura_models.dart';

class ApiException implements Exception {
  final int? statusCode;
  final String message;

  const ApiException(this.message, {this.statusCode});

  @override
  String toString() => message;
}

class ApiService {
  String _backendUrl;
  UserSession? _session;
  final Map<String, String> _cookies = {};
  Future<void>? _refreshPromise;
  void Function()? onSessionExpired;

  /// Cliente HTTP persistente (reutiliza conexiones TCP/TLS Keep-Alive y descomprime gzip)
  late final HttpClient _httpClient;

  ApiService({String backendUrl = AppConfig.defaultBackendUrl})
      : _backendUrl = _normalizeUrl(backendUrl) {
    _httpClient = HttpClient()
      ..connectionTimeout = const Duration(seconds: 15)
      ..idleTimeout = const Duration(seconds: 60)
      ..maxConnectionsPerHost = 6
      ..autoUncompress = true;
  }

  String get backendUrl => _backendUrl;

  set backendUrl(String value) {
    _backendUrl = _normalizeUrl(value);
  }

  UserSession? get session => _session;
  bool get autenticado => _session != null;

  static String _normalizeUrl(String url) {
    final trimmed = url.trim().replaceAll(RegExp(r'/+$'), '');
    return trimmed.isEmpty ? AppConfig.defaultBackendUrl : trimmed;
  }

  /// Resuelve la URL de una imagen protegida en /archivos/...
  String getImageUrl(String? path) {
    if (path == null || path.trim().isEmpty) return '';
    final clean = path.trim();
    if (clean.startsWith('http://') || clean.startsWith('https://')) {
      return clean;
    }
    final rutaLimpia = clean
        .replaceFirst(RegExp(r'^/+'), '')
        .replaceFirst(RegExp(r'^archivos/'), '');
    return '$_backendUrl/archivos/$rutaLimpia';
  }

  /// Headers de autenticación para Image.network en Flutter
  Map<String, String> get imageHeaders {
    final headers = <String, String>{};
    if (_session != null && _session!.accessToken.isNotEmpty) {
      headers['Authorization'] = 'Bearer ${_session!.accessToken}';
    }
    if (_cookies.isNotEmpty) {
      headers['Cookie'] =
          _cookies.entries.map((e) => '${e.key}=${e.value}').join('; ');
    }
    return headers;
  }

  void limpiarSesionLocal() {
    _session = null;
    _cookies.clear();
  }

  // =========================================================
  // AUTENTICACIÓN Y SESIÓN
  // =========================================================

  Future<UserSession> login({
    required String username,
    required String password,
  }) async {
    final uri = Uri.parse('$_backendUrl/api/auth/login');
    try {
      final request = await _httpClient.postUrl(uri);
      final body =
          'username=${Uri.encodeQueryComponent(username.trim())}&password=${Uri.encodeQueryComponent(password)}';
      final bodyBytes = utf8.encode(body);
      request.headers.set(
        HttpHeaders.contentTypeHeader,
        'application/x-www-form-urlencoded; charset=utf-8',
      );
      request.headers.set(HttpHeaders.acceptHeader, 'application/json');
      request.contentLength = bodyBytes.length;
      request.add(bodyBytes);

      final response =
          await request.close().timeout(const Duration(seconds: 20));
      _guardarCookies(response.cookies);
      final responseBody = await response.transform(utf8.decoder).join();

      if (response.statusCode >= 200 && response.statusCode < 300) {
        final decoded = jsonDecode(responseBody) as Map<String, dynamic>;
        _session = UserSession.fromJson(decoded);
        return _session!;
      } else {
        final detail = _extraerDetalleError(
          responseBody,
          'Usuario o contraseña incorrectos.',
        );
        throw ApiException(detail, statusCode: response.statusCode);
      }
    } on SocketException {
      throw const ApiException(
        'Sin conexión con el servidor. Verifica la URL del servidor o tu red.',
      );
    } on TimeoutException {
      throw const ApiException(
        'Tiempo de espera agotado al conectar con el servidor.',
      );
    }
  }

  Future<void> logout() async {
    try {
      await _requestJson('POST', '/api/auth/logout', isAuthRoute: true);
    } catch (_) {
      // Aunque falle la red, se limpia la sesión local
    } finally {
      limpiarSesionLocal();
    }
  }

  Future<void> refrescarToken() async {
    final uri = Uri.parse('$_backendUrl/api/auth/refresh');
    final request = await _httpClient.postUrl(uri);
    _aplicarHeaders(request, isAuthRoute: true);
    final response =
        await request.close().timeout(const Duration(seconds: 10));
    _guardarCookies(response.cookies);
    final responseBody = await response.transform(utf8.decoder).join();

    if (response.statusCode >= 200 && response.statusCode < 300) {
      final decoded = jsonDecode(responseBody) as Map<String, dynamic>;
      if (_session != null) {
        _session = UserSession.fromJson(
          {
            'username': _session!.username,
            'rol': _session!.rol,
            'codigo_cliente_asignado': _session!.codigoClienteAsignado,
            'access_token':
                decoded['access_token'] ?? _session!.accessToken,
            'csrf_token': decoded['csrf_token'] ?? _session!.csrfToken,
            'permisos': decoded['permisos'] ?? _session!.permisos,
          },
        );
      }
    } else {
      throw ApiException(
        'Sesión expirada.',
        statusCode: response.statusCode,
      );
    }
  }

  // =========================================================
  // ENDPOINTS DE FACTURAS
  // =========================================================

  Future<PaginatedFacturas> cargarFacturas({
    int page = 1,
    int limit = AppConfig.porPagina,
    String? q,
    String? estado,
    String? contenedor,
  }) async {
    final skip = (page - 1) * limit;
    final queryParams = <String, String>{
      'skip': skip.toString(),
      'limit': limit.toString(),
    };
    if (q != null && q.trim().isNotEmpty) {
      queryParams['q'] = q.trim();
    }
    if (estado != null && estado.trim().isNotEmpty) {
      queryParams['estado'] = estado.trim();
    }
    if (contenedor != null && contenedor.trim().isNotEmpty) {
      queryParams['contenedor'] = contenedor.trim();
    }

    final data = await _requestJson(
      'GET',
      '/api/inventario/facturas',
      queryParameters: queryParams,
    );
    return PaginatedFacturas.fromDynamic(data, limit);
  }

  Future<List<String>> cargarOpcionesFacturas() async {
    final data = await _requestJson('GET', '/api/inventario/facturas/opciones');
    if (data is Map && data['contenedores'] is List) {
      return (data['contenedores'] as List)
          .map((e) => e.toString())
          .where((c) => c.isNotEmpty && c != 'S/N')
          .toList();
    }
    return [];
  }

  Future<FacturaModel> obtenerFactura(int id) async {
    final data = await _requestJson('GET', '/api/inventario/factura/$id');
    return FacturaModel.fromJson(Map<String, dynamic>.from(data as Map));
  }

  Future<void> actualizarNotaFactura(int facturaId, String nota) async {
    await _requestJson(
      'PUT',
      '/api/inventario/factura/$facturaId/nota',
      jsonBody: {'nota': nota},
    );
  }

  Future<void> actualizarFactura({
    required int facturaId,
    required String numeroFactura,
    required String contenedorNumero,
    required String codigoCliente,
    required double montoMercancia,
    required double cbmTotal,
    required int cantidadEsperada,
    required int cantidadRecibida,
    required String estadoLlegada,
    required String notasFaltante,
  }) async {
    await _requestMultipart(
      method: 'PUT',
      path: '/api/inventario/factura/$facturaId',
      fields: {
        'numero_factura': numeroFactura,
        'contenedor_numero': contenedorNumero,
        'codigo_cliente': codigoCliente,
        'monto_mercancia': montoMercancia.toString(),
        'cbm_total': cbmTotal.toString(),
        'cantidad_esperada': cantidadEsperada.toString(),
        'cantidad_recibida': cantidadRecibida.toString(),
        'estado_llegada': estadoLlegada,
        'notas_faltante': notasFaltante.trim(),
      },
    );
  }

  Future<void> eliminarFactura(int facturaId) async {
    await _requestJson('DELETE', '/api/inventario/factura/$facturaId');
  }

  Future<void> eliminarFotoFactura(int facturaId) async {
    await _requestJson('DELETE', '/api/inventario/factura/$facturaId/foto');
  }

  Future<void> actualizarItem({
    required int itemId,
    required String descripcion,
    required int cantidad,
    required String medidas,
    required double cbm,
    required double pesoUnitario,
    required double pesoTotal,
  }) async {
    await _requestMultipart(
      method: 'PUT',
      path: '/api/inventario/item/$itemId',
      fields: {
        'descripcion': descripcion,
        'cantidad': cantidad.toString(),
        'medidas': medidas,
        'cbm': cbm.toString(),
        'peso_unitario': pesoUnitario.toString(),
        'peso_total': pesoTotal.toString(),
      },
    );
  }

  Future<void> eliminarItem(int itemId) async {
    await _requestJson('DELETE', '/api/inventario/item/$itemId');
  }

  Future<void> eliminarFotoItem(int itemId) async {
    await _requestJson('DELETE', '/api/inventario/item/$itemId/foto');
  }

  Future<void> crearFacturaManual({
    required String contenedor,
    required String codigoCliente,
    required String nombreCliente,
    required String telefonoCliente,
    required String numeroFactura,
    double? montoMercancia,
    double? cbmTotal,
    required List<Map<String, dynamic>> items,
  }) async {
    final datos = {
      'contenedor': contenedor,
      'cliente': {
        'codigo': codigoCliente,
        'nombre': nombreCliente,
        'telefono': telefonoCliente,
      },
      'factura': {
        'numero': numeroFactura,
        'monto': montoMercancia,
        'cbm': cbmTotal,
      },
      'items': items,
    };

    await _requestMultipart(
      method: 'POST',
      path: '/api/inventario/factura-manual/',
      fields: {
        'datos': jsonEncode(datos),
      },
    );
  }

  Future<List<ClienteSimpleModel>> buscarClientes(
    String q, {
    int limit = 5,
  }) async {
    if (q.trim().isEmpty) return [];
    final data = await _requestJson(
      'GET',
      '/api/inventario/clientes',
      queryParameters: {
        'q': q.trim(),
        'skip': '0',
        'limit': limit.toString(),
      },
    );
    List rawList = [];
    if (data is List) {
      rawList = data;
    } else if (data is Map && data['items'] is List) {
      rawList = data['items'] as List;
    }
    return rawList
        .whereType<Map>()
        .map((e) => ClienteSimpleModel.fromJson(Map<String, dynamic>.from(e)))
        .toList();
  }

  Future<List<FotoHuerfanaModel>> listarFotosHuerfanas(int facturaId) async {
    final data = await _requestJson(
      'GET',
      '/api/inventario/factura/$facturaId/fotos-huerfanas',
    );
    if (data is List) {
      return data
          .whereType<Map>()
          .map((e) => FotoHuerfanaModel.fromJson(Map<String, dynamic>.from(e)))
          .toList();
    }
    return [];
  }

  Future<void> asignarFotoHuerfana(int facturaId, int huerfanaId) async {
    await _requestJson(
      'PUT',
      '/api/inventario/factura/$facturaId/asignar-huerfana/$huerfanaId',
    );
  }

  Future<void> descartarFotoHuerfana(int huerfanaId) async {
    await _requestJson('DELETE', '/api/inventario/factura-huerfana/$huerfanaId');
  }

  // =========================================================
  // CLIENTE HTTP PERSISTENTE CON INTERCEPTOR 401 Y MULTIPART
  // =========================================================

  void _guardarCookies(List<Cookie> cookies) {
    for (final c in cookies) {
      if (c.value.isNotEmpty) {
        _cookies[c.name] = c.value;
      }
    }
  }

  void _aplicarHeaders(
    HttpClientRequest request, {
    bool isAuthRoute = false,
  }) {
    request.headers.set(HttpHeaders.acceptHeader, 'application/json');
    if (_session != null && _session!.accessToken.isNotEmpty) {
      request.headers.set(
        HttpHeaders.authorizationHeader,
        'Bearer ${_session!.accessToken}',
      );
    }
    if (_cookies.isNotEmpty) {
      request.headers.set(
        HttpHeaders.cookieHeader,
        _cookies.entries.map((e) => '${e.key}=${e.value}').join('; '),
      );
    }
    final method = request.method.toUpperCase();
    if (!['GET', 'HEAD', 'OPTIONS'].contains(method) &&
        _session != null &&
        _session!.csrfToken.isNotEmpty &&
        !isAuthRoute) {
      request.headers.set('X-CSRF-Token', _session!.csrfToken);
    }
  }

  Future<dynamic> _requestJson(
    String method,
    String path, {
    Map<String, String>? queryParameters,
    Map<String, dynamic>? jsonBody,
    bool isAuthRoute = false,
    bool isRetry = false,
  }) async {
    var uri = Uri.parse('$_backendUrl$path');
    if (queryParameters != null && queryParameters.isNotEmpty) {
      uri = uri.replace(queryParameters: queryParameters);
    }

    try {
      final request = await _httpClient.openUrl(method, uri);
      _aplicarHeaders(request, isAuthRoute: isAuthRoute);

      if (jsonBody != null) {
        final encoded = utf8.encode(jsonEncode(jsonBody));
        request.headers.set(
          HttpHeaders.contentTypeHeader,
          'application/json; charset=utf-8',
        );
        request.contentLength = encoded.length;
        request.add(encoded);
      }

      final response =
          await request.close().timeout(const Duration(seconds: 25));
      _guardarCookies(response.cookies);
      final responseBody = await response.transform(utf8.decoder).join();

      if (response.statusCode == 401 &&
          autenticado &&
          !isAuthRoute &&
          !isRetry) {
        final refreshed = await _intentarRefrescar();
        if (refreshed) {
          return await _requestJson(
            method,
            path,
            queryParameters: queryParameters,
            jsonBody: jsonBody,
            isAuthRoute: isAuthRoute,
            isRetry: true,
          );
        }
      }

      if (response.statusCode >= 200 && response.statusCode < 300) {
        if (responseBody.trim().isEmpty) return null;
        return jsonDecode(responseBody);
      }

      throw ApiException(
        _extraerDetalleError(responseBody, 'Error en la petición al servidor.'),
        statusCode: response.statusCode,
      );
    } on SocketException {
      throw const ApiException('Sin conexión con el servidor.');
    } on TimeoutException {
      throw const ApiException('Tiempo de espera agotado.');
    }
  }

  Future<dynamic> _requestMultipart({
    required String method,
    required String path,
    required Map<String, String> fields,
    bool isRetry = false,
  }) async {
    final uri = Uri.parse('$_backendUrl$path');
    final boundary =
        '----DafangWmsBoundary${DateTime.now().microsecondsSinceEpoch}';

    try {
      final request = await _httpClient.openUrl(method, uri);
      _aplicarHeaders(request);
      request.headers.set(
        HttpHeaders.contentTypeHeader,
        'multipart/form-data; boundary=$boundary',
      );

      final builder = BytesBuilder(copy: false);
      fields.forEach((key, value) {
        builder.add(utf8.encode('--$boundary\r\n'));
        builder.add(
          utf8.encode(
            'Content-Disposition: form-data; name="$key"\r\n\r\n$value\r\n',
          ),
        );
      });
      builder.add(utf8.encode('--$boundary--\r\n'));

      final bodyBytes = builder.takeBytes();
      request.contentLength = bodyBytes.length;
      request.add(bodyBytes);

      final response =
          await request.close().timeout(const Duration(seconds: 30));
      _guardarCookies(response.cookies);
      final responseBody = await response.transform(utf8.decoder).join();

      if (response.statusCode == 401 && autenticado && !isRetry) {
        final refreshed = await _intentarRefrescar();
        if (refreshed) {
          return await _requestMultipart(
            method: method,
            path: path,
            fields: fields,
            isRetry: true,
          );
        }
      }

      if (response.statusCode >= 200 && response.statusCode < 300) {
        if (responseBody.trim().isEmpty) return null;
        return jsonDecode(responseBody);
      }

      throw ApiException(
        _extraerDetalleError(responseBody, 'Error al guardar los datos.'),
        statusCode: response.statusCode,
      );
    } on SocketException {
      throw const ApiException('Sin conexión con el servidor.');
    } on TimeoutException {
      throw const ApiException('Tiempo de espera agotado.');
    }
  }

  Future<bool> _intentarRefrescar() async {
    try {
      _refreshPromise ??= refrescarToken().whenComplete(() {
        _refreshPromise = null;
      });
      await _refreshPromise;
      return true;
    } catch (_) {
      limpiarSesionLocal();
      onSessionExpired?.call();
      return false;
    }
  }

  String _extraerDetalleError(String rawBody, String fallback) {
    try {
      final decoded = jsonDecode(rawBody);
      if (decoded is Map && decoded['detail'] != null) {
        final detail = decoded['detail'];
        if (detail is String && detail.trim().isNotEmpty) {
          return detail;
        }
        return detail.toString();
      }
    } catch (_) {}
    return fallback;
  }
}
