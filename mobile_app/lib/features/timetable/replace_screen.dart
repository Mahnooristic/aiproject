import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/network/providers.dart';
import '../../core/router/app_router.dart';
import '../../shared/widgets/states.dart';
import 'timetable_providers.dart';

final _comparisonProvider = FutureProvider.autoDispose.family<VersionCheck, String>(
  (ref, id) => ref.read(apiSessionProvider).getComparison(id),
);

/// Version replacement confirmation (route `/replace?timetable=<draft id>`): "New Timetable Version Detected",
/// the current and the new version, the differences in the user's classes, and Replace Timetable / Keep
/// Current / Cancel. The active timetable changes ONLY when the user presses Replace (and confirms the extra
/// question for a different semester, an older or an unknown version).
class VersionConfirmationScreen extends ConsumerStatefulWidget {
  const VersionConfirmationScreen({super.key, required this.timetableId});
  final String? timetableId;

  @override
  ConsumerState<VersionConfirmationScreen> createState() => _VersionConfirmationScreenState();
}

class _VersionConfirmationScreenState extends ConsumerState<VersionConfirmationScreen> {
  bool _busy = false;

  String get _id => widget.timetableId ?? '';

  Future<void> _finish(Future<PersonalTimetable> Function() action, String done) async {
    setState(() => _busy = true);
    try {
      await action();
      if (!mounted) return;
      refreshTimetableViews(ref);
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(done)));
      context.go(Routes.home);
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(timetableErrorMessage(e.code, e.message))));
        ref.invalidate(_comparisonProvider(_id)); // the situation may have changed: show it fresh
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _replace(VersionCheck c) async {
    final question = c.needsSemesterSwitch
        ? 'Switch to ${c.incoming.semester}? Your ${c.current?.semester ?? 'current'} timetable will be kept in '
              'your history, not overwritten.'
        : c.needsOlderConfirmation
        ? 'Go back to the older version ${c.incoming.label}?'
        : c.needsUnknownConfirmation
        ? 'The version of this document could not be determined. Use it anyway?'
        : null;
    if (question != null) {
      final ok = await showDialog<bool>(
        context: context,
        builder: (d) => AlertDialog(
          title: Text(c.title),
          content: Text(question),
          actions: [
            TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('No')),
            FilledButton(
              key: const ValueKey('confirm-extra'),
              onPressed: () => Navigator.pop(d, true),
              child: const Text('Yes, replace'),
            ),
          ],
        ),
      );
      if (ok != true) return;
    }
    await _finish(
      () => ref
          .read(apiSessionProvider)
          .confirmTimetable(
            _id,
            switchSemester: c.needsSemesterSwitch,
            acceptOlder: c.needsOlderConfirmation,
            acceptUnknown: c.needsUnknownConfirmation,
          ),
      c.current == null ? 'Your timetable is now active.' : 'Your timetable was updated.',
    );
  }

  @override
  Widget build(BuildContext context) {
    final cmp = ref.watch(_comparisonProvider(_id));
    return Scaffold(
      appBar: AppBar(title: const Text('Confirm your timetable')),
      body: AsyncBody<VersionCheck>(
        value: cmp,
        onRetry: () => ref.invalidate(_comparisonProvider(_id)),
        data: (c) => ListView(
          padding: const EdgeInsets.all(16),
          children: [
            VersionDecisionCard(c),
            const SizedBox(height: 16),
            if (c.replaceAllowed)
              FilledButton.icon(
                key: const ValueKey('replace'),
                icon: const Icon(Icons.swap_horiz),
                label: Text(c.current == null ? 'Activate Timetable' : 'Replace Timetable'),
                onPressed: _busy ? null : () => _replace(c),
              ),
            if (c.actions.contains('keep')) ...[
              const SizedBox(height: 8),
              OutlinedButton(
                key: const ValueKey('keep-current'),
                onPressed: _busy
                    ? null
                    : () => _finish(() => ref.read(apiSessionProvider).keepCurrent(_id), 'You kept your timetable.'),
                child: const Text('Keep Current'),
              ),
            ],
            const SizedBox(height: 8),
            TextButton(
              key: const ValueKey('cancel'),
              onPressed: _busy
                  ? null
                  : () =>
                        _finish(() => ref.read(apiSessionProvider).cancelTimetable(_id), 'Cancelled. Nothing changed.'),
              child: const Text('Cancel'),
            ),
          ],
        ),
      ),
    );
  }
}

/// "New Timetable Version Detected" and its relatives: both versions side by side and the differences.
class VersionDecisionCard extends StatelessWidget {
  const VersionDecisionCard(this.c, {super.key});
  final VersionCheck c;

  @override
  Widget build(BuildContext context) {
    final d = c.differences;
    final theme = Theme.of(context);
    return Card(
      key: const ValueKey('version-decision'),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Semantics(header: true, child: Text(c.title, style: theme.textTheme.titleLarge)),
            const SizedBox(height: 8),
            for (final l in c.lines) Padding(padding: const EdgeInsets.only(bottom: 4), child: Text(l)),
            if (c.current != null) ...[
              const SizedBox(height: 8),
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(child: _VersionBox('Current', c.current!)),
                  const Padding(padding: EdgeInsets.only(top: 16), child: Icon(Icons.arrow_forward)),
                  Expanded(child: _VersionBox('New', c.incoming)),
                ],
              ),
            ],
            if (d != null && d.totalChanges > 0) ...[
              const SizedBox(height: 12),
              Text('What changes in your classes', style: theme.textTheme.titleSmall),
              for (final x in d.added) _line(Icons.add_circle_outline, '${x.subject} · ${x.when} (new)'),
              for (final x in d.removed) _line(Icons.remove_circle_outline, '${x.subject} · ${x.when} (removed)'),
              for (final x in d.moved) _line(Icons.schedule, '${x.subject}: ${x.old.when} → ${x.now.when}'),
              for (final x in d.changed)
                _line(
                  Icons.edit_outlined,
                  '${x.subject}: ${[for (final e in x.fields.entries) '${e.key} ${(e.value as Map)['old'] ?? '—'} → ${(e.value as Map)['new'] ?? '—'}'].join(', ')}',
                ),
              Text('${d.unchanged} classes unchanged', style: theme.textTheme.bodySmall),
            ] else if (d != null && c.current != null) ...[
              const SizedBox(height: 8),
              Text('None of your classes are different.', style: theme.textTheme.bodySmall),
            ],
          ],
        ),
      ),
    );
  }

  Widget _line(IconData icon, String text) =>
      ListTile(dense: true, contentPadding: EdgeInsets.zero, leading: Icon(icon, size: 20), title: Text(text));
}

class _VersionBox extends StatelessWidget {
  const _VersionBox(this.title, this.v);
  final String title;
  final VersionInfo v;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(horizontal: 4),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(title, style: Theme.of(context).textTheme.labelSmall),
        Text(v.label, style: Theme.of(context).textTheme.bodyLarge),
        Text(v.filename, style: Theme.of(context).textTheme.bodySmall, overflow: TextOverflow.ellipsis),
        if (v.documentDate != null) Text('dated ${v.documentDate}', style: Theme.of(context).textTheme.bodySmall),
      ],
    ),
  );
}
