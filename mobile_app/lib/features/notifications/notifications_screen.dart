import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sta_core/sta_core.dart';

import '../../shared/widgets/states.dart';
import '../timetable/timetable_providers.dart';

const _lastReadKey = 'notifications_last_read_v1';

/// When the user last opened the notifications (stored on the device; the feed itself is from the server).
final lastReadProvider = FutureProvider<DateTime?>((ref) async {
  final ms = (await SharedPreferences.getInstance()).getInt(_lastReadKey);
  return ms == null ? null : DateTime.fromMillisecondsSinceEpoch(ms, isUtc: true);
});

Future<void> markAllRead(WidgetRef ref) async {
  await (await SharedPreferences.getInstance()).setInt(_lastReadKey, DateTime.now().toUtc().millisecondsSinceEpoch);
  ref.invalidate(lastReadProvider);
}

/// Unread count for the navigation badge.
final unreadCountProvider = Provider.autoDispose<int>((ref) {
  final items = ref.watch(notificationsProvider).valueOrNull ?? const [];
  final last = ref.watch(lastReadProvider).valueOrNull;
  return items.where((n) => n.unreadSince(last)).length;
});

IconData _icon(String kind) => switch (kind) {
  'reminder' => Icons.alarm,
  'invalid_file' => Icons.gpp_bad_outlined,
  'new_version' => Icons.fiber_new_outlined,
  'activated' => Icons.check_circle_outline,
  'archived' => Icons.inventory_2_outlined,
  'kept_current' => Icons.do_not_disturb_on_outlined,
  _ => Icons.notifications_outlined,
};

/// Notifications (route /notifications, a main tab): upcoming class reminders, then timetable events.
class NotificationsScreen extends ConsumerWidget {
  const NotificationsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final feed = ref.watch(notificationsProvider);
    final last = ref.watch(lastReadProvider).valueOrNull;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Notifications'),
        actions: [
          TextButton(
            key: const ValueKey('mark-all-read'),
            onPressed: () => markAllRead(ref),
            child: const Text('Mark all read'),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: () async => ref.invalidate(notificationsProvider),
        child: AsyncBody<List<AppNotification>>(
          value: feed,
          onRetry: () => ref.invalidate(notificationsProvider),
          data: (items) {
            if (items.isEmpty) {
              return ListView(
                children: const [
                  SizedBox(height: 80),
                  EmptyView(
                    icon: Icons.notifications_none,
                    title: 'No notifications yet',
                    message: 'Class reminders and news about your timetable files appear here.',
                  ),
                ],
              );
            }
            final upcoming = items.where((n) => n.upcoming).toList();
            final events = items.where((n) => !n.upcoming).toList();
            return ListView(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              children: [
                if (upcoming.isNotEmpty) const SectionTitle('Upcoming reminders'),
                for (final n in upcoming) _Tile(n, unread: false),
                if (events.isNotEmpty) const SectionTitle('Timetable'),
                for (final n in events) _Tile(n, unread: n.unreadSince(last)),
              ],
            );
          },
        ),
      ),
    );
  }
}

class _Tile extends StatelessWidget {
  const _Tile(this.n, {required this.unread});
  final AppNotification n;
  final bool unread;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final when = n.at.toLocal();
    final loc = MaterialLocalizations.of(context);
    return Card(
      color: unread ? cs.primaryContainer.withValues(alpha: .5) : null,
      child: ListTile(
        key: ValueKey('notification-${n.id}'),
        leading: Icon(_icon(n.kind), color: n.kind == 'invalid_file' ? cs.error : cs.primary),
        title: Text(n.title, style: unread ? const TextStyle(fontWeight: FontWeight.w600) : null),
        subtitle: Text('${n.body}\n${loc.formatMediumDate(when)} ${loc.formatTimeOfDay(TimeOfDay.fromDateTime(when))}'),
        isThreeLine: true,
        trailing: n.route == null ? null : const Icon(Icons.chevron_right),
        onTap: n.route == null ? null : () => context.push(n.route!),
      ),
    );
  }
}
