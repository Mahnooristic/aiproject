import 'dart:async';

import 'package:flutter/services.dart';
import 'package:sta_core/sta_core.dart';

/// The phone's lecture reminders (Phase 09). On Android: MethodChannel `pk.edu.smarttimetable/reminders`,
/// implemented by MainActivity.kt + reminders/ReminderCore.kt (alarms, channel, reboot rescheduling).
abstract interface class ReminderBridge implements ReminderDevice {
  /// The session id of a reminder the user tapped while the app was running.
  Stream<String> get opened;

  /// The session id of the reminder that opened the app, once.
  Future<String?> takeOpened();

  Future<bool> openNotificationSettings();

  /// Android 12+: the "Alarms & reminders" setting (exact timing). False where it does not exist.
  Future<bool> openExactAlarmSettings();
}

class MethodChannelReminderBridge implements ReminderBridge {
  MethodChannelReminderBridge() {
    _channel.setMethodCallHandler((call) async {
      if (call.method == 'opened' && call.arguments is String) _opened.add(call.arguments as String);
      return null;
    });
  }

  static const _channel = MethodChannel('pk.edu.smarttimetable/reminders');
  final _opened = StreamController<String>.broadcast();

  @override
  Stream<String> get opened => _opened.stream;

  Future<T> _call<T>(String method, [Map<String, Object?>? args]) async {
    try {
      return await _channel.invokeMethod<T>(method, args) as T;
    } on PlatformException catch (e) {
      throw ReminderSyncException(e.message ?? 'Reminders could not be updated on this phone.');
    } on MissingPluginException {
      throw const ReminderSyncException('Lecture reminders need the Android app.');
    }
  }

  @override
  Future<ReminderSyncResult> sync(
    String userId, {
    required bool enabled,
    required List<Map<String, Object?>> items,
  }) async => ReminderSyncResult.fromMap(
    await _call<Object?>('sync', {'user_id': userId, 'enabled': enabled, 'reminders': items}),
  );

  @override
  Future<int> cancelUser(String userId) async => (await _call<int?>('cancelUser', {'user_id': userId})) ?? 0;

  @override
  Future<ReminderDeviceStatus> status(String userId) async =>
      ReminderDeviceStatus.fromMap(await _call<Object?>('status', {'user_id': userId}));

  @override
  Future<bool> testNotification(int leadMinutes) async => (await _call<bool?>('test', {'lead': leadMinutes})) ?? false;

  @override
  Future<String?> takeOpened() => _call<String?>('takeOpened');

  @override
  Future<bool> openNotificationSettings() async => (await _call<bool?>('openNotificationSettings')) ?? false;

  @override
  Future<bool> openExactAlarmSettings() async => (await _call<bool?>('openExactAlarmSettings')) ?? false;
}

/// Platforms without the Android host (desktop runs of the app): reminders are not available, and say so.
class NoReminderBridge implements ReminderBridge {
  const NoReminderBridge();
  static const _why = ReminderSyncException('Lecture reminders need the Android app.');

  @override
  Stream<String> get opened => const Stream.empty();
  @override
  Future<ReminderSyncResult> sync(String userId, {required bool enabled, required List<Map<String, Object?>> items}) =>
      Future.error(_why);
  @override
  Future<int> cancelUser(String userId) async => 0;
  @override
  Future<ReminderDeviceStatus> status(String userId) => Future.error(_why);
  @override
  Future<bool> testNotification(int leadMinutes) async => false;
  @override
  Future<String?> takeOpened() async => null;
  @override
  Future<bool> openNotificationSettings() async => false;
  @override
  Future<bool> openExactAlarmSettings() async => false;
}
