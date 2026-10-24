import 'dart:async';
import 'dart:math' as math;
import 'package:flutter/material.dart';

import '../config.dart';
import '../models/factura_models.dart';
import '../services/api_service.dart';
import '../widgets/factura_card.dart';
import '../widgets/factura_detalle_sheet.dart';
import '../widgets/formulario_factura_manual.dart';
import '../widgets/visor_imagenes_modal.dart';

/// Pantalla principal de Facturas para Android (60/120 FPS) con resaltado en amarillo
class FacturasScreen extends StatefulWidget {
  final ApiService api;
  final VoidCallback onLogout;

  const FacturasScreen({
    super.key,
    required this.api,
    required this.onLogout,
  });

  @override
  State<FacturasScreen> createState() => _FacturasScreenState();
}

class _FacturasScreenState extends State<FacturasScreen> {
  List<FacturaModel> _listaFacturas = [];
  int _facturasTotal = 0;
  int _facturasPagina = 1;
  int _facturasPorPagina = AppConfig.porPagina;
  List<String> _facturasOpciones = [];
  bool _cargandoFacturas = false;
  int _facturasSeq = 0;

  final TextEditingController _busquedaCtrl = TextEditingController();
  final ScrollController _listScrollCtrl = ScrollController();
  String _filtroEstado = '';
  String _filtroContenedor = '';
  Timer? _debounceTimer;

  UserSession get _session => widget.api.session!;
  bool get _esAdmin => _session.esAdmin;
  bool get _puedeCrear => _esAdmin || _session.tienePermiso('crear');
  bool get _puedeEditar => _esAdmin || _session.tienePermiso('editar');
  bool get _puedeEliminar => _esAdmin || _session.tienePermiso('eliminar');

  int get _totalPaginas =>
      math.max(1, (_facturasTotal / math.max(1, _facturasPorPagina)).ceil());

  List<String> get _contenedoresDisponibles {
    if (_facturasOpciones.isNotEmpty) return _facturasOpciones;
    final setCont = <String>{};
    for (final f in _listaFacturas) {
      if (f.contenedor.isNotEmpty && f.contenedor != 'S/N') {
        setCont.add(f.contenedor);
      }
    }
    return setCont.toList()..sort();
  }

  @override
  void initState() {
    super.initState();
    _cargarOpciones();
    _recargar(page: 1);
  }

  @override
  void dispose() {
    _debounceTimer?.cancel();
    _busquedaCtrl.dispose();
    _listScrollCtrl.dispose();
    super.dispose();
  }

  Future<void> _cargarOpciones() async {
    try {
      final opciones = await widget.api.cargarOpcionesFacturas();
      if (mounted) {
        setState(() {
          _facturasOpciones = opciones;
        });
      }
    } catch (_) {}
  }

  Future<void> _recargar({int? page, bool scrollToTop = false}) async {
    final paginaObjetivo = page ?? _facturasPagina;
    final seq = ++_facturasSeq;

    setState(() {
      _cargandoFacturas = true;
    });

    try {
      final respuesta = await widget.api.cargarFacturas(
        page: paginaObjetivo,
        limit: _facturasPorPagina,
        q: _busquedaCtrl.text,
        estado: _filtroEstado,
        contenedor: _filtroContenedor,
      );

      if (!mounted || seq != _facturasSeq) return;

      if (respuesta.items.isEmpty &&
          respuesta.total > 0 &&
          paginaObjetivo > 1) {
        await _recargar(page: paginaObjetivo - 1);
        return;
      }

      setState(() {
        _listaFacturas = respuesta.items;
        _facturasTotal = respuesta.total;
        _facturasPagina = paginaObjetivo;
        _facturasPorPagina = respuesta.limit;
      });

      if (scrollToTop && _listScrollCtrl.hasClients) {
        _listScrollCtrl.jumpTo(0);
      }
    } catch (e) {
      if (!mounted || seq != _facturasSeq) return;
      setState(() {
        _listaFacturas = [];
        _facturasTotal = 0;
      });
      _mostrarToast(e.toString(), esError: true);
    } finally {
      if (mounted && seq == _facturasSeq) {
        setState(() {
          _cargandoFacturas = false;
        });
      }
    }
  }

  void _onBusquedaChanged(String value) {
    _debounceTimer?.cancel();
    _debounceTimer = Timer(const Duration(milliseconds: 250), () {
      _recargar(page: 1, scrollToTop: true);
    });
  }

  void _limpiarFiltros() {
    _debounceTimer?.cancel();
    _busquedaCtrl.clear();
    setState(() {
      _filtroEstado = '';
      _filtroContenedor = '';
    });
    _recargar(page: 1, scrollToTop: true);
  }

  void _abrirModalImagen(String ruta) {
    final fullUrl = widget.api.getImageUrl(ruta);
    if (fullUrl.isEmpty) return;
    VisorImagenesModal.mostrar(
      context,
      imageUrl: fullUrl,
      headers: widget.api.imageHeaders,
    );
  }

  void _abrirDetalleFactura(FacturaModel factura) {
    FacturaDetalleSheet.mostrar(
      context,
      factura: factura,
      searchQuery: _busquedaCtrl.text,
      api: widget.api,
      puedeEditar: _puedeEditar,
      puedeEliminar: _puedeEliminar,
      onAbrirImagen: _abrirModalImagen,
      onMostrarMensaje: _mostrarToast,
      onRecargar: () {
        _recargar(page: _facturasPagina);
        _cargarOpciones();
      },
    );
  }

  void _abrirSelectorContenedor() {
    final contenedores = _contenedoresDisponibles;
    showModalBottomSheet(
      context: context,
      backgroundColor: Colors.white,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (ctx) {
        return SafeArea(
          child: ConstrainedBox(
            constraints: BoxConstraints(
              maxHeight: MediaQuery.of(ctx).size.height * 0.65,
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const SizedBox(height: 10),
                Container(
                  width: 40,
                  height: 4,
                  decoration: BoxDecoration(
                    color: const Color(0xFFCBD5E1),
                    borderRadius: BorderRadius.circular(4),
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.fromLTRB(18, 12, 12, 8),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      const Text(
                        '🚢 Filtrar por Contenedor',
                        style: TextStyle(
                          fontSize: 16,
                          fontWeight: FontWeight.w800,
                          color: Color(0xFF0F172A),
                        ),
                      ),
                      IconButton(
                        onPressed: () => Navigator.of(ctx).pop(),
                        icon: const Icon(Icons.close),
                      ),
                    ],
                  ),
                ),
                const Divider(height: 1),
                Flexible(
                  child: ListView.builder(
                    shrinkWrap: true,
                    itemCount: contenedores.length + 1,
                    itemBuilder: (context, idx) {
                      final esTodos = idx == 0;
                      final valor = esTodos ? '' : contenedores[idx - 1];
                      final seleccionado = _filtroContenedor == valor;
                      return ListTile(
                        dense: true,
                        leading: Icon(
                          esTodos
                              ? Icons.all_inbox_rounded
                              : Icons.directions_boat_outlined,
                          color: seleccionado
                              ? const Color(0xFF0284C7)
                              : const Color(0xFF64748B),
                        ),
                        title: Text(
                          esTodos
                              ? 'Todos los Contenedores'
                              : 'Contenedor $valor',
                          style: TextStyle(
                            fontWeight: seleccionado
                                ? FontWeight.w800
                                : FontWeight.w500,
                            color: seleccionado
                                ? const Color(0xFF0284C7)
                                : const Color(0xFF0F172A),
                          ),
                        ),
                        trailing: seleccionado
                            ? const Icon(
                                Icons.check_circle_rounded,
                                color: Color(0xFF0284C7),
                              )
                            : null,
                        onTap: () {
                          Navigator.of(ctx).pop();
                          setState(() {
                            _filtroContenedor = valor;
                          });
                          _recargar(page: 1, scrollToTop: true);
                        },
                      );
                    },
                  ),
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  void _abrirFormularioManualSheet() {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      backgroundColor: Colors.white,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(22)),
      ),
      builder: (ctx) => DraggableScrollableSheet(
        initialChildSize: 0.92,
        minChildSize: 0.6,
        maxChildSize: 0.96,
        expand: false,
        builder: (context, scrollCtrl) {
          return Column(
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(18, 14, 10, 8),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    const Text(
                      '➕ Nueva Factura Manual',
                      style: TextStyle(
                        fontSize: 18,
                        fontWeight: FontWeight.w800,
                        color: Color(0xFF0F172A),
                      ),
                    ),
                    IconButton(
                      onPressed: () => Navigator.of(ctx).pop(),
                      icon: const Icon(Icons.close_rounded),
                    ),
                  ],
                ),
              ),
              const Divider(height: 1),
              Expanded(
                child: SingleChildScrollView(
                  controller: scrollCtrl,
                  padding: const EdgeInsets.all(16),
                  child: FormularioFacturaManual(
                    api: widget.api,
                    onMostrarMensaje: _mostrarToast,
                    onGuardado: () {
                      Navigator.of(ctx).pop();
                      _cargarOpciones();
                      _recargar(page: 1, scrollToTop: true);
                    },
                  ),
                ),
              ),
            ],
          );
        },
      ),
    );
  }

  void _mostrarToast(String mensaje, {bool esError = false}) {
    if (!mounted || mensaje.trim().isEmpty) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        SnackBar(
          content: Text(
            mensaje,
            style: const TextStyle(color: Colors.white, fontSize: 14),
          ),
          backgroundColor:
              esError ? const Color(0xFFDC2626) : const Color(0xFF059669),
          behavior: SnackBarBehavior.floating,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(10),
          ),
          duration: const Duration(seconds: 3),
        ),
      );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFF1F5F9),
      body: SafeArea(
        child: Column(
          children: [
            // =========================================================
            // 1. BARRA SUPERIOR COMPACTA Y BUSCADOR
            // =========================================================
            Container(
              color: const Color(0xFF0F172A),
              padding: const EdgeInsets.fromLTRB(14, 10, 14, 12),
              child: Column(
                children: [
                  Row(
                    children: [
                      const Text(
                        '🚛 DAFANG WMS',
                        style: TextStyle(
                          color: Colors.white,
                          fontSize: 17,
                          fontWeight: FontWeight.w800,
                          letterSpacing: 0.3,
                        ),
                      ),
                      const SizedBox(width: 8),
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 8,
                          vertical: 3,
                        ),
                        decoration: BoxDecoration(
                          color: _esAdmin
                              ? const Color(0xFF0284C7)
                              : const Color(0xFF334155),
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: Text(
                          '👤 ${_session.username}',
                          style: const TextStyle(
                            color: Colors.white,
                            fontSize: 11,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                      const Spacer(),
                      IconButton(
                        onPressed: widget.onLogout,
                        tooltip: 'Cerrar sesión',
                        visualDensity: VisualDensity.compact,
                        icon: const Icon(
                          Icons.logout_rounded,
                          color: Color(0xFFF87171),
                          size: 20,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  ValueListenableBuilder<TextEditingValue>(
                    valueListenable: _busquedaCtrl,
                    builder: (context, value, _) {
                      return Container(
                        height: 42,
                        decoration: BoxDecoration(
                          color: const Color(0xFF1E293B),
                          borderRadius: BorderRadius.circular(12),
                          border: Border.all(color: const Color(0xFF334155)),
                        ),
                        child: TextField(
                          controller: _busquedaCtrl,
                          onChanged: _onBusquedaChanged,
                          style: const TextStyle(
                            color: Colors.white,
                            fontSize: 14,
                          ),
                          decoration: InputDecoration(
                            isDense: true,
                            hintText:
                                'Buscar factura, cliente, código o caja...',
                            hintStyle: const TextStyle(
                              color: Color(0xFF94A3B8),
                              fontSize: 13,
                            ),
                            prefixIcon: const Icon(
                              Icons.search_rounded,
                              color: Color(0xFF38BDF8),
                              size: 20,
                            ),
                            suffixIcon: value.text.isNotEmpty
                                ? IconButton(
                                    icon: const Icon(
                                      Icons.close_rounded,
                                      color: Color(0xFF94A3B8),
                                      size: 18,
                                    ),
                                    onPressed: () {
                                      _busquedaCtrl.clear();
                                      _onBusquedaChanged('');
                                    },
                                  )
                                : null,
                            border: InputBorder.none,
                            contentPadding:
                                const EdgeInsets.symmetric(vertical: 10),
                          ),
                        ),
                      );
                    },
                  ),
                ],
              ),
            ),

            // =========================================================
            // 2. BARRA HORIZONTAL DE CHIPS DE FILTRO RÁPIDO
            // =========================================================
            Container(
              height: 46,
              decoration: const BoxDecoration(
                color: Colors.white,
                border: Border(
                  bottom: BorderSide(color: Color(0xFFE2E8F0)),
                ),
              ),
              child: ListView(
                scrollDirection: Axis.horizontal,
                padding:
                    const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
                children: [
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: GestureDetector(
                      onTap: _abrirSelectorContenedor,
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 11),
                        alignment: Alignment.center,
                        decoration: BoxDecoration(
                          color: _filtroContenedor.isNotEmpty
                              ? const Color(0xFF0F172A)
                              : const Color(0xFFF1F5F9),
                          borderRadius: BorderRadius.circular(18),
                          border: Border.all(
                            color: _filtroContenedor.isNotEmpty
                                ? const Color(0xFF0F172A)
                                : const Color(0xFFCBD5E1),
                          ),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text(
                              _filtroContenedor.isEmpty
                                  ? '🚢 Contenedor'
                                  : '🚢 $_filtroContenedor',
                              style: TextStyle(
                                fontSize: 12,
                                fontWeight: FontWeight.w700,
                                color: _filtroContenedor.isNotEmpty
                                    ? Colors.white
                                    : const Color(0xFF334155),
                              ),
                            ),
                            const SizedBox(width: 4),
                            Icon(
                              Icons.keyboard_arrow_down_rounded,
                              size: 16,
                              color: _filtroContenedor.isNotEmpty
                                  ? Colors.white
                                  : const Color(0xFF64748B),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                  _StatusChip(
                    label: 'Todos',
                    selected: _filtroEstado.isEmpty,
                    onTap: () {
                      if (_filtroEstado.isNotEmpty) {
                        setState(() => _filtroEstado = '');
                        _recargar(page: 1, scrollToTop: true);
                      }
                    },
                  ),
                  for (final est in AppConfig.estadosFactura)
                    _StatusChip(
                      label: est,
                      selected: _filtroEstado == est,
                      onTap: () {
                        setState(() {
                          _filtroEstado = _filtroEstado == est ? '' : est;
                        });
                        _recargar(page: 1, scrollToTop: true);
                      },
                    ),
                ],
              ),
            ),

            if (_cargandoFacturas && _listaFacturas.isNotEmpty)
              const LinearProgressIndicator(
                minHeight: 2.5,
                color: Color(0xFF0EA5E9),
                backgroundColor: Color(0xFFE0F2FE),
              ),

            // =========================================================
            // 3. LISTA DE TARJETAS COMPACTAS (ListView.builder)
            // =========================================================
            Expanded(
              child: RefreshIndicator(
                color: const Color(0xFF0EA5E9),
                onRefresh: () async {
                  await Future.wait([
                    _recargar(page: _facturasPagina),
                    _cargarOpciones(),
                  ]);
                },
                child: _cargandoFacturas && _listaFacturas.isEmpty
                    ? const Center(
                        child: CircularProgressIndicator(
                          color: Color(0xFF0EA5E9),
                        ),
                      )
                    : _listaFacturas.isEmpty
                        ? Center(
                            child: Padding(
                              padding: const EdgeInsets.all(24),
                              child: Column(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  const Icon(
                                    Icons.receipt_long_outlined,
                                    size: 48,
                                    color: Color(0xFF94A3B8),
                                  ),
                                  const SizedBox(height: 10),
                                  const Text(
                                    'No se encontraron facturas con estos filtros.',
                                    textAlign: TextAlign.center,
                                    style: TextStyle(
                                      color: Color(0xFF64748B),
                                      fontSize: 14,
                                    ),
                                  ),
                                  const SizedBox(height: 12),
                                  OutlinedButton.icon(
                                    onPressed: _limpiarFiltros,
                                    icon: const Icon(
                                      Icons.cleaning_services_outlined,
                                      size: 16,
                                    ),
                                    label: const Text('Limpiar filtros'),
                                  ),
                                ],
                              ),
                            ),
                          )
                        : ListView.builder(
                            controller: _listScrollCtrl,
                            physics: const AlwaysScrollableScrollPhysics(),
                            padding: const EdgeInsets.fromLTRB(12, 12, 12, 86),
                            itemCount: _listaFacturas.length,
                            addAutomaticKeepAlives: false,
                            addRepaintBoundaries: true,
                            itemBuilder: (context, index) {
                              final f = _listaFacturas[index];
                              return FacturaCard(
                                key: ValueKey('fac-${f.id}'),
                                factura: f,
                                searchQuery: _busquedaCtrl.text,
                                onTap: () => _abrirDetalleFactura(f),
                                onTapFoto: f.fotoFacturaUrl != null
                                    ? () => _abrirModalImagen(f.fotoFacturaUrl!)
                                    : null,
                                onTapFirma: f.firmas.isNotEmpty
                                    ? () => _abrirModalImagen(f.firmas.first)
                                    : (f.fotoGuiaFirmadaUrl != null
                                        ? () => _abrirModalImagen(
                                            f.fotoGuiaFirmadaUrl!)
                                        : null),
                                onTapContenedor: (cont) {
                                  if (cont.isNotEmpty && cont != 'S/N') {
                                    setState(() => _filtroContenedor = cont);
                                    _recargar(page: 1, scrollToTop: true);
                                  }
                                },
                                onTapCliente: (cod) {
                                  if (cod.isNotEmpty && cod != 'N/A') {
                                    _busquedaCtrl.text = cod;
                                    _onBusquedaChanged(cod);
                                  }
                                },
                              );
                            },
                          ),
              ),
            ),
          ],
        ),
      ),

      // =========================================================
      // 4. DOCK FLOTANTE DE PAGINACIÓN Y NUEVA FACTURA
      // =========================================================
      floatingActionButtonLocation: FloatingActionButtonLocation.centerDocked,
      floatingActionButton: _facturasTotal > 0 || _puedeCrear
          ? Padding(
              padding: const EdgeInsets.fromLTRB(14, 0, 14, 10),
              child: Row(
                children: [
                  if (_facturasTotal > 0)
                    Expanded(
                      child: Container(
                        height: 46,
                        padding: const EdgeInsets.symmetric(horizontal: 6),
                        decoration: BoxDecoration(
                          color: const Color(0xFF0F172A),
                          borderRadius: BorderRadius.circular(24),
                          boxShadow: [
                            BoxShadow(
                              color: Colors.black.withValues(alpha: 0.18),
                              blurRadius: 12,
                              offset: const Offset(0, 4),
                            ),
                          ],
                        ),
                        child: Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            IconButton(
                              onPressed:
                                  (_facturasPagina > 1 && !_cargandoFacturas)
                                      ? () => _recargar(
                                            page: _facturasPagina - 1,
                                            scrollToTop: true,
                                          )
                                      : null,
                              icon: const Icon(Icons.chevron_left_rounded),
                              color: Colors.white,
                              disabledColor: const Color(0xFF475569),
                            ),
                            Text(
                              'Pág. $_facturasPagina / $_totalPaginas  •  $_facturasTotal fact.',
                              style: const TextStyle(
                                color: Colors.white,
                                fontSize: 12,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                            IconButton(
                              onPressed: (_facturasPagina < _totalPaginas &&
                                      !_cargandoFacturas)
                                  ? () => _recargar(
                                        page: _facturasPagina + 1,
                                        scrollToTop: true,
                                      )
                                  : null,
                              icon: const Icon(Icons.chevron_right_rounded),
                              color: Colors.white,
                              disabledColor: const Color(0xFF475569),
                            ),
                          ],
                        ),
                      ),
                    ),
                  if (_puedeCrear) ...[
                    const SizedBox(width: 10),
                    FloatingActionButton.extended(
                      onPressed: _abrirFormularioManualSheet,
                      backgroundColor: const Color(0xFF0EA5E9),
                      foregroundColor: Colors.white,
                      elevation: 3,
                      icon: const Icon(Icons.add_rounded, size: 20),
                      label: const Text(
                        'Nueva',
                        style: TextStyle(
                          fontWeight: FontWeight.w800,
                          fontSize: 13,
                        ),
                      ),
                    ),
                  ],
                ],
              ),
            )
          : null,
    );
  }
}

class _StatusChip extends StatelessWidget {
  final String label;
  final bool selected;
  final VoidCallback onTap;

  const _StatusChip({
    required this.label,
    required this.selected,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(right: 6),
      child: GestureDetector(
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 12),
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: selected ? const Color(0xFF0EA5E9) : const Color(0xFFF1F5F9),
            borderRadius: BorderRadius.circular(18),
            border: Border.all(
              color:
                  selected ? const Color(0xFF0EA5E9) : const Color(0xFFE2E8F0),
            ),
          ),
          child: Text(
            label,
            style: TextStyle(
              fontSize: 12,
              fontWeight: FontWeight.w700,
              color: selected ? Colors.white : const Color(0xFF475569),
            ),
          ),
        ),
      ),
    );
  }
}
