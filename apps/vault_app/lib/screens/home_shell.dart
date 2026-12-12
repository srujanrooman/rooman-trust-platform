import 'package:flutter/material.dart';
import '../core/vault_controller.dart';
import 'audit_screen.dart';
import 'devices_sessions_screen.dart';
import 'health_screen.dart';
import 'settings_screen.dart';
import 'vault_list_screen.dart';

class HomeShell extends StatefulWidget {
  const HomeShell({super.key, required this.controller});
  final VaultController controller;

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int _index = 0;

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    final screens = [
      VaultListScreen(controller: c),
      HealthScreen(controller: c),
      DevicesSessionsScreen(controller: c),
      AuditScreen(controller: c),
      SettingsScreen(controller: c),
    ];

    const destinations = [
      NavigationDestination(icon: Icon(Icons.vpn_key_outlined), label: 'Vault'),
      NavigationDestination(icon: Icon(Icons.health_and_safety_outlined), label: 'Health'),
      NavigationDestination(icon: Icon(Icons.devices_outlined), label: 'Devices'),
      NavigationDestination(icon: Icon(Icons.receipt_long_outlined), label: 'Audit'),
      NavigationDestination(icon: Icon(Icons.settings_outlined), label: 'Settings'),
    ];

    return Listener(
      onPointerDown: (_) => c.recordActivity(),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final isDesktop = constraints.maxWidth >= 720;
          return Scaffold(
            appBar: AppBar(
              title: const Text('Rooman Trust Vault'),
              actions: [
                IconButton(
                  tooltip: 'Refresh',
                  icon: const Icon(Icons.refresh),
                  onPressed: () => c.refreshAll(),
                ),
                IconButton(
                  tooltip: 'Lock Vault',
                  icon: const Icon(Icons.lock_outline),
                  onPressed: () => c.lockApp(),
                ),
              ],
            ),
            body: Row(
              children: [
                if (isDesktop)
                  NavigationRail(
                    selectedIndex: _index,
                    onDestinationSelected: (i) => setState(() => _index = i),
                    labelType: NavigationRailLabelType.all,
                    destinations: const [
                      NavigationRailDestination(
                          icon: Icon(Icons.vpn_key_outlined), label: Text('Vault')),
                      NavigationRailDestination(
                          icon: Icon(Icons.health_and_safety_outlined), label: Text('Health')),
                      NavigationRailDestination(
                          icon: Icon(Icons.devices_outlined), label: Text('Devices')),
                      NavigationRailDestination(
                          icon: Icon(Icons.receipt_long_outlined), label: Text('Audit')),
                      NavigationRailDestination(
                          icon: Icon(Icons.settings_outlined), label: Text('Settings')),
                    ],
                  ),
                Expanded(child: screens[_index]),
              ],
            ),
            bottomNavigationBar: isDesktop
                ? null
                : NavigationBar(
                    selectedIndex: _index,
                    onDestinationSelected: (i) => setState(() => _index = i),
                    destinations: destinations,
                  ),
          );
        },
      ),
    );
  }
}
