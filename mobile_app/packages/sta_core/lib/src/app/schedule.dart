/// Phase 08: pure timetable-view logic for the app (unit-tested without Flutter).
library;

/// The week the app navigates: Monday to Friday (Saturday / Sunday appear only when a timetable uses them).
const weekdays = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'];
const _allDays = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

/// The days to show: Monday–Friday plus any weekend day that has classes.
List<String> visibleDays(Iterable<String> usedDays) => [
      for (final d in _allDays)
        if (weekdays.contains(d) || usedDays.contains(d)) d
    ];

/// Monday–Friday tab to open first: today on a weekday, Monday on the weekend.
int initialDayIndex(DateTime localNow, List<String> days) {
  final today = _allDays[localNow.weekday - 1];
  final i = days.indexOf(today);
  return i < 0 ? 0 : i;
}

int minutesOf(String hhmm) {
  final p = hhmm.split(':');
  return int.parse(p[0]) * 60 + int.parse(p[1]);
}

/// One block of the day grid: a class from [start] to [end]. A two-slot lab is ONE block spanning both slots.
class GridBlock<T> {
  const GridBlock(this.item, this.top, this.height, this.lane, this.lanes);
  final T item;
  final double top; // minutes from the grid start
  final double height; // minutes
  final int lane; // 0-based column when classes overlap (faculty clashes)
  final int lanes;
}

/// Lays out one day's classes on a vertical time grid ([gridStart]..[gridEnd], 'HH:MM').
/// Overlapping classes get side-by-side lanes; nothing is ever split into slots.
List<GridBlock<T>> layoutDay<T>(List<T> items, String Function(T) start, String Function(T) end,
    {String gridStart = '08:30', String gridEnd = '18:00'}) {
  final g0 = minutesOf(gridStart), g1 = minutesOf(gridEnd);
  final sorted = [...items]..sort((a, b) => minutesOf(start(a)).compareTo(minutesOf(start(b))));
  final out = <GridBlock<T>>[];
  var cluster = <(T, int, int, int)>[]; // item, s, e, lane
  var clusterEnd = -1;
  void flush() {
    final lanes = cluster.isEmpty ? 1 : cluster.map((c) => c.$4).reduce((a, b) => a > b ? a : b) + 1;
    for (final (item, s, e, lane) in cluster) {
      final top = (s.clamp(g0, g1) - g0).toDouble();
      out.add(GridBlock(item, top, (e.clamp(g0, g1) - g0) - top, lane, lanes));
    }
    cluster = [];
  }

  for (final it in sorted) {
    final s = minutesOf(start(it)), e = minutesOf(end(it));
    if (s >= clusterEnd) {
      flush();
      clusterEnd = e;
    } else if (e > clusterEnd) {
      clusterEnd = e;
    }
    final used = {
      for (final c in cluster)
        if (c.$3 > s) c.$4
    };
    var lane = 0;
    while (used.contains(lane)) {
      lane++;
    }
    cluster.add((it, s, e, lane));
  }
  flush();
  return out;
}

/// "in 2 h 05 min", "in 12 min", "now" (for a class in progress: "ends in 40 min").
String formatCountdown(Duration d, {bool inProgress = false}) {
  if (d.isNegative || d.inSeconds == 0) return inProgress ? 'ending now' : 'now';
  final days = d.inDays, hours = d.inHours % 24, minutes = d.inMinutes % 60;
  final parts = <String>[
    if (days > 0) '$days d',
    if (hours > 0) '$hours h',
    if (days == 0) (hours > 0 ? '${minutes.toString().padLeft(2, '0')} min' : '${d.inMinutes < 1 ? 1 : minutes} min'),
  ];
  return '${inProgress ? 'ends in' : 'in'} ${parts.join(' ')}';
}

/// "13:30–16:30 · 3 h" (a lab over two slots shows its full span).
String durationLabel(String start, String end) {
  final m = minutesOf(end) - minutesOf(start);
  final h = m ~/ 60, r = m % 60;
  return '$start–$end · ${h > 0 ? '$h h' : ''}${h > 0 && r > 0 ? ' ' : ''}${r > 0 ? '$r min' : ''}';
}
