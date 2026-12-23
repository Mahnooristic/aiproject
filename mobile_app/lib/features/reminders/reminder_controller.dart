import 'dart:io' show Platform;

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/network/providers.dart';
import '../../core/reminders/reminder_channel.dart';
import '../auth/auth_controller.dart';

final reminderBridgeProvider = Provider<ReminderBridge>(
  (ref) => !kIsWeb && Platform.isAndroid ? MethodChannelReminderBridge() : const NoReminderBridge(),
);

final reminderPreferencesProvider = FutureProvider.autoDispose<ReminderPreferences>(
  (ref) => ref.watch(apiSessionProvider).getReminderPreferences(),
);

/// What the phone has scheduled for the signed-in user (null when signed out).
final reminderStatusProvider = FutureProvider.autoDispose<ReminderDeviceStatus?>((ref) async {
  final user = ref.watch(authProvider.select((a) => a.user));
  if (user == null) return null;
  return ref.watch(reminderBridgeProvider).status(user.id);
});

class ReminderState {
  const ReminderState({this.syncing = false, this.last, this.error, this.syncedAt});
  final bool syncing;
  final ReminderSyncResult? last;
  final String? error;
  final DateTime? syncedAt;
}

/// Keeps the phone's lecture reminders in step with the signed-in user's timetable (Phase 09).
///
/// Synced after sign-in, when the app comes back to the foreground, after a timetable is activated or
/// replaced, after the reminder settings change and after notifications are allowed. Only ever for the
/// signed-in user: reminders of anyone else who used this phone are not touched.
class ReminderController extends Notifier<ReminderState> {
  late final ReminderSync _sync = ReminderSync(
    () => ref.read(apiSessionProvider).getReminderPlan(),
    ref.read(reminderBridgeProvider),
  );

  @override
  ReminderState build() => const ReminderState();

  Future<ReminderSyncResult?> sync() async {
    final user = ref.read(authProvider).user;
    if (user == null || !user.emailVerified) return null;
    state = ReminderState(syncing: true, last: state.last, syncedAt: state.syncedAt);
    try {
      final r = await _sync.run(user.id);
      state = ReminderState(last: r, syncedAt: DateTime.now());
      ref.invalidate(reminderStatusProvider);
      return r;
    } on Object catch (e) {
      // The phone keeps the alarms it already has (they stay valid offline).
      state = ReminderState(last: state.last, syncedAt: state.syncedAt, error: e is ApiException ? e.message : '$e');
      return null;
    }
  }

  /// Sign-out / account deletion: this user's reminders leave the phone.
  Future<void> signOut(String userId) async {
    try {
      await _sync.signOut(userId);
    } on Object {
      // nothing scheduled, or not on Android
    }
    state = const ReminderState();
  }

  Future<ReminderPreferences> updatePreferences({bool? enabled, int? leadMinutes}) async {
    final p = await ref.read(apiSessionProvider).updateReminderPreferences(enabled: enabled, leadMinutes: leadMinutes);
    ref.invalidate(reminderPreferencesProvider);
    await sync();
    return p;
  }

  Future<bool> testNotification(int leadMinutes) => ref.read(reminderBridgeProvider).testNotification(leadMinutes);
}

final reminderControllerProvider = NotifierProvider<ReminderController, ReminderState>(ReminderController.new);
