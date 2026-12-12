import 'dart:io' show Platform;
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import '../core/theme.dart';
import '../core/vault_controller.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key, required this.controller});
  final VaultController controller;

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _emailCtrl = TextEditingController();
  final _passCtrl = TextEditingController();
  final _totpCtrl = TextEditingController();
  late final TextEditingController _urlCtrl;
  String? _error;

  @override
  void initState() {
    super.initState();
    _urlCtrl = TextEditingController(text: widget.controller.apiBaseUrl);
  }

  @override
  void dispose() {
    _emailCtrl.dispose();
    _passCtrl.dispose();
    _totpCtrl.dispose();
    _urlCtrl.dispose();
    super.dispose();
  }

  String _detectPlatform() {
    if (kIsWeb) return 'windows';
    if (Platform.isAndroid) return 'android';
    if (Platform.isIOS) return 'ios';
    if (Platform.isMacOS) return 'macos';
    if (Platform.isLinux) return 'linux';
    return 'windows';
  }

  Future<void> _submit() async {
    setState(() => _error = null);
    try {
      await widget.controller.updateSettings(nextBaseUrl: _urlCtrl.text);
      await widget.controller.login(
        email: _emailCtrl.text.trim(),
        password: _passCtrl.text,
        totpCode: _totpCtrl.text.trim(),
        deviceName: 'Rooman Trust ${_detectPlatform().toUpperCase()}',
        platform: _detectPlatform(),
      );
      _passCtrl.clear();
      _totpCtrl.clear();
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    return Scaffold(
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 420),
          child: Card(
            margin: const EdgeInsets.all(20),
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: c.locked
                  ? Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.lock_outline, size: 48, color: RoomanColors.brand),
                        const SizedBox(height: 12),
                        Text('Rooman Trust Vault Locked',
                            style: Theme.of(context).textTheme.titleLarge),
                        const SizedBox(height: 8),
                        const Text('Unlock with biometrics or sign in again.'),
                        const SizedBox(height: 16),
                        FilledButton.icon(
                          onPressed: () => c.unlockWithBiometrics(),
                          icon: const Icon(Icons.fingerprint),
                          label: const Text('Unlock with Biometrics'),
                        ),
                        const SizedBox(height: 8),
                        TextButton(
                          onPressed: () => c.logout(),
                          child: const Text('Sign out & clear local session'),
                        ),
                      ],
                    )
                  : Column(
                      mainAxisSize: MainAxisSize.min,
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        const Text('ROOMAN TRUST VAULT',
                            style: TextStyle(
                                fontSize: 12,
                                fontWeight: FontWeight.w700,
                                color: RoomanColors.brandGreenDeep)),
                        const SizedBox(height: 4),
                        Text('Sign in', style: Theme.of(context).textTheme.headlineSmall),
                        const SizedBox(height: 16),
                        TextField(
                          controller: _urlCtrl,
                          decoration: const InputDecoration(labelText: 'Rooman Trust API URL'),
                        ),
                        const SizedBox(height: 12),
                        TextField(
                          controller: _emailCtrl,
                          keyboardType: TextInputType.emailAddress,
                          decoration: const InputDecoration(labelText: 'Email'),
                        ),
                        const SizedBox(height: 12),
                        TextField(
                          controller: _passCtrl,
                          obscureText: true,
                          decoration: const InputDecoration(labelText: 'Password'),
                        ),
                        const SizedBox(height: 12),
                        TextField(
                          controller: _totpCtrl,
                          decoration: const InputDecoration(labelText: 'TOTP Code (if MFA enabled)'),
                        ),
                        if (_error != null) ...[
                          const SizedBox(height: 12),
                          Text(_error!, style: const TextStyle(color: RoomanColors.brandRed)),
                        ],
                        const SizedBox(height: 16),
                        FilledButton(
                          onPressed: c.loading ? null : _submit,
                          child: Text(c.loading ? 'Signing in…' : 'Sign In'),
                        ),
                      ],
                    ),
            ),
          ),
        ),
      ),
    );
  }
}
