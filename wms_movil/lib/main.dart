import 'package:flutter/material.dart';

import 'screens/facturas_screen.dart';
import 'screens/login_screen.dart';
import 'services/api_service.dart';

void main() {
  runApp(const DafangWmsApp());
}

class DafangWmsApp extends StatefulWidget {
  const DafangWmsApp({super.key});

  @override
  State<DafangWmsApp> createState() => _DafangWmsAppState();
}

class _DafangWmsAppState extends State<DafangWmsApp> {
  late final ApiService _api;

  @override
  void initState() {
    super.initState();
    _api = ApiService();
    _api.onSessionExpired = () {
      if (mounted) {
        setState(() {});
      }
    };
  }

  Future<void> _cerrarSesion() async {
    await _api.logout();
    if (mounted) {
      setState(() {});
    }
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'DAFANG WMS',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        useMaterial3: true,
        scaffoldBackgroundColor: const Color(0xFFF1F5F9),
        colorScheme: ColorScheme.fromSeed(
          seedColor: const Color(0xFF0EA5E9),
          primary: const Color(0xFF0EA5E9),
          secondary: const Color(0xFF2563EB),
          surface: Colors.white,
        ),
      ),
      home: !_api.autenticado
          ? LoginScreen(
              api: _api,
              onLoginSuccess: () {
                setState(() {});
              },
            )
          : FacturasScreen(
              api: _api,
              onLogout: _cerrarSesion,
            ),
    );
  }
}
