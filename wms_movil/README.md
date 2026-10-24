# DAFANG WMS — Móvil (Android)

Aplicación Android nativa en Flutter (Material 3) optimizada a 60/120 FPS para la gestión móvil de facturas e inventario de DAFANG WMS.

## Requisitos

- Flutter SDK (Dart `^3.13.5`) y Android SDK.

## Ejecución y Compilación

```bash
cd wms_movil
flutter pub get
flutter run
```

Compilar APK de producción (con compilación AOT e Impeller para máxima fluidez):

```bash
flutter build apk --release
```

## Estructura

```text
wms_movil/
  android/                            # Proyecto nativo Android (única plataforma activa)
  lib/
    config.dart                       # URL del backend, paginación y paleta de estados
    main.dart                         # Punto de entrada y navegación de sesión
    models/
      factura_models.dart             # Modelos de Factura, Ítem, Sesión, Clientes y Fotos Huérfanas
    services/
      api_service.dart                # Cliente HTTP persistente (Keep-Alive, gzip, Bearer + Cookies + CSRF)
    utils/
      search_highlight.dart           # Resaltado en amarillo (insensible a tildes/mayúsculas)
    screens/
      login_screen.dart               # Inicio de sesión y selector rápido de servidor API
      facturas_screen.dart            # Listado virtualizado, filtros por chips y paginación flotante
    widgets/
      factura_card.dart               # Tarjeta compacta con subrayado amarillo de factura e ítems
      factura_detalle_sheet.dart      # Bottom sheet con detalle, edición móvil y fotos huérfanas
      formulario_factura_manual.dart  # Creación manual de factura con autocompletado de clientes
      visor_imagenes_modal.dart       # Visor de fotos y firmas con zoom/rotación a 120 FPS
  test/
    widget_test.dart                  # Pruebas de widgets y resaltado de búsqueda
```
