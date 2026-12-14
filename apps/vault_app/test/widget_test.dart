import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:rooman_trust_vault/core/api_client.dart';
import 'package:rooman_trust_vault/core/biometric_service.dart';
import 'package:rooman_trust_vault/core/secure_storage.dart';
import 'package:rooman_trust_vault/core/vault_controller.dart';
import 'package:rooman_trust_vault/main.dart';

void main() {
  testWidgets('RoomanTrustVaultApp smoke test', (WidgetTester tester) async {
    final ctrl = VaultController(
      api: TrustApiClient(client: MockClient((_) async => http.Response('{}', 200))),
      storage: InMemorySecureStorage(),
      biometric: FakeBiometricService(),
    );
    await tester.pumpWidget(RoomanTrustVaultApp(controller: ctrl));
    expect(find.text('Sign In'), findsOneWidget);
  });
}
