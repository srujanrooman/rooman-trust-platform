import 'package:flutter/material.dart';
import '../core/vault_controller.dart';

class HealthScreen extends StatefulWidget {
  const HealthScreen({super.key, required this.controller});
  final VaultController controller;

  @override
  State<HealthScreen> createState() => _HealthScreenState();
}

class _HealthScreenState extends State<HealthScreen> {
  String? _generated;
  double _len = 20;

  @override
  Widget build(BuildContext context) {
    final h = widget.controller.health;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Vault Credential Health',
                    style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
                const SizedBox(height: 8),
                if (h == null || h.isEmpty)
                  const Text('Health data unavailable.')
                else
                  Wrap(
                    spacing: 16,
                    runSpacing: 8,
                    children: [
                      Text('Score: ${h['health_score'] ?? 100}%'),
                      Text('Weak: ${h['weak_count'] ?? 0}'),
                      Text('Reused: ${h['reused_count'] ?? 0}'),
                      Text('Breached: ${h['breached_count'] ?? 0}'),
                      Text('Rotation Due: ${h['rotation_due_count'] ?? 0}'),
                    ],
                  ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 12),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Policy-Enforced Password Generator',
                    style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
                Slider(
                  min: 10,
                  max: 64,
                  divisions: 54,
                  value: _len,
                  label: _len.round().toString(),
                  onChanged: (v) => setState(() => _len = v),
                ),
                FilledButton(
                  onPressed: () async {
                    final res = await widget.controller.generatePassword(length: _len.round());
                    if (mounted) setState(() => _generated = res['password'] as String);
                  },
                  child: Text('Generate (${_len.round()} chars)'),
                ),
                if (_generated != null) ...[
                  const SizedBox(height: 10),
                  SelectableText(_generated!, style: const TextStyle(fontFamily: 'monospace')),
                ],
              ],
            ),
          ),
        ),
      ],
    );
  }
}
