import 'dart:math' as math;
import 'package:flutter/material.dart';

class _ViewerTransform {
  final double zoomScale;
  final Offset panOffset;
  final int rotacionCuartos;

  const _ViewerTransform({
    this.zoomScale = 1.0,
    this.panOffset = Offset.zero,
    this.rotacionCuartos = 0,
  });

  _ViewerTransform copyWith({
    double? zoomScale,
    Offset? panOffset,
    int? rotacionCuartos,
  }) {
    return _ViewerTransform(
      zoomScale: zoomScale ?? this.zoomScale,
      panOffset: panOffset ?? this.panOffset,
      rotacionCuartos: rotacionCuartos ?? this.rotacionCuartos,
    );
  }
}

/// Replica el Visor Global de Imágenes con ValueNotifier para 120 FPS sin reconstruir Image.network
class VisorImagenesModal extends StatefulWidget {
  final String imageUrl;
  final Map<String, String> headers;
  final String? titulo;

  const VisorImagenesModal({
    super.key,
    required this.imageUrl,
    required this.headers,
    this.titulo,
  });

  static Future<void> mostrar(
    BuildContext context, {
    required String imageUrl,
    required Map<String, String> headers,
    String? titulo,
  }) {
    if (imageUrl.trim().isEmpty) return Future.value();
    return showGeneralDialog(
      context: context,
      barrierDismissible: true,
      barrierLabel: 'Cerrar visor',
      barrierColor: Colors.black.withValues(alpha: 0.88),
      transitionDuration: const Duration(milliseconds: 160),
      pageBuilder: (ctx, anim1, anim2) {
        return VisorImagenesModal(
          imageUrl: imageUrl,
          headers: headers,
          titulo: titulo,
        );
      },
    );
  }

  @override
  State<VisorImagenesModal> createState() => _VisorImagenesModalState();
}

class _VisorImagenesModalState extends State<VisorImagenesModal> {
  final ValueNotifier<_ViewerTransform> _transform =
      ValueNotifier(const _ViewerTransform());
  double _baseScaleFactor = 1.0;

  @override
  void dispose() {
    _transform.dispose();
    super.dispose();
  }

  void _cambiarZoom(double delta) {
    final actual = _transform.value;
    final nuevo = (actual.zoomScale + delta).clamp(0.5, 5.0);
    final redondeado = (nuevo * 100).roundToDouble() / 100;
    _transform.value = actual.copyWith(
      zoomScale: redondeado,
      panOffset: redondeado <= 1.0 ? Offset.zero : actual.panOffset,
    );
  }

  void _resetearZoom() {
    _transform.value = const _ViewerTransform();
  }

  void _rotarImagen() {
    final actual = _transform.value;
    _transform.value = actual.copyWith(
      rotacionCuartos: (actual.rotacionCuartos + 1) % 4,
    );
  }

  void _alternarZoomDobleToque() {
    final actual = _transform.value;
    if (actual.zoomScale > 1.0) {
      _transform.value = actual.copyWith(
        zoomScale: 1.0,
        panOffset: Offset.zero,
      );
    } else {
      _transform.value = actual.copyWith(zoomScale: 2.5);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.transparent,
      body: SafeArea(
        child: Column(
          children: [
            // Sugerencia superior (viewer-hint)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
              child: Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
                decoration: BoxDecoration(
                  color: const Color(0xFF0F172A).withValues(alpha: 0.78),
                  borderRadius: BorderRadius.circular(20),
                ),
                child: const Text(
                  '💡 Pellizca para Zoom • Doble toque 2.5x • Arrastra para moverte',
                  textAlign: TextAlign.center,
                  style: TextStyle(
                    color: Color(0xFFCBD5E1),
                    fontSize: 12,
                  ),
                ),
              ),
            ),

            // Escenario de imagen interactiva (Image.network se construye una sola vez en `child`)
            Expanded(
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onDoubleTap: _alternarZoomDobleToque,
                onScaleStart: (_) {
                  _baseScaleFactor = _transform.value.zoomScale;
                },
                onScaleUpdate: (details) {
                  final actual = _transform.value;
                  if (details.pointerCount >= 2) {
                    final nuevo =
                        (_baseScaleFactor * details.scale).clamp(0.5, 5.0);
                    _transform.value = actual.copyWith(
                      zoomScale: (nuevo * 100).roundToDouble() / 100,
                    );
                  } else {
                    _transform.value = actual.copyWith(
                      panOffset: actual.panOffset + details.focalPointDelta,
                    );
                  }
                },
                onScaleEnd: (_) {
                  final actual = _transform.value;
                  if (actual.zoomScale <= 1.0) {
                    if (actual.panOffset.dy.abs() > 120) {
                      Navigator.of(context).pop();
                      return;
                    }
                    _transform.value = actual.copyWith(panOffset: Offset.zero);
                  }
                },
                child: Center(
                  child: ValueListenableBuilder<_ViewerTransform>(
                    valueListenable: _transform,
                    child: RepaintBoundary(
                      child: Padding(
                        padding: const EdgeInsets.all(16),
                        child: Image.network(
                          widget.imageUrl,
                          headers: widget.headers,
                          fit: BoxFit.contain,
                          filterQuality: FilterQuality.medium,
                          loadingBuilder: (ctx, child, progress) {
                            if (progress == null) return child;
                            return Container(
                              padding: const EdgeInsets.all(32),
                              decoration: BoxDecoration(
                                color: const Color(0xFF0F172A),
                                borderRadius: BorderRadius.circular(12),
                              ),
                              child: const Column(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  CircularProgressIndicator(
                                    color: Color(0xFF38BDF8),
                                  ),
                                  SizedBox(height: 12),
                                  Text(
                                    'Cargando imagen...',
                                    style: TextStyle(color: Colors.white),
                                  ),
                                ],
                              ),
                            );
                          },
                          errorBuilder: (ctx, err, stack) {
                            return Container(
                              padding: const EdgeInsets.all(24),
                              margin: const EdgeInsets.all(24),
                              decoration: BoxDecoration(
                                color: const Color(0xFF1E293B),
                                borderRadius: BorderRadius.circular(12),
                                border: Border.all(
                                  color: const Color(0xFFEF4444),
                                ),
                              ),
                              child: const Column(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  Icon(
                                    Icons.broken_image_outlined,
                                    color: Color(0xFFF87171),
                                    size: 48,
                                  ),
                                  SizedBox(height: 10),
                                  Text(
                                    'No se pudo cargar la imagen o no tienes permiso para verla.',
                                    textAlign: TextAlign.center,
                                    style: TextStyle(
                                      color: Colors.white,
                                      fontSize: 14,
                                    ),
                                  ),
                                ],
                              ),
                            );
                          },
                        ),
                      ),
                    ),
                    builder: (context, t, cachedImageChild) {
                      return Transform.translate(
                        offset: t.panOffset,
                        child: Transform.scale(
                          scale: t.zoomScale,
                          child: Transform.rotate(
                            angle: t.rotacionCuartos * (math.pi / 2),
                            child: cachedImageChild,
                          ),
                        ),
                      );
                    },
                  ),
                ),
              ),
            ),

            // Botonera ergonómica inferior
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 8, 12, 18),
              child: Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 10, vertical: 10),
                decoration: BoxDecoration(
                  color: const Color(0xFF0F172A).withValues(alpha: 0.94),
                  borderRadius: BorderRadius.circular(14),
                  border: Border.all(color: const Color(0xFF334155)),
                ),
                child: Wrap(
                  alignment: WrapAlignment.center,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  spacing: 6,
                  runSpacing: 6,
                  children: [
                    _ZoomButton(
                      label: '➖',
                      tooltip: 'Alejar',
                      onTap: () => _cambiarZoom(-0.25),
                    ),
                    ValueListenableBuilder<_ViewerTransform>(
                      valueListenable: _transform,
                      builder: (context, t, _) {
                        return Container(
                          constraints: const BoxConstraints(minWidth: 52),
                          alignment: Alignment.center,
                          child: Text(
                            '${(t.zoomScale * 100).round()}%',
                            style: const TextStyle(
                              color: Color(0xFF38BDF8),
                              fontWeight: FontWeight.bold,
                              fontSize: 14,
                            ),
                          ),
                        );
                      },
                    ),
                    _ZoomButton(
                      label: '➕',
                      tooltip: 'Acercar',
                      onTap: () => _cambiarZoom(0.25),
                    ),
                    _ZoomButton(
                      label: '🔄 1:1',
                      tooltip: 'Tamaño original (1:1)',
                      onTap: _resetearZoom,
                    ),
                    _ZoomButton(
                      label: '↻ Rotar',
                      tooltip: 'Rotar 90°',
                      onTap: _rotarImagen,
                    ),
                    _ZoomButton(
                      label: '✖ Cerrar',
                      tooltip: 'Cerrar',
                      isDanger: true,
                      onTap: () => Navigator.of(context).pop(),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _ZoomButton extends StatelessWidget {
  final String label;
  final String tooltip;
  final VoidCallback onTap;
  final bool isDanger;

  const _ZoomButton({
    required this.label,
    required this.tooltip,
    required this.onTap,
    this.isDanger = false,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        decoration: BoxDecoration(
          color: isDanger ? const Color(0xFFEF4444) : const Color(0xFF1E293B),
          borderRadius: BorderRadius.circular(20),
          border: Border.all(
            color: isDanger
                ? const Color(0xFFF87171)
                : const Color(0xFF475569),
          ),
        ),
        child: Text(
          label,
          style: const TextStyle(
            color: Color(0xFFF8FAFC),
            fontSize: 13,
            fontWeight: FontWeight.bold,
          ),
        ),
      ),
    );
  }
}
