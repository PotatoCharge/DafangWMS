import 'package:flutter/material.dart';

import '../models/factura_models.dart';

/// Normaliza acentos manteniendo la misma longitud del string para mapear índices exactos
String normalizarSinAcentos(String input) {
  return input
      .toLowerCase()
      .replaceAll('á', 'a')
      .replaceAll('é', 'e')
      .replaceAll('í', 'i')
      .replaceAll('ó', 'o')
      .replaceAll('ú', 'u')
      .replaceAll('ü', 'u');
}

bool textoCoincideBusqueda(String texto, String? query) {
  if (query == null) return false;
  final q = query.trim();
  if (q.isEmpty || texto.isEmpty) return false;
  return normalizarSinAcentos(texto).contains(normalizarSinAcentos(q));
}

bool itemCoincideBusqueda(ItemFacturaModel item, String? query) {
  if (query == null || query.trim().isEmpty) return false;
  return textoCoincideBusqueda(item.descripcionTraducida, query) ||
      textoCoincideBusqueda(item.descripcionOriginal, query);
}

bool facturaCoincideBusqueda(FacturaModel factura, String? query) {
  if (query == null || query.trim().isEmpty) return false;
  if (textoCoincideBusqueda(factura.numeroFactura, query) ||
      textoCoincideBusqueda(factura.cliente, query) ||
      textoCoincideBusqueda(factura.codigoCliente, query) ||
      textoCoincideBusqueda(factura.contenedor, query)) {
    return true;
  }
  return factura.items.any((it) => itemCoincideBusqueda(it, query));
}

/// Widget ultraligero que subraya y resalta en amarillo las coincidencias de búsqueda
class HighlightText extends StatelessWidget {
  final String text;
  final String? query;
  final TextStyle style;
  final TextStyle? highlightStyle;
  final int? maxLines;
  final TextOverflow? overflow;
  final TextAlign? textAlign;

  const HighlightText({
    super.key,
    required this.text,
    required this.query,
    required this.style,
    this.highlightStyle,
    this.maxLines,
    this.overflow,
    this.textAlign,
  });

  @override
  Widget build(BuildContext context) {
    final q = query?.trim() ?? '';
    if (q.isEmpty || text.isEmpty) {
      return Text(
        text,
        style: style,
        maxLines: maxLines,
        overflow: overflow,
        textAlign: textAlign,
      );
    }

    final normText = normalizarSinAcentos(text);
    final normQuery = normalizarSinAcentos(q);

    final firstMatch = normText.indexOf(normQuery);
    if (firstMatch == -1) {
      return Text(
        text,
        style: style,
        maxLines: maxLines,
        overflow: overflow,
        textAlign: textAlign,
      );
    }

    final effectiveHighlightStyle = highlightStyle ??
        style.copyWith(
          backgroundColor: const Color(0xFFFDE047),
          color: const Color(0xFF713F12),
          fontWeight: FontWeight.w900,
          decoration: TextDecoration.underline,
          decorationColor: const Color(0xFFCA8A04),
          decorationThickness: 2.0,
        );

    final spans = <TextSpan>[];
    int start = 0;
    int indexOfHighlight = firstMatch;

    while (indexOfHighlight != -1) {
      if (indexOfHighlight > start) {
        spans.add(
          TextSpan(
            text: text.substring(start, indexOfHighlight),
            style: style,
          ),
        );
      }
      final end = indexOfHighlight + normQuery.length;
      spans.add(
        TextSpan(
          text: text.substring(indexOfHighlight, end),
          style: effectiveHighlightStyle,
        ),
      );
      start = end;
      indexOfHighlight = normText.indexOf(normQuery, start);
    }

    if (start < text.length) {
      spans.add(
        TextSpan(
          text: text.substring(start),
          style: style,
        ),
      );
    }

    return Text.rich(
      TextSpan(children: spans),
      maxLines: maxLines,
      overflow: overflow,
      textAlign: textAlign,
    );
  }
}
