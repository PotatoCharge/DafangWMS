import 'package:flutter/material.dart';

import '../config.dart';
import '../models/factura_models.dart';
import '../services/api_service.dart';
import '../utils/search_highlight.dart';

/// Hoja de detalle nativa (Bottom Sheet) con resaltado en amarillo,
/// edición móvil de factura/ítems y recuperación de fotos huérfanas.
class FacturaDetalleSheet extends StatefulWidget {
  final FacturaModel factura;
  final String? searchQuery;
  final ApiService api;
  final bool puedeEditar;
  final bool puedeEliminar;
  final ValueChanged<String> onAbrirImagen;
  final VoidCallback onRecargar;
  final void Function(String mensaje, {bool esError}) onMostrarMensaje;

  const FacturaDetalleSheet({
    super.key,
    required this.factura,
    this.searchQuery,
    required this.api,
    required this.puedeEditar,
    required this.puedeEliminar,
    required this.onAbrirImagen,
    required this.onRecargar,
    required this.onMostrarMensaje,
  });

  static Future<void> mostrar(
    BuildContext context, {
    required FacturaModel factura,
    String? searchQuery,
    required ApiService api,
    required bool puedeEditar,
    required bool puedeEliminar,
    required ValueChanged<String> onAbrirImagen,
    required VoidCallback onRecargar,
    required void Function(String mensaje, {bool esError}) onMostrarMensaje,
  }) {
    return showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      backgroundColor: const Color(0xFFF8FAFC),
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(22)),
      ),
      builder: (ctx) => DraggableScrollableSheet(
        initialChildSize: 0.88,
        minChildSize: 0.5,
        maxChildSize: 0.96,
        expand: false,
        builder: (context, scrollController) {
          return FacturaDetalleSheet(
            factura: factura,
            searchQuery: searchQuery,
            api: api,
            puedeEditar: puedeEditar,
            puedeEliminar: puedeEliminar,
            onAbrirImagen: onAbrirImagen,
            onRecargar: onRecargar,
            onMostrarMensaje: onMostrarMensaje,
          );
        },
      ),
    );
  }

  @override
  State<FacturaDetalleSheet> createState() => _FacturaDetalleSheetState();
}

class _FacturaDetalleSheetState extends State<FacturaDetalleSheet> {
  bool _editandoFactura = false;
  bool _guardandoFactura = false;

  TextEditingController? _numFacturaCtrl;
  TextEditingController? _contenedorCtrl;
  TextEditingController? _clienteCtrl;
  TextEditingController? _montoCtrl;
  TextEditingController? _bultosCtrl;
  TextEditingController? _recibidasCtrl;
  TextEditingController? _cbmCtrl;
  TextEditingController? _notasCtrl;
  String _estadoSeleccionado = 'En Tránsito';

  int? _itemEditandoId;
  bool _guardandoItem = false;
  TextEditingController? _itemCantCtrl;
  TextEditingController? _itemMedidasCtrl;
  TextEditingController? _itemPesoUnitCtrl;
  TextEditingController? _itemPesoTotalCtrl;
  TextEditingController? _itemCbmCtrl;
  TextEditingController? _itemDescCtrl;

  bool _mostrandoHuerfanas = false;
  bool _cargandoHuerfanas = false;
  List<FotoHuerfanaModel> _fotosHuerfanas = [];

  @override
  void dispose() {
    _numFacturaCtrl?.dispose();
    _contenedorCtrl?.dispose();
    _clienteCtrl?.dispose();
    _montoCtrl?.dispose();
    _bultosCtrl?.dispose();
    _recibidasCtrl?.dispose();
    _cbmCtrl?.dispose();
    _notasCtrl?.dispose();
    _itemCantCtrl?.dispose();
    _itemMedidasCtrl?.dispose();
    _itemPesoUnitCtrl?.dispose();
    _itemPesoTotalCtrl?.dispose();
    _itemCbmCtrl?.dispose();
    _itemDescCtrl?.dispose();
    super.dispose();
  }

  void _iniciarEdicionFactura() {
    if (!widget.puedeEditar) return;
    final f = widget.factura;
    _numFacturaCtrl ??= TextEditingController();
    _contenedorCtrl ??= TextEditingController();
    _clienteCtrl ??= TextEditingController();
    _bultosCtrl ??= TextEditingController();
    _recibidasCtrl ??= TextEditingController();
    _montoCtrl ??= TextEditingController();
    _cbmCtrl ??= TextEditingController();
    _notasCtrl ??= TextEditingController();

    setState(() {
      _editandoFactura = true;
      _numFacturaCtrl!.text = f.numeroFactura;
      _contenedorCtrl!.text = f.contenedor;
      _clienteCtrl!.text = f.codigoCliente;
      _bultosCtrl!.text = f.cantidadEsperada.toString();
      _recibidasCtrl!.text = f.cantidadRecibida.toString();
      _montoCtrl!.text = f.montoMercancia.toString();
      _cbmCtrl!.text = f.cbmTotal.toString();
      _estadoSeleccionado = AppConfig.estadosFactura.contains(f.estadoLlegada)
          ? f.estadoLlegada
          : 'En Tránsito';
      _notasCtrl!.text = f.notasFaltante ?? '';
    });
  }

  void _iniciarEdicionItem(ItemFacturaModel item) {
    if (!widget.puedeEditar) return;
    _itemDescCtrl ??= TextEditingController();
    _itemCantCtrl ??= TextEditingController();
    _itemMedidasCtrl ??= TextEditingController();
    _itemCbmCtrl ??= TextEditingController();
    _itemPesoUnitCtrl ??= TextEditingController();
    _itemPesoTotalCtrl ??= TextEditingController();

    setState(() {
      _itemEditandoId = item.id;
      _itemDescCtrl!.text = item.descripcionTraducida;
      _itemCantCtrl!.text = item.cantidad.toString();
      _itemMedidasCtrl!.text = item.medidasCaja;
      _itemCbmCtrl!.text = item.cbmCaja.toString();
      _itemPesoUnitCtrl!.text = item.pesoUnitario.toString();
      _itemPesoTotalCtrl!.text = item.pesoTotal.toString();
    });
  }

  void _recalcularPesoTotalEdicion() {
    final cant = double.tryParse(_itemCantCtrl?.text ?? '') ?? 0;
    final pu = double.tryParse(_itemPesoUnitCtrl?.text ?? '') ?? 0;
    if (cant > 0 && pu > 0) {
      final total = (cant * pu * 100).roundToDouble() / 100;
      _itemPesoTotalCtrl?.text = total.toString();
    }
  }

  Future<bool> _confirmarDialogo(String titulo, String mensaje) async {
    final res = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(titulo, style: const TextStyle(fontSize: 17)),
        content: Text(mensaje),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancelar'),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(
              backgroundColor: const Color(0xFFEF4444),
              foregroundColor: Colors.white,
            ),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Confirmar'),
          ),
        ],
      ),
    );
    return res == true;
  }

  Future<void> _guardarEdicionFactura() async {
    setState(() => _guardandoFactura = true);
    try {
      await widget.api.actualizarFactura(
        facturaId: widget.factura.id,
        numeroFactura: (_numFacturaCtrl?.text ?? '').trim(),
        contenedorNumero: (_contenedorCtrl?.text ?? '').trim(),
        codigoCliente: (_clienteCtrl?.text ?? '').trim(),
        montoMercancia: double.tryParse(_montoCtrl?.text ?? '') ?? 0.0,
        cbmTotal: double.tryParse(_cbmCtrl?.text ?? '') ?? 0.0,
        cantidadEsperada: int.tryParse(_bultosCtrl?.text ?? '') ?? 0,
        cantidadRecibida: int.tryParse(_recibidasCtrl?.text ?? '') ?? 0,
        estadoLlegada: _estadoSeleccionado,
        notasFaltante: (_notasCtrl?.text ?? '').trim(),
      );
      widget.onMostrarMensaje('Factura actualizada con éxito.', esError: false);
      widget.onRecargar();
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      widget.onMostrarMensaje(
        'Error al actualizar la factura: $e',
        esError: true,
      );
    } finally {
      if (mounted) setState(() => _guardandoFactura = false);
    }
  }

  Future<void> _eliminarFactura() async {
    final ok = await _confirmarDialogo(
      '⚠️ Eliminar Factura',
      '¿Eliminar factura de forma permanente? Se borrarán sus artículos y fotos asociadas.',
    );
    if (!ok) return;
    try {
      await widget.api.eliminarFactura(widget.factura.id);
      widget.onMostrarMensaje('Factura eliminada.', esError: false);
      widget.onRecargar();
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      widget.onMostrarMensaje('Error al eliminar: $e', esError: true);
    }
  }

  Future<void> _eliminarFotoFactura() async {
    final ok = await _confirmarDialogo(
      'Eliminar foto',
      '¿Seguro que deseas eliminar la foto de esta factura permanentemente?',
    );
    if (!ok) return;
    try {
      await widget.api.eliminarFotoFactura(widget.factura.id);
      widget.onMostrarMensaje('Foto eliminada con éxito.', esError: false);
      widget.onRecargar();
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      widget.onMostrarMensaje('Error al eliminar la foto: $e', esError: true);
    }
  }

  Future<void> _borrarNotaRapida() async {
    final ok = await _confirmarDialogo(
      'Borrar nota',
      '¿Seguro que deseas borrar esta nota?',
    );
    if (!ok) return;
    try {
      await widget.api.actualizarNotaFactura(widget.factura.id, '');
      widget.onMostrarMensaje('Nota eliminada.', esError: false);
      widget.onRecargar();
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      widget.onMostrarMensaje('Error al borrar la nota: $e', esError: true);
    }
  }

  Future<void> _guardarEdicionItem(int itemId) async {
    setState(() => _guardandoItem = true);
    try {
      await widget.api.actualizarItem(
        itemId: itemId,
        descripcion: (_itemDescCtrl?.text ?? '').trim(),
        cantidad: int.tryParse(_itemCantCtrl?.text ?? '') ?? 0,
        medidas: (_itemMedidasCtrl?.text ?? '').trim(),
        cbm: double.tryParse(_itemCbmCtrl?.text ?? '') ?? 0.0,
        pesoUnitario: double.tryParse(_itemPesoUnitCtrl?.text ?? '') ?? 0.0,
        pesoTotal: double.tryParse(_itemPesoTotalCtrl?.text ?? '') ?? 0.0,
      );
      widget.onMostrarMensaje('Artículo actualizado.', esError: false);
      widget.onRecargar();
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      widget.onMostrarMensaje('Error al actualizar: $e', esError: true);
    } finally {
      if (mounted) setState(() => _guardandoItem = false);
    }
  }

  Future<void> _eliminarItem(int itemId) async {
    final ok = await _confirmarDialogo(
      'Eliminar artículo',
      '¿Eliminar este artículo/caja?',
    );
    if (!ok) return;
    try {
      await widget.api.eliminarItem(itemId);
      widget.onMostrarMensaje('Artículo eliminado.', esError: false);
      widget.onRecargar();
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      widget.onMostrarMensaje('Error al eliminar: $e', esError: true);
    }
  }

  Future<void> _eliminarFotoItem(int itemId) async {
    final ok = await _confirmarDialogo(
      'Eliminar foto de caja',
      '¿Seguro que deseas eliminar la foto de este artículo permanentemente?',
    );
    if (!ok) return;
    try {
      await widget.api.eliminarFotoItem(itemId);
      widget.onMostrarMensaje('Foto de artículo eliminada.', esError: false);
      widget.onRecargar();
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      widget.onMostrarMensaje('Error al eliminar la foto: $e', esError: true);
    }
  }

  Future<void> _toggleFotosHuerfanas() async {
    if (_mostrandoHuerfanas) {
      setState(() => _mostrandoHuerfanas = false);
      return;
    }
    setState(() {
      _mostrandoHuerfanas = true;
      _cargandoHuerfanas = true;
    });
    try {
      final lista = await widget.api.listarFotosHuerfanas(widget.factura.id);
      if (mounted) {
        setState(() => _fotosHuerfanas = lista);
      }
    } catch (e) {
      widget.onMostrarMensaje(
        'Error al cargar fotos huérfanas: $e',
        esError: true,
      );
    } finally {
      if (mounted) setState(() => _cargandoHuerfanas = false);
    }
  }

  Future<void> _asignarHuerfana(int huerfanaId) async {
    try {
      await widget.api.asignarFotoHuerfana(widget.factura.id, huerfanaId);
      widget.onMostrarMensaje('Foto vinculada a la factura.', esError: false);
      widget.onRecargar();
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      widget.onMostrarMensaje('Error al vincular foto: $e', esError: true);
    }
  }

  Future<void> _descartarHuerfana(int huerfanaId) async {
    try {
      await widget.api.descartarFotoHuerfana(huerfanaId);
      if (mounted) {
        setState(() {
          _fotosHuerfanas.removeWhere((h) => h.id == huerfanaId);
        });
      }
      widget.onMostrarMensaje('Foto huérfana descartada.', esError: false);
    } catch (e) {
      widget.onMostrarMensaje('Error al descartar foto: $e', esError: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final f = widget.factura;
    final badge = BadgeColors.forEstado(f.estadoLlegada);
    final pesoTotal = f.pesoTotalFactura;
    final queryLimpia = widget.searchQuery?.trim() ?? '';

    return Column(
      children: [
        const SizedBox(height: 10),
        Container(
          width: 42,
          height: 4,
          decoration: BoxDecoration(
            color: const Color(0xFFCBD5E1),
            borderRadius: BorderRadius.circular(4),
          ),
        ),
        const SizedBox(height: 10),

        // Cabecera fija de la hoja de detalle
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16),
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        HighlightText(
                          text: 'Factura #${f.numeroFactura}',
                          query: queryLimpia,
                          style: const TextStyle(
                            fontSize: 20,
                            fontWeight: FontWeight.w800,
                            color: Color(0xFF0F172A),
                          ),
                        ),
                        const SizedBox(width: 10),
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 10,
                            vertical: 4,
                          ),
                          decoration: BoxDecoration(
                            color: badge.background,
                            borderRadius: BorderRadius.circular(20),
                          ),
                          child: Text(
                            f.estadoLlegada,
                            style: TextStyle(
                              color: badge.text,
                              fontWeight: FontWeight.w800,
                              fontSize: 11,
                            ),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 2),
                    HighlightText(
                      text:
                          '${f.cliente} (Cód: ${f.codigoCliente}) • Contenedor ${f.contenedor}',
                      query: queryLimpia,
                      style: const TextStyle(
                        fontSize: 13,
                        color: Color(0xFF64748B),
                      ),
                    ),
                  ],
                ),
              ),
              if (widget.puedeEditar)
                IconButton(
                  tooltip: _editandoFactura
                      ? 'Cancelar edición'
                      : 'Editar datos de factura',
                  onPressed: () {
                    if (_editandoFactura) {
                      setState(() => _editandoFactura = false);
                    } else {
                      _iniciarEdicionFactura();
                    }
                  },
                  icon: Icon(
                    _editandoFactura ? Icons.close_fullscreen : Icons.edit_note,
                    color: const Color(0xFF0284C7),
                  ),
                ),
              IconButton(
                onPressed: () => Navigator.of(context).pop(),
                icon: const Icon(Icons.close_rounded),
              ),
            ],
          ),
        ),

        const Divider(height: 16, color: Color(0xFFE2E8F0)),

        // Contenido desplazable
        Expanded(
          child: ListView(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
            children: [
              // 1. BOTONES DE FOTOS, FIRMAS Y FOTOS HUÉRFANAS
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  if (f.fotoFacturaUrl != null)
                    ElevatedButton.icon(
                      onPressed: () => widget.onAbrirImagen(f.fotoFacturaUrl!),
                      icon: const Icon(Icons.photo_camera, size: 16),
                      label: const Text('Ver Foto de Factura'),
                      style: ElevatedButton.styleFrom(
                        backgroundColor: const Color(0xFF0EA5E9),
                        foregroundColor: Colors.white,
                        elevation: 0,
                      ),
                    ),
                  if (f.firmas.isNotEmpty)
                    ...List.generate(f.firmas.length, (idx) {
                      final label = f.firmas.length > 1
                          ? 'Firma ${idx + 1}'
                          : 'Ver Firma';
                      return ElevatedButton.icon(
                        onPressed: () => widget.onAbrirImagen(f.firmas[idx]),
                        icon: const Icon(Icons.draw, size: 16),
                        label: Text(label),
                        style: ElevatedButton.styleFrom(
                          backgroundColor: const Color(0xFFFEF08A),
                          foregroundColor: const Color(0xFF854D0E),
                          elevation: 0,
                        ),
                      );
                    })
                  else if (f.fotoGuiaFirmadaUrl != null)
                    ElevatedButton.icon(
                      onPressed: () =>
                          widget.onAbrirImagen(f.fotoGuiaFirmadaUrl!),
                      icon: const Icon(Icons.draw, size: 16),
                      label: const Text('Ver Firma'),
                      style: ElevatedButton.styleFrom(
                        backgroundColor: const Color(0xFFFEF08A),
                        foregroundColor: const Color(0xFF854D0E),
                        elevation: 0,
                      ),
                    ),
                  if (widget.puedeEditar && f.fotoFacturaUrl == null)
                    OutlinedButton.icon(
                      onPressed: _toggleFotosHuerfanas,
                      icon: const Icon(Icons.image_search_rounded, size: 16),
                      label: const Text('Fotos Huérfanas'),
                    ),
                ],
              ),

              if (_mostrandoHuerfanas) ...[
                const SizedBox(height: 12),
                _buildPanelFotosHuerfanas(),
              ],

              const SizedBox(height: 14),

              // 2. PANEL DE EDICIÓN O RESUMEN DE CAJAS Y FINANZAS
              if (_editandoFactura && widget.puedeEditar)
                _buildFormularioEdicionFactura(f)
              else
                Container(
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: Colors.white,
                    borderRadius: BorderRadius.circular(14),
                    border: Border.all(color: const Color(0xFFE2E8F0)),
                  ),
                  child: Column(
                    children: [
                      Row(
                        children: [
                          Expanded(
                            child: _StatTile(
                              title: 'Esperadas',
                              value: '${f.cantidadEsperada}',
                              color: const Color(0xFF334155),
                            ),
                          ),
                          Expanded(
                            child: _StatTile(
                              title: 'Recibidas',
                              value: '${f.cantidadRecibida}',
                              color: const Color(0xFF0284C7),
                            ),
                          ),
                          Expanded(
                            child: _StatTile(
                              title: 'Despachadas',
                              value: '${f.cantidadDespachada}',
                              color: const Color(0xFF059669),
                            ),
                          ),
                        ],
                      ),
                      const Divider(height: 20, color: Color(0xFFF1F5F9)),
                      Row(
                        children: [
                          Expanded(
                            child: _StatTile(
                              title: 'Deuda Flete',
                              value: '\$${f.montoMercancia}',
                              color: const Color(0xFF0F172A),
                            ),
                          ),
                          Expanded(
                            child: _StatTile(
                              title: 'Volumen CBM',
                              value: '${f.cbmTotal} m³',
                              color: const Color(0xFF047857),
                            ),
                          ),
                          Expanded(
                            child: _StatTile(
                              title: 'Peso Total',
                              value: '$pesoTotal kg',
                              color: const Color(0xFF0369A1),
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),

              // 3. NOTA DE FALTANTES
              if (f.tieneNota && !_editandoFactura) ...[
                const SizedBox(height: 12),
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: const Color(0xFFFEF08A),
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(color: const Color(0xFFEAB308)),
                  ),
                  child: Row(
                    children: [
                      Expanded(
                        child: Text(
                          '⚠️ Nota / Faltante: ${f.notasFaltante}',
                          style: const TextStyle(
                            color: Color(0xFF854D0E),
                            fontWeight: FontWeight.w600,
                            fontSize: 13,
                          ),
                        ),
                      ),
                      if (widget.puedeEditar)
                        TextButton(
                          onPressed: _borrarNotaRapida,
                          child: const Text(
                            '✖ Borrar',
                            style: TextStyle(
                              color: Color(0xFFB45309),
                              fontWeight: FontWeight.w800,
                              fontSize: 12,
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
              ],

              const SizedBox(height: 18),

              // 4. LISTA DE CAJAS / ARTÍCULOS EN FORMATO TARJETA MÓVIL
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Text(
                    '📦 Cajas / Artículos (${f.items.length})',
                    style: const TextStyle(
                      fontSize: 16,
                      fontWeight: FontWeight.w800,
                      color: Color(0xFF0F172A),
                    ),
                  ),
                  if (widget.puedeEditar && !_editandoFactura)
                    TextButton.icon(
                      onPressed: _iniciarEdicionFactura,
                      icon: const Icon(Icons.edit, size: 15),
                      label: const Text(
                        'Editar Factura',
                        style: TextStyle(fontSize: 12),
                      ),
                    ),
                ],
              ),
              const SizedBox(height: 8),

              for (final item in f.items)
                _buildItemCard(item, queryLimpia),
            ],
          ),
        ),
      ],
    );
  }

  Widget _buildPanelFotosHuerfanas() {
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: const Color(0xFFF0F9FF),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: const Color(0xFFBAE6FD)),
      ),
      child: _cargandoHuerfanas
          ? const Center(
              child: Padding(
                padding: EdgeInsets.all(12),
                child: CircularProgressIndicator(strokeWidth: 2),
              ),
            )
          : _fotosHuerfanas.isEmpty
              ? const Text(
                  'No hay fotos huérfanas disponibles para vincular.',
                  style: TextStyle(fontSize: 13, color: Color(0xFF475569)),
                )
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'Fotos sin factura vinculada:',
                      style: TextStyle(
                        fontWeight: FontWeight.w800,
                        fontSize: 13,
                        color: Color(0xFF0C4A6E),
                      ),
                    ),
                    const SizedBox(height: 8),
                    for (final h in _fotosHuerfanas)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 6),
                        child: Row(
                          children: [
                            Expanded(
                              child: Text(
                                'Foto #${h.id}${h.numeroOcr != null ? ' • OCR: ${h.numeroOcr}' : ''}${h.filaExcel != null ? ' • Fila ${h.filaExcel}' : ''}',
                                style: const TextStyle(fontSize: 12),
                              ),
                            ),
                            TextButton(
                              onPressed: () =>
                                  widget.onAbrirImagen(h.rutaFoto),
                              child: const Text('Ver'),
                            ),
                            ElevatedButton(
                              onPressed: () => _asignarHuerfana(h.id),
                              style: ElevatedButton.styleFrom(
                                backgroundColor: const Color(0xFF10B981),
                                foregroundColor: Colors.white,
                                visualDensity: VisualDensity.compact,
                              ),
                              child: const Text('Vincular'),
                            ),
                            if (widget.puedeEliminar)
                              IconButton(
                                onPressed: () => _descartarHuerfana(h.id),
                                icon: const Icon(
                                  Icons.delete_outline,
                                  color: Color(0xFFEF4444),
                                  size: 18,
                                ),
                              ),
                          ],
                        ),
                      ),
                  ],
                ),
    );
  }

  Widget _buildFormularioEdicionFactura(FacturaModel f) {
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: const Color(0xFFF0F9FF),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: const Color(0xFFBAE6FD)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text(
            '✏️ Editar Datos Principales',
            style: TextStyle(
              color: Color(0xFF0C4A6E),
              fontWeight: FontWeight.w800,
              fontSize: 15,
            ),
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              Expanded(
                child: _EditField(
                  label: 'N° Factura',
                  controller: _numFacturaCtrl!,
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: _EditField(
                  label: 'Contenedor',
                  controller: _contenedorCtrl!,
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: _EditField(
                  label: 'Cód. Cliente',
                  controller: _clienteCtrl!,
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: _EditField(
                  label: 'Deuda (\$)',
                  controller: _montoCtrl!,
                  keyboardType: const TextInputType.numberWithOptions(
                    decimal: true,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: _EditField(
                  label: 'Cajas Esperadas',
                  controller: _bultosCtrl!,
                  keyboardType: TextInputType.number,
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: _EditField(
                  label: 'Cajas Recibidas',
                  controller: _recibidasCtrl!,
                  keyboardType: TextInputType.number,
                  labelColor: const Color(0xFF0284C7),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(
                child: _EditField(
                  label: 'CBM Total',
                  controller: _cbmCtrl!,
                  keyboardType: const TextInputType.numberWithOptions(
                    decimal: true,
                  ),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'Estado',
                      style: TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                        color: Color(0xFF475569),
                      ),
                    ),
                    const SizedBox(height: 4),
                    DropdownButtonFormField<String>(
                      initialValue: _estadoSeleccionado,
                      isExpanded: true,
                      decoration: InputDecoration(
                        isDense: true,
                        filled: true,
                        fillColor: Colors.white,
                        contentPadding: const EdgeInsets.symmetric(
                          horizontal: 10,
                          vertical: 10,
                        ),
                        border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(8),
                          borderSide: const BorderSide(
                            color: Color(0xFFCBD5E1),
                          ),
                        ),
                      ),
                      items: AppConfig.estadosFactura
                          .map(
                            (est) => DropdownMenuItem(
                              value: est,
                              child: Text(
                                est,
                                style: const TextStyle(fontSize: 13),
                              ),
                            ),
                          )
                          .toList(),
                      onChanged: (val) {
                        if (val != null) {
                          setState(() => _estadoSeleccionado = val);
                        }
                      },
                    ),
                  ],
                ),
              ),
            ],
          ),
          if (f.fotoFacturaUrl != null && widget.puedeEliminar) ...[
            const SizedBox(height: 8),
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                onPressed: _eliminarFotoFactura,
                icon: const Icon(
                  Icons.delete_outline,
                  color: Color(0xFFEF4444),
                  size: 18,
                ),
                label: const Text(
                  'Borrar foto de factura actual',
                  style: TextStyle(
                    color: Color(0xFFEF4444),
                    fontSize: 12,
                    fontWeight: FontWeight.bold,
                  ),
                ),
              ),
            ),
          ],
          const SizedBox(height: 10),
          _EditField(
            label: 'Nota / Observación (Faltantes)',
            controller: _notasCtrl!,
            maxLines: 2,
            hint: 'Ej: Faltan 2 cajas, vinieron rotas...',
            labelColor: const Color(0xFFB45309),
          ),
          const SizedBox(height: 14),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            alignment: WrapAlignment.spaceBetween,
            children: [
              Wrap(
                spacing: 8,
                children: [
                  ElevatedButton(
                    onPressed:
                        _guardandoFactura ? null : _guardarEdicionFactura,
                    style: ElevatedButton.styleFrom(
                      backgroundColor: const Color(0xFF10B981),
                      foregroundColor: Colors.white,
                    ),
                    child: Text(
                      _guardandoFactura ? 'Guardando...' : '💾 Guardar',
                    ),
                  ),
                  OutlinedButton(
                    onPressed: () => setState(() => _editandoFactura = false),
                    child: const Text('Cancelar'),
                  ),
                ],
              ),
              if (widget.puedeEliminar)
                ElevatedButton.icon(
                  onPressed: _eliminarFactura,
                  style: ElevatedButton.styleFrom(
                    backgroundColor: const Color(0xFFEF4444),
                    foregroundColor: Colors.white,
                  ),
                  icon: const Icon(Icons.delete_outline, size: 16),
                  label: const Text('Eliminar Factura'),
                ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildItemCard(ItemFacturaModel item, String queryLimpia) {
    final itemCoincide = itemCoincideBusqueda(item, queryLimpia);
    final editandoEste = _itemEditandoId == item.id && widget.puedeEditar;

    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: itemCoincide ? const Color(0xFFFEF9C3) : Colors.white,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(
          color: itemCoincide
              ? const Color(0xFFEAB308)
              : const Color(0xFFE2E8F0),
          width: itemCoincide ? 2.0 : 1.0,
        ),
      ),
      child: editandoEste
          ? Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                _EditField(
                  label: 'Descripción',
                  controller: _itemDescCtrl!,
                ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: _EditField(
                        label: 'Cantidad',
                        controller: _itemCantCtrl!,
                        keyboardType: TextInputType.number,
                        onChanged: (_) => _recalcularPesoTotalEdicion(),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: _EditField(
                        label: 'Medidas',
                        controller: _itemMedidasCtrl!,
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: _EditField(
                        label: 'CBM (m³)',
                        controller: _itemCbmCtrl!,
                        keyboardType: const TextInputType.numberWithOptions(
                          decimal: true,
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: _EditField(
                        label: 'Peso Unit. (kg)',
                        controller: _itemPesoUnitCtrl!,
                        keyboardType: const TextInputType.numberWithOptions(
                          decimal: true,
                        ),
                        onChanged: (_) => _recalcularPesoTotalEdicion(),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: _EditField(
                        label: 'Peso Total (kg)',
                        controller: _itemPesoTotalCtrl!,
                        keyboardType: const TextInputType.numberWithOptions(
                          decimal: true,
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  alignment: WrapAlignment.spaceBetween,
                  children: [
                    Wrap(
                      spacing: 8,
                      children: [
                        ElevatedButton(
                          onPressed: _guardandoItem
                              ? null
                              : () => _guardarEdicionItem(item.id),
                          style: ElevatedButton.styleFrom(
                            backgroundColor: const Color(0xFF10B981),
                            foregroundColor: Colors.white,
                            visualDensity: VisualDensity.compact,
                          ),
                          child: Text(
                            _guardandoItem ? 'Guardando...' : '💾 Guardar',
                          ),
                        ),
                        OutlinedButton(
                          onPressed: () =>
                              setState(() => _itemEditandoId = null),
                          style: OutlinedButton.styleFrom(
                            visualDensity: VisualDensity.compact,
                          ),
                          child: const Text('Cancelar'),
                        ),
                      ],
                    ),
                    Wrap(
                      spacing: 4,
                      children: [
                        if (item.fotoArticuloUrl != null &&
                            widget.puedeEliminar)
                          TextButton.icon(
                            onPressed: () => _eliminarFotoItem(item.id),
                            icon: const Icon(
                              Icons.hide_image_outlined,
                              color: Color(0xFFEF4444),
                              size: 16,
                            ),
                            label: const Text(
                              'Borrar foto',
                              style: TextStyle(
                                color: Color(0xFFEF4444),
                                fontSize: 12,
                              ),
                            ),
                          ),
                        if (widget.puedeEliminar)
                          IconButton(
                            onPressed: () => _eliminarItem(item.id),
                            tooltip: 'Eliminar artículo',
                            icon: const Icon(
                              Icons.delete_outline,
                              color: Color(0xFFEF4444),
                            ),
                          ),
                      ],
                    ),
                  ],
                ),
              ],
            )
          : Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (itemCoincide)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 6),
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 8,
                        vertical: 2,
                      ),
                      decoration: BoxDecoration(
                        color: const Color(0xFFFDE047),
                        borderRadius: BorderRadius.circular(6),
                        border: Border.all(
                          color: const Color(0xFFCA8A04),
                        ),
                      ),
                      child: const Text(
                        '🔍 Coincide con tu búsqueda',
                        style: TextStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.w800,
                          color: Color(0xFF713F12),
                        ),
                      ),
                    ),
                  ),
                Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 9,
                        vertical: 4,
                      ),
                      decoration: BoxDecoration(
                        color: itemCoincide
                            ? const Color(0xFF713F12)
                            : const Color(0xFFEFF6FF),
                        borderRadius: BorderRadius.circular(8),
                      ),
                      child: Text(
                        '${item.cantidad}x',
                        style: TextStyle(
                          color: itemCoincide
                              ? const Color(0xFFFEF08A)
                              : const Color(0xFF1D4ED8),
                          fontWeight: FontWeight.w800,
                          fontSize: 14,
                        ),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          HighlightText(
                            text: item.descripcionTraducida.isNotEmpty
                                ? item.descripcionTraducida
                                : 'Sin descripción',
                            query: queryLimpia,
                            style: const TextStyle(
                              fontWeight: FontWeight.w700,
                              fontSize: 14,
                              color: Color(0xFF0F172A),
                            ),
                          ),
                          if (item.descripcionOriginal.isNotEmpty)
                            HighlightText(
                              text: item.descripcionOriginal,
                              query: queryLimpia,
                              style: const TextStyle(
                                fontSize: 12,
                                color: Color(0xFF64748B),
                              ),
                            ),
                        ],
                      ),
                    ),
                    if (item.fotoArticuloUrl != null)
                      GestureDetector(
                        onTap: () => widget.onAbrirImagen(
                          item.fotoArticuloUrl!,
                        ),
                        child: Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 10,
                            vertical: 6,
                          ),
                          decoration: BoxDecoration(
                            color: const Color(0xFFE0F2FE),
                            borderRadius: BorderRadius.circular(8),
                          ),
                          child: const Text(
                            '📷 Foto',
                            style: TextStyle(
                              color: Color(0xFF0369A1),
                              fontWeight: FontWeight.bold,
                              fontSize: 12,
                            ),
                          ),
                        ),
                      ),
                    if (widget.puedeEditar) ...[
                      const SizedBox(width: 4),
                      IconButton(
                        visualDensity: VisualDensity.compact,
                        tooltip: 'Editar artículo',
                        onPressed: () => _iniciarEdicionItem(item),
                        icon: const Icon(
                          Icons.edit_outlined,
                          size: 18,
                          color: Color(0xFF64748B),
                        ),
                      ),
                    ],
                  ],
                ),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 8,
                  runSpacing: 6,
                  children: [
                    if (item.medidasCaja.isNotEmpty)
                      _ItemSpecBadge(
                        text: '📏 ${item.medidasCaja}',
                      ),
                    if (item.pesoUnitario > 0)
                      _ItemSpecBadge(
                        text: '⚖️ ${item.pesoUnitario} kg/caja',
                      ),
                    if (item.pesoTotal > 0)
                      _ItemSpecBadge(
                        text: '⚖️ Total: ${item.pesoTotal} kg',
                        highlight: true,
                      ),
                    if (item.cbmCaja > 0)
                      _ItemSpecBadge(
                        text: '📐 ${item.cbmCaja} m³',
                      ),
                  ],
                ),
              ],
            ),
    );
  }
}

class _StatTile extends StatelessWidget {
  final String title;
  final String value;
  final Color color;

  const _StatTile({
    required this.title,
    required this.value,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Text(
          value,
          style: TextStyle(
            fontSize: 16,
            fontWeight: FontWeight.w800,
            color: color,
          ),
        ),
        const SizedBox(height: 2),
        Text(
          title,
          style: const TextStyle(
            fontSize: 11,
            color: Color(0xFF64748B),
            fontWeight: FontWeight.w600,
          ),
        ),
      ],
    );
  }
}

class _ItemSpecBadge extends StatelessWidget {
  final String text;
  final bool highlight;

  const _ItemSpecBadge({
    required this.text,
    this.highlight = false,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      decoration: BoxDecoration(
        color: highlight ? const Color(0xFFF0F9FF) : const Color(0xFFF8FAFC),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(
          color: highlight ? const Color(0xFFBAE6FD) : const Color(0xFFE2E8F0),
        ),
      ),
      child: Text(
        text,
        style: TextStyle(
          fontSize: 11,
          fontWeight: FontWeight.w600,
          color: highlight ? const Color(0xFF0369A1) : const Color(0xFF475569),
        ),
      ),
    );
  }
}

class _EditField extends StatelessWidget {
  final String label;
  final TextEditingController controller;
  final TextInputType? keyboardType;
  final int maxLines;
  final String? hint;
  final Color labelColor;
  final ValueChanged<String>? onChanged;

  const _EditField({
    required this.label,
    required this.controller,
    this.keyboardType,
    this.maxLines = 1,
    this.hint,
    this.labelColor = const Color(0xFF475569),
    this.onChanged,
  });

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          label,
          style: TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w600,
            color: labelColor,
          ),
        ),
        const SizedBox(height: 4),
        TextField(
          controller: controller,
          keyboardType: keyboardType,
          maxLines: maxLines,
          onChanged: onChanged,
          style: const TextStyle(fontSize: 13),
          decoration: InputDecoration(
            isDense: true,
            hintText: hint,
            filled: true,
            fillColor: Colors.white,
            contentPadding: const EdgeInsets.symmetric(
              horizontal: 10,
              vertical: 9,
            ),
            border: OutlineInputBorder(
              borderRadius: BorderRadius.circular(8),
              borderSide: const BorderSide(color: Color(0xFFCBD5E1)),
            ),
          ),
        ),
      ],
    );
  }
}
