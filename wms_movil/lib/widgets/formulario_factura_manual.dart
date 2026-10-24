import 'dart:async';
import 'package:flutter/material.dart';

import '../services/api_service.dart';

/// Replica el componente FormularioFacturaManual.vue de wms_frontend
class FormularioFacturaManual extends StatefulWidget {
  final ApiService api;
  final VoidCallback onGuardado;
  final void Function(String mensaje, {bool esError}) onMostrarMensaje;

  const FormularioFacturaManual({
    super.key,
    required this.api,
    required this.onGuardado,
    required this.onMostrarMensaje,
  });

  @override
  State<FormularioFacturaManual> createState() =>
      _FormularioFacturaManualState();
}

class _ItemFormRow {
  final TextEditingController descripcionCtrl = TextEditingController();
  final TextEditingController cantidadCtrl = TextEditingController(text: '1');
  final TextEditingController medidasCtrl = TextEditingController();
  final TextEditingController pesoUnitarioCtrl = TextEditingController();
  final TextEditingController pesoTotalCtrl = TextEditingController();
  final TextEditingController cbmCtrl = TextEditingController();

  void recalcularPeso() {
    final cant = double.tryParse(cantidadCtrl.text) ?? 0;
    final pu = double.tryParse(pesoUnitarioCtrl.text) ?? 0;
    if (cant > 0 && pu > 0) {
      final total = (cant * pu * 100).roundToDouble() / 100;
      pesoTotalCtrl.text = total.toString();
    }
  }

  void dispose() {
    descripcionCtrl.dispose();
    cantidadCtrl.dispose();
    medidasCtrl.dispose();
    pesoUnitarioCtrl.dispose();
    pesoTotalCtrl.dispose();
    cbmCtrl.dispose();
  }
}

class _FormularioFacturaManualState extends State<FormularioFacturaManual> {
  final _formKey = GlobalKey<FormState>();

  final _contenedorCtrl = TextEditingController();
  final _numeroFacturaCtrl = TextEditingController();
  final _codigoClienteCtrl = TextEditingController();
  final _nombreClienteCtrl = TextEditingController();
  final _telefonoClienteCtrl = TextEditingController();
  final _montoCtrl = TextEditingController();
  final _cbmTotalCtrl = TextEditingController();

  final List<_ItemFormRow> _items = [_ItemFormRow()];

  bool _guardando = false;
  String? _error;
  Timer? _timerCliente;
  int _seqCliente = 0;

  @override
  void initState() {
    super.initState();
    _codigoClienteCtrl.addListener(_onCodigoClienteChanged);
  }

  @override
  void dispose() {
    _timerCliente?.cancel();
    _contenedorCtrl.dispose();
    _numeroFacturaCtrl.dispose();
    _codigoClienteCtrl.dispose();
    _nombreClienteCtrl.dispose();
    _telefonoClienteCtrl.dispose();
    _montoCtrl.dispose();
    _cbmTotalCtrl.dispose();
    for (final it in _items) {
      it.dispose();
    }
    super.dispose();
  }

  /// Autocompletado puntual de cliente (igual que watch form.codigo_cliente en FormularioFacturaManual.vue)
  void _onCodigoClienteChanged() {
    final texto = _codigoClienteCtrl.text.trim();
    _timerCliente?.cancel();
    if (texto.length < 2) return;

    _timerCliente = Timer(const Duration(milliseconds: 350), () async {
      final seq = ++_seqCliente;
      try {
        final encontrados = await widget.api.buscarClientes(texto, limit: 5);
        if (!mounted || seq != _seqCliente) return;
        for (final c in encontrados) {
          if (c.codigo == texto) {
            _nombreClienteCtrl.text = c.nombre;
            _telefonoClienteCtrl.text = c.telefono;
            break;
          }
        }
      } catch (_) {
        // Si la búsqueda falla, el usuario puede completar nombre y teléfono a mano.
      }
    });
  }

  void _agregarItem() {
    setState(() {
      _items.add(_ItemFormRow());
    });
  }

  void _eliminarItem(int index) {
    if (_items.length <= 1) return;
    setState(() {
      final removed = _items.removeAt(index);
      removed.dispose();
    });
  }

  Future<void> _enviar() async {
    if (!_formKey.currentState!.validate()) return;

    setState(() {
      _error = null;
      _guardando = true;
    });

    try {
      final itemsPayload = _items.map((it) {
        return {
          'descripcion': it.descripcionCtrl.text.trim(),
          'cantidad': int.tryParse(it.cantidadCtrl.text.trim()) ?? 1,
          'medidas': it.medidasCtrl.text.trim(),
          'cbm': double.tryParse(it.cbmCtrl.text.trim()),
          'peso_unitario': double.tryParse(it.pesoUnitarioCtrl.text.trim()),
          'peso_total': double.tryParse(it.pesoTotalCtrl.text.trim()),
        };
      }).toList();

      await widget.api.crearFacturaManual(
        contenedor: _contenedorCtrl.text.trim(),
        codigoCliente: _codigoClienteCtrl.text.trim(),
        nombreCliente: _nombreClienteCtrl.text.trim(),
        telefonoCliente: _telefonoClienteCtrl.text.trim(),
        numeroFactura: _numeroFacturaCtrl.text.trim(),
        montoMercancia: double.tryParse(_montoCtrl.text.trim()),
        cbmTotal: double.tryParse(_cbmTotalCtrl.text.trim()),
        items: itemsPayload,
      );

      widget.onMostrarMensaje(
        'Factura ${_numeroFacturaCtrl.text.trim()} registrada exitosamente.',
        esError: false,
      );
      widget.onGuardado();
    } catch (e) {
      setState(() {
        _error = e.toString();
      });
    } finally {
      if (mounted) {
        setState(() {
          _guardando = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Form(
      key: _formKey,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text(
            'Registra una factura rápidamente sin necesidad de un Excel.',
            style: TextStyle(color: Color(0xFF475569), fontSize: 14),
          ),
          const SizedBox(height: 14),

          if (_error != null)
            Container(
              margin: const EdgeInsets.only(bottom: 14),
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: const Color(0xFFFEF2F2),
                borderRadius: BorderRadius.circular(8),
                border: Border.all(color: const Color(0xFFFECACA)),
              ),
              child: Text(
                '❌ $_error',
                style: const TextStyle(
                  color: Color(0xFF991B1B),
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),

          // 1. DATOS PRINCIPALES
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: const Color(0xFFF8FAFC),
              borderRadius: BorderRadius.circular(8),
              border: Border.all(color: const Color(0xFFE2E8F0)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Container(
                  padding: const EdgeInsets.only(bottom: 8),
                  margin: const EdgeInsets.only(bottom: 12),
                  decoration: const BoxDecoration(
                    border: Border(
                      bottom: BorderSide(color: Color(0xFFE2E8F0), width: 2),
                    ),
                  ),
                  child: const Text(
                    '1. Datos Principales',
                    style: TextStyle(
                      fontSize: 15,
                      fontWeight: FontWeight.bold,
                      color: Color(0xFF0C4A6E),
                    ),
                  ),
                ),
                Row(
                  children: [
                    Expanded(
                      child: _buildTextField(
                        label: 'N° Contenedor Interno *',
                        controller: _contenedorCtrl,
                        placeholder: 'Ej: LCL-01',
                        requiredField: true,
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: _buildTextField(
                        label: 'Número de Factura *',
                        controller: _numeroFacturaCtrl,
                        placeholder: 'Ej: 9942',
                        requiredField: true,
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: _buildTextField(
                        label: 'Código del Cliente *',
                        controller: _codigoClienteCtrl,
                        placeholder: 'Ej: 63218',
                        requiredField: true,
                        highlightBlue: true,
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: _buildTextField(
                        label: 'Teléfono',
                        controller: _telefonoClienteCtrl,
                        placeholder: 'Ej: 0412-1234567',
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                _buildTextField(
                  label: 'Nombre del Cliente *',
                  controller: _nombreClienteCtrl,
                  placeholder: 'Nombre completo',
                  requiredField: true,
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: _buildTextField(
                        label: 'Deuda Total (\$)',
                        controller: _montoCtrl,
                        keyboardType: const TextInputType.numberWithOptions(
                          decimal: true,
                        ),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: _buildTextField(
                        label: 'CBM Total (m³)',
                        controller: _cbmTotalCtrl,
                        keyboardType: const TextInputType.numberWithOptions(
                          decimal: true,
                        ),
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),

          const SizedBox(height: 16),

          // 2. ARTÍCULOS / CAJAS
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: const Color(0xFFF8FAFC),
              borderRadius: BorderRadius.circular(8),
              border: Border.all(color: const Color(0xFFE2E8F0)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Container(
                  padding: const EdgeInsets.only(bottom: 8),
                  margin: const EdgeInsets.only(bottom: 12),
                  decoration: const BoxDecoration(
                    border: Border(
                      bottom: BorderSide(color: Color(0xFFE2E8F0), width: 2),
                    ),
                  ),
                  child: const Text(
                    '2. Artículos / Cajas',
                    style: TextStyle(
                      fontSize: 15,
                      fontWeight: FontWeight.bold,
                      color: Color(0xFF0C4A6E),
                    ),
                  ),
                ),
                ...List.generate(_items.length, (idx) {
                  final item = _items[idx];
                  return Container(
                    margin: const EdgeInsets.only(bottom: 12),
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: Colors.white,
                      borderRadius: BorderRadius.circular(8),
                      border: Border.all(color: const Color(0xFFCBD5E1)),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Text(
                              'Caja #${idx + 1}',
                              style: const TextStyle(
                                fontWeight: FontWeight.bold,
                                color: Color(0xFF0F172A),
                              ),
                            ),
                            if (_items.length > 1)
                              TextButton.icon(
                                onPressed: () => _eliminarItem(idx),
                                icon: const Icon(
                                  Icons.delete_outline,
                                  color: Color(0xFFEF4444),
                                  size: 16,
                                ),
                                label: const Text(
                                  'Eliminar',
                                  style: TextStyle(
                                    color: Color(0xFFEF4444),
                                    fontSize: 12,
                                    fontWeight: FontWeight.bold,
                                  ),
                                ),
                              ),
                          ],
                        ),
                        const Divider(height: 12, color: Color(0xFFF1F5F9)),
                        _buildTextField(
                          label: 'Descripción *',
                          controller: item.descripcionCtrl,
                          requiredField: true,
                        ),
                        const SizedBox(height: 10),
                        Row(
                          children: [
                            Expanded(
                              child: _buildTextField(
                                label: 'Cant. Cajas *',
                                controller: item.cantidadCtrl,
                                keyboardType: TextInputType.number,
                                requiredField: true,
                                onChanged: (_) => item.recalcularPeso(),
                              ),
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: _buildTextField(
                                label: 'Medidas',
                                controller: item.medidasCtrl,
                                placeholder: 'Ej: 50*40*30',
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 10),
                        Row(
                          children: [
                            Expanded(
                              child: _buildTextField(
                                label: 'Peso/Caja (kg)',
                                controller: item.pesoUnitarioCtrl,
                                placeholder: 'Ej: 14.2',
                                keyboardType:
                                    const TextInputType.numberWithOptions(
                                      decimal: true,
                                    ),
                                onChanged: (_) => item.recalcularPeso(),
                              ),
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: _buildTextField(
                                label: 'Peso Total (kg)',
                                controller: item.pesoTotalCtrl,
                                placeholder: 'Ej: 284',
                                keyboardType:
                                    const TextInputType.numberWithOptions(
                                      decimal: true,
                                    ),
                              ),
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: _buildTextField(
                                label: 'CBM Caja(s)',
                                controller: item.cbmCtrl,
                                keyboardType:
                                    const TextInputType.numberWithOptions(
                                      decimal: true,
                                    ),
                              ),
                            ),
                          ],
                        ),
                      ],
                    ),
                  );
                }),
                OutlinedButton(
                  onPressed: _agregarItem,
                  style: OutlinedButton.styleFrom(
                    backgroundColor: Colors.white,
                    foregroundColor: const Color(0xFF0F172A),
                    side: const BorderSide(color: Color(0xFFCBD5E1)),
                    padding: const EdgeInsets.symmetric(vertical: 12),
                  ),
                  child: const Text(
                    '➕ Añadir Otra Caja',
                    style: TextStyle(fontWeight: FontWeight.bold),
                  ),
                ),
              ],
            ),
          ),

          const SizedBox(height: 20),

          ElevatedButton(
            onPressed: _guardando ? null : _enviar,
            style: ElevatedButton.styleFrom(
              backgroundColor: const Color(0xFF0EA5E9),
              foregroundColor: Colors.white,
              padding: const EdgeInsets.symmetric(vertical: 14),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(8),
              ),
            ),
            child: Text(
              _guardando ? '⏳ Guardando...' : '💾 Guardar Factura Manual',
              style: const TextStyle(
                fontSize: 16,
                fontWeight: FontWeight.bold,
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildTextField({
    required String label,
    required TextEditingController controller,
    String? placeholder,
    bool requiredField = false,
    bool highlightBlue = false,
    TextInputType? keyboardType,
    ValueChanged<String>? onChanged,
  }) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          label,
          style: const TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w600,
            color: Color(0xFF475569),
          ),
        ),
        const SizedBox(height: 4),
        TextFormField(
          controller: controller,
          keyboardType: keyboardType,
          onChanged: onChanged,
          style: TextStyle(
            fontSize: 14,
            color: highlightBlue
                ? const Color(0xFF2563EB)
                : const Color(0xFF1E293B),
            fontWeight: highlightBlue ? FontWeight.bold : FontWeight.normal,
          ),
          validator: requiredField
              ? (val) {
                  if (val == null || val.trim().isEmpty) {
                    return 'Campo obligatorio';
                  }
                  return null;
                }
              : null,
          decoration: InputDecoration(
            isDense: true,
            hintText: placeholder,
            filled: true,
            fillColor: Colors.white,
            contentPadding:
                const EdgeInsets.symmetric(horizontal: 10, vertical: 10),
            border: OutlineInputBorder(
              borderRadius: BorderRadius.circular(6),
              borderSide: const BorderSide(color: Color(0xFFCBD5E1)),
            ),
          ),
        ),
      ],
    );
  }
}
