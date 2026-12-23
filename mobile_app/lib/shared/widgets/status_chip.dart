import 'package:flutter/material.dart';

/// Coloured chip for health states: ok/ready (good), degraded (warning), down/not_ready (error), disabled (neutral).
class StatusChip extends StatelessWidget {
  const StatusChip({super.key, required this.status});
  final String status;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final (Color bg, Color fg) = switch (status) {
      'ok' || 'ready' => (cs.primaryContainer, cs.onPrimaryContainer),
      'degraded' => (cs.tertiaryContainer, cs.onTertiaryContainer),
      'down' || 'not_ready' => (cs.errorContainer, cs.onErrorContainer),
      _ => (cs.surfaceContainerHighest, cs.onSurfaceVariant),
    };
    return Chip(
      label: Text(status.replaceAll('_', ' '), style: TextStyle(color: fg)),
      backgroundColor: bg,
      side: BorderSide.none,
      visualDensity: VisualDensity.compact,
    );
  }
}
