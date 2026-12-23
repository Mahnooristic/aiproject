import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/network/providers.dart';
import '../reminders/reminder_controller.dart';

/// Server data for the timetable screens. Every value comes from the API (the signed-in user's own records).

/// The user's active timetable, or null when they have none yet.
final activeTimetableProvider = FutureProvider.autoDispose<PersonalTimetable?>(
  (ref) => ref.read(apiSessionProvider).getActiveTimetable(),
);

/// The dashboard plus the moment it was received (to align the countdown with the server clock).
final dashboardProvider = FutureProvider.autoDispose<(Dashboard, DateTime)>((ref) async {
  final d = await ref.read(apiSessionProvider).getDashboard();
  return (d, DateTime.now().toUtc());
});

final notificationsProvider = FutureProvider.autoDispose<List<AppNotification>>(
  (ref) => ref.read(apiSessionProvider).getNotifications(),
);

final historyProvider = FutureProvider.autoDispose<List<PersonalTimetable>>(
  (ref) => ref.read(apiSessionProvider).getHistory(),
);

/// After a timetable changes (Replace / Keep / Cancel), everything that shows it reloads.
void refreshTimetableViews(WidgetRef ref) {
  ref.invalidate(activeTimetableProvider);
  ref.invalidate(dashboardProvider);
  ref.invalidate(notificationsProvider);
  ref.invalidate(historyProvider);
  // Phase 09: the phone's reminders follow the new timetable (old ones cancelled, new ones scheduled)
  unawaited(ref.read(reminderControllerProvider.notifier).sync());
}
