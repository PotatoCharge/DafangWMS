import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:wms_movil/main.dart';
import 'package:wms_movil/models/factura_models.dart';
import 'package:wms_movil/utils/search_highlight.dart';
import 'package:wms_movil/widgets/factura_card.dart';

void main() {
  testWidgets('Renderiza la pantalla de Login de DAFANG WMS al iniciar', (
    WidgetTester tester,
  ) async {
    await tester.pumpWidget(const DafangWmsApp());

    expect(find.text('DAFANG WMS'), findsOneWidget);
    expect(find.text('Ingresar al Sistema'), findsOneWidget);
  });

  testWidgets('FacturaCard resalta la factura y el ítem que coincide con la búsqueda', (
    WidgetTester tester,
  ) async {
    const factura = FacturaModel(
      id: 1,
      numeroFactura: '9602',
      contenedor: '262',
      cliente: 'Importadora Sol',
      codigoCliente: '63218',
      montoMercancia: 150.0,
      cbmTotal: 2.5,
      cantidadEsperada: 10,
      cantidadRecibida: 10,
      cantidadDespachada: 0,
      estadoLlegada: 'En Almacén',
      estadoPago: 'Pendiente',
      firmas: [],
      items: [
        ItemFacturaModel(
          id: 101,
          cantidad: 4,
          cantidadRecibida: 4,
          descripcionTraducida: 'Audífonos Bluetooth',
          descripcionOriginal: 'Bluetooth Headphones',
          medidasCaja: '40x30x20',
          cbmCaja: 0.24,
          pesoUnitario: 5.0,
          pesoTotal: 20.0,
        ),
      ],
    );

    expect(facturaCoincideBusqueda(factura, 'audifonos'), isTrue);
    expect(itemCoincideBusqueda(factura.items.first, 'audifonos'), isTrue);

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: FacturaCard(
            factura: factura,
            searchQuery: 'audifonos',
            onTap: () {},
          ),
        ),
      ),
    );

    expect(find.text('Ítem que coincide con tu búsqueda:'), findsOneWidget);
  });
}
