import 'package:flutter/material.dart';

import '../config.dart';
import '../models/factura_models.dart';
import '../utils/search_highlight.dart';

/// Tarjeta compacta de alto rendimiento con resaltado en amarillo de factura e ítems coincidentes
class FacturaCard extends StatelessWidget {
  final FacturaModel factura;
  final String? searchQuery;
  final VoidCallback onTap;
  final VoidCallback? onTapFoto;
  final VoidCallback? onTapFirma;
  final ValueChanged<String>? onTapContenedor;
  final ValueChanged<String>? onTapCliente;

  const FacturaCard({
    super.key,
    required this.factura,
    this.searchQuery,
    required this.onTap,
    this.onTapFoto,
    this.onTapFirma,
    this.onTapContenedor,
    this.onTapCliente,
  });

  @override
  Widget build(BuildContext context) {
    final badge = BadgeColors.forEstado(factura.estadoLlegada);
    final estadoTexto = factura.estadoLlegada == 'En Carga'
        ? '🟡 En Carga'
        : factura.estadoLlegada;
    final pesoTotal = factura.pesoTotalFactura;
    final sobrantes = factura.cajasSobrantes;
    final tieneFirmas =
        factura.firmas.isNotEmpty || factura.fotoGuiaFirmadaUrl != null;

    final queryLimpia = searchQuery?.trim() ?? '';
    final facturaResaltada =
        queryLimpia.isNotEmpty && facturaCoincideBusqueda(factura, queryLimpia);
    final numFacturaCoincide =
        queryLimpia.isNotEmpty &&
        textoCoincideBusqueda(factura.numeroFactura, queryLimpia);
    final itemsCoincidentes = queryLimpia.isNotEmpty
        ? factura.items
              .where((it) => itemCoincideBusqueda(it, queryLimpia))
              .toList()
        : const <ItemFacturaModel>[];

    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Material(
        color: facturaResaltada ? const Color(0xFFFEFCE8) : Colors.white,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(14),
          side: BorderSide(
            color: facturaResaltada
                ? const Color(0xFFEAB308)
                : (factura.tieneNota
                      ? const Color(0xFFFACC15)
                      : const Color(0xFFE2E8F0)),
            width: facturaResaltada ? 2.0 : (factura.tieneNota ? 1.5 : 1.0),
          ),
        ),
        child: InkWell(
          borderRadius: BorderRadius.circular(14),
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                // 1. FILA SUPERIOR: N° Factura + Chip Contenedor + Estado
                Row(
                  children: [
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 9,
                        vertical: 4,
                      ),
                      decoration: BoxDecoration(
                        color: numFacturaCoincide
                            ? const Color(0xFFFDE047)
                            : const Color(0xFF0F172A),
                        borderRadius: BorderRadius.circular(8),
                        border: numFacturaCoincide
                            ? Border.all(color: const Color(0xFFCA8A04))
                            : null,
                      ),
                      child: HighlightText(
                        text: '#${factura.numeroFactura}',
                        query: queryLimpia,
                        style: TextStyle(
                          color: numFacturaCoincide
                              ? const Color(0xFF713F12)
                              : Colors.white,
                          fontWeight: FontWeight.w800,
                          fontSize: 14,
                          letterSpacing: 0.2,
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    GestureDetector(
                      onTap: onTapContenedor != null
                          ? () => onTapContenedor!(factura.contenedor)
                          : null,
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 8,
                          vertical: 4,
                        ),
                        decoration: BoxDecoration(
                          color: const Color(0xFFF1F5F9),
                          borderRadius: BorderRadius.circular(8),
                          border: Border.all(color: const Color(0xFFCBD5E1)),
                        ),
                        child: HighlightText(
                          text: '🚢 ${factura.contenedor}',
                          query: queryLimpia,
                          style: const TextStyle(
                            color: Color(0xFF334155),
                            fontWeight: FontWeight.w700,
                            fontSize: 12,
                          ),
                        ),
                      ),
                    ),
                    const Spacer(),
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 10,
                        vertical: 4,
                      ),
                      decoration: BoxDecoration(
                        color: badge.background,
                        borderRadius: BorderRadius.circular(20),
                        border: badge.border != null
                            ? Border.all(color: badge.border!)
                            : null,
                      ),
                      child: Text(
                        estadoTexto,
                        style: TextStyle(
                          color: badge.text,
                          fontSize: 11,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ),
                  ],
                ),

                const SizedBox(height: 10),

                // 2. CLIENTE Y CÓDIGO
                GestureDetector(
                  onTap: onTapCliente != null
                      ? () => onTapCliente!(factura.codigoCliente)
                      : null,
                  child: Row(
                    children: [
                      const Icon(
                        Icons.person_outline_rounded,
                        size: 16,
                        color: Color(0xFF2563EB),
                      ),
                      const SizedBox(width: 5),
                      Expanded(
                        child: HighlightText(
                          text: factura.cliente,
                          query: queryLimpia,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(
                            color: Color(0xFF0F172A),
                            fontWeight: FontWeight.w700,
                            fontSize: 14,
                          ),
                        ),
                      ),
                      const SizedBox(width: 6),
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 7,
                          vertical: 2,
                        ),
                        decoration: BoxDecoration(
                          color: const Color(0xFFEFF6FF),
                          borderRadius: BorderRadius.circular(6),
                        ),
                        child: HighlightText(
                          text: 'Cód: ${factura.codigoCliente}',
                          query: queryLimpia,
                          style: const TextStyle(
                            color: Color(0xFF2563EB),
                            fontWeight: FontWeight.w700,
                            fontSize: 11,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),

                const SizedBox(height: 10),

                // 3. MÉTRICAS DE CAJAS Y CARGA EN BLOQUES COMPACTOS
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 8,
                  ),
                  decoration: BoxDecoration(
                    color: facturaResaltada
                        ? Colors.white.withValues(alpha: 0.85)
                        : const Color(0xFFF8FAFC),
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: Row(
                    children: [
                      _MetricPill(
                        label: 'Esp.',
                        value: '${factura.cantidadEsperada}',
                        color: const Color(0xFF475569),
                      ),
                      _VerticalDivider(),
                      _MetricPill(
                        label: 'Rec.',
                        value: '${factura.cantidadRecibida}',
                        color: const Color(0xFF0284C7),
                      ),
                      if (sobrantes > 0) ...[
                        _VerticalDivider(),
                        _MetricPill(
                          label: 'Sobr.',
                          value: '+$sobrantes',
                          color: const Color(0xFFD97706),
                        ),
                      ],
                      _VerticalDivider(),
                      _MetricPill(
                        label: 'Desp.',
                        value: '${factura.cantidadDespachada}',
                        color: const Color(0xFF059669),
                      ),
                      const Spacer(),
                      Column(
                        crossAxisAlignment: CrossAxisAlignment.end,
                        children: [
                          Text(
                            '\$${factura.montoMercancia}',
                            style: const TextStyle(
                              fontWeight: FontWeight.w800,
                              fontSize: 14,
                              color: Color(0xFF0F172A),
                            ),
                          ),
                          Text(
                            '${factura.cbmTotal} m³${pesoTotal > 0 ? ' • $pesoTotal kg' : ''}',
                            style: const TextStyle(
                              fontSize: 11,
                              color: Color(0xFF64748B),
                              fontWeight: FontWeight.w500,
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),

                // 4. ÍTEMS ESPECÍFIOS QUE COINCIDEN CON LA BÚSQUEDA POR DESCRIPCIÓN
                if (itemsCoincidentes.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(10),
                    decoration: BoxDecoration(
                      color: const Color(0xFFFEF08A),
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(
                        color: const Color(0xFFEAB308),
                        width: 1.5,
                      ),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            const Icon(
                              Icons.manage_search_rounded,
                              size: 16,
                              color: Color(0xFF713F12),
                            ),
                            const SizedBox(width: 5),
                            Text(
                              itemsCoincidentes.length == 1
                                  ? 'Ítem que coincide con tu búsqueda:'
                                  : '${itemsCoincidentes.length} ítems coinciden con tu búsqueda:',
                              style: const TextStyle(
                                fontSize: 11,
                                fontWeight: FontWeight.w800,
                                color: Color(0xFF713F12),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 6),
                        for (final item in itemsCoincidentes)
                          Padding(
                            padding: const EdgeInsets.only(bottom: 4),
                            child: Row(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Container(
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: 6,
                                    vertical: 1,
                                  ),
                                  decoration: BoxDecoration(
                                    color: const Color(0xFF713F12),
                                    borderRadius: BorderRadius.circular(4),
                                  ),
                                  child: Text(
                                    '${item.cantidad}x',
                                    style: const TextStyle(
                                      color: Color(0xFFFEF08A),
                                      fontSize: 11,
                                      fontWeight: FontWeight.w800,
                                    ),
                                  ),
                                ),
                                const SizedBox(width: 6),
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      if (item.descripcionTraducida.isNotEmpty)
                                        HighlightText(
                                          text: item.descripcionTraducida,
                                          query: queryLimpia,
                                          style: const TextStyle(
                                            fontSize: 12,
                                            fontWeight: FontWeight.w700,
                                            color: Color(0xFF422006),
                                          ),
                                        ),
                                      if (item.descripcionOriginal.isNotEmpty)
                                        HighlightText(
                                          text: item.descripcionOriginal,
                                          query: queryLimpia,
                                          style: const TextStyle(
                                            fontSize: 11,
                                            color: Color(0xFF713F12),
                                          ),
                                        ),
                                    ],
                                  ),
                                ),
                              ],
                            ),
                          ),
                      ],
                    ),
                  ),
                ],

                // 5. NOTA DE FALTANTE (SI EXISTE)
                if (factura.tieneNota) ...[
                  const SizedBox(height: 8),
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.symmetric(
                      horizontal: 10,
                      vertical: 6,
                    ),
                    decoration: BoxDecoration(
                      color: const Color(0xFFFEF9C3),
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Text(
                      '⚠️ ${factura.notasFaltante}',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        color: Color(0xFF854D0E),
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ),
                ],

                const SizedBox(height: 10),

                // 6. PIE DE TARJETA: ACCESOS RÁPIDOS A FOTOS/FIRMAS Y CANTIDAD DE CAJAS
                Row(
                  children: [
                    if (factura.fotoFacturaUrl != null && onTapFoto != null)
                      Padding(
                        padding: const EdgeInsets.only(right: 6),
                        child: _QuickChip(
                          icon: Icons.photo_camera_outlined,
                          label: 'Foto',
                          bgColor: const Color(0xFFE0F2FE),
                          textColor: const Color(0xFF0369A1),
                          onTap: onTapFoto!,
                        ),
                      ),
                    if (tieneFirmas && onTapFirma != null)
                      Padding(
                        padding: const EdgeInsets.only(right: 6),
                        child: _QuickChip(
                          icon: Icons.draw_outlined,
                          label: factura.firmas.length > 1
                              ? '${factura.firmas.length} Firmas'
                              : 'Firma',
                          bgColor: const Color(0xFFFEF08A),
                          textColor: const Color(0xFF854D0E),
                          onTap: onTapFirma!,
                        ),
                      ),
                    const Spacer(),
                    Text(
                      '${factura.items.length} ${factura.items.length == 1 ? 'artículo' : 'artículos'}',
                      style: const TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                        color: Color(0xFF64748B),
                      ),
                    ),
                    const SizedBox(width: 4),
                    const Icon(
                      Icons.chevron_right_rounded,
                      size: 18,
                      color: Color(0xFF94A3B8),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _MetricPill extends StatelessWidget {
  final String label;
  final String value;
  final Color color;

  const _MetricPill({
    required this.label,
    required this.value,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 4),
      child: Column(
        children: [
          Text(
            value,
            style: TextStyle(
              fontWeight: FontWeight.w800,
              fontSize: 14,
              color: color,
            ),
          ),
          Text(
            label,
            style: const TextStyle(
              fontSize: 10,
              color: Color(0xFF64748B),
              fontWeight: FontWeight.w600,
            ),
          ),
        ],
      ),
    );
  }
}

class _VerticalDivider extends StatelessWidget {
  @override
  Widget build(BuildContext context) {
    return Container(
      width: 1,
      height: 22,
      margin: const EdgeInsets.symmetric(horizontal: 4),
      color: const Color(0xFFE2E8F0),
    );
  }
}

class _QuickChip extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color bgColor;
  final Color textColor;
  final VoidCallback onTap;

  const _QuickChip({
    required this.icon,
    required this.label,
    required this.bgColor,
    required this.textColor,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        decoration: BoxDecoration(
          color: bgColor,
          borderRadius: BorderRadius.circular(6),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 13, color: textColor),
            const SizedBox(width: 4),
            Text(
              label,
              style: TextStyle(
                color: textColor,
                fontSize: 11,
                fontWeight: FontWeight.w700,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
