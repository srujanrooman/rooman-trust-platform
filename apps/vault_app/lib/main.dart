import 'package:flutter/material.dart';
import 'core/api_client.dart';
import 'core/biometric_service.dart';
import 'core/secure_storage.dart';
import 'core/theme.dart';
import 'core/vault_controller.dart';
import 'screens/home_shell.dart';
import 'screens/login_screen.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  final controller = VaultController(
    api: TrustApiClient(),
    storage: NativeSecureStorage(),
    biometric: LocalAuthBiometricService(),
  );
  controller.init();
  runApp(RoomanTrustVaultApp(controller: controller));
}

class RoomanTrustVaultApp extends StatelessWidget {
  const RoomanTrustVaultApp({super.key, required this.controller});
  final VaultController controller;

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: controller,
      builder: (context, _) {
        final showHome = controller.isAuthenticated && !controller.locked;
        return MaterialApp(
          title: 'Rooman Trust Vault',
          debugShowCheckedModeBanner: false,
          theme: buildRoomanTheme(),
          home: showHome
              ? HomeShell(controller: controller)
              : LoginScreen(controller: controller),
        );
      },
    );
  }
}
