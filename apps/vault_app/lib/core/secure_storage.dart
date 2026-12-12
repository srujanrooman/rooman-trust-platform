import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Platform-backed secure storage port:
/// - Android: Android Keystore + EncryptedSharedPreferences
/// - iOS / macOS: Apple Keychain
/// - Windows: DPAPI / Windows Credential Manager
/// - Linux: Secret Service (libsecret)
abstract class SecureStoragePort {
  Future<String?> read(String key);
  Future<void> write(String key, String value);
  Future<void> delete(String key);
  Future<void> deleteAll();
}

class NativeSecureStorage implements SecureStoragePort {
  NativeSecureStorage()
      : _storage = const FlutterSecureStorage(
          aOptions: AndroidOptions(encryptedSharedPreferences: true),
          iOptions: IOSOptions(accessibility: KeychainAccessibility.first_unlock_this_device),
          mOptions: MacOsOptions(accessibility: KeychainAccessibility.first_unlock_this_device),
        );

  final FlutterSecureStorage _storage;

  @override
  Future<String?> read(String key) => _storage.read(key: key);

  @override
  Future<void> write(String key, String value) => _storage.write(key: key, value: value);

  @override
  Future<void> delete(String key) => _storage.delete(key: key);

  @override
  Future<void> deleteAll() => _storage.deleteAll();
}

class InMemorySecureStorage implements SecureStoragePort {
  final Map<String, String> _mem = {};

  @override
  Future<String?> read(String key) async => _mem[key];

  @override
  Future<void> write(String key, String value) async {
    _mem[key] = value;
  }

  @override
  Future<void> delete(String key) async {
    _mem.remove(key);
  }

  @override
  Future<void> deleteAll() async {
    _mem.clear();
  }
}
