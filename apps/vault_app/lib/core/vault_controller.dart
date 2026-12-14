import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'api_client.dart';
import 'biometric_service.dart';
import 'secure_storage.dart';

class VaultController extends ChangeNotifier {
  VaultController({
    required this.api,
    required this.storage,
    required this.biometric,
  });

  final TrustApiClient api;
  final SecureStoragePort storage;
  final BiometricPort biometric;

  static const _tokenKey = 'rooman_vault_access_token';
  static const _expiryKey = 'rooman_vault_token_expiry_ms';
  static const _offlineMetaKey = 'rooman_vault_offline_meta_v1';
  static const _prefsKey = 'rooman_vault_prefs_v1';

  String apiBaseUrl = 'http://127.0.0.1:8000';
  String? _accessToken;
  DateTime? _tokenExpiry;
  String? userEmail;
  bool locked = false;
  bool biometricEnabled = false;
  bool offlineMetadataCacheEnabled = false; // Conservative default: OFF
  int autoLockSeconds = 180;
  int clipboardClearSeconds = 30;

  bool loading = false;
  String? errorMessage;

  List<Map<String, dynamic>> items = [];
  Map<String, dynamic>? health;
  List<Map<String, dynamic>> devices = [];
  List<Map<String, dynamic>> sessions = [];
  List<Map<String, dynamic>> securityEvents = [];
  Map<String, dynamic>? mfaStatus;
  Set<String> favoriteIds = {};
  List<String> recentIds = [];

  Timer? _inactivityTimer;
  Timer? _clipboardTimer;

  bool get isAuthenticated =>
      _accessToken != null &&
      _tokenExpiry != null &&
      DateTime.now().isBefore(_tokenExpiry!);

  Future<void> init() async {
    final prefsRaw = await storage.read(_prefsKey);
    if (prefsRaw != null) {
      final p = jsonDecode(prefsRaw) as Map<String, dynamic>;
      apiBaseUrl = (p['apiBaseUrl'] as String?) ?? apiBaseUrl;
      biometricEnabled = (p['biometricEnabled'] as bool?) ?? false;
      offlineMetadataCacheEnabled = (p['offlineMetadataCacheEnabled'] as bool?) ?? false;
      autoLockSeconds = (p['autoLockSeconds'] as int?) ?? 180;
      clipboardClearSeconds = (p['clipboardClearSeconds'] as int?) ?? 30;
      favoriteIds = Set<String>.from((p['favoriteIds'] as List?) ?? []);
      recentIds = List<String>.from((p['recentIds'] as List?) ?? []);
    }

    final tok = await storage.read(_tokenKey);
    final expStr = await storage.read(_expiryKey);
    if (tok != null && expStr != null) {
      final exp = DateTime.fromMillisecondsSinceEpoch(int.tryParse(expStr) ?? 0);
      if (DateTime.now().isBefore(exp)) {
        _accessToken = tok;
        _tokenExpiry = exp;
        if (biometricEnabled) {
          locked = true;
        } else {
          await refreshAll();
        }
      } else {
        await storage.delete(_tokenKey);
        await storage.delete(_expiryKey);
      }
    }
    notifyListeners();
  }

  void recordActivity() {
    _inactivityTimer?.cancel();
    if (!isAuthenticated || locked) return;
    _inactivityTimer = Timer(Duration(seconds: autoLockSeconds), () {
      lockApp();
    });
  }

  void lockApp() {
    locked = true;
    _inactivityTimer?.cancel();
    // Clear decrypted/volatile items from memory on lock if offline cache is off
    if (!offlineMetadataCacheEnabled) {
      items = [];
    }
    notifyListeners();
  }

  Future<bool> unlockWithBiometrics() async {
    final ok = await biometric.authenticate(
      reason: 'Unlock Rooman Trust Vault',
    );
    if (ok) {
      locked = false;
      recordActivity();
      await refreshAll();
      notifyListeners();
    }
    return ok;
  }

  Future<void> login({
    required String email,
    required String password,
    String? totpCode,
    required String deviceName,
    required String platform,
  }) async {
    loading = true;
    errorMessage = null;
    notifyListeners();
    try {
      final res = await api.login(apiBaseUrl, email: email, password: password, totpCode: totpCode);
      final token = res['access_token'] as String;
      final expiresIn = (res['expires_in'] as int?) ?? 900;
      final exp = DateTime.now().add(Duration(seconds: expiresIn));
      _accessToken = token;
      _tokenExpiry = exp;
      userEmail = email;
      locked = false;
      await storage.write(_tokenKey, token);
      await storage.write(_expiryKey, exp.millisecondsSinceEpoch.toString());

      await api.registerDevice(
        apiBaseUrl,
        token,
        deviceName: deviceName,
        platform: platform,
        fingerprint: 'rtv-$platform-${email.hashCode.abs()}',
        biometricEnabled: biometricEnabled,
      );
      recordActivity();
      await refreshAll();
    } catch (e) {
      errorMessage = e.toString();
      rethrow;
    } finally {
      loading = false;
      notifyListeners();
    }
  }

  Future<void> logout() async {
    final tok = _accessToken;
    if (tok != null) {
      try {
        await api.logout(apiBaseUrl, tok);
      } catch (_) {}
    }
    _inactivityTimer?.cancel();
    _clipboardTimer?.cancel();
    _accessToken = null;
    _tokenExpiry = null;
    locked = false;
    items = [];
    health = null;
    devices = [];
    sessions = [];
    securityEvents = [];
    await storage.delete(_tokenKey);
    await storage.delete(_expiryKey);
    await storage.delete(_offlineMetaKey);
    notifyListeners();
  }

  Future<void> refreshAll() async {
    final tok = _accessToken;
    if (tok == null || !isAuthenticated || locked) return;
    try {
      items = await api.listVaultItems(apiBaseUrl, tok);
      if (offlineMetadataCacheEnabled) {
        await storage.write(
          _offlineMetaKey,
          jsonEncode({
            'cachedAtMs': DateTime.now().millisecondsSinceEpoch,
            'items': items,
          }),
        );
      }
      health = await api.getVaultHealth(apiBaseUrl, tok).catchError((_) => <String, dynamic>{});
      devices = await api.listDevices(apiBaseUrl, tok).catchError((_) => <Map<String, dynamic>>[]);
      sessions =
          await api.listSessions(apiBaseUrl, tok).catchError((_) => <Map<String, dynamic>>[]);
      securityEvents = await api
          .listSecurityEvents(apiBaseUrl, tok)
          .catchError((_) => <Map<String, dynamic>>[]);
      mfaStatus =
          await api.getMfaStatus(apiBaseUrl, tok).catchError((_) => <String, dynamic>{});
      errorMessage = null;
    } on ApiException catch (e) {
      if (e.status == 401 || e.status == 403) {
        // Remote revocation detected -> wipe offline cache and session immediately
        await logout();
        errorMessage = 'Session revoked or expired. Please sign in again.';
      } else {
        errorMessage = e.message;
      }
    } catch (e) {
      if (offlineMetadataCacheEnabled) {
        final raw = await storage.read(_offlineMetaKey);
        if (raw != null) {
          final parsed = jsonDecode(raw) as Map<String, dynamic>;
          final cachedAt = (parsed['cachedAtMs'] as int?) ?? 0;
          if (DateTime.now().millisecondsSinceEpoch - cachedAt < 3600 * 1000) {
            items = List<Map<String, dynamic>>.from(parsed['items'] as List);
            errorMessage = 'Offline mode: showing encrypted metadata cache only.';
            notifyListeners();
            return;
          }
        }
      }
      errorMessage = e.toString();
    }
    notifyListeners();
  }

  Future<String> revealSecret(String itemId, String justification) async {
    final tok = _accessToken;
    if (tok == null) throw ApiException(401, 'Not authenticated');
    recordActivity();
    final res = await api.revealVaultItem(apiBaseUrl, tok, itemId, justification);
    recentIds = [itemId, ...recentIds.where((id) => id != itemId)].take(10).toList();
    await _savePrefs();
    notifyListeners();
    return res['secret'] as String;
  }

  Future<void> stepUp({String? password, String? totpCode}) async {
    final tok = _accessToken;
    if (tok == null) throw ApiException(401, 'Not authenticated');
    await api.stepUp(apiBaseUrl, tok, password: password, totpCode: totpCode);
  }

  Future<void> copyWithBestEffortClear(String secret) async {
    await Clipboard.setData(ClipboardData(text: secret));
    _clipboardTimer?.cancel();
    _clipboardTimer = Timer(Duration(seconds: clipboardClearSeconds), () {
      Clipboard.setData(const ClipboardData(text: ''));
    });
  }

  Future<void> toggleFavorite(String itemId) async {
    if (favoriteIds.contains(itemId)) {
      favoriteIds.remove(itemId);
    } else {
      favoriteIds.add(itemId);
    }
    await _savePrefs();
    notifyListeners();
  }

  Future<void> createItem({
    required String kind,
    required String name,
    required String secretValue,
    String? description,
  }) async {
    final tok = _accessToken;
    if (tok == null) throw ApiException(401, 'Not authenticated');
    recordActivity();
    await api.createVaultItem(
      apiBaseUrl,
      tok,
      kind: kind,
      name: name,
      secretValue: secretValue,
      description: description,
    );
    await refreshAll();
  }

  Future<void> rotateItem(String itemId, String newSecret) async {
    final tok = _accessToken;
    if (tok == null) throw ApiException(401, 'Not authenticated');
    recordActivity();
    await api.rotateVaultItem(apiBaseUrl, tok, itemId, newSecret);
    await refreshAll();
  }

  Future<void> archiveItem(String itemId) async {
    final tok = _accessToken;
    if (tok == null) throw ApiException(401, 'Not authenticated');
    recordActivity();
    await api.archiveVaultItem(apiBaseUrl, tok, itemId);
    await refreshAll();
  }

  Future<List<Map<String, dynamic>>> fetchVersions(String itemId) async {
    final tok = _accessToken;
    if (tok == null) throw ApiException(401, 'Not authenticated');
    return api.listItemVersions(apiBaseUrl, tok, itemId);
  }

  Future<void> restoreVersion(String itemId, int versionNo) async {
    final tok = _accessToken;
    if (tok == null) throw ApiException(401, 'Not authenticated');
    recordActivity();
    await api.restoreItemVersion(apiBaseUrl, tok, itemId, versionNo);
    await refreshAll();
  }

  Future<void> requestItemAccess(String itemId, String justification) async {
    final tok = _accessToken;
    if (tok == null) throw ApiException(401, 'Not authenticated');
    recordActivity();
    await api.requestAccess(apiBaseUrl, tok, itemId, justification);
  }

  Future<Map<String, dynamic>> generatePassword({int length = 20}) async {
    final tok = _accessToken;
    if (tok == null) throw ApiException(401, 'Not authenticated');
    recordActivity();
    return api.generatePassword(apiBaseUrl, tok, length: length);
  }

  Future<void> revokeDevice(String deviceId) async {
    final tok = _accessToken;
    if (tok == null) throw ApiException(401, 'Not authenticated');
    recordActivity();
    await api.revokeDevice(apiBaseUrl, tok, deviceId);
    await refreshAll();
  }

  Future<void> revokeSession(String sessionId) async {
    final tok = _accessToken;
    if (tok == null) throw ApiException(401, 'Not authenticated');
    recordActivity();
    await api.revokeSession(apiBaseUrl, tok, sessionId);
    await refreshAll();
  }

  Future<void> updateSettings({
    String? nextBaseUrl,
    bool? nextBiometric,
    bool? nextOfflineCache,
    int? nextAutoLockSeconds,
    int? nextClipboardClearSeconds,
  }) async {
    if (nextBaseUrl != null) apiBaseUrl = nextBaseUrl.trim();
    if (nextBiometric != null) biometricEnabled = nextBiometric;
    if (nextOfflineCache != null) {
      offlineMetadataCacheEnabled = nextOfflineCache;
      if (!offlineMetadataCacheEnabled) {
        await storage.delete(_offlineMetaKey);
      }
    }
    if (nextAutoLockSeconds != null) autoLockSeconds = nextAutoLockSeconds;
    if (nextClipboardClearSeconds != null) clipboardClearSeconds = nextClipboardClearSeconds;
    await _savePrefs();
    notifyListeners();
  }

  Future<void> _savePrefs() async {
    await storage.write(
      _prefsKey,
      jsonEncode({
        'apiBaseUrl': apiBaseUrl,
        'biometricEnabled': biometricEnabled,
        'offlineMetadataCacheEnabled': offlineMetadataCacheEnabled,
        'autoLockSeconds': autoLockSeconds,
        'clipboardClearSeconds': clipboardClearSeconds,
        'favoriteIds': favoriteIds.toList(),
        'recentIds': recentIds,
      }),
    );
  }

  @override
  void dispose() {
    _inactivityTimer?.cancel();
    _clipboardTimer?.cancel();
    super.dispose();
  }
}
