import 'dart:async';
import 'package:flutter/material.dart';
import '../core/theme.dart';
import '../core/vault_controller.dart';

class VaultDetailScreen extends StatefulWidget {
  const VaultDetailScreen({super.key, required this.controller, required this.item});
  final VaultController controller;
  final Map<String, dynamic> item;

  @override
  State<VaultDetailScreen> createState() => _VaultDetailScreenState();
}

class _VaultDetailScreenState extends State<VaultDetailScreen> {
  String? _revealedSecret;
  Timer? _remaskTimer;
  List<Map<String, dynamic>> _versions = [];
  String? _status;

  @override
  void initState() {
    super.initState();
    _loadVersions();
  }

  @override
  void dispose() {
    _remaskTimer?.cancel();
    _revealedSecret = null;
    super.dispose();
  }

  Future<void> _loadVersions() async {
    try {
      final v = await widget.controller.fetchVersions(widget.item['id'].toString());
      if (mounted) setState(() => _versions = v);
    } catch (_) {}
  }

  Future<void> _reveal() async {
    final justCtrl = TextEditingController();
    final stepUpCtrl = TextEditingController();
    await showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Authorize Secret Reveal'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: justCtrl,
              decoration: const InputDecoration(labelText: 'Justification (min 5 chars)'),
            ),
            const SizedBox(height: 8),
            TextField(
              controller: stepUpCtrl,
              obscureText: true,
              decoration: const InputDecoration(labelText: 'Step-up Password (if required)'),
            ),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          FilledButton(
            onPressed: () async {
              try {
                if (stepUpCtrl.text.isNotEmpty) {
                  await widget.controller.stepUp(password: stepUpCtrl.text);
                }
                final sec = await widget.controller.revealSecret(
                  widget.item['id'].toString(),
                  justCtrl.text.trim(),
                );
                _remaskTimer?.cancel();
                _remaskTimer = Timer(const Duration(seconds: 30), () {
                  if (mounted) setState(() => _revealedSecret = null);
                });
                if (mounted) setState(() => _revealedSecret = sec);
                if (ctx.mounted) Navigator.pop(ctx);
              } catch (e) {
                if (mounted) setState(() => _status = e.toString());
                if (ctx.mounted) Navigator.pop(ctx);
              }
            },
            child: const Text('Confirm Reveal'),
          ),
        ],
      ),
    );
  }

  Future<void> _rotate() async {
    final ctrl = TextEditingController();
    await showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Rotate Secret'),
        content: TextField(
          controller: ctrl,
          obscureText: true,
          decoration: const InputDecoration(labelText: 'New secret value'),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          FilledButton(
            onPressed: () async {
              await widget.controller.rotateItem(widget.item['id'].toString(), ctrl.text);
              await _loadVersions();
              if (mounted) setState(() => _status = 'Secret rotated.');
              if (ctx.mounted) Navigator.pop(ctx);
            },
            child: const Text('Rotate'),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final it = widget.item;
    return Scaffold(
      appBar: AppBar(title: Text((it['name'] ?? 'Vault Item').toString())),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (_status != null)
            Card(
              child: Padding(padding: const EdgeInsets.all(12), child: Text(_status!)),
            ),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('Kind: ${it['kind']} · Status: ${it['status']}'),
                  Text('Key Ref: ${it['key_ref']}'),
                  if (it['description'] != null) Text('Description: ${it['description']}'),
                  const SizedBox(height: 12),
                  Container(
                    width: double.infinity,
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: RoomanColors.surface,
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: Text(
                      _revealedSecret ?? '•••••••••••• (masked)',
                      style: const TextStyle(fontFamily: 'monospace'),
                    ),
                  ),
                  const SizedBox(height: 12),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      FilledButton.icon(
                        onPressed: _reveal,
                        icon: const Icon(Icons.visibility_outlined),
                        label: const Text('Reveal (30s)'),
                      ),
                      if (_revealedSecret != null)
                        OutlinedButton.icon(
                          onPressed: () async {
                            await widget.controller.copyWithBestEffortClear(_revealedSecret!);
                            if (mounted) {
                              setState(() => _status =
                                  'Copied. Best-effort clipboard clear scheduled in ${widget.controller.clipboardClearSeconds}s.');
                            }
                          },
                          icon: const Icon(Icons.copy),
                          label: const Text('Copy'),
                        ),
                      OutlinedButton(onPressed: _rotate, child: const Text('Rotate')),
                      OutlinedButton(
                        onPressed: () async {
                          await widget.controller.requestItemAccess(
                              it['id'].toString(), 'Mobile/Desktop access request');
                          if (mounted) setState(() => _status = 'Access request submitted.');
                        },
                        child: const Text('Request Access'),
                      ),
                      OutlinedButton(
                        onPressed: () async {
                          final nav = Navigator.of(context);
                          await widget.controller.archiveItem(it['id'].toString());
                          if (mounted) nav.pop();
                        },
                        child: const Text('Archive'),
                      ),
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
                  const Text('Version History', style: TextStyle(fontWeight: FontWeight.w700)),
                  const SizedBox(height: 8),
                  if (_versions.isEmpty) const Text('No prior versions recorded.'),
                  for (final v in _versions)
                    ListTile(
                      dense: true,
                      title: Text('v${v['version_no']} · ${v['key_ref']}'),
                      subtitle: Text((v['created_at'] ?? '').toString()),
                      trailing: TextButton(
                        onPressed: () async {
                          await widget.controller.restoreVersion(
                              it['id'].toString(), (v['version_no'] as num).toInt());
                          await _loadVersions();
                          if (mounted) setState(() => _status = 'Restored version v${v['version_no']}.');
                        },
                        child: const Text('Restore'),
                      ),
                    ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
