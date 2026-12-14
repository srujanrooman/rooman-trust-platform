import 'dart:convert';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:rooman_trust_vault/core/api_client.dart';
import 'package:rooman_trust_vault/core/biometric_service.dart';
import 'package:rooman_trust_vault/core/secure_storage.dart';
import 'package:rooman_trust_vault/core/vault_controller.dart';
import 'package:rooman_trust_vault/main.dart';

void main() {
  test('VaultController login, lock/biometric unlock, offline cache wipe on 401, and logout', () async {
    bool revoked = false;
    final mockClient = MockClient((req) async {
      final path = req.url.path;
      if (path == '/api/v1/auth/login') {
        return http.Response(
          jsonEncode({'access_token': 'tok_123', 'expires_in': 900}),
          200,
        );
      }
      if (path == '/api/v1/auth/devices/register') {
        return http.Response(jsonEncode({'id': 'dev-1', 'platform': 'windows'}), 201);
      }
      if (path == '/api/v1/vault/items') {
        if (revoked) {
          return http.Response(jsonEncode({'detail': 'revoked'}), 401);
        }
        return http.Response(
          jsonEncode({
            'items': [
              {
                'id': 'item-1',
                'kind': 'credential',
                'name': 'Prod DB',
                'status': 'active',
                'key_ref': 'local-v1',
              }
            ]
          }),
          200,
        );
      }
      if (path == '/api/v1/vault/health') {
        return http.Response(jsonEncode({'health_score': 95}), 200);
      }
      if (path == '/api/v1/auth/devices' ||
          path == '/api/v1/auth/sessions' ||
          path == '/api/v1/security-audit/events') {
        return http.Response(jsonEncode({'items': []}), 200);
      }
      if (path == '/api/v1/auth/mfa/status') {
        return http.Response(jsonEncode({'totp_enabled': false}), 200);
      }
      if (path == '/api/v1/auth/logout') {
        return http.Response('{}', 200);
      }
      return http.Response('{}', 200);
    });

    final storage = InMemorySecureStorage();
    final bio = FakeBiometricService(supported: true, shouldSucceed: true);
    final ctrl = VaultController(
      api: TrustApiClient(client: mockClient),
      storage: storage,
      biometric: bio,
    );

    await ctrl.login(
      email: 'alice@rooman.test',
      password: 'Password!123',
      deviceName: 'Test Windows',
      platform: 'windows',
    );
    expect(ctrl.isAuthenticated, isTrue);
    expect(ctrl.items.length, 1);

    // Lock clears volatile items when offline cache is off
    ctrl.lockApp();
    expect(ctrl.locked, isTrue);
    expect(ctrl.items, isEmpty);

    // Biometric unlock restores access
    expect(await ctrl.unlockWithBiometrics(), isTrue);
    expect(ctrl.locked, isFalse);
    expect(ctrl.items.length, 1);

    // Enable opt-in offline cache, then simulate remote session revocation (401)
    await ctrl.updateSettings(nextOfflineCache: true);
    await ctrl.refreshAll();
    expect(await storage.read('rooman_vault_offline_meta_v1'), isNotNull);

    revoked = true;
    await ctrl.refreshAll();
    expect(ctrl.isAuthenticated, isFalse);
    expect(await storage.read('rooman_vault_offline_meta_v1'), isNull);
    expect(await storage.read('rooman_vault_access_token'), isNull);
  });

  testWidgets('RoomanTrustVaultApp renders Sign In screen when unauthenticated', (tester) async {
    final ctrl = VaultController(
      api: TrustApiClient(client: MockClient((_) async => http.Response('{}', 200))),
      storage: InMemorySecureStorage(),
      biometric: FakeBiometricService(),
    );
    await tester.pumpWidget(RoomanTrustVaultApp(controller: ctrl));
    expect(find.text('ROOMAN TRUST VAULT'), findsOneWidget);
    expect(find.text('Sign In'), findsOneWidget);
  });
}
