import '../api_envelope.dart';
import '../timetables/timetables.dart';
import '../uploads/uploads.dart';

/// Phase 08: notifications, assistant answers and the upload workflow stages.

List<String> _strings(Object? v) => [for (final x in (v as List? ?? const [])) x as String];

/// GET /notifications: built by the server from the user's own records.
class AppNotification {
  const AppNotification(
      {required this.id,
      required this.kind,
      required this.title,
      required this.body,
      required this.at,
      this.upcoming = false,
      this.route});
  final String id;
  final String kind; // invalid_file | new_version | activated | kept_current | archived | reminder
  final String title;
  final String body;
  final DateTime at; // UTC
  final bool upcoming;
  final String? route;

  bool unreadSince(DateTime? lastRead) => !upcoming && (lastRead == null || at.isAfter(lastRead));

  factory AppNotification.fromJson(Object? raw) {
    final m = asMap(raw);
    final at = m['at'] as String;
    return AppNotification(
      id: m['id'] as String,
      kind: m['kind'] as String,
      title: m['title'] as String,
      body: m['body'] as String,
      at: DateTime.parse(at.endsWith('Z') || at.contains('+') ? at : '${at}Z').toUtc(),
      upcoming: m['upcoming'] == true,
      route: m['route'] as String?,
    );
  }
}

/// POST /assistant/ask.
class AssistantAnswer {
  const AssistantAnswer(
      {required this.question,
      required this.intent,
      required this.answer,
      required this.grounded,
      this.sessionIds = const [],
      this.suggestions = const []});
  final String question;
  final String intent;
  final String answer;
  final bool grounded; // based on the user's own timetable records
  final List<String> sessionIds;
  final List<String> suggestions;

  factory AssistantAnswer.fromJson(Object? raw) {
    final m = asMap(raw);
    return AssistantAnswer(
      question: m['question'] as String,
      intent: m['intent'] as String,
      answer: m['answer'] as String,
      grounded: m['grounded'] == true,
      sessionIds: _strings(m['session_ids']),
      suggestions: _strings(m['suggestions']),
    );
  }
}

enum StageState { pending, active, done, failed, skipped }

/// One row of the upload workflow screen.
class FlowStage {
  const FlowStage(this.key, this.title, this.state, [this.detail]);
  final String key; // file | upload | validation | processing | preview | version | confirmation
  final String title;
  final StageState state;
  final String? detail;
}

/// The upload workflow as the user sees it: file, upload progress, validation, AI processing, extracted
/// preview, version detection, confirmation. Derived ONLY from what the server reports (pure; unit-tested).
///
/// [sentFraction] is the client's upload progress while the file is still being sent (null afterwards);
/// [version] is the version check once the timetable has been read; [confirmed] when the user replaced
/// or activated their timetable.
List<FlowStage> uploadStages(
    {required String fileName,
    required String fileType,
    UploadInfo? upload,
    double? sentFraction,
    String? uploadError,
    VersionCheck? version,
    bool confirmed = false}) {
  final st = upload?.status;
  final stages = <FlowStage>[FlowStage('file', fileName, StageState.done, fileType.toUpperCase())];
  if (upload == null) {
    stages.add(FlowStage('upload', 'Uploading', uploadError != null ? StageState.failed : StageState.active,
        uploadError ?? (sentFraction == null ? null : '${(sentFraction * 100).round()} %')));
    for (final (k, t) in _rest) {
      stages.add(FlowStage(k, t, StageState.pending));
    }
    return stages;
  }
  stages.add(const FlowStage('upload', 'Uploaded', StageState.done));
  final invalid = st == UploadStatus.invalid || st == UploadStatus.needsReview;
  final failedValidation = st == UploadStatus.failed && upload.failedStage != 'extraction';
  final validating = st == UploadStatus.received || st == UploadStatus.validating;
  stages.add(FlowStage(
      'validation',
      'Checking the document',
      validating
          ? StageState.active
          : invalid || failedValidation || st == UploadStatus.cancelled
              ? StageState.failed
              : StageState.done,
      switch (st) {
        UploadStatus.invalid => upload.validation?.title ?? ValidationCopy.invalidTitle,
        UploadStatus.needsReview => 'Could not confirm that this is a timetable',
        _ when validating && upload.progress != null => '${upload.progress!.step}/${upload.progress!.total}',
        _ when failedValidation => upload.failureMessage,
        _ => upload.validation?.title,
      }));
  if (invalid || failedValidation || st == UploadStatus.cancelled) {
    for (final (k, t) in _rest.skip(1)) {
      stages.add(FlowStage(k, t, StageState.skipped));
    }
    return stages;
  }
  final extracting = st == UploadStatus.processing || st == UploadStatus.validated;
  final ep = upload.extractionProgress;
  stages.add(FlowStage(
      'processing',
      'Reading the timetable (AI)',
      st == UploadStatus.extracted
          ? StageState.done
          : st == UploadStatus.failed
              ? StageState.failed
              : extracting
                  ? StageState.active
                  : StageState.pending,
      st == UploadStatus.failed
          ? upload.failureMessage
          : ep != null
              ? '${ep.step}/${ep.total} ${ep.name ?? ''}'.trim()
              : null));
  final e = upload.extraction;
  stages.add(FlowStage('preview', 'Extracted preview', e != null ? StageState.done : StageState.pending,
      e == null ? null : '${e.sections} sections · ${e.lectures} classes'));
  stages.add(FlowStage(
      'version',
      'Version detection',
      version != null
          ? StageState.done
          : e != null
              ? StageState.active
              : StageState.pending,
      version?.title));
  stages.add(FlowStage('confirmation', 'Your confirmation', confirmed ? StageState.done : StageState.pending));
  return stages;
}

const _rest = [
  ('validation', 'Checking the document'),
  ('processing', 'Reading the timetable (AI)'),
  ('preview', 'Extracted preview'),
  ('version', 'Version detection'),
  ('confirmation', 'Your confirmation'),
];
