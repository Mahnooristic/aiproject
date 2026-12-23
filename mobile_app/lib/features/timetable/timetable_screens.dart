import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/network/providers.dart';
import '../../core/router/app_router.dart';
import '../../shared/widgets/lecture_card.dart';
import '../../shared/widgets/states.dart';
import 'timetable_providers.dart';

// ================================================================= 1. match (route /match?upload=<id>)

/// Shows which section (student) or printed name (faculty) is the user's. When the server is not certain it
/// offers candidates and the user chooses; nothing is guessed and nothing is activated here.
class MatchScreen extends ConsumerStatefulWidget {
  const MatchScreen({super.key, required this.uploadId});
  final String? uploadId;

  @override
  ConsumerState<MatchScreen> createState() => _MatchScreenState();
}

class _MatchScreenState extends ConsumerState<MatchScreen> {
  TimetableMatch? _match;
  ApiException? _error;
  bool _busy = false;
  final Set<String> _chosen = {};

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final m = await ref.read(apiSessionProvider).getMatch(widget.uploadId ?? '');
      if (!mounted) return;
      setState(() {
        _match = m;
        _error = null;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  Future<void> _create() async {
    final m = _match!;
    setState(() => _busy = true);
    try {
      final draft = await ref
          .read(apiSessionProvider)
          .createDraft(m.uploadId, keys: m.status == MatchStatus.matched ? null : _chosen.toList());
      if (mounted) context.go('${Routes.review}?timetable=${draft.id}');
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(timetableErrorMessage(e.code, e.message))));
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final m = _match;
    return Scaffold(
      appBar: AppBar(title: const Text('Find my classes')),
      body: m == null
          ? Center(
              child: _error == null
                  ? const CircularProgressIndicator()
                  : Padding(
                      padding: const EdgeInsets.all(24),
                      child: Text(timetableErrorMessage(_error!.code, _error!.message), textAlign: TextAlign.center),
                    ),
            )
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                Card(
                  color: switch (m.status) {
                    MatchStatus.matched => Theme.of(context).colorScheme.primaryContainer,
                    MatchStatus.notFound => Theme.of(context).colorScheme.errorContainer,
                    _ => Theme.of(context).colorScheme.tertiaryContainer,
                  },
                  child: ListTile(
                    key: const ValueKey('match-message'),
                    leading: Icon(switch (m.status) {
                      MatchStatus.matched => Icons.check_circle_outline,
                      MatchStatus.notFound => Icons.search_off,
                      _ => Icons.help_outline,
                    }),
                    title: Text(m.message),
                    subtitle: Text('Your profile: ${m.query}'),
                  ),
                ),
                for (final w in m.warnings)
                  ListTile(dense: true, leading: const Icon(Icons.warning_amber_outlined), title: Text(w)),
                if (m.status == MatchStatus.needsConfirmation) ...[
                  const SizedBox(height: 8),
                  Text(
                    m.multiple ? 'Choose every name under which YOUR classes are printed:' : 'Choose your class:',
                    style: Theme.of(context).textTheme.titleSmall,
                  ),
                  if (!m.multiple)
                    RadioGroup<String>(
                      groupValue: _chosen.firstOrNull,
                      onChanged: (v) => setState(() {
                        _chosen.clear();
                        if (v != null) _chosen.add(v);
                      }),
                      child: Column(
                        children: [
                          for (final c in m.candidates)
                            RadioListTile<String>(
                              key: ValueKey('candidate-${c.key}'),
                              value: c.key,
                              title: Text(c.label),
                              subtitle: Text(_candidateDetail(c)),
                            ),
                        ],
                      ),
                    ),
                  for (final c in m.candidates)
                    if (m.multiple)
                      CheckboxListTile(
                        key: ValueKey('candidate-${c.key}'),
                        value: _chosen.contains(c.key),
                        title: Text(c.label),
                        subtitle: Text(_candidateDetail(c)),
                        onChanged: (v) => setState(() => v == true ? _chosen.add(c.key) : _chosen.remove(c.key)),
                      ),
                ],
                if (m.status == MatchStatus.matched)
                  for (final c in m.candidates) ListTile(title: Text(c.label), subtitle: Text(_candidateDetail(c))),
                const SizedBox(height: 16),
                if (m.status != MatchStatus.notFound)
                  FilledButton.icon(
                    key: const ValueKey('create-draft'),
                    icon: const Icon(Icons.event_note_outlined),
                    label: const Text('Create my timetable for review'),
                    onPressed: _busy || (m.status == MatchStatus.needsConfirmation && _chosen.isEmpty) ? null : _create,
                  ),
                if (m.status == MatchStatus.notFound) ...[
                  FilledButton.tonal(
                    onPressed: () => context.go(Routes.profile),
                    child: const Text('Check my profile'),
                  ),
                  TextButton(
                    onPressed: () => context.go('${Routes.preview}?upload=${m.uploadId}'),
                    child: const Text('Look through the timetable'),
                  ),
                ],
              ],
            ),
    );
  }
}

String _candidateDetail(MatchCandidate c) => [
  if (c.detail.isNotEmpty) c.detail,
  '${c.lectures} classes',
  if (c.spellings.isNotEmpty) 'printed as ${c.spellings.join(', ')}',
].join(' · ');

// ================================================================= 2. review a draft / view a timetable

/// Review of a generated personal timetable (route `/review?timetable=<id>`): every class as a card, editable
/// (subject, room, teacher). "Continue" opens the version replacement confirmation; nothing is activated here.
class TimetableScreen extends ConsumerStatefulWidget {
  const TimetableScreen({super.key, this.timetableId});
  final String? timetableId;

  @override
  ConsumerState<TimetableScreen> createState() => _TimetableScreenState();
}

class _TimetableScreenState extends ConsumerState<TimetableScreen> {
  PersonalTimetable? _t;
  bool _loaded = false;
  bool _busy = false;
  ApiException? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final t = await ref.read(apiSessionProvider).getTimetable(widget.timetableId ?? '');
      if (!mounted) return;
      setState(() {
        _t = t;
        _loaded = true;
        _error = null;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _loaded = true;
        _error = e;
      });
    }
  }

  Future<void> _edit(TimetableSession s) async {
    final t = _t!;
    final result = await showDialog<Map<String, String>>(context: context, builder: (_) => _EditDialog(s));
    if (result == null) return;
    setState(() => _busy = true);
    try {
      final updated = await ref
          .read(apiSessionProvider)
          .editSession(t.id, s.id, subject: result['subject'], room: result['room'], faculty: result['faculty']);
      if (mounted) setState(() => _t = updated);
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(timetableErrorMessage(e.code, e.message))));
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = _t;
    final draft = t?.isDraft ?? false;
    return Scaffold(
      appBar: AppBar(title: Text(draft ? 'Review your timetable' : 'Timetable')),
      body: !_loaded
          ? const LoadingView()
          : t == null
          ? ErrorView(
              message: _error == null
                  ? timetableErrorMessage('not_found')
                  : timetableErrorMessage(_error!.code, _error!.message),
              onRetry: _load,
            )
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                if (draft)
                  Card(
                    color: Theme.of(context).colorScheme.tertiaryContainer,
                    child: const ListTile(
                      key: ValueKey('review-banner'),
                      leading: Icon(Icons.rate_review_outlined),
                      title: Text('Check your classes before activating'),
                      subtitle: Text(
                        'Tap a class to correct its subject, room or teacher. '
                        'Your current timetable stays active until you confirm.',
                      ),
                    ),
                  ),
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(t.labels.join(', ')),
                  subtitle: Text(
                    [
                      if (t.semester != null) t.semester!,
                      if (t.versionLabel != null) t.versionLabel!,
                      '${t.sessionCount} classes',
                      if (t.labCount > 0) '${t.labCount} labs',
                    ].join(' · '),
                  ),
                ),
                for (final w in t.warnings)
                  ListTile(dense: true, leading: const Icon(Icons.warning_amber_outlined), title: Text(w)),
                for (final day in t.week) ...[
                  SectionTitle(day.day),
                  if (day.sessions.isEmpty) const ListTile(dense: true, title: Text('No classes')),
                  for (final s in day.sessions)
                    LectureCard(
                      LectureView.fromSession(s),
                      showSections: t.role == 'faculty',
                      highlight: s.editedFields.isEmpty ? null : 'Edited',
                      onTap: draft && !_busy ? () => _edit(s) : null,
                    ),
                ],
                const SizedBox(height: 16),
                if (draft)
                  FilledButton.icon(
                    key: const ValueKey('continue-to-confirm'),
                    icon: const Icon(Icons.arrow_forward),
                    label: const Text('Continue'),
                    onPressed: _busy ? null : () => context.push('${Routes.replace}?timetable=${t.id}'),
                  ),
                TextButton(onPressed: () => context.push(Routes.history), child: const Text('Version history')),
              ],
            ),
    );
  }
}

class _EditDialog extends StatefulWidget {
  const _EditDialog(this.s);
  final TimetableSession s;
  @override
  State<_EditDialog> createState() => _EditDialogState();
}

class _EditDialogState extends State<_EditDialog> {
  late final _subject = TextEditingController(text: widget.s.subject);
  late final _room = TextEditingController(text: widget.s.room ?? '');
  late final _faculty = TextEditingController(text: widget.s.faculty ?? '');

  @override
  void dispose() {
    _subject.dispose();
    _room.dispose();
    _faculty.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text('${widget.s.day} ${widget.s.timeRange}'),
    content: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        TextField(
          controller: _subject,
          decoration: const InputDecoration(labelText: 'Subject'),
          onChanged: (_) => setState(() {}),
        ),
        TextField(
          controller: _room,
          decoration: const InputDecoration(labelText: 'Room', helperText: 'Leave empty if not printed'),
        ),
        TextField(
          controller: _faculty,
          decoration: const InputDecoration(labelText: 'Teacher'),
        ),
        const SizedBox(height: 8),
        const Text('Day and time come from the official timetable and cannot be changed here.'),
      ],
    ),
    actions: [
      TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
      FilledButton(
        onPressed: _subject.text.trim().isEmpty
            ? null
            : () => Navigator.pop(context, {
                'subject': _subject.text.trim(),
                'room': _room.text.trim(),
                'faculty': _faculty.text.trim(),
              }),
        child: const Text('Save'),
      ),
    ],
  );
}

/// Route /history: every timetable you used, newest first (Phase 07).
class HistoryScreen extends ConsumerWidget {
  const HistoryScreen({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) => Scaffold(
    appBar: AppBar(title: const Text('Version history')),
    body: RefreshIndicator(
      onRefresh: () async => ref.invalidate(historyProvider),
      child: AsyncBody<List<PersonalTimetable>>(
        value: ref.watch(historyProvider),
        onRetry: () => ref.invalidate(historyProvider),
        data: (items) => items.isEmpty
            ? ListView(
                children: const [
                  SizedBox(height: 80),
                  EmptyView(
                    icon: Icons.history,
                    title: 'No timetable yet',
                    message: 'Every timetable you activate is kept here, also after a new version replaces it.',
                  ),
                ],
              )
            : ListView(
                padding: const EdgeInsets.all(12),
                children: [
                  for (final t in items)
                    Card(
                      child: ListTile(
                        key: ValueKey('history-${t.id}'),
                        leading: Icon(switch (t.status) {
                          TimetableStatus.active => Icons.check_circle,
                          TimetableStatus.declined => Icons.do_not_disturb_on_outlined,
                          _ => Icons.history,
                        }),
                        title: Text([t.semester, t.versionLabel].whereType<String>().join(' ')),
                        subtitle: Text(
                          [
                            t.labels.join(', '),
                            switch (t.status) {
                              TimetableStatus.active => 'active',
                              TimetableStatus.declined => 'not used (you kept your timetable)',
                              _ => switch (t.archivedReason) {
                                'semester_switch' => 'archived when you switched semesters',
                                'older_restored' => 'archived (you went back to an older version)',
                                _ => 'archived',
                              },
                            },
                            if (t.filename != null) t.filename!,
                          ].join(' · '),
                        ),
                        onTap: t.status == TimetableStatus.active ? () => context.go(Routes.week) : null,
                      ),
                    ),
                ],
              ),
      ),
    ),
  );
}
