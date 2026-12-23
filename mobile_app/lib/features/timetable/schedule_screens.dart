import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/router/app_router.dart';
import '../../shared/widgets/lecture_card.dart';
import '../../shared/widgets/states.dart';
import 'timetable_providers.dart';

const _allDays = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

String _today() => _allDays[DateTime.now().weekday - 1];

Widget _noTimetable(BuildContext context) => EmptyView(
  icon: Icons.event_busy_outlined,
  title: 'No active timetable',
  message: 'Share your official university timetable with the app and confirm your classes.',
  action: OutlinedButton(onPressed: () => context.push(Routes.help), child: const Text('How to share a file')),
);

// ================================================================= weekly timetable

/// Monday–Friday tabs (plus a weekend day only if the timetable uses it). Each day is a time grid: a card's
/// height follows the class length, so a two-slot lab is ONE continuous card (route /timetable/week).
class WeeklyTimetableScreen extends ConsumerWidget {
  const WeeklyTimetableScreen({super.key, this.initialDay});
  final String? initialDay;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tt = ref.watch(activeTimetableProvider);
    return tt.when(
      skipLoadingOnRefresh: true,
      loading: () => Scaffold(
        appBar: AppBar(title: const Text('Weekly timetable')),
        body: const LoadingView(),
      ),
      error: (e, _) => Scaffold(
        appBar: AppBar(title: const Text('Weekly timetable')),
        body: ErrorView.of(e, onRetry: () => ref.invalidate(activeTimetableProvider)),
      ),
      data: (t) {
        if (t == null) {
          return Scaffold(
            appBar: AppBar(title: const Text('Weekly timetable')),
            body: _noTimetable(context),
          );
        }
        final days = visibleDays(t.week.where((d) => d.sessions.isNotEmpty).map((d) => d.day));
        final start = initialDay != null && days.contains(initialDay)
            ? days.indexOf(initialDay!)
            : initialDayIndex(DateTime.now(), days);
        return DefaultTabController(
          length: days.length,
          initialIndex: start,
          child: Scaffold(
            appBar: AppBar(
              title: Text('Weekly timetable · ${[t.semester, t.versionLabel].whereType<String>().join(' ')}'),
              actions: [
                IconButton(
                  tooltip: 'Day view',
                  icon: const Icon(Icons.view_day_outlined),
                  onPressed: () => context.push('${Routes.day}?day=${_today()}'),
                ),
              ],
              bottom: TabBar(
                isScrollable: days.length > 5,
                tabs: [for (final d in days) Tab(key: ValueKey('tab-$d'), text: d.substring(0, 3))],
              ),
            ),
            body: RefreshIndicator(
              onRefresh: () async => ref.invalidate(activeTimetableProvider),
              child: TabBarView(
                children: [
                  for (final d in days)
                    _DayGrid(t.dayOf(d)?.sessions ?? const [], day: d, faculty: t.role == 'faculty'),
                ],
              ),
            ),
          ),
        );
      },
    );
  }
}

class _DayGrid extends StatelessWidget {
  const _DayGrid(this.sessions, {required this.day, required this.faculty});
  final List<TimetableSession> sessions;
  final String day;
  final bool faculty;
  static const _pxPerMin = 1.15;
  static const _gutter = 52.0;

  @override
  Widget build(BuildContext context) {
    if (sessions.isEmpty) {
      return ListView(
        children: [
          const SizedBox(height: 80),
          EmptyView(icon: Icons.weekend_outlined, title: 'No classes on $day'),
        ],
      );
    }
    final earliest = sessions.map((s) => s.start).reduce((a, b) => a.compareTo(b) < 0 ? a : b);
    final latest = sessions.map((s) => s.end).reduce((a, b) => a.compareTo(b) > 0 ? a : b);
    final g0 = earliest.compareTo('08:30') < 0 ? earliest : '08:30';
    final g1 = latest.compareTo('18:00') > 0 ? latest : '18:00';
    final blocks = layoutDay<TimetableSession>(sessions, (s) => s.start, (s) => s.end, gridStart: g0, gridEnd: g1);
    final total = (minutesOf(g1) - minutesOf(g0)) * _pxPerMin;
    final muted = Theme.of(context).colorScheme.outlineVariant;
    return LayoutBuilder(
      builder: (context, box) {
        final width = box.maxWidth - _gutter - 12;
        return ListView(
          padding: const EdgeInsets.symmetric(vertical: 12),
          children: [
            SizedBox(
              height: total + 16,
              child: Stack(
                children: [
                  // hour lines and labels
                  for (var m = (minutesOf(g0) ~/ 60 + 1) * 60; m <= minutesOf(g1); m += 60)
                    Positioned(
                      top: (m - minutesOf(g0)) * _pxPerMin,
                      left: 0,
                      right: 0,
                      child: Row(
                        children: [
                          SizedBox(
                            width: _gutter,
                            child: Text(
                              '${(m ~/ 60).toString().padLeft(2, '0')}:00',
                              textAlign: TextAlign.center,
                              style: Theme.of(context).textTheme.labelSmall,
                            ),
                          ),
                          Expanded(child: Divider(height: 1, color: muted)),
                        ],
                      ),
                    ),
                  for (final b in blocks)
                    Positioned(
                      top: b.top * _pxPerMin,
                      height: b.height * _pxPerMin,
                      left: _gutter + b.lane * width / b.lanes,
                      width: width / b.lanes,
                      child: LectureCard(
                        LectureView.fromSession(b.item),
                        dense: true,
                        showSections: faculty,
                        onTap: () => context.push('${Routes.lecture}?session=${b.item.id}'),
                      ),
                    ),
                ],
              ),
            ),
          ],
        );
      },
    );
  }
}

// ================================================================= daily timetable

/// One day as a list of lecture cards, with previous / next day buttons (route /timetable/day?day=Monday).
class DailyTimetableScreen extends ConsumerWidget {
  const DailyTimetableScreen({super.key, this.day});
  final String? day;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final d = _allDays.contains(day) ? day! : _today();
    final tt = ref.watch(activeTimetableProvider);
    final i = _allDays.indexOf(d);
    void go(int delta) => context.replace('${Routes.day}?day=${_allDays[(i + delta) % 7]}');
    return Scaffold(
      appBar: AppBar(
        title: Text(d == _today() ? 'Today · $d' : d),
        actions: [
          IconButton(tooltip: 'Previous day', icon: const Icon(Icons.chevron_left), onPressed: () => go(-1)),
          IconButton(tooltip: 'Next day', icon: const Icon(Icons.chevron_right), onPressed: () => go(1)),
        ],
      ),
      body: AsyncBody<PersonalTimetable?>(
        value: tt,
        onRetry: () => ref.invalidate(activeTimetableProvider),
        data: (t) {
          if (t == null) return _noTimetable(context);
          final sessions = t.dayOf(d)?.sessions ?? const <TimetableSession>[];
          if (sessions.isEmpty) {
            return EmptyView(icon: Icons.weekend_outlined, title: 'No classes on $d');
          }
          return ListView(
            padding: const EdgeInsets.all(16),
            children: [
              Text(
                '${sessions.length} class${sessions.length == 1 ? '' : 'es'} · '
                '${sessions.first.start}–${sessions.last.end}',
                style: Theme.of(context).textTheme.titleSmall,
              ),
              const SizedBox(height: 8),
              for (final s in sessions)
                LectureCard(
                  LectureView.fromSession(s),
                  showSections: t.role == 'faculty',
                  onTap: () => context.push('${Routes.lecture}?session=${s.id}'),
                ),
            ],
          );
        },
      ),
    );
  }
}

// ================================================================= lecture details

/// Everything known about one class of the active timetable (route `/lecture?session=<id>`).
class LectureDetailsScreen extends ConsumerWidget {
  const LectureDetailsScreen({super.key, required this.sessionId});
  final String? sessionId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tt = ref.watch(activeTimetableProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Lecture details')),
      body: AsyncBody<PersonalTimetable?>(
        value: tt,
        onRetry: () => ref.invalidate(activeTimetableProvider),
        data: (t) {
          final s = t?.sessions.where((x) => x.id == sessionId).firstOrNull;
          if (s == null) {
            return const EmptyView(
              icon: Icons.search_off,
              title: 'Class not found',
              message: 'It is not part of your active timetable (it may have changed with a new version).',
            );
          }
          final reminder = minutesOf(s.start) - 30;
          final remindAt =
              '${(reminder ~/ 60).toString().padLeft(2, '0')}:${(reminder % 60).toString().padLeft(2, '0')}';
          return ListView(
            padding: const EdgeInsets.all(16),
            children: [
              LectureCard(LectureView.fromSession(s), showSections: true),
              const SectionTitle('Details'),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    children: [
                      InfoRow('Subject', s.subject, icon: Icons.menu_book_outlined),
                      InfoRow('Day', s.day, icon: Icons.today_outlined),
                      InfoRow('Time', durationLabel(s.start, s.end), icon: Icons.schedule),
                      InfoRow('Class type', switch (s.classType) {
                        'laboratory' => s.consolidated ? 'Lab (one continuous session over two slots)' : 'Lab',
                        'extended' => 'Extended class',
                        _ => 'Lecture',
                      }, icon: Icons.category_outlined),
                      InfoRow('Teacher', s.faculty ?? 'Not printed in the timetable', icon: Icons.person_outline),
                      InfoRow('Room', s.room ?? 'Not printed in the timetable', icon: Icons.place_outlined),
                      InfoRow('Section', s.sections.join(', '), icon: Icons.groups_outlined),
                      if (s.annotations.isNotEmpty)
                        InfoRow('Notes', s.annotations.join(', '), icon: Icons.sticky_note_2_outlined),
                      InfoRow('Reminder', '$remindAt (30 minutes before)', icon: Icons.notifications_outlined),
                      InfoRow(
                        'Timetable',
                        [t!.semester, t.versionLabel].whereType<String>().join(' '),
                        icon: Icons.calendar_month_outlined,
                      ),
                    ],
                  ),
                ),
              ),
              if (s.editedFields.isNotEmpty)
                Card(
                  child: ListTile(
                    leading: const Icon(Icons.edit_note),
                    title: Text('You corrected: ${s.editedFields.join(', ')}'),
                    subtitle: Text(
                      s.original.entries.map((e) => '${e.key} was ${e.value ?? 'not printed'}').join(' · '),
                    ),
                  ),
                ),
              for (final w in s.warnings)
                Card(
                  child: ListTile(leading: const Icon(Icons.info_outline), title: Text(w)),
                ),
              if (s.confidence < 0.9)
                const Card(
                  child: ListTile(
                    leading: Icon(Icons.visibility_outlined),
                    title: Text('Read from an image with lower confidence: check it against the original.'),
                  ),
                ),
            ],
          );
        },
      ),
    );
  }
}
