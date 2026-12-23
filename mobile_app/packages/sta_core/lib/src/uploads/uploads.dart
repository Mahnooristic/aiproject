import '../api_envelope.dart';
import '../api_exception.dart';

/// Supported formats and limits. Mirrors the backend (`uploads/validation.py`, MAX_UPLOAD_MB) and the
/// Android share core (`ShareRules.kt`); `tests/integration/test_cross_language_rules.py` keeps them equal.
abstract final class UploadRules {
  static const int maxBytes = 25 * 1024 * 1024;
  static const int maxItemsPerShare = 5;
  static const Map<String, String> extensions = {
    'pdf': 'pdf',
    'xls': 'xls',
    'xlsx': 'xlsx',
    'csv': 'csv',
    'jpg': 'jpeg',
    'jpeg': 'jpeg',
    'png': 'png',
  };
  static const Map<String, String> mimeForType = {
    'pdf': 'application/pdf',
    'xls': 'application/vnd.ms-excel',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'csv': 'text/csv',
    'jpeg': 'image/jpeg',
    'png': 'image/png',
  };

  /// Client-side check before any network traffic (the server repeats every check).
  static ApiException? precheck(SharedFile f) {
    if (f.sizeBytes <= 0) return _local('empty_file', 'The shared file is empty.');
    if (f.sizeBytes > maxBytes) {
      return _local('file_too_large', 'This file is larger than ${maxBytes ~/ (1024 * 1024)} MB.');
    }
    if (!mimeForType.containsKey(f.fileType)) {
      return _local('unsupported_file_type', uploadErrorMessage('unsupported_file_type'));
    }
    return null;
  }

  static ApiException _local(String code, String message) =>
      ApiException(kind: ApiErrorKind.validation, code: code, message: message);
}

/// A file Android copied into the app's private storage (from the share channel map).
class SharedFile {
  const SharedFile({
    required this.id,
    required this.path,
    required this.displayName,
    required this.fileType,
    required this.mimeType,
    required this.sizeBytes,
    required this.sha256,
    required this.origin,
    required this.batchId,
    required this.batchSize,
    required this.receivedAt,
    this.sourceApp,
  });

  final String id;
  final String path;
  final String displayName;
  final String fileType; // pdf | xls | xlsx | csv | jpeg | png
  final String mimeType;
  final int sizeBytes;
  final String sha256;
  final String origin; // share | open_with | picker
  final String? sourceApp;
  final String batchId;
  final int batchSize;
  final DateTime receivedAt;

  static final _id = RegExp(r'^[0-9a-f]{32}$');
  static final _sha = RegExp(r'^[0-9a-f]{64}$');

  /// Strict: a malformed map from the platform side is a bug, not something to guess around.
  factory SharedFile.fromMap(Object? raw) {
    final m = asMap(raw);
    final id = m['id'];
    final sha = m['sha256'];
    final type = m['fileType'];
    if (id is! String || !_id.hasMatch(id)) throw const FormatException('SharedFile.id');
    if (sha is! String || !_sha.hasMatch(sha)) throw const FormatException('SharedFile.sha256');
    if (type is! String || !UploadRules.mimeForType.containsKey(type))
      throw const FormatException('SharedFile.fileType');
    final origin = switch (m['origin']) { 'open_with' => 'open_with', 'picker' => 'picker', _ => 'share' };
    return SharedFile(
      id: id,
      path: m['path'] as String,
      displayName: m['displayName'] as String,
      fileType: type,
      mimeType: UploadRules.mimeForType[type]!,
      sizeBytes: (m['sizeBytes'] as num).toInt(),
      sha256: sha,
      origin: origin,
      sourceApp: m['sourceApp'] as String?,
      batchId: m['batchId'] as String,
      batchSize: (m['batchSize'] as num).toInt(),
      receivedAt: DateTime.fromMillisecondsSinceEpoch((m['receivedAtMillis'] as num).toInt(), isUtc: true),
    );
  }

  String get sizeLabel => formatBytes(sizeBytes);

  @override
  bool operator ==(Object other) => other is SharedFile && other.id == id;

  @override
  int get hashCode => id.hashCode;
}

/// A file Android refused, with the reason shown to the user.
class ShareRejectionInfo {
  const ShareRejectionInfo(this.code, this.message, this.displayName);
  final String code;
  final String message;
  final String? displayName;
}

/// Result of one share action (one or more files) reported by Android.
class ShareBatch {
  const ShareBatch(
      {required this.batchId, required this.accepted, required this.rejected, required this.alreadyPending});
  final String batchId;
  final List<SharedFile> accepted;
  final List<ShareRejectionInfo> rejected;
  final Set<String> alreadyPending;

  factory ShareBatch.fromMap(Object? raw) {
    final m = asMap(raw);
    return ShareBatch(
      batchId: m['batchId'] as String,
      accepted: [for (final a in (m['accepted'] as List? ?? const [])) SharedFile.fromMap(a)],
      rejected: [
        for (final r in (m['rejected'] as List? ?? const []))
          ShareRejectionInfo(
              asMap(r)['code'] as String, asMap(r)['message'] as String, asMap(r)['displayName'] as String?)
      ],
      alreadyPending: {for (final id in (m['alreadyPending'] as List? ?? const [])) id as String},
    );
  }
}

/// Pending shared files and what to show next. Pure state, unit-tested; the Flutter controller feeds
/// it from the platform channel.
class ShareInbox {
  const ShareInbox({this.files = const [], this.importing = false, this.notices = const []});

  /// Files waiting for upload, oldest first.
  final List<SharedFile> files;

  /// Android is still copying a shared file (large files take a moment).
  final bool importing;

  /// Messages about refused files from the latest share.
  final List<ShareRejectionInfo> notices;

  bool get hasPending => files.isNotEmpty;

  /// The files the receive screen offers: the most recent share's batch (several when the user shared
  /// several files), otherwise the oldest pending file.
  List<SharedFile> get current {
    if (files.isEmpty) return const [];
    final latest = files.reduce((a, b) => b.receivedAt.isAfter(a.receivedAt) ? b : a);
    return files.where((f) => f.batchId == latest.batchId).toList();
  }

  ShareInbox withPending(List<SharedFile> pending) => ShareInbox(
      files: [...pending]..sort((a, b) => a.receivedAt.compareTo(b.receivedAt)),
      importing: importing,
      notices: notices);

  ShareInbox startImport() => ShareInbox(files: files, importing: true, notices: const []);

  ShareInbox applyBatch(ShareBatch b) {
    final byId = {for (final f in files) f.id: f};
    for (final f in b.accepted) {
      byId[f.id] = f;
    }
    final merged = byId.values.toList()..sort((a, b) => a.receivedAt.compareTo(b.receivedAt));
    // A file shared again while still pending moves to the front as the current share.
    final refreshed = [
      for (final f in merged)
        if (b.alreadyPending.contains(f.id)) f._rebatched(b.batchId, b.accepted.length) else f
    ];
    return ShareInbox(files: refreshed, importing: false, notices: b.rejected);
  }

  ShareInbox remove(Iterable<String> ids) {
    final drop = ids.toSet();
    return ShareInbox(files: [
      for (final f in files)
        if (!drop.contains(f.id)) f
    ], importing: importing, notices: notices);
  }

  /// The user picked [chosen] from a multi-file share: the other files of that batch are discarded.
  List<String> othersInBatch(SharedFile chosen) => [
        for (final f in files)
          if (f.batchId == chosen.batchId && f.id != chosen.id) f.id
      ];

  ShareInbox clearNotices() => ShareInbox(files: files, importing: importing);
}

extension on SharedFile {
  SharedFile _rebatched(String batchId, int size) => SharedFile(
        id: id,
        path: path,
        displayName: displayName,
        fileType: fileType,
        mimeType: mimeType,
        sizeBytes: sizeBytes,
        sha256: sha256,
        origin: origin,
        sourceApp: sourceApp,
        batchId: batchId,
        batchSize: size,
        receivedAt: DateTime.now().toUtc(),
      );
}

/// Upload lifecycle (backend `uploads.status`). Phase 04 adds document validation:
/// received -> validating -> validated | needsReview | invalid   (failed: the check itself could not run).
/// Phase 05: validated -> processing -> extracted in the same background job (failed: `failedStage`).
enum UploadStatus {
  received('received'),
  validating('validating'),
  validated('validated'),
  needsReview('needs_review'),
  invalid('invalid'),
  failed('failed'),
  processing('processing'),
  extracted('extracted'),
  cancelled('cancelled'),
  unknown('unknown');

  const UploadStatus(this.wire);
  final String wire;

  static UploadStatus parse(Object? v) => values.firstWhere((s) => s.wire == v, orElse: () => unknown);

  /// The server is still working on it: keep polling.
  bool get inProgress => this == received || this == validating || this == processing;
}

/// Texts and steps of the document validation (exact wording required by the master prompt).
abstract final class ValidationCopy {
  static const invalidTitle = 'Invalid Timetable File';
  static const invalidMessage =
      'This file cannot be used to generate your timetable. Please share your official university timetable.';
  static const uncertainTitle = 'Could not confirm this timetable';

  /// The ten pipeline steps in order (keys match the server's `validation.steps[].key`).
  static const steps = <(String, String)>[
    ('mime', 'File type check'),
    ('integrity', 'File integrity'),
    ('text', 'Text extraction'),
    ('tables', 'Table detection'),
    ('classification', 'Document classification'),
    ('indicators', 'Timetable indicators'),
    ('semester_version', 'Semester and version'),
    ('batch_section', 'Batches and sections'),
    ('confidence', 'Confidence'),
    ('decision', 'Final decision'),
  ];
}

/// The fourteen extraction modules in order (keys match the server's `extraction_progress.key`).
abstract final class ExtractionCopy {
  static const modules = <(String, String)>[
    ('classification', 'Document classification'),
    ('pdf', 'PDF extraction'),
    ('excel', 'Excel extraction'),
    ('csv', 'CSV extraction'),
    ('preprocess', 'Image preprocessing'),
    ('ocr', 'OCR'),
    ('layout', 'Layout detection'),
    ('table', 'Table structure recognition'),
    ('understanding', 'Timetable understanding'),
    ('faculty', 'Faculty extraction'),
    ('sections', 'Student section extraction'),
    ('normalize', 'Data normalisation'),
    ('validation', 'Timetable validation'),
    ('json', 'Structured JSON generation'),
  ];
}

enum ValidationDecision { valid, uncertain, invalid, unknown }

class ValidationStep {
  const ValidationStep(this.key, this.name, this.status, this.detail);
  final String key;
  final String name;
  final String status; // passed | warning | failed | skipped
  final String detail;
}

/// Result of the server's document validation (`UploadOut.validation`).
class ValidationInfo {
  const ValidationInfo({
    required this.decision,
    required this.confidence,
    required this.activatable,
    required this.title,
    required this.message,
    required this.documentType,
    this.reason,
    this.evidence = const [],
    this.steps = const [],
    this.semester,
    this.versionLabel,
    this.documentDate,
    this.institution,
    this.campus,
    this.documentTitle,
    this.sectionCount = 0,
    this.sections = const [],
    this.programs = const [],
    this.batches = const [],
    this.pageCount = 0,
    this.ocrUsed = false,
  });

  final ValidationDecision decision;
  final double confidence;
  final bool activatable;
  final String title;
  final String message;
  final String? reason;
  final List<String> evidence;
  final String documentType;
  final List<ValidationStep> steps;
  final String? semester;
  final String? versionLabel;
  final String? documentDate;
  final String? institution;
  final String? campus;
  final String? documentTitle;
  final int sectionCount;
  final List<String> sections;
  final List<String> programs;
  final List<String> batches;
  final int pageCount;
  final bool ocrUsed;

  int get confidencePercent => (confidence * 100).round();

  factory ValidationInfo.fromJson(Object? raw) {
    final m = asMap(raw);
    List<String> strings(Object? v) => [for (final x in (v as List? ?? const [])) x as String];
    final decision =
        ValidationDecision.values.firstWhere((d) => d.name == m['decision'], orElse: () => ValidationDecision.unknown);
    return ValidationInfo(
      decision: decision,
      confidence: (m['confidence'] as num).toDouble(),
      // never trust a flag over the decision: only "valid" can be activated
      activatable: m['activatable'] == true && decision == ValidationDecision.valid,
      title: m['title'] as String,
      message: m['message'] as String,
      reason: m['reason'] as String?,
      evidence: strings(m['evidence']),
      documentType: m['document_type'] as String? ?? 'unknown',
      steps: [
        for (final st in (m['steps'] as List? ?? const []))
          ValidationStep(asMap(st)['key'] as String, asMap(st)['name'] as String, asMap(st)['status'] as String,
              asMap(st)['detail'] as String? ?? '')
      ],
      semester: m['semester'] as String?,
      versionLabel: m['version_label'] as String?,
      documentDate: m['document_date'] as String?,
      institution: m['institution'] as String?,
      campus: m['campus'] as String?,
      documentTitle: m['document_title'] as String?,
      sectionCount: (m['section_count'] as num?)?.toInt() ?? 0,
      sections: strings(m['sections']),
      programs: strings(m['programs']),
      batches: strings(m['batches']),
      pageCount: (m['page_count'] as num?)?.toInt() ?? 0,
      ocrUsed: m['ocr_used'] == true,
    );
  }
}

/// Live progress while the server validates (`UploadOut.validation_progress`).
class ValidationProgress {
  const ValidationProgress(this.step, this.total, this.key, this.name);
  final int step; // completed steps
  final int total;
  final String? key;
  final String? name;
  double get fraction => total > 0 ? (step / total).clamp(0.0, 1.0) : 0;
}

/// Summary of the timetable read from the file (`UploadOut.extraction`).
class ExtractionSummary {
  const ExtractionSummary({
    required this.engineVersion,
    required this.sections,
    required this.lectures,
    required this.labs,
    required this.validationPassed,
    this.labsConsolidated = 0,
    this.extended = 0,
    this.faculty = 0,
    this.rooms = 0,
    this.pages = 0,
    this.pagesOcr = 0,
    this.validationErrors = 0,
    this.validationWarnings = 0,
    this.semester,
    this.versionLabel,
    this.versionNumber,
    this.confidence = 0,
    this.reused = false,
    this.warnings = const [],
  });

  final String engineVersion;
  final int sections;
  final int lectures;
  final int labs;
  final int labsConsolidated;
  final int extended;
  final int faculty;
  final int rooms;
  final int pages;
  final int pagesOcr;
  final bool validationPassed;
  final int validationErrors;
  final int validationWarnings;
  final String? semester;
  final String? versionLabel;
  final int? versionNumber;
  final double confidence;
  final bool reused;
  final List<String> warnings;

  bool get usedOcr => pagesOcr > 0;

  factory ExtractionSummary.fromJson(Object? raw) {
    final m = asMap(raw);
    int n(String k) => (m[k] as num?)?.toInt() ?? 0;
    return ExtractionSummary(
      engineVersion: m['engine_version'] as String,
      sections: n('sections'),
      lectures: n('lectures'),
      labs: n('labs'),
      labsConsolidated: n('labs_consolidated'),
      extended: n('extended'),
      faculty: n('faculty'),
      rooms: n('rooms'),
      pages: n('pages'),
      pagesOcr: n('pages_ocr'),
      validationPassed: m['validation_passed'] == true,
      validationErrors: n('validation_errors'),
      validationWarnings: n('validation_warnings'),
      semester: m['semester'] as String?,
      versionLabel: m['version_label'] as String?,
      versionNumber: (m['version_number'] as num?)?.toInt(),
      confidence: (m['confidence'] as num?)?.toDouble() ?? 0,
      reused: m['reused'] == true,
      warnings: [for (final w in (m['warnings'] as List? ?? const [])) w as String],
    );
  }
}

/// `UploadOut` from the backend.
class UploadInfo {
  const UploadInfo({
    required this.id,
    required this.originalFilename,
    required this.fileType,
    required this.sizeBytes,
    required this.sha256,
    required this.status,
    required this.duplicate,
    required this.contentStored,
    required this.createdAt,
    this.activatable = false,
    this.validation,
    this.progress,
    this.validationError,
    this.validationAttempts = 0,
    this.failedStage,
    this.extraction,
    this.extractionProgress,
    this.extractionError,
  });

  final String id;
  final String originalFilename;
  final String fileType;
  final int sizeBytes;
  final String sha256;
  final UploadStatus status;
  final bool duplicate;
  final bool contentStored;
  final DateTime createdAt;
  final bool activatable;
  final ValidationInfo? validation;
  final ValidationProgress? progress;
  final String? validationError;
  final int validationAttempts;
  final String? failedStage; // status failed: "validation" | "extraction"
  final ExtractionSummary? extraction; // status extracted
  final ValidationProgress? extractionProgress; // status processing (same shape: step / total / key / name)
  final String? extractionError;

  /// Why a failed upload failed, for the failure card.
  String? get failureMessage => failedStage == 'extraction' ? (extractionError ?? validationError) : validationError;

  /// The timetable read from the file can be opened (GET /uploads/{id}/preview).
  bool get hasPreview => status == UploadStatus.extracted && extraction != null;

  /// Retry is offered for a failed check and for uncertain / invalid results.
  bool get canRetryValidation =>
      status == UploadStatus.failed || status == UploadStatus.needsReview || status == UploadStatus.invalid;

  factory UploadInfo.fromJson(Object? raw) {
    final m = asMap(raw);
    final status = UploadStatus.parse(m['status']);
    final validation = m['validation'] == null ? null : ValidationInfo.fromJson(m['validation']);
    final p = m['validation_progress'] == null ? null : asMap(m['validation_progress']);
    final ep = m['extraction_progress'] == null ? null : asMap(m['extraction_progress']);
    final extraction = m['extraction'] == null ? null : ExtractionSummary.fromJson(m['extraction']);
    // only a valid timetable can be activated; once extracted, the result must also have passed its checks
    final gate = (validation?.activatable ?? false) &&
        switch (status) {
          UploadStatus.validated || UploadStatus.processing => true,
          UploadStatus.extracted => extraction?.validationPassed ?? false,
          _ => false,
        };
    return UploadInfo(
      id: m['id'] as String,
      originalFilename: m['original_filename'] as String,
      fileType: m['file_type'] as String,
      sizeBytes: (m['size_bytes'] as num).toInt(),
      sha256: m['sha256'] as String,
      status: status,
      duplicate: m['duplicate'] == true,
      contentStored: m['content_stored'] == true,
      createdAt: DateTime.parse(m['created_at'] as String),
      activatable: m['activatable'] == true && gate,
      validation: validation,
      progress: p == null
          ? null
          : ValidationProgress(
              (p['step'] as num).toInt(), (p['total'] as num).toInt(), p['key'] as String?, p['name'] as String?),
      validationError: m['validation_error'] as String?,
      validationAttempts: (m['validation_attempts'] as num?)?.toInt() ?? 0,
      failedStage: m['failed_stage'] as String?,
      extraction: extraction,
      extractionProgress: ep == null
          ? null
          : ValidationProgress(
              (ep['step'] as num).toInt(), (ep['total'] as num).toInt(), ep['key'] as String?, ep['name'] as String?),
      extractionError: m['extraction_error'] as String?,
    );
  }
}

// ================================================================= Phase 05: timetable preview

class PreviewSlot {
  const PreviewSlot(this.index, this.label, this.start, this.end, this.isBreak);
  final int index;
  final String label;
  final String start; // HH:MM, 24-hour
  final String end;
  final bool isBreak;
}

class PreviewFaculty {
  const PreviewFaculty(this.name, this.department, this.raw);
  final String name;
  final String? department;
  final String raw;
}

/// One class as read from the timetable. A lab over two slots is ONE record (start of the first slot to the
/// end of the second). Missing room / teacher stay null: the app shows "not printed", never a guess.
class PreviewLecture {
  const PreviewLecture({
    required this.id,
    required this.day,
    required this.start,
    required this.end,
    required this.slotIndices,
    required this.subject,
    required this.subjectRaw,
    required this.classType,
    required this.mergeEvidence,
    required this.sourcePage,
    required this.confidence,
    this.annotations = const [],
    this.faculty,
    this.room,
    this.warnings = const [],
  });

  final String id;
  final String day;
  final String start;
  final String end;
  final List<int> slotIndices;
  final String subject;
  final String subjectRaw;
  final List<String> annotations;
  final PreviewFaculty? faculty;
  final String? room;
  final String classType; // lecture | laboratory | extended
  final String mergeEvidence; // none | merged_cell | identical_adjacent_cells
  final int sourcePage;
  final double confidence;
  final List<String> warnings;

  bool get isLab => classType == 'laboratory';

  factory PreviewLecture.fromJson(Object? raw) {
    final m = asMap(raw);
    final f = m['faculty'] == null ? null : asMap(m['faculty']);
    return PreviewLecture(
      id: m['id'] as String,
      day: m['day'] as String,
      start: m['start'] as String,
      end: m['end'] as String,
      slotIndices: [for (final i in m['slot_indices'] as List) (i as num).toInt()],
      subject: m['subject'] as String,
      subjectRaw: m['subject_raw'] as String,
      annotations: [for (final a in (m['annotations'] as List? ?? const [])) a as String],
      faculty: f == null ? null : PreviewFaculty(f['name'] as String, f['department'] as String?, f['raw'] as String),
      room: m['room'] as String?,
      classType: m['class_type'] as String,
      mergeEvidence: m['merge_evidence'] as String,
      sourcePage: (m['source_page'] as num).toInt(),
      confidence: (m['confidence'] as num).toDouble(),
      warnings: [for (final w in (m['warnings'] as List? ?? const [])) w as String],
    );
  }
}

class PreviewSectionBrief {
  const PreviewSectionBrief(
      {required this.sectionId,
      required this.heading,
      required this.sourcePage,
      required this.lectures,
      required this.confidence,
      this.program,
      this.batch,
      this.semesterNumber,
      this.sectionLetter,
      this.groupLabel});
  final String sectionId;
  final String heading;
  final String? program;
  final String? batch;
  final int? semesterNumber;
  final String? sectionLetter;
  final String? groupLabel;
  final int sourcePage;
  final int lectures;
  final double confidence;

  factory PreviewSectionBrief.fromJson(Object? raw) {
    final m = asMap(raw);
    return PreviewSectionBrief(
      sectionId: m['section_id'] as String,
      heading: m['heading'] as String? ?? '',
      program: m['program'] as String?,
      batch: m['batch'] as String?,
      semesterNumber: (m['semester_number'] as num?)?.toInt(),
      sectionLetter: m['section_letter'] as String?,
      groupLabel: m['group_label'] as String?,
      sourcePage: (m['source_page'] as num).toInt(),
      lectures: (m['lectures'] as num).toInt(),
      confidence: (m['confidence'] as num).toDouble(),
    );
  }
}

class PreviewSection {
  const PreviewSection(
      {required this.brief,
      required this.days,
      required this.items,
      this.homeRooms = const [],
      this.freePeriods = 0,
      this.enrollment,
      this.warnings = const []});
  final PreviewSectionBrief brief;
  final List<String> days;
  final List<PreviewLecture> items;
  final List<String> homeRooms;
  final int freePeriods;
  final int? enrollment;
  final List<String> warnings;

  List<PreviewLecture> on(String day) => [
        for (final l in items)
          if (l.day == day) l
      ];

  factory PreviewSection.fromJson(Object? raw) {
    final m = asMap(raw);
    return PreviewSection(
      brief: PreviewSectionBrief.fromJson(m),
      days: [for (final d in m['days'] as List) d as String],
      items: [for (final i in m['items'] as List) PreviewLecture.fromJson(i)],
      homeRooms: [for (final r in (m['home_rooms'] as List? ?? const [])) r as String],
      freePeriods: (m['free_periods'] as num?)?.toInt() ?? 0,
      enrollment: (m['enrollment'] as num?)?.toInt(),
      warnings: [for (final w in (m['warnings'] as List? ?? const [])) w as String],
    );
  }
}

/// GET /uploads/{id}/preview.
class TimetablePreview {
  const TimetablePreview(
      {required this.uploadId, required this.extraction, required this.slots, required this.sections, this.section});
  final String uploadId;
  final ExtractionSummary extraction;
  final List<PreviewSlot> slots;
  final List<PreviewSectionBrief> sections;
  final PreviewSection? section;

  factory TimetablePreview.fromJson(Object? raw) {
    final m = asMap(raw);
    return TimetablePreview(
      uploadId: m['upload_id'] as String,
      extraction: ExtractionSummary.fromJson(m['extraction']),
      slots: [
        for (final s in m['slots'] as List)
          PreviewSlot((asMap(s)['index'] as num).toInt(), asMap(s)['label'] as String, asMap(s)['start'] as String,
              asMap(s)['end'] as String, asMap(s)['is_break'] == true)
      ],
      sections: [for (final s in m['sections'] as List) PreviewSectionBrief.fromJson(s)],
      section: m['section'] == null ? null : PreviewSection.fromJson(m['section']),
    );
  }
}

/// User-facing text for upload error codes (backend and Android use the same codes).
String uploadErrorMessage(String code, [String? serverMessage]) => switch (code) {
      'file_too_large' => 'This file is larger than ${UploadRules.maxBytes ~/ (1024 * 1024)} MB. '
          'Share a smaller copy of the timetable (for example the PDF instead of photos).',
      'unsupported_file_type' =>
        'This file type is not supported. Share a PDF, Excel (XLS/XLSX), CSV, JPG or PNG timetable.',
      'content_mismatch' => serverMessage ?? "The file's content does not match its type. Share the original file.",
      'corrupt_file' => serverMessage ?? 'The file is damaged. Share the original file again.',
      'empty_file' => 'The shared file is empty.',
      'integrity_mismatch' => 'The file was damaged during upload. Please try again.',
      'too_many_files' => 'Share one timetable file at a time.',
      'email_not_verified' => 'Verify your email address before uploading timetables.',
      'rate_limited' => 'You have uploaded many files recently. Please wait a while and try again.',
      'network_error' => 'No connection to the server. Your file is kept; try again when you are online.',
      'timeout' => 'The upload took too long. Your file is kept; please try again.',
      'cancelled' => 'Upload cancelled. Your file is kept until you discard it.',
      'not_revalidatable' => serverMessage ?? 'This file cannot be checked again right now.',
      'not_extracted' => serverMessage ?? 'The timetable has not been read from this file yet.',
      'extraction_missing' => serverMessage ?? 'The timetable read from this file is no longer available.',
      'file_unreadable' => 'The file could not be read. Open it in the sending app and share it again.',
      'session_ended' || 'not_authenticated' => 'Please log in again. Your file is kept and will upload after login.',
      _ => serverMessage ?? 'The upload failed. Please try again.',
    };

/// Whether retrying the same file can succeed (network trouble) or the file itself is the problem.
bool isRetryable(ApiException e) => switch (e.kind) {
      ApiErrorKind.network || ApiErrorKind.timeout || ApiErrorKind.server || ApiErrorKind.rateLimited => true,
      ApiErrorKind.cancelled => true,
      _ => e.code == 'integrity_mismatch',
    };

String formatBytes(int n) {
  if (n < 1024) return '$n B';
  if (n < 1024 * 1024) return '${(n / 1024).toStringAsFixed(0)} KB';
  return '${(n / (1024 * 1024)).toStringAsFixed(1)} MB';
}
