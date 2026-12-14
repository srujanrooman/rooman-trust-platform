import 'package:flutter/material.dart';
import '../core/vault_controller.dart';

class AuditScreen extends StatelessWidget {
  const AuditScreen({super.key, required this.controller});
  final VaultController controller;

  @override
  Widget build(BuildContext context) {
    final events = controller.securityEvents;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const Text('Security Activity & Audit History',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
        const SizedBox(height: 8),
        if (events.isEmpty) const Text('No recent security events.'),
        for (final ev in events)
          Card(
            margin: const EdgeInsets.only(bottom: 8),
            child: ListTile(
              title: Text('${ev['action']} (${ev['outcome']})'),
              subtitle: Text('${ev['severity']} · ${ev['category']} · ${ev['occurred_at']}'),
            ),
          ),
      ],
    );
  }
}
