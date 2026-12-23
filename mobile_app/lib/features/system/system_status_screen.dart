import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/config/app_config.dart';
import '../../shared/widgets/status_chip.dart';
import 'system_status_controller.dart';

/// Shows whether the app can reach the backend and whether the backend can reach MongoDB / Redis.
class SystemStatusScreen extends ConsumerWidget {
  const SystemStatusScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final config = ref.watch(appConfigProvider);
    final status = ref.watch(systemStatusProvider);
    return Scaffold(
      appBar: AppBar(
        title: const Text('System status'),
        actions: [
          IconButton(
            tooltip: 'Refresh',
            icon: const Icon(Icons.refresh),
            onPressed: () => ref.invalidate(systemStatusProvider),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: () => ref.refresh(systemStatusProvider.future),
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Card(
              child: ListTile(
                leading: const Icon(Icons.phone_android),
                title: Text('App · ${config.environment.name}'),
                subtitle: Text('API ${config.apiBaseUrl}'),
              ),
            ),
            status.when(
              loading: () => const Padding(
                padding: EdgeInsets.all(32),
                child: Center(child: CircularProgressIndicator()),
              ),
              error: (e, _) => _ErrorCard(error: e, onRetry: () => ref.invalidate(systemStatusProvider)),
              data: (s) => Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Card(
                    child: ListTile(
                      leading: const Icon(Icons.dns_outlined),
                      title: Text('${s.info.name} ${s.info.version}'),
                      subtitle: Text('Server environment: ${s.info.environment}'),
                      trailing: StatusChip(status: s.ready.status),
                    ),
                  ),
                  for (final e in s.ready.components.entries)
                    Card(
                      child: ListTile(
                        leading: Icon(_iconFor(e.key)),
                        title: Text(_labelFor(e.key)),
                        subtitle: Text(
                          [
                            if (e.value.latencyMs != null) '${e.value.latencyMs!.toStringAsFixed(1)} ms',
                            if (e.value.detail != null) e.value.detail!,
                          ].join(' · '),
                        ),
                        trailing: StatusChip(status: e.value.status),
                      ),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  static IconData _iconFor(String k) => switch (k) {
    'mongodb' => Icons.storage,
    'redis' => Icons.memory,
    'celery' => Icons.engineering,
    _ => Icons.extension,
  };

  static String _labelFor(String k) => switch (k) {
    'mongodb' => 'MongoDB',
    'redis' => 'Redis',
    'celery' => 'Background workers',
    _ => k,
  };
}

class _ErrorCard extends StatelessWidget {
  const _ErrorCard({required this.error, required this.onRetry});
  final Object error;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final msg = error is ApiException ? (error as ApiException).userMessage : error.toString();
    return Card(
      color: Theme.of(context).colorScheme.errorContainer,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          children: [
            const Icon(Icons.cloud_off, size: 40),
            const SizedBox(height: 8),
            Text(msg, textAlign: TextAlign.center),
            const SizedBox(height: 8),
            FilledButton.tonal(onPressed: onRetry, child: const Text('Retry')),
          ],
        ),
      ),
    );
  }
}
