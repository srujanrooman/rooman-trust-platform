import 'package:flutter/material.dart';
import '../core/vault_controller.dart';

class SettingsScreen extends StatelessWidget {
  const SettingsScreen({super.key, required this.controller});
  final VaultController controller;

  @override
  Widget build(BuildContext context) {
    final c = controller;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Card(
          child: Column(
            children: [
              SwitchListTile(
                title: const Text('Biometric Unlock'),
                subtitle: const Text('Use OS Face ID / Touch ID / Windows Hello with PIN fallback.'),
                value: c.biometricEnabled,
                onChanged: (v) => c.updateSettings(nextBiometric: v),
              ),
              SwitchListTile(
                title: const Text('Encrypted Offline Metadata Cache (Opt-in)'),
                subtitle: const Text(
                    'Stores encrypted item metadata only (never plaintext secrets); wiped on logout or revocation.'),
                value: c.offlineMetadataCacheEnabled,
                onChanged: (v) => c.updateSettings(nextOfflineCache: v),
              ),
              ListTile(
                title: const Text('Inactivity Auto-Lock'),
                subtitle: Text('${c.autoLockSeconds} seconds'),
              ),
              ListTile(
                title: const Text('Best-Effort Clipboard Auto-Clear'),
                subtitle: Text(
                  '${c.clipboardClearSeconds}s. Note: clipboard clearing is best-effort because OS and third-party apps control clipboard history.',
                ),
              ),
              if (c.mfaStatus != null && c.mfaStatus!.isNotEmpty)
                ListTile(
                  title: const Text('MFA Status'),
                  subtitle: Text(
                      'TOTP enabled: ${c.mfaStatus!['totp_enabled'] ?? false} · Step-up valid: ${c.mfaStatus!['step_up_valid'] ?? false}'),
                ),
            ],
          ),
        ),
        const SizedBox(height: 16),
        FilledButton.icon(
          onPressed: () => c.logout(),
          icon: const Icon(Icons.logout),
          label: const Text('Sign Out & Clear Volatile State'),
        ),
      ],
    );
  }
}
