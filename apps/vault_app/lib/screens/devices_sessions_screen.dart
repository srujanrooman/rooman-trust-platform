import 'package:flutter/material.dart';
import '../core/vault_controller.dart';

class DevicesSessionsScreen extends StatelessWidget {
  const DevicesSessionsScreen({super.key, required this.controller});
  final VaultController controller;

  @override
  Widget build(BuildContext context) {
    final c = controller;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const Text('Registered Devices',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
        const SizedBox(height: 8),
        if (c.devices.isEmpty) const Text('No registered devices.'),
        for (final d in c.devices)
          Card(
            margin: const EdgeInsets.only(bottom: 8),
            child: ListTile(
              title: Text('${d['device_name']} (${d['platform']})'),
              subtitle: Text(
                d['revoked_at'] != null
                    ? 'Revoked: ${d['revoked_at']}'
                    : 'Last active: ${d['last_active_at']}',
              ),
              trailing: d['revoked_at'] == null
                  ? TextButton(
                      onPressed: () => c.revokeDevice(d['id'].toString()),
                      child: const Text('Revoke'),
                    )
                  : null,
            ),
          ),
        const SizedBox(height: 16),
        const Text('Active Sessions',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
        const SizedBox(height: 8),
        if (c.sessions.isEmpty) const Text('No active sessions.'),
        for (final s in c.sessions)
          Card(
            margin: const EdgeInsets.only(bottom: 8),
            child: ListTile(
              title: Text('${s['auth_method']} ${s['is_current'] == true ? '(Current)' : ''}'),
              subtitle: Text('Last used: ${s['last_used_at']}'),
              trailing: s['revoked_at'] == null && s['is_current'] != true
                  ? TextButton(
                      onPressed: () => c.revokeSession(s['id'].toString()),
                      child: const Text('Revoke'),
                    )
                  : null,
            ),
          ),
      ],
    );
  }
}
