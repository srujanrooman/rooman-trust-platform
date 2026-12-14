import 'dart:convert';
import 'package:http/http.dart' as http;

class ApiException implements Exception {
  ApiException(this.status, this.message);
  final int status;
  final String message;

  @override
  String toString() => 'ApiException($status): $message';
}

class TrustApiClient {
  TrustApiClient({http.Client? client}) : _client = client ?? http.Client();

  final http.Client _client;

  Future<dynamic> _request(
    String baseUrl,
    String method,
    String path, {
    String? token,
    Map<String, dynamic>? body,
  }) async {
    final cleanBase = baseUrl.replaceAll(RegExp(r'/+$'), '');
    final uri = Uri.parse('$cleanBase$path');
    final headers = <String, String>{
      'Accept': 'application/json',
      if (token != null) 'Authorization': 'Bearer $token',
      if (body != null) 'Content-Type': 'application/json',
    };

    final encoded = body != null ? jsonEncode(body) : null;
    late http.Response resp;
    switch (method) {
      case 'GET':
        resp = await _client.get(uri, headers: headers);
        break;
      case 'POST':
        resp = await _client.post(uri, headers: headers, body: encoded);
        break;
      case 'PATCH':
        resp = await _client.patch(uri, headers: headers, body: encoded);
        break;
      case 'DELETE':
        resp = await _client.delete(uri, headers: headers);
        break;
      default:
        throw ArgumentError('Unsupported method $method');
    }

    if (resp.statusCode >= 400) {
      String detail = 'HTTP ${resp.statusCode}';
      try {
        final decoded = jsonDecode(resp.body) as Map<String, dynamic>;
        detail = (decoded['detail'] ?? decoded['title'] ?? detail).toString();
      } catch (_) {}
      throw ApiException(resp.statusCode, detail);
    }
    if (resp.statusCode == 204 || resp.body.isEmpty) return null;
    return jsonDecode(resp.body);
  }

  Future<Map<String, dynamic>> login(
    String baseUrl, {
    required String email,
    required String password,
    String? totpCode,
  }) async {
    final res = await _request(baseUrl, 'POST', '/api/v1/auth/login', body: {
      'email': email,
      'password': password,
      if (totpCode != null && totpCode.isNotEmpty) 'totp_code': totpCode,
    });
    return Map<String, dynamic>.from(res as Map);
  }

  Future<Map<String, dynamic>> stepUp(
    String baseUrl,
    String token, {
    String? password,
    String? totpCode,
  }) async {
    final res = await _request(baseUrl, 'POST', '/api/v1/auth/step-up', token: token, body: {
      if (password != null && password.isNotEmpty) 'password': password,
      if (totpCode != null && totpCode.isNotEmpty) 'totp_code': totpCode,
    });
    return Map<String, dynamic>.from(res as Map);
  }

  Future<void> logout(String baseUrl, String token) async {
    await _request(baseUrl, 'POST', '/api/v1/auth/logout', token: token);
  }

  Future<Map<String, dynamic>> registerDevice(
    String baseUrl,
    String token, {
    required String deviceName,
    required String platform,
    required String fingerprint,
    required bool biometricEnabled,
  }) async {
    final res = await _request(baseUrl, 'POST', '/api/v1/auth/devices/register',
        token: token,
        body: {
          'device_name': deviceName,
          'platform': platform,
          'device_fingerprint': fingerprint,
          'app_version': '1.0.0',
          'biometric_enabled': biometricEnabled,
        });
    return Map<String, dynamic>.from(res as Map);
  }

  Future<List<Map<String, dynamic>>> listDevices(String baseUrl, String token) async {
    final res = await _request(baseUrl, 'GET', '/api/v1/auth/devices', token: token);
    return List<Map<String, dynamic>>.from((res['items'] as List?) ?? []);
  }

  Future<void> revokeDevice(String baseUrl, String token, String deviceId) async {
    await _request(baseUrl, 'DELETE', '/api/v1/auth/devices/$deviceId', token: token);
  }

  Future<List<Map<String, dynamic>>> listSessions(String baseUrl, String token) async {
    final res = await _request(baseUrl, 'GET', '/api/v1/auth/sessions', token: token);
    return List<Map<String, dynamic>>.from((res['items'] as List?) ?? []);
  }

  Future<void> revokeSession(String baseUrl, String token, String sessionId) async {
    await _request(baseUrl, 'DELETE', '/api/v1/auth/sessions/$sessionId', token: token);
  }

  Future<Map<String, dynamic>> getMfaStatus(String baseUrl, String token) async {
    final res = await _request(baseUrl, 'GET', '/api/v1/auth/mfa/status', token: token);
    return Map<String, dynamic>.from(res as Map);
  }

  Future<List<Map<String, dynamic>>> listVaultItems(String baseUrl, String token) async {
    final res = await _request(baseUrl, 'GET', '/api/v1/vault/items?limit=100', token: token);
    return List<Map<String, dynamic>>.from((res['items'] as List?) ?? []);
  }

  Future<Map<String, dynamic>> createVaultItem(
    String baseUrl,
    String token, {
    required String kind,
    required String name,
    required String secretValue,
    String? description,
    List<String>? tags,
  }) async {
    final res = await _request(baseUrl, 'POST', '/api/v1/vault/items', token: token, body: {
      'kind': kind,
      'name': name,
      'secret_value': secretValue,
      if (description != null && description.isNotEmpty) 'description': description,
      'tags': ?tags,
    });
    return Map<String, dynamic>.from(res as Map);
  }

  Future<Map<String, dynamic>> rotateVaultItem(
    String baseUrl,
    String token,
    String itemId,
    String newSecret,
  ) async {
    final res = await _request(baseUrl, 'POST', '/api/v1/vault/items/$itemId/rotate',
        token: token, body: {'secret_value': newSecret});
    return Map<String, dynamic>.from(res as Map);
  }

  Future<void> archiveVaultItem(String baseUrl, String token, String itemId) async {
    await _request(baseUrl, 'POST', '/api/v1/vault/items/$itemId/archive',
        token: token, body: {'reason': 'Archived from Rooman Trust Vault app'});
  }

  Future<Map<String, dynamic>> revealVaultItem(
    String baseUrl,
    String token,
    String itemId,
    String justification,
  ) async {
    final res = await _request(baseUrl, 'POST', '/api/v1/vault/items/$itemId/reveal',
        token: token, body: {'justification': justification});
    return Map<String, dynamic>.from(res as Map);
  }

  Future<List<Map<String, dynamic>>> listItemVersions(
      String baseUrl, String token, String itemId) async {
    final res =
        await _request(baseUrl, 'GET', '/api/v1/vault/items/$itemId/versions', token: token);
    return List<Map<String, dynamic>>.from((res['items'] as List?) ?? []);
  }

  Future<void> restoreItemVersion(
      String baseUrl, String token, String itemId, int versionNo) async {
    await _request(
        baseUrl, 'POST', '/api/v1/vault/items/$itemId/versions/$versionNo/restore',
        token: token);
  }

  Future<void> requestAccess(
      String baseUrl, String token, String itemId, String justification) async {
    await _request(baseUrl, 'POST', '/api/v1/vault/items/$itemId/access-requests',
        token: token, body: {'justification': justification, 'ttl_hours': 4});
  }

  Future<Map<String, dynamic>> getVaultHealth(String baseUrl, String token) async {
    final res = await _request(baseUrl, 'GET', '/api/v1/vault/health', token: token);
    return Map<String, dynamic>.from(res as Map);
  }

  Future<Map<String, dynamic>> generatePassword(
    String baseUrl,
    String token, {
    int length = 20,
  }) async {
    final res = await _request(baseUrl, 'POST', '/api/v1/vault/generate-password',
        token: token, body: {'length': length});
    return Map<String, dynamic>.from(res as Map);
  }

  Future<List<Map<String, dynamic>>> listSecurityEvents(
      String baseUrl, String token) async {
    final res =
        await _request(baseUrl, 'GET', '/api/v1/security-audit/events?limit=50', token: token);
    return List<Map<String, dynamic>>.from((res['items'] as List?) ?? []);
  }
}
