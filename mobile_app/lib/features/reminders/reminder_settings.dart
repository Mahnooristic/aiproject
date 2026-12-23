import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/network/providers.dart';
import '../../shared/widgets/form_widgets.dart';
import '../../shared/widgets/states.dart';
import 'reminder_controller.dart';

final _permissionStatusProvider = FutureProvider.autoDispose<PermissionStatus>(
  (ref) => ref.read(notificationPermissionProvider).status(),
);

String _time(DateTime utc) {
  final l = utc.toLocal();
  const days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
  return '${days[l.weekday - 1]} ${l.hour.toString().padLeft(2, '0')}:${l.minute.toString().padLeft(2, '0')}';
}

/// Settings → Lecture reminders (Phase 09): permission, on/off, lead time, what the phone has scheduled,
/// exact timing, a test notification and the Android channel settings.
class ReminderSettingsSection extends ConsumerWidget {
  const ReminderSettingsSection({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final perm = ref.watch(_permissionStatusProvider);
    final prefs = ref.watch(reminderPreferencesProvider);
    final status = ref.watch(reminderStatusProvider);
    final ctl = ref.read(reminderControllerProvider.notifier);
    final sync = ref.watch(reminderControllerProvider);
    final bridge = ref.read(reminderBridgeProvider);

    Future<void> change({bool? enabled, int? lead}) async {
      try {
        await ctl.updatePreferences(enabled: enabled, leadMinutes: lead);
      } catch (e) {
        if (context.mounted) showApiError(context, e);
      }
    }

    // what the phone itself reports (NotificationManager), else the runtime permission
    final granted = status.valueOrNull?.permission ?? perm.valueOrNull?.isGranted ?? false;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        perm.when(
          loading: () => const ListTile(title: Text('Notifications'), trailing: CircularProgressIndicator()),
          error: (e, _) => ListTile(title: const Text('Notifications'), subtitle: Text('$e')),
          data: (s) => ListTile(
            key: const ValueKey('notification-permission'),
            leading: Icon(s.isGranted ? Icons.notifications_active : Icons.notifications_off_outlined),
            title: const Text('Notifications'),
            subtitle: Text(
              s.isGranted
                  ? 'Allowed.'
                  : s.isPermanentlyDenied
                  ? 'Blocked in Android settings, so no reminder can be shown. Tap to open settings.'
                  : 'Not allowed yet, so no reminder can be shown. Tap to allow notifications.',
            ),
            trailing: s.isGranted ? const Icon(Icons.check_circle) : const Icon(Icons.chevron_right),
            onTap: s.isGranted
                ? null
                : () async {
                    final svc = ref.read(notificationPermissionProvider);
                    if (s.isPermanentlyDenied) {
                      await svc.openSettings();
                    } else {
                      await svc.request();
                    }
                    ref.invalidate(_permissionStatusProvider);
                    await ctl.sync();
                  },
          ),
        ),
        prefs.when(
          loading: () => const ListTile(title: Text('Lecture reminders'), trailing: CircularProgressIndicator()),
          error: (e, _) => ErrorView.of(e, onRetry: () => ref.invalidate(reminderPreferencesProvider)),
          data: (p) => Column(
            children: [
              SwitchListTile(
                key: const ValueKey('reminders-enabled'),
                secondary: const Icon(Icons.alarm),
                title: const Text('Lecture reminders'),
                subtitle: Text(
                  p.enabled
                      ? 'One notification ${p.leadMinutes} minutes before each class. A continuous lab gets one.'
                      : 'Off: no lecture notifications on this phone.',
                ),
                value: p.enabled,
                onChanged: (v) => change(enabled: v),
              ),
              ListTile(
                leading: const Icon(Icons.timer_outlined),
                title: const Text('Remind me'),
                enabled: p.enabled,
                trailing: DropdownButton<int>(
                  key: const ValueKey('reminder-lead'),
                  value: p.leadChoices.contains(p.leadMinutes) ? p.leadMinutes : null,
                  onChanged: p.enabled ? (v) => v == null ? null : change(lead: v) : null,
                  items: [
                    for (final m in p.leadChoices)
                      DropdownMenuItem(value: m, child: Text('$m min before${m == 30 ? ' (default)' : ''}')),
                  ],
                ),
              ),
              status.when(
                loading: () => const ListTile(title: Text('On this phone'), trailing: CircularProgressIndicator()),
                error: (e, _) => ListTile(
                  leading: const Icon(Icons.info_outline),
                  title: const Text('On this phone'),
                  subtitle: Text(e is ReminderSyncException ? e.message : '$e'),
                ),
                data: (s) => s == null
                    ? const SizedBox.shrink()
                    : Column(
                        children: [
                          ListTile(
                            key: const ValueKey('reminder-status'),
                            leading: const Icon(Icons.event_available_outlined),
                            title: const Text('On this phone'),
                            subtitle: Text(
                              [
                                reminderStatusLine(s, enabled: p.enabled),
                                if (p.enabled && s.nextFireAt != null && s.nextSubject != null)
                                  'Next: ${s.nextSubject} at ${_time(s.nextFireAt!)}.',
                                if (sync.error != null) 'Last update failed: ${sync.error}',
                              ].join('\n'),
                            ),
                            trailing: sync.syncing
                                ? const SizedBox.square(dimension: 20, child: CircularProgressIndicator(strokeWidth: 2))
                                : IconButton(
                                    key: const ValueKey('reminder-resync'),
                                    tooltip: 'Update reminders now',
                                    icon: const Icon(Icons.sync),
                                    onPressed: ctl.sync,
                                  ),
                          ),
                          if (p.enabled && s.permission && !s.exact)
                            ListTile(
                              key: const ValueKey('exact-alarms'),
                              leading: const Icon(Icons.schedule),
                              title: const Text('Allow exact timing'),
                              subtitle: const Text(
                                'Android is not allowing alarms at the exact minute, so a reminder may arrive a '
                                'few minutes late. Tap to allow "Alarms & reminders".',
                              ),
                              onTap: () async => await bridge.openExactAlarmSettings(),
                            ),
                        ],
                      ),
              ),
              ListTile(
                key: const ValueKey('reminder-test'),
                leading: const Icon(Icons.notifications_outlined),
                title: const Text('Send a test notification'),
                enabled: granted,
                onTap: () async {
                  final ok = await ctl.testNotification(p.leadMinutes).catchError((Object _) => false);
                  if (context.mounted) {
                    showMessage(
                      context,
                      ok ? 'Test notification sent.' : 'Notifications are not allowed on this phone.',
                    );
                  }
                },
              ),
              ListTile(
                leading: const Icon(Icons.tune),
                title: const Text('Sound and vibration'),
                subtitle: const Text('Android notification settings for "Lecture reminders"'),
                onTap: () async => await bridge.openNotificationSettings(),
              ),
            ],
          ),
        ),
      ],
    );
  }
}
