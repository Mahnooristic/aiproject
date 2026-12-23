import 'package:flutter/material.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/theme/app_theme.dart';

/// What a lecture card shows; built from any of the server's class shapes (never from sample data).
class LectureView {
  const LectureView({
    required this.subject,
    required this.start,
    required this.end,
    this.day,
    this.room,
    this.faculty,
    this.sections = const [],
    this.isLab = false,
    this.consolidated = false,
    this.sessionId,
    this.warnings = const [],
  });

  final String subject;
  final String start;
  final String end;
  final String? day;
  final String? room; // null: not printed in the timetable
  final String? faculty; // null: not printed
  final List<String> sections;
  final bool isLab;
  final bool consolidated; // a lab over two slots: ONE continuous card
  final String? sessionId;
  final List<String> warnings;

  factory LectureView.fromSession(TimetableSession s) => LectureView(
    subject: s.subject,
    start: s.start,
    end: s.end,
    day: s.day,
    room: s.room,
    faculty: s.faculty,
    sections: s.sections,
    isLab: s.isLab,
    consolidated: s.consolidated,
    sessionId: s.id,
    warnings: s.warnings,
  );

  factory LectureView.fromBrief(ClassBrief c) => LectureView(
    subject: c.subject ?? '',
    start: c.start ?? '',
    end: c.end ?? '',
    day: c.day,
    room: c.room,
    faculty: c.faculty,
    sections: c.sections,
    isLab: c.isLab,
    consolidated: c.consolidated,
    sessionId: c.sessionId,
  );
}

/// One class: subject, time, teacher, room (and sections for faculty). A lab is tinted and labelled, and a
/// lab over two slots is a single card showing its whole span.
class LectureCard extends StatelessWidget {
  const LectureCard(this.l, {super.key, this.onTap, this.showSections = false, this.dense = false, this.highlight});
  final LectureView l;
  final VoidCallback? onTap;
  final bool showSections;
  final bool dense; // inside the weekly grid
  final String? highlight; // e.g. "Now" / "Next"

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final tt = Theme.of(context).textTheme;
    final bg = l.isLab ? AppTheme.labContainer(cs) : AppTheme.lectureContainer(cs);
    final fg = l.isLab ? cs.onTertiaryContainer : cs.onPrimaryContainer;
    final where = l.room ?? 'Room not printed';
    final who = l.faculty ?? 'Teacher not printed';
    return Semantics(
      button: onTap != null,
      label:
          '${l.subject}, ${l.isLab ? 'lab, ' : ''}${l.start} to ${l.end}, $where, $who'
          '${showSections && l.sections.isNotEmpty ? ', ${l.sections.join(', ')}' : ''}',
      excludeSemantics: true,
      child: Card(
        color: bg,
        margin: dense ? const EdgeInsets.all(1) : null,
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          key: l.sessionId == null ? null : ValueKey('lecture-${l.sessionId}'),
          onTap: onTap,
          child: Padding(
            padding: EdgeInsets.all(dense ? 8 : 14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        '${l.start}–${l.end}',
                        style: tt.labelLarge?.copyWith(color: fg, fontWeight: FontWeight.w600),
                      ),
                    ),
                    if (highlight != null) _Tag(highlight!, cs.primary, cs.onPrimary),
                    if (l.isLab) ...[const SizedBox(width: 4), _Tag('Lab', cs.tertiary, cs.onTertiary)],
                  ],
                ),
                const SizedBox(height: 4),
                Text(
                  l.subject,
                  maxLines: dense ? 2 : 3,
                  overflow: TextOverflow.ellipsis,
                  style: (dense ? tt.titleSmall : tt.titleMedium)?.copyWith(color: fg),
                ),
                const SizedBox(height: 4),
                _Line(Icons.place_outlined, where, fg, muted: l.room == null),
                _Line(Icons.person_outline, who, fg, muted: l.faculty == null),
                if (showSections && l.sections.isNotEmpty) _Line(Icons.groups_outlined, l.sections.join(', '), fg),
                if (l.consolidated && !dense)
                  _Line(Icons.link, 'One continuous session (${durationLabel(l.start, l.end).split(' · ').last})', fg),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _Tag extends StatelessWidget {
  const _Tag(this.text, this.bg, this.fg);
  final String text;
  final Color bg;
  final Color fg;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
    decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(8)),
    child: Text(text, style: Theme.of(context).textTheme.labelSmall?.copyWith(color: fg)),
  );
}

class _Line extends StatelessWidget {
  const _Line(this.icon, this.text, this.color, {this.muted = false});
  final IconData icon;
  final String text;
  final Color color;
  final bool muted;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 2),
    child: Row(
      children: [
        Icon(icon, size: 16, color: color.withValues(alpha: .8)),
        const SizedBox(width: 6),
        Expanded(
          child: Text(
            text,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: TextStyle(color: color, fontStyle: muted ? FontStyle.italic : null),
          ),
        ),
      ],
    ),
  );
}
