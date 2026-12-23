import '../api_envelope.dart';

/// Phase 07: timetable versions (version check, differences, dashboard).

List<String> _strings(Object? v) => [for (final x in (v as List? ?? const [])) x as String];

enum VersionKind {
  first,
  duplicate,
  sameContent,
  newVersion,
  olderVersion,
  differentSemester,
  unknownVersion,
  invalid,
  unknown
}

VersionKind _kind(Object? v) => switch (v) {
      'first' => VersionKind.first,
      'duplicate' => VersionKind.duplicate,
      'same_content' => VersionKind.sameContent,
      'new_version' => VersionKind.newVersion,
      'older_version' => VersionKind.olderVersion,
      'different_semester' => VersionKind.differentSemester,
      'unknown_version' => VersionKind.unknownVersion,
      'invalid' => VersionKind.invalid,
      _ => VersionKind.unknown,
    };

class VersionInfo {
  const VersionInfo(
      {required this.label,
      required this.filename,
      this.semester,
      this.versionLabel,
      this.documentDate,
      this.university,
      this.timetableId});
  final String label; // "Fall 2026 V-4"
  final String filename;
  final String? semester;
  final String? versionLabel;
  final String? documentDate;
  final String? university;
  final String? timetableId;

  factory VersionInfo.fromJson(Object? raw) {
    final m = asMap(raw);
    return VersionInfo(
      label: m['label'] as String,
      filename: m['filename'] as String? ?? '',
      semester: m['semester'] as String?,
      versionLabel: m['version_label'] as String?,
      documentDate: m['document_date'] as String?,
      university: m['university'] as String?,
      timetableId: m['timetable_id'] as String?,
    );
  }
}

/// One class as it appears in a version comparison or on the dashboard.
class ClassBrief {
  const ClassBrief(this.day, this.start, this.end, this.subject, this.room, this.faculty,
      {this.classType, this.sections = const [], this.consolidated = false, this.sessionId});
  final String? day;
  final String? start;
  final String? end;
  final String? subject;
  final String? room;
  final String? faculty;
  final String? classType; // lecture | laboratory | extended
  final List<String> sections;
  final bool consolidated; // a lab over two slots, shown as ONE class
  final String? sessionId;

  String get when => '${day ?? ''} ${start ?? ''}–${end ?? ''}'.trim();
  bool get isLab => classType == 'laboratory';

  factory ClassBrief.fromJson(Object? raw) {
    final m = asMap(raw);
    return ClassBrief(m['day'] as String?, m['start'] as String?, m['end'] as String?, m['subject'] as String?,
        m['room'] as String?, m['faculty'] as String?,
        classType: m['class_type'] as String?,
        sections: _strings(m['sections']),
        consolidated: m['consolidated'] == true,
        sessionId: m['session_id'] as String?);
  }
}

/// The class in progress, or the next one, with real UTC times (GET /dashboard `next_class`).
class NextClass {
  const NextClass(this.info, this.startsAt, this.endsAt, this.inProgress);
  final ClassBrief info;
  final DateTime startsAt; // UTC
  final DateTime endsAt;
  final bool inProgress;

  factory NextClass.fromJson(Object? raw) {
    final m = asMap(raw);
    return NextClass(
        ClassBrief.fromJson(m), _utc(m['starts_at'] as String), _utc(m['ends_at'] as String), m['in_progress'] == true);
  }
}

DateTime _utc(String s) => DateTime.parse(s.endsWith('Z') || s.contains('+') ? s : '${s}Z').toUtc();

class ClassChange {
  const ClassChange(this.subject, this.old, this.now, this.fields);
  final String? subject;
  final ClassBrief old;
  final ClassBrief now;
  final Map<String, Object?> fields; // field -> {old, new}

  factory ClassChange.fromJson(Object? raw) {
    final m = asMap(raw);
    return ClassChange(
        m['subject'] as String?, ClassBrief.fromJson(m['old']), ClassBrief.fromJson(m['new']), asMap(m['fields']));
  }
}

class VersionDifferences {
  const VersionDifferences(
      {required this.added,
      required this.removed,
      required this.changed,
      required this.moved,
      required this.unchanged,
      required this.totalChanges});
  final List<ClassBrief> added;
  final List<ClassBrief> removed;
  final List<ClassChange> changed;
  final List<ClassChange> moved; // the same class at another day / time
  final int unchanged;
  final int totalChanges;

  factory VersionDifferences.fromJson(Object? raw) {
    final m = asMap(raw);
    return VersionDifferences(
      added: [for (final x in m['added'] as List) ClassBrief.fromJson(x)],
      removed: [for (final x in m['removed'] as List) ClassBrief.fromJson(x)],
      changed: [for (final x in m['changed'] as List) ClassChange.fromJson(x)],
      moved: [for (final x in m['moved'] as List) ClassChange.fromJson(x)],
      unchanged: (m['unchanged'] as num).toInt(),
      totalChanges: (m['total_changes'] as num).toInt(),
    );
  }
}

/// How a new document relates to YOUR active timetable, e.g. "New Timetable Version Detected".
class VersionCheck {
  const VersionCheck({
    required this.kind,
    required this.title,
    required this.lines,
    required this.replaceAllowed,
    required this.actions,
    required this.incoming,
    this.requires = const {},
    this.current,
    this.differences,
    this.sameFile = false,
    this.filenameDiffers = false,
  });
  final VersionKind kind;
  final String title;
  final List<String> lines;
  final bool replaceAllowed;
  final List<String> actions; // replace / keep / cancel
  final Map<String, bool> requires; // switch_semester / accept_older / accept_unknown
  final VersionInfo? current;
  final VersionInfo incoming;
  final VersionDifferences? differences;
  final bool sameFile;
  final bool filenameDiffers;

  bool get needsSemesterSwitch => requires['switch_semester'] == true;
  bool get needsOlderConfirmation => requires['accept_older'] == true;
  bool get needsUnknownConfirmation => requires['accept_unknown'] == true;

  factory VersionCheck.fromJson(Object? raw) {
    final m = asMap(raw);
    return VersionCheck(
      kind: _kind(m['kind']),
      title: m['title'] as String,
      lines: _strings(m['lines']),
      replaceAllowed: m['replace_allowed'] == true,
      actions: _strings(m['actions']),
      requires: {for (final e in asMap(m['requires'] ?? const <String, Object?>{}).entries) e.key: e.value == true},
      current: m['current'] == null ? null : VersionInfo.fromJson(m['current']),
      incoming: VersionInfo.fromJson(m['incoming']),
      differences: m['differences'] == null ? null : VersionDifferences.fromJson(m['differences']),
      sameFile: m['same_file'] == true,
      filenameDiffers: m['filename_differs'] == true,
    );
  }
}

/// GET /dashboard.
class Dashboard {
  const Dashboard(
      {required this.hasTimetable,
      required this.today,
      required this.todayClasses,
      this.semester,
      this.versionLabel,
      this.labels = const [],
      this.sessionCount = 0,
      this.remindersScheduled = 0,
      this.nextReminderAt,
      this.nextReminderSubject,
      this.pendingReviewId,
      this.nextClass,
      this.serverTime,
      this.timezone,
      this.university,
      this.labCount = 0});
  final bool hasTimetable;
  final String today;
  final List<ClassBrief> todayClasses;
  final String? semester;
  final String? versionLabel;
  final List<String> labels;
  final int sessionCount;
  final int remindersScheduled;
  final String? nextReminderAt; // "Friday 13:00"
  final String? nextReminderSubject;
  final String? pendingReviewId;
  final NextClass? nextClass;
  final DateTime? serverTime; // UTC: countdowns use the server clock, not the phone's
  final String? timezone;
  final String? university;
  final int labCount;

  /// Difference between the server clock and this device's clock (add it to DateTime.now()).
  Duration clockOffset(DateTime receivedAt) => serverTime == null ? Duration.zero : serverTime!.difference(receivedAt);

  factory Dashboard.fromJson(Object? raw) {
    final m = asMap(raw);
    final r = m['next_reminder'] == null ? null : asMap(m['next_reminder']);
    return Dashboard(
      hasTimetable: m['has_timetable'] == true,
      today: m['today'] as String,
      todayClasses: [for (final x in (m['today_classes'] as List? ?? const [])) ClassBrief.fromJson(x)],
      semester: m['semester'] as String?,
      versionLabel: m['version_label'] as String?,
      labels: _strings(m['labels']),
      sessionCount: (m['session_count'] as num?)?.toInt() ?? 0,
      remindersScheduled: (m['reminders_scheduled'] as num?)?.toInt() ?? 0,
      nextReminderAt: r == null ? null : '${r['day']} ${r['remind_at']}',
      nextReminderSubject: r?['subject'] as String?,
      pendingReviewId: m['pending_review_id'] as String?,
      nextClass: m['next_class'] == null ? null : NextClass.fromJson(m['next_class']),
      serverTime: m['server_time'] == null ? null : _utc(m['server_time'] as String),
      timezone: m['timezone'] as String?,
      university: m['university'] as String?,
      labCount: (m['lab_count'] as num?)?.toInt() ?? 0,
    );
  }
}
