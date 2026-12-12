import 'package:flutter/material.dart';
import '../core/theme.dart';
import '../core/vault_controller.dart';
import 'vault_detail_screen.dart';

class VaultListScreen extends StatefulWidget {
  const VaultListScreen({super.key, required this.controller});
  final VaultController controller;

  @override
  State<VaultListScreen> createState() => _VaultListScreenState();
}

class _VaultListScreenState extends State<VaultListScreen> {
  String _search = '';
  String _filter = 'all'; // all | favorites | recent

  Future<void> _showCreateDialog() async {
    final nameCtrl = TextEditingController();
    final secretCtrl = TextEditingController();
    final descCtrl = TextEditingController();
    String kind = 'credential';

    await showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('New Vault Item'),
        content: StatefulBuilder(
          builder: (ctx, setLocal) => SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                DropdownButtonFormField<String>(
                  initialValue: kind,
                  items: const [
                    DropdownMenuItem(value: 'credential', child: Text('Credential')),
                    DropdownMenuItem(value: 'api_key', child: Text('API Key')),
                    DropdownMenuItem(value: 'certificate', child: Text('Certificate')),
                    DropdownMenuItem(value: 'secret_note', child: Text('Secret Note')),
                  ],
                  onChanged: (v) => setLocal(() => kind = v ?? 'credential'),
                ),
                const SizedBox(height: 8),
                TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Name')),
                const SizedBox(height: 8),
                TextField(
                  controller: secretCtrl,
                  obscureText: true,
                  decoration: InputDecoration(
                    labelText: 'Secret value',
                    suffixIcon: IconButton(
                      tooltip: 'Generate Strong Password',
                      icon: const Icon(Icons.auto_fix_high),
                      onPressed: () async {
                        final res = await widget.controller.generatePassword(length: 20);
                        secretCtrl.text = res['password'] as String;
                      },
                    ),
                  ),
                ),
                const SizedBox(height: 8),
                TextField(
                    controller: descCtrl,
                    decoration: const InputDecoration(labelText: 'Username / Description')),
              ],
            ),
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          FilledButton(
            onPressed: () async {
              await widget.controller.createItem(
                kind: kind,
                name: nameCtrl.text.trim(),
                secretValue: secretCtrl.text,
                description: descCtrl.text.trim(),
              );
              if (ctx.mounted) Navigator.pop(ctx);
            },
            child: const Text('Encrypt & Save'),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    final q = _search.trim().toLowerCase();
    final filtered = c.items.where((it) {
      final id = it['id'].toString();
      if (_filter == 'favorites' && !c.favoriteIds.contains(id)) return false;
      if (_filter == 'recent' && !c.recentIds.contains(id)) return false;
      if (q.isNotEmpty) {
        final name = (it['name'] ?? '').toString().toLowerCase();
        final desc = (it['description'] ?? '').toString().toLowerCase();
        return name.contains(q) || desc.contains(q);
      }
      return true;
    }).toList();

    return Scaffold(
      floatingActionButton: FloatingActionButton.extended(
        backgroundColor: RoomanColors.brandGreenDeep,
        foregroundColor: Colors.white,
        onPressed: _showCreateDialog,
        icon: const Icon(Icons.add),
        label: const Text('New Secret'),
      ),
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          children: [
            if (c.errorMessage != null)
              Card(
                color: RoomanColors.brandRed.withValues(alpha: 0.12),
                child: Padding(
                  padding: const EdgeInsets.all(12),
                  child: Row(
                    children: [
                      const Icon(Icons.warning_amber, color: RoomanColors.brandRed),
                      const SizedBox(width: 8),
                      Expanded(child: Text(c.errorMessage!)),
                    ],
                  ),
                ),
              ),
            TextField(
              decoration: const InputDecoration(
                prefixIcon: Icon(Icons.search),
                hintText: 'Search encrypted Vault metadata…',
              ),
              onChanged: (v) => setState(() => _search = v),
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                for (final f in [('all', 'All'), ('favorites', 'Favorites'), ('recent', 'Recent')])
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: ChoiceChip(
                      label: Text(f.$2),
                      selected: _filter == f.$1,
                      onSelected: (_) => setState(() => _filter = f.$1),
                    ),
                  ),
              ],
            ),
            const SizedBox(height: 10),
            Expanded(
              child: filtered.isEmpty
                  ? const Center(child: Text('No Vault items found.'))
                  : ListView.builder(
                      itemCount: filtered.length,
                      itemBuilder: (ctx, i) {
                        final it = filtered[i];
                        final id = it['id'].toString();
                        final isFav = c.favoriteIds.contains(id);
                        final isWeak = it['is_weak'] == true;
                        final isBreached = it['is_breached'] == true;
                        return Card(
                          margin: const EdgeInsets.only(bottom: 8),
                          child: ListTile(
                            title: Text((it['name'] ?? '').toString(),
                                style: const TextStyle(fontWeight: FontWeight.w600)),
                            subtitle: Text(
                              '${it['kind']} · ${it['status']}'
                              '${isWeak ? ' · Weak' : ''}'
                              '${isBreached ? ' · Breached' : ''}',
                            ),
                            trailing: IconButton(
                              icon: Icon(isFav ? Icons.star : Icons.star_border,
                                  color: isFav ? RoomanColors.brandOrange : null),
                              onPressed: () => c.toggleFavorite(id),
                            ),
                            onTap: () {
                              Navigator.push(
                                context,
                                MaterialPageRoute(
                                  builder: (_) => VaultDetailScreen(controller: c, item: it),
                                ),
                              );
                            },
                          ),
                        );
                      },
                    ),
            ),
          ],
        ),
      ),
    );
  }
}
