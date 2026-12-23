import '../api_envelope.dart';

/// Phase 09: local lecture reminders.
///
/// The server keeps one reminder record per class of the user's active timetable and serves the *plan*
/// (`GET /reminders/plan`). The phone schedules it as local Android alarms (Kotlin, see
/// android/.../reminders): one notification 30 minutes (the user's lead time) before each class, a two-slot lab
/// being one class. [ReminderSync] connects the two; it never touches another user's reminders.

DateTime _utc(String s) => DateTime.parse(s.endsWith('Z') || s.contains('+') ? s : '${s}Z').toUtc();

/// One class reminder of the plan. [raw] is passed to the phone unchanged (snake_case keys).
class ReminderPlanItem {
  const ReminderPlanItem(this.raw);
  final Map<String, Object?> raw;

  String get key => raw['key'] as String;
  String get sessionId => raw['session_id'] as String;
  String get subject => raw['subject'] as String;
  String? get room => raw['room'] as String?;
  String get classType => raw['class_type'] as String;
  bool get isLab => classType == 'laboratory';
  String get classDay => raw['class_day'] as String;
  String get classStart => raw['class_start'] as String;
  String get classEnd => raw['class_end'] as String;
  String get remindDay => raw['remind_day'] as String;
  String get remindAt => raw['remind_at'] as String;
  int get leadMinutes => (raw['lead_minutes'] as num).toInt();
  String get timezone => raw['timezone'] as String;
  DateTime get nextFireAt => _utc(raw['next_fire_at'] as String);
}

/// GET /reminders/plan.
class ReminderPlan {
  const ReminderPlan({
    required this.userId,
    required this.enabled,
    required this.leadMinutes,
    required this.revision,
    required this.generatedAt,
    required this.reminders,
    this.timetableId,
    this.versionLabel,
  });
  final String userId;
  final bool enabled;
  final int leadMinutes;
  final int revision;
  final DateTime generatedAt;
  final List<ReminderPlanItem> reminders; // empty when reminders are switched off
  final String? timetableId;
  final String? versionLabel;

  ReminderPlanItem? get next =>
      reminders.isEmpty ? null : reminders.reduce((a, b) => a.nextFireAt.isBefore(b.nextFireAt) ? a : b);

  factory ReminderPlan.fromJson(Object? raw) {
    final m = asMap(raw);
    return ReminderPlan(
      userId: m['user_id'] as String,
      enabled: m['enabled'] as bool,
      leadMinutes: (m['lead_minutes'] as num).toInt(),
      revision: (m['revision'] as num? ?? 0).toInt(),
      generatedAt: _utc(m['generated_at'] as String),
      reminders: [for (final r in (m['reminders'] as List? ?? const [])) ReminderPlanItem(asMap(r))],
      timetableId: m['timetable_id'] as String?,
      versionLabel: m['version_label'] as String?,
    );
  }
}

/// GET / PUT /reminders/preferences.
class ReminderPreferences {
  const ReminderPreferences({required this.enabled, required this.leadMinutes, this.leadChoices = defaultChoices});
  static const defaultChoices = [5, 10, 15, 20, 30, 45, 60];
  final bool enabled;
  final int leadMinutes;
  final List<int> leadChoices;

  factory ReminderPreferences.fromJson(Object? raw) {
    final m = asMap(raw);
    return ReminderPreferences(
      enabled: m['enabled'] as bool,
      leadMinutes: (m['lead_minutes'] as num).toInt(),
      leadChoices: [for (final x in (m['lead_choices'] as List? ?? defaultChoices)) (x as num).toInt()],
    );
  }
}

/// What the phone did with a plan (the Kotlin engine's SyncResult).
class ReminderSyncResult {
  const ReminderSyncResult(
      {required this.total,
      required this.scheduled,
      required this.kept,
      required this.cancelled,
      required this.blocked,
      required this.mergedOrDuplicate,
      required this.invalid,
      required this.permission,
      required this.exact});
  final int total, scheduled, kept, cancelled, blocked, mergedOrDuplicate, invalid;
  final bool permission; // notifications allowed
  final bool exact; // exact alarms allowed (Android 12+ setting)

  factory ReminderSyncResult.fromMap(Object? raw) {
    final m = asMap(raw);
    int n(String k) => (m[k] as num? ?? 0).toInt();
    return ReminderSyncResult(
        total: n('total'),
        scheduled: n('scheduled'),
        kept: n('kept'),
        cancelled: n('cancelled'),
        blocked: n('blocked'),
        mergedOrDuplicate: n('merged_or_duplicate'),
        invalid: n('invalid'),
        permission: m['permission'] == true,
        exact: m['exact'] == true);
  }
}

/// The phone's reminder state for one user (the Kotlin engine's ReminderStatus).
class ReminderDeviceStatus {
  const ReminderDeviceStatus(
      {required this.total,
      required this.scheduled,
      required this.blocked,
      required this.permission,
      required this.exact,
      this.nextFireAt,
      this.nextSubject});
  final int total, scheduled, blocked;
  final bool permission, exact;
  final DateTime? nextFireAt;
  final String? nextSubject;

  factory ReminderDeviceStatus.fromMap(Object? raw) {
    final m = asMap(raw);
    final next = m['next_fire_at'] as num?;
    return ReminderDeviceStatus(
        total: (m['total'] as num? ?? 0).toInt(),
        scheduled: (m['scheduled'] as num? ?? 0).toInt(),
        blocked: (m['blocked'] as num? ?? 0).toInt(),
        permission: m['permission'] == true,
        exact: m['exact'] == true,
        nextFireAt: next == null ? null : DateTime.fromMillisecondsSinceEpoch(next.toInt(), isUtc: true),
        nextSubject: m['next_subject'] as String?);
  }
}

/// The phone's reminder scheduler (Android: MethodChannel `pk.edu.smarttimetable/reminders`).
abstract class ReminderDevice {
  Future<ReminderSyncResult> sync(String userId, {required bool enabled, required List<Map<String, Object?>> items});
  Future<int> cancelUser(String userId);
  Future<ReminderDeviceStatus> status(String userId);
  Future<bool> testNotification(int leadMinutes);
}

/// Why a sync did not reach the phone.
class ReminderSyncException implements Exception {
  const ReminderSyncException(this.message);
  final String message;
  @override
  String toString() => message;
}

/// Brings the phone's alarms in line with the server plan for ONE signed-in user.
class ReminderSync {
  ReminderSync(this.fetchPlan, this.device);
  final Future<ReminderPlan> Function() fetchPlan;
  final ReminderDevice device;
  Future<ReminderSyncResult>? _running;

  /// Fetches the plan and gives it to the phone. A plan for another user is refused (the phone keeps what it
  /// has); when the plan cannot be fetched the phone also keeps its alarms (they stay valid offline). Calls
  /// made while a sync runs share it.
  Future<ReminderSyncResult> run(String userId) {
    final running = _running;
    if (running != null) return running;
    final f = _run(userId);
    _running = f;
    return f.whenComplete(() => _running = null);
  }

  Future<ReminderSyncResult> _run(String userId) async {
    if (userId.isEmpty) throw const ReminderSyncException('Not signed in.');
    final plan = await fetchPlan();
    if (plan.userId != userId) {
      throw const ReminderSyncException('The reminder plan belongs to another account; nothing was changed.');
    }
    return device.sync(userId, enabled: plan.enabled, items: [for (final r in plan.reminders) r.raw]);
  }

  /// Sign-out or account deletion: removes this user's reminders from the phone (no one else's).
  Future<int> signOut(String userId) => device.cancelUser(userId);
}

/// One line describing the phone's reminders, for Settings.
String reminderStatusLine(ReminderDeviceStatus s, {required bool enabled}) {
  if (!enabled) return 'Reminders are off.';
  if (!s.permission) return 'Notifications are not allowed, so no reminder can be shown.';
  if (s.total == 0) return 'No reminders: there is no active timetable yet.';
  final exact = s.exact ? '' : ' (Android may deliver them a few minutes late)';
  return '${s.scheduled} lecture reminder${s.scheduled == 1 ? '' : 's'} scheduled$exact.';
}
