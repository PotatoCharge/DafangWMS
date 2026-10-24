import 'package:flutter/material.dart';

class AppConfig {
  /// URL por defecto del servidor de producción (DEPLOY.md / README.md)
  static const String defaultBackendUrl = 'https://dafang.felgve.com';

  /// URL para emulador Android apuntando al localhost del PC
  static const String emulatorBackendUrl = 'http://10.0.2.2:8000';

  /// Cantidad de facturas por página (igual a POR_PAGINA en stores/data.js)
  static const int porPagina = 20;

  /// Estados disponibles de una factura (igual a FacturasModulo.vue y TarjetaFactura.vue)
  static const List<String> estadosFactura = [
    'En Tránsito',
    'Por Confirmar',
    'Llegada Parcial',
    'No Recibido',
    'Recibida',
    'En Carga',
    'Despacho Parcial',
    'Entregado',
  ];
}

class BadgeColors {
  final Color background;
  final Color text;
  final Color? border;

  const BadgeColors({
    required this.background,
    required this.text,
    this.border,
  });

  /// Replica exactamente los colores de estado de TarjetaFactura.vue
  static BadgeColors forEstado(String estado) {
    switch (estado) {
      case 'En Tránsito':
        return const BadgeColors(
          background: Color(0xFFFEF08A),
          text: Color(0xFF854D0E),
        );
      case 'Por Confirmar':
        return const BadgeColors(
          background: Color(0xFFBAE6FD),
          text: Color(0xFF075985),
        );
      case 'Llegada Parcial':
        return const BadgeColors(
          background: Color(0xFFFFEDD5),
          text: Color(0xFFC2410C),
        );
      case 'No Recibido':
        return const BadgeColors(
          background: Color(0xFFFEE2E2),
          text: Color(0xFF991B1B),
          border: Color(0xFFF87171),
        );
      case 'Recibida':
        return const BadgeColors(
          background: Color(0xFFBBF7D0),
          text: Color(0xFF166534),
        );
      case 'En Carga':
        return const BadgeColors(
          background: Color(0xFFFEF3C7),
          text: Color(0xFFB45309),
          border: Color(0xFFF59E0B),
        );
      case 'Entregado':
        return const BadgeColors(
          background: Color(0xFFBBF7D0),
          text: Color(0xFF166534),
        );
      case 'Despacho Parcial':
        return const BadgeColors(
          background: Color(0xFFF3E8FF),
          text: Color(0xFF7E22CE),
        );
      default:
        return const BadgeColors(
          background: Color(0xFFE2E8F0),
          text: Color(0xFF475569),
        );
    }
  }
}
