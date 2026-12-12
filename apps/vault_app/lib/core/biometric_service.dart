import 'package:local_auth/local_auth.dart';

abstract class BiometricPort {
  Future<bool> isSupported();
  Future<bool> authenticate({required String reason});
}

class LocalAuthBiometricService implements BiometricPort {
  LocalAuthBiometricService() : _auth = LocalAuthentication();

  final LocalAuthentication _auth;

  @override
  Future<bool> isSupported() async {
    try {
      final canCheck = await _auth.canCheckBiometrics;
      final isSupported = await _auth.isDeviceSupported();
      return canCheck || isSupported;
    } catch (_) {
      return false;
    }
  }

  @override
  Future<bool> authenticate({required String reason}) async {
    try {
      return await _auth.authenticate(
        localizedReason: reason,
        options: const AuthenticationOptions(
          biometricOnly: false, // Allows OS PIN/passcode fallback
          stickyAuth: true,
        ),
      );
    } catch (_) {
      return false;
    }
  }
}

class FakeBiometricService implements BiometricPort {
  FakeBiometricService({this.supported = true, this.shouldSucceed = true});

  bool supported;
  bool shouldSucceed;

  @override
  Future<bool> isSupported() async => supported;

  @override
  Future<bool> authenticate({required String reason}) async => shouldSucceed;
}
