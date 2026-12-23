import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/network/providers.dart';
import '../../core/router/app_router.dart';

/// Phase 05: the timetable read from a shared file (route `/preview?upload=<id>[&section=<id>]`).
/// Read-only: picking a section here only shows it; activating a personal timetable is a later phase.
class PreviewScreen extends ConsumerStatefulWidget {
  const PreviewScreen({super.key, required this.uploadId, this.sectionId});
  final String? uploadId;
  final String? sectionId;

  @override
  ConsumerState<PreviewScreen> createState() => _PreviewScreenState();
}

class _PreviewScreenState extends ConsumerState<PreviewScreen> {
  TimetablePreview? _preview;
  ApiException? _error;
  bool _loading = true;
  String? _section;

  @override
  void initState() {
    super.initState();
    _section = widget.sectionId;
    _load();
  }

  Future<void> _load() async {
    setState(() => _loading = true);
    try {
      final p = await ref.read(apiSessionProvider).getPreview(widget.uploadId ?? '', section: _section);
      if (!mounted) return;
      setState(() {
        _preview = p;
        _error = null;
        _section = p.section?.brief.sectionId ?? _section;
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _pickSection() async {
    final p = _preview;
    if (p == null) return;
    final chosen = await showModalBottomSheet<String>(
      context: context,
      isScrollControlled: true,
      builder: (_) => _SectionPicker(sections: p.sections, selected: _section),
    );
    if (chosen != null && chosen != _section) {
      _section = chosen;
      await _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = _preview;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Timetable preview'),
        leading: IconButton(
          icon: const Icon(Icons.arrow_back),
          onPressed: () => context.go('${Routes.processing}?upload=${widget.uploadId ?? ''}'),
        ),
      ),
      body: p == null
          ? Center(
              child: _loading
                  ? const CircularProgressIndicator()
                  : Padding(
                      padding: const EdgeInsets.all(24),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Text(_error?.userMessage ?? 'Nothing to show.', textAlign: TextAlign.center),
                          const SizedBox(height: 12),
                          FilledButton(onPressed: _load, child: const Text('Try again')),
                        ],
                      ),
                    ),
            )
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                Card(
                  child: ListTile(
                    key: const ValueKey('section-picker'),
                    leading: const Icon(Icons.groups_outlined),
                    title: Text(p.section?.brief.sectionId ?? 'Choose your section'),
                    subtitle: Text(
                      p.section == null
                          ? '${p.sections.length} sections in this timetable'
                          : [
                              if (p.extraction.semester != null) p.extraction.semester!,
                              if (p.extraction.versionLabel != null) p.extraction.versionLabel!,
                              'page ${p.section!.brief.sourcePage}',
                            ].join(' · '),
                    ),
                    trailing: p.sections.length > 1 ? const Icon(Icons.expand_more) : null,
                    onTap: p.sections.length > 1 ? _pickSection : null,
                  ),
                ),
                if (_loading) const LinearProgressIndicator(),
                if (_error != null) Padding(padding: const EdgeInsets.all(8), child: Text(_error!.userMessage)),
                if (p.section != null) ..._week(context, p.section!),
                if (p.section == null)
                  const Padding(padding: EdgeInsets.all(16), child: Text('Pick your section to see its classes.')),
              ],
            ),
    );
  }

  List<Widget> _week(BuildContext context, PreviewSection s) => [
    if (s.homeRooms.isNotEmpty)
      Padding(padding: const EdgeInsets.symmetric(vertical: 4), child: Text('Home rooms: ${s.homeRooms.join(', ')}')),
    for (final w in s.warnings) ListTile(dense: true, leading: const Icon(Icons.error_outline), title: Text(w)),
    for (final day in s.days) ...[
      Padding(
        padding: const EdgeInsets.only(top: 16, bottom: 4),
        child: Text(day, style: Theme.of(context).textTheme.titleMedium),
      ),
      if (s.on(day).isEmpty) const ListTile(dense: true, title: Text('No classes')),
      for (final l in s.on(day)) _LectureTile(l),
    ],
  ];
}

class _LectureTile extends StatelessWidget {
  const _LectureTile(this.l);
  final PreviewLecture l;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final details = [
      l.room ?? 'Room not printed',
      l.faculty?.name ?? 'Teacher not printed',
      if (l.annotations.isNotEmpty) l.annotations.join(', '),
    ].join(' · ');
    return Card(
      child: ListTile(
        key: ValueKey('lecture-${l.id}'),
        leading: SizedBox(
          width: 64,
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Text(l.start),
              Text(l.end, style: Theme.of(context).textTheme.bodySmall),
            ],
          ),
        ),
        title: Text(l.subject),
        subtitle: Text(details),
        trailing: Wrap(
          spacing: 4,
          children: [
            if (l.isLab) const Chip(label: Text('Lab'), visualDensity: VisualDensity.compact),
            if (l.confidence < 0.9 || l.warnings.isNotEmpty)
              Tooltip(
                message: l.warnings.isEmpty ? 'Read with lower confidence: check it' : l.warnings.join('\n'),
                child: Icon(Icons.info_outline, color: scheme.tertiary),
              ),
          ],
        ),
      ),
    );
  }
}

class _SectionPicker extends StatefulWidget {
  const _SectionPicker({required this.sections, this.selected});
  final List<PreviewSectionBrief> sections;
  final String? selected;

  @override
  State<_SectionPicker> createState() => _SectionPickerState();
}

class _SectionPickerState extends State<_SectionPicker> {
  String _query = '';

  @override
  Widget build(BuildContext context) {
    final q = _query.toUpperCase();
    final shown = [
      for (final s in widget.sections)
        if (q.isEmpty || s.sectionId.toUpperCase().contains(q)) s,
    ];
    return SafeArea(
      child: SizedBox(
        height: MediaQuery.of(context).size.height * 0.75,
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.all(12),
              child: TextField(
                autofocus: true,
                decoration: const InputDecoration(
                  prefixIcon: Icon(Icons.search),
                  hintText: 'Search a section, e.g. BCS-FA26-1A',
                ),
                onChanged: (v) => setState(() => _query = v.trim()),
              ),
            ),
            Expanded(
              child: ListView(
                children: [
                  for (final s in shown)
                    ListTile(
                      selected: s.sectionId == widget.selected,
                      title: Text(s.sectionId),
                      subtitle: Text('${s.lectures} classes · page ${s.sourcePage}'),
                      onTap: () => Navigator.pop(context, s.sectionId),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
