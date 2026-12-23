import '../api_envelope.dart';
import 'versions.dart';

export 'versions.dart';

/// Phase 06: personal timetable matching and review (backend `/timetables`).

enum MatchStatus { matched, needsConfirmation, notFound, unknown }

MatchStatus _matchStatus(Object? v) => switch (v) {
      'matched' => MatchStatus.matched,
      'needs_confirmation' => MatchStatus.needsConfirmation,
      'not_found' => MatchStatus.notFound,
      _ => MatchStatus.unknown,
    };

List<String> _strings(Object? v) => [for (final x in (v as List? ?? const [])) x as String];

/// A section (student) or a printed teacher name (faculty) the user may choose.
class MatchCandidate {
  const MatchCandidate(
      {required this.key,
      required this.label,
      this.detail = '',
      this.score,
      this.department,
      this.spellings = const [],
      this.lectures = 0,
      this.sections = const []});
  final String key;
  final String label;
  final String detail;
  final double? score;
  final String? department;
  final List<String> spellings;
  final int lectures;
  final List<String> sections;

  factory MatchCandidate.fromJson(Object? raw) {
    final m = asMap(raw);
    return MatchCandidate(
      key: m['key'] as String,
      label: m['label'] as String,
      detail: m['detail'] as String? ?? '',
      score: (m['score'] as num?)?.toDouble(),
      department: m['department'] as String?,
      spellings: _strings(m['spellings']),
      lectures: (m['lectures'] as num?)?.toInt() ?? 0,
      sections: _strings(m['sections']),
    );
  }
}

/// GET /timetables/match: which part of the timetable is the signed-in user's. Never a guess: when the
/// status is [MatchStatus.needsConfirmation] the user must choose among [candidates].
class TimetableMatch {
  const TimetableMatch(
      {required this.uploadId,
      required this.kind,
      required this.status,
      required this.message,
      required this.query,
      this.selected,
      this.method,
      this.multiple = false,
      this.candidates = const [],
      this.evidence = const [],
      this.warnings = const []});
  final String uploadId;
  final String kind; // student | faculty
  final MatchStatus status;
  final String message;
  final String query;
  final String? selected;
  final String? method;
  final bool multiple; // faculty may choose several printed spellings of their own name
  final List<MatchCandidate> candidates;
  final List<String> evidence;
  final List<String> warnings;

  bool get isFaculty => kind == 'faculty';

  factory TimetableMatch.fromJson(Object? raw) {
    final m = asMap(raw);
    return TimetableMatch(
      uploadId: m['upload_id'] as String,
      kind: m['kind'] as String,
      status: _matchStatus(m['status']),
      message: m['message'] as String,
      query: m['query'] as String? ?? '',
      selected: m['selected'] as String?,
      method: m['method'] as String?,
      multiple: m['multiple'] == true,
      candidates: [for (final c in (m['candidates'] as List? ?? const [])) MatchCandidate.fromJson(c)],
      evidence: _strings(m['evidence']),
      warnings: _strings(m['warnings']),
    );
  }
}

/// One class in a personal timetable. A lab over two slots is ONE session ([consolidated]).
class TimetableSession {
  const TimetableSession({
    required this.id,
    required this.day,
    required this.start,
    required this.end,
    required this.slotIndices,
    required this.subject,
    required this.classType,
    required this.sections,
    required this.consolidated,
    required this.confidence,
    this.annotations = const [],
    this.room,
    this.faculty,
    this.facultyDepartment,
    this.warnings = const [],
    this.editedFields = const [],
    this.original = const {},
  });
  final String id;
  final String day;
  final String start;
  final String end;
  final List<int> slotIndices;
  final String subject;
  final List<String> annotations;
  final String? room; // null: not printed
  final String? faculty; // null: not printed
  final String? facultyDepartment;
  final String classType; // lecture | laboratory | extended
  final List<String> sections;
  final bool consolidated;
  final double confidence;
  final List<String> warnings;
  final List<String> editedFields;
  final Map<String, Object?> original;

  bool get isLab => classType == 'laboratory';
  String get timeRange => '$start–$end';

  factory TimetableSession.fromJson(Object? raw) {
    final m = asMap(raw);
    return TimetableSession(
      id: m['id'] as String,
      day: m['day'] as String,
      start: m['start'] as String,
      end: m['end'] as String,
      slotIndices: [for (final i in m['slot_indices'] as List) (i as num).toInt()],
      subject: m['subject'] as String,
      annotations: _strings(m['annotations']),
      room: m['room'] as String?,
      faculty: m['faculty'] as String?,
      facultyDepartment: m['faculty_department'] as String?,
      classType: m['class_type'] as String,
      sections: _strings(m['sections']),
      consolidated: m['consolidated'] == true,
      confidence: (m['confidence'] as num).toDouble(),
      warnings: _strings(m['warnings']),
      editedFields: _strings(m['edited_fields']),
      original: m['original'] == null ? const {} : asMap(m['original']),
    );
  }
}

class TimetableDay {
  const TimetableDay(this.day, this.sessions);
  final String day;
  final List<TimetableSession> sessions;
}

enum TimetableStatus { draft, active, archived, declined, cancelled, unknown }

TimetableStatus _status(Object? v) => switch (v) {
      'draft' => TimetableStatus.draft,
      'active' => TimetableStatus.active,
      'archived' || 'superseded' => TimetableStatus.archived, // Phase 06 called it superseded
      'declined' => TimetableStatus.declined,
      'cancelled' => TimetableStatus.cancelled,
      _ => TimetableStatus.unknown,
    };

/// A personal timetable (draft under review, or the active one).
class PersonalTimetable {
  const PersonalTimetable({
    required this.id,
    required this.status,
    required this.role,
    required this.uploadId,
    required this.labels,
    required this.week,
    required this.sessionCount,
    required this.labCount,
    required this.edited,
    required this.chosenByUser,
    this.semester,
    this.versionLabel,
    this.evidence = const [],
    this.warnings = const [],
    this.filename,
    this.archivedReason,
    this.replacedBy,
    this.versionCheck,
  });
  final String id;
  final TimetableStatus status;
  final String role;
  final String uploadId;
  final List<String> labels; // the section(s) or printed name(s) this timetable was made for
  final List<TimetableDay> week;
  final int sessionCount;
  final int labCount;
  final bool edited;
  final bool chosenByUser;
  final String? semester;
  final String? versionLabel;
  final List<String> evidence;
  final List<String> warnings;
  final String? filename;
  final String? archivedReason; // replaced | semester_switch | older_restored | unknown_replaced
  final String? replacedBy;
  final VersionCheck? versionCheck; // with a new draft

  bool get isDraft => status == TimetableStatus.draft;
  List<TimetableSession> get sessions => [for (final d in week) ...d.sessions];
  TimetableDay? dayOf(String day) => week.where((d) => d.day == day).firstOrNull;

  factory PersonalTimetable.fromJson(Object? raw) {
    final m = asMap(raw);
    final match = asMap(m['match']);
    return PersonalTimetable(
      id: m['id'] as String,
      status: _status(m['status']),
      role: m['role'] as String,
      uploadId: m['upload_id'] as String,
      labels: _strings(match['labels']),
      week: [
        for (final d in m['week'] as List)
          TimetableDay(
              asMap(d)['day'] as String, [for (final s in asMap(d)['sessions'] as List) TimetableSession.fromJson(s)])
      ],
      sessionCount: (m['session_count'] as num).toInt(),
      labCount: (m['lab_count'] as num?)?.toInt() ?? 0,
      edited: m['edited'] == true,
      chosenByUser: match['chosen_by_user'] == true,
      semester: m['semester'] as String?,
      versionLabel: m['version_label'] as String?,
      evidence: _strings(match['evidence']),
      warnings: _strings(match['warnings']),
      filename: m['filename'] as String?,
      archivedReason: m['archived_reason'] as String?,
      replacedBy: m['replaced_by'] as String?,
      versionCheck: m['version_check'] == null ? null : VersionCheck.fromJson(m['version_check']),
    );
  }
}

/// User-facing text for timetable error codes.
String timetableErrorMessage(String code, [String? serverMessage]) => switch (code) {
      'no_match' => serverMessage ?? 'Your class could not be found in this timetable.',
      'confirmation_required' => 'Please choose from the options first.',
      'invalid_choice' => 'You can only choose from the options offered for this timetable.',
      'not_draft' => serverMessage ?? 'This timetable can no longer be changed.',
      'no_active_timetable' => 'You have no active timetable yet. Share your university timetable to create one.',
      'not_activatable' => serverMessage ?? 'This timetable file cannot be used.',
      'profile_incomplete' => 'Complete your profile first.',
      'already_active' => serverMessage ?? 'This timetable is already active. Nothing needs to change.',
      'semester_switch_required' => 'Please confirm that you want to switch semesters.',
      'older_version_confirmation_required' => 'Please confirm that you want to go back to the older version.',
      'unknown_version_confirmation_required' => 'Please confirm that you want to use this timetable.',
      'transactions_unavailable' => 'Your timetable cannot be changed right now. Nothing was changed.',
      _ => serverMessage ?? 'Something went wrong. Please try again.',
    };
