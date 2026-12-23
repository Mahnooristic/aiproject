import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/network/providers.dart';
import '../../core/router/app_router.dart';
import 'share_controller.dart';

IconData fileIcon(String type) => switch (type) {
  'pdf' => Icons.picture_as_pdf_outlined,
  'xls' || 'xlsx' || 'csv' => Icons.table_chart_outlined,
  _ => Icons.image_outlined,
};

/// "Choose file": opens Android's file chooser. The chosen file is copied, checked and then shown on the
/// "Shared file" screen exactly like a file shared from WhatsApp (see MainActivity.kt, `pick`).
Future<void> chooseTimetableFile(BuildContext context, WidgetRef ref) async {
  final opened = await ref.read(documentPickerProvider).pick();
  if (!opened && context.mounted) {
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text(
          'The file chooser could not be opened. Share the timetable with Smart Timetable AI '
          'from WhatsApp, Files or your Gallery instead.',
        ),
      ),
    );
  }
}

String _appLabel(String? pkg) => switch (pkg) {
  'com.whatsapp' || 'com.whatsapp.w4b' => 'WhatsApp',
  'com.google.android.apps.docs' => 'Google Drive',
  'com.google.android.documentsui' || 'com.android.documentsui' => 'Files',
  'com.google.android.apps.nbu.files' => 'Files by Google',
  'com.google.android.apps.photos' => 'Google Photos',
  'com.android.gallery3d' || 'com.sec.android.gallery3d' || 'com.miui.gallery' => 'Gallery',
  null => 'another app',
  _ => pkg,
};

// ================================================================= 1. file receiving

/// Shown when a file arrives through "Share with" / "Open with" (and after login when one is pending).
class ShareReceiveScreen extends ConsumerStatefulWidget {
  const ShareReceiveScreen({super.key});

  @override
  ConsumerState<ShareReceiveScreen> createState() => _ShareReceiveScreenState();
}

class _ShareReceiveScreenState extends ConsumerState<ShareReceiveScreen> {
  String? _selected;

  @override
  Widget build(BuildContext context) {
    final inbox = ref.watch(shareProvider);
    final busy = ref.watch(uploadProvider.select((u) => u.phase == UploadPhase.uploading));
    final current = inbox.current;
    final selected = current.length == 1 ? current.single : current.where((f) => f.id == _selected).firstOrNull;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Shared file'),
        leading: IconButton(
          tooltip: 'Back to home',
          icon: const Icon(Icons.close),
          onPressed: () => context.go(Routes.home), // the file stays pending
        ),
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (inbox.importing) const _Receiving(),
          for (final n in inbox.notices) _RejectedNotice(n),
          if (!inbox.importing && current.isEmpty) const _NothingToUpload(),
          if (current.length > 1) ...[
            Text('You shared ${current.length} files', style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 4),
            const Text(
              'Smart Timetable AI reads one timetable at a time. Choose the file that is your '
              'official university timetable; the others will be discarded.',
            ),
            const SizedBox(height: 8),
            RadioGroup<String>(
              groupValue: _selected,
              onChanged: (v) => setState(() => _selected = v),
              child: Column(children: [for (final f in current) _FileTile(f, radio: true)]),
            ),
          ] else if (current.length == 1)
            _FileTile(current.single),
          if (current.isNotEmpty) ...[
            const SizedBox(height: 16),
            if (busy)
              const Padding(
                padding: EdgeInsets.only(bottom: 8),
                child: Text('Another file is still uploading. You can upload this one when it has finished.'),
              ),
            FilledButton.icon(
              icon: const Icon(Icons.cloud_upload_outlined),
              label: const Text('Upload timetable'),
              onPressed: selected == null || busy
                  ? null
                  : () async {
                      if (current.length > 1) await ref.read(shareProvider.notifier).choose(selected);
                      ref.read(uploadProvider.notifier).reset();
                      if (context.mounted) context.go('${Routes.upload}?file=${selected.id}');
                    },
            ),
            const SizedBox(height: 8),
            OutlinedButton(
              onPressed: () async {
                await ref.read(shareProvider.notifier).discard(current.map((f) => f.id));
                if (context.mounted && ref.read(shareProvider).current.isEmpty) context.go(Routes.home);
              },
              child: Text(current.length > 1 ? 'Discard all' : 'Discard'),
            ),
          ],
        ],
      ),
    );
  }
}

class _Receiving extends StatelessWidget {
  const _Receiving();
  @override
  Widget build(BuildContext context) => const Card(
    child: ListTile(
      leading: SizedBox(width: 24, height: 24, child: CircularProgressIndicator(strokeWidth: 2.5)),
      title: Text('Receiving file…'),
      subtitle: Text('Copying it securely into the app.'),
    ),
  );
}

class _RejectedNotice extends StatelessWidget {
  const _RejectedNotice(this.notice);
  final ShareRejectionInfo notice;
  @override
  Widget build(BuildContext context) => Card(
    color: Theme.of(context).colorScheme.errorContainer,
    child: ListTile(
      leading: const Icon(Icons.block_outlined),
      title: Text(notice.displayName ?? 'File not accepted'),
      subtitle: Text(notice.message),
    ),
  );
}

class _NothingToUpload extends StatelessWidget {
  const _NothingToUpload();
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 24),
    child: Column(
      children: [
        const Icon(Icons.inbox_outlined, size: 48),
        const SizedBox(height: 8),
        const Text('No file is waiting to be uploaded.', textAlign: TextAlign.center),
        const SizedBox(height: 16),
        FilledButton(onPressed: () => context.go(Routes.home), child: const Text('Go to home')),
      ],
    ),
  );
}

class _FileTile extends StatelessWidget {
  const _FileTile(this.file, {this.radio = false});
  final SharedFile file;
  final bool radio;
  @override
  Widget build(BuildContext context) {
    final subtitle = '${file.fileType.toUpperCase()} · ${file.sizeLabel} · '
        '${file.origin == 'picker' ? 'chosen on this phone' : 'from ${_appLabel(file.sourceApp)}'}';
    if (radio) {
      return RadioListTile<String>(
        value: file.id,
        secondary: Icon(fileIcon(file.fileType)),
        title: Text(file.displayName, maxLines: 2, overflow: TextOverflow.ellipsis),
        subtitle: Text(subtitle),
      );
    }
    return Card(
      child: ListTile(
        leading: Icon(fileIcon(file.fileType), size: 36),
        title: Text(file.displayName, maxLines: 2, overflow: TextOverflow.ellipsis),
        subtitle: Text(subtitle),
      ),
    );
  }
}

// ================================================================= 2. upload + progress + failures

class UploadScreen extends ConsumerStatefulWidget {
  const UploadScreen({super.key, required this.fileId});
  final String? fileId;

  @override
  ConsumerState<UploadScreen> createState() => _UploadScreenState();
}

class _UploadScreenState extends ConsumerState<UploadScreen> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _startIfIdle());
  }

  void _startIfIdle() {
    final up = ref.read(uploadProvider);
    if (up.phase != UploadPhase.idle) return; // resumed screen: show the running / finished upload
    final f = ref.read(shareProvider).files.where((f) => f.id == widget.fileId).firstOrNull;
    if (f != null) ref.read(uploadProvider.notifier).start(f);
  }

  @override
  Widget build(BuildContext context) {
    final up = ref.watch(uploadProvider);
    ref.listen<UploadState>(uploadProvider, (prev, next) {
      final r = next.result;
      if (next.phase == UploadPhase.done && prev?.phase != UploadPhase.done && r != null && !r.duplicate) {
        context.go('${Routes.processing}?upload=${r.id}');
      }
    });
    final file = up.file ?? ref.watch(shareProvider).files.where((f) => f.id == widget.fileId).firstOrNull;
    return PopScope(
      canPop: up.phase != UploadPhase.uploading,
      child: Scaffold(
        appBar: AppBar(title: const Text('Upload timetable'), automaticallyImplyLeading: false),
        body: Padding(
          padding: const EdgeInsets.all(24),
          child: switch (up.phase) {
            UploadPhase.idle when file == null => _Gone(onHome: () => context.go(Routes.home)),
            UploadPhase.idle || UploadPhase.uploading => _Progress(state: up, file: file),
            UploadPhase.done => _Duplicate(info: up.result!),
            UploadPhase.failed => _Failed(state: up),
          },
        ),
      ),
    );
  }
}

class _Progress extends ConsumerWidget {
  const _Progress({required this.state, required this.file});
  final UploadState state;
  final SharedFile? file;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final pct = state.fraction;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (file != null) Icon(fileIcon(file!.fileType), size: 56),
        const SizedBox(height: 12),
        Text(file?.displayName ?? '', textAlign: TextAlign.center, style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 24),
        LinearProgressIndicator(value: pct, minHeight: 8),
        const SizedBox(height: 8),
        Text(
          pct == null
              ? 'Preparing…'
              : pct >= 1
              ? 'Checking the file on the server…'
              : '${(pct * 100).toStringAsFixed(0)} %  ·  ${formatBytes(state.sent)} of ${formatBytes(state.total)}',
          textAlign: TextAlign.center,
        ),
        const Spacer(),
        OutlinedButton(onPressed: () => ref.read(uploadProvider.notifier).cancel(), child: const Text('Cancel upload')),
      ],
    );
  }
}

class _Duplicate extends StatelessWidget {
  const _Duplicate({required this.info});
  final UploadInfo info;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      const Icon(Icons.content_copy_outlined, size: 56),
      const SizedBox(height: 12),
      Text('Already uploaded', textAlign: TextAlign.center, style: Theme.of(context).textTheme.titleLarge),
      const SizedBox(height: 8),
      Text(
        'You shared this exact file on ${MaterialLocalizations.of(context).formatMediumDate(info.createdAt.toLocal())}. '
        'It was not uploaded again.',
        textAlign: TextAlign.center,
      ),
      const Spacer(),
      FilledButton(
        onPressed: () => context.go('${Routes.processing}?upload=${info.id}'),
        child: const Text('View its status'),
      ),
      TextButton(onPressed: () => context.go(Routes.home), child: const Text('Go to home')),
    ],
  );
}

class _Failed extends ConsumerWidget {
  const _Failed({required this.state});
  final UploadState state;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final e = state.error!;
    final retry = isRetryable(e);
    final invalidFile =
        e.kind == ApiErrorKind.unsupportedMediaType ||
        e.kind == ApiErrorKind.payloadTooLarge ||
        {'corrupt_file', 'empty_file', 'content_mismatch'}.contains(e.code);
    final file = state.file;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Icon(
          invalidFile ? Icons.block_outlined : Icons.cloud_off_outlined,
          size: 56,
          color: Theme.of(context).colorScheme.error,
        ),
        const SizedBox(height: 12),
        Text(
          invalidFile
              ? 'This file cannot be used'
              : e.kind == ApiErrorKind.cancelled
              ? 'Upload cancelled'
              : 'Upload failed',
          textAlign: TextAlign.center,
          style: Theme.of(context).textTheme.titleLarge,
        ),
        const SizedBox(height: 8),
        Text(uploadErrorMessage(e.code, e.message), textAlign: TextAlign.center),
        if (e.requestId != null) ...[
          const SizedBox(height: 8),
          Text('Reference: ${e.requestId}', textAlign: TextAlign.center, style: Theme.of(context).textTheme.bodySmall),
        ],
        const Spacer(),
        if (retry && file != null)
          FilledButton.icon(
            icon: const Icon(Icons.refresh),
            label: const Text('Try again'),
            onPressed: () {
              ref.read(uploadProvider.notifier).reset();
              ref.read(uploadProvider.notifier).start(file);
            },
          ),
        if (file != null)
          OutlinedButton(
            onPressed: () async {
              await ref.read(shareProvider.notifier).discard([file.id]);
              ref.read(uploadProvider.notifier).reset();
              if (context.mounted) context.go(Routes.home);
            },
            child: const Text('Discard file'),
          ),
        TextButton(
          onPressed: () {
            ref.read(uploadProvider.notifier).reset();
            context.go(Routes.home); // a retryable file stays pending
          },
          child: Text(retry ? 'Later' : 'Back to home'),
        ),
      ],
    );
  }
}

class _Gone extends StatelessWidget {
  const _Gone({required this.onHome});
  final VoidCallback onHome;
  @override
  Widget build(BuildContext context) => Column(
    mainAxisAlignment: MainAxisAlignment.center,
    children: [
      const Text(
        'This file is no longer available. Share it again from the app that holds it.',
        textAlign: TextAlign.center,
      ),
      const SizedBox(height: 16),
      FilledButton(onPressed: onHome, child: const Text('Go to home')),
    ],
  );
}

// ================================================================= 3. validation (Phase 04)

String statusLabel(UploadStatus s) => switch (s) {
  UploadStatus.received || UploadStatus.validating => 'Checking',
  UploadStatus.validated => 'Verified',
  UploadStatus.needsReview => 'Needs review',
  UploadStatus.invalid => 'Invalid',
  UploadStatus.failed => 'Check failed',
  UploadStatus.processing => 'Reading',
  UploadStatus.extracted => 'Ready',
  UploadStatus.cancelled => 'Cancelled',
  UploadStatus.unknown => 'Unknown',
};

/// Validation and extraction progress, success, invalid document and retry (route `/processing?upload=<id>`).
/// The server runs the ten-step classification and then the fourteen extraction modules in one background
/// job; this screen follows it and never activates anything itself.
class ProcessingScreen extends ConsumerStatefulWidget {
  const ProcessingScreen({super.key, required this.uploadId});
  final String? uploadId;

  @override
  ConsumerState<ProcessingScreen> createState() => _ProcessingScreenState();
}

class _ProcessingScreenState extends ConsumerState<ProcessingScreen> {
  UploadInfo? _upload;
  ApiException? _error;
  Timer? _poll;
  bool _busy = false;
  VersionCheck? _version; // Phase 08: how the extracted file relates to the user's active timetable

  String get _id => widget.uploadId ?? '';

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _poll?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    _poll?.cancel();
    try {
      final u = await ref.read(apiSessionProvider).getUpload(_id);
      if (!mounted) return;
      setState(() {
        _upload = u;
        _error = null;
      });
      if (u.status == UploadStatus.invalid && GoRouter.maybeOf(context) != null) {
        // the dedicated invalid-document screen (the required title, message and next steps); without a
        // router (embedded / tests) the inline invalid card below is shown instead
        context.replace('${Routes.invalid}?upload=${u.id}');
        return;
      }
      if (u.status == UploadStatus.extracted && _version == null) {
        try {
          final v = await ref.read(apiSessionProvider).getVersionCheck(u.id);
          if (mounted) setState(() => _version = v);
        } on ApiException {
          // version detection is shown when available; the upload result itself stands
        }
      }
      if (u.status.inProgress) {
        // a large scan is read for minutes: poll less often while extracting
        final wait = u.status == UploadStatus.processing ? 1500 : 800;
        _poll = Timer(Duration(milliseconds: wait), _load);
      }
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() => _error = e);
      if (isRetryable(e)) _poll = Timer(const Duration(seconds: 3), _load);
    }
  }

  Future<void> _act(Future<UploadInfo> Function() action) async {
    setState(() => _busy = true);
    try {
      final u = await action();
      if (mounted) setState(() => _upload = u);
      await _load();
    } on ApiException catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.userMessage)));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final u = _upload;
    return Scaffold(
      appBar: AppBar(
        title: Text(
          u?.status == UploadStatus.processing || u?.status == UploadStatus.extracted
              ? 'Reading your timetable'
              : 'Checking your timetable',
        ),
        leading: IconButton(icon: const Icon(Icons.close), onPressed: () => context.go(Routes.home)),
      ),
      body: u == null
          ? Center(
              child: _error == null
                  ? const CircularProgressIndicator()
                  : Padding(
                      padding: const EdgeInsets.all(24),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Text(_error!.userMessage, textAlign: TextAlign.center),
                          const SizedBox(height: 12),
                          FilledButton(onPressed: _load, child: const Text('Try again')),
                        ],
                      ),
                    ),
            )
          : ListView(
              padding: const EdgeInsets.all(16),
              children: [
                _FileHeader(u),
                const SizedBox(height: 8),
                _WorkflowCard(
                  uploadStages(fileName: u.originalFilename, fileType: u.fileType, upload: u, version: _version),
                ),
                const SizedBox(height: 12),
                if (u.status == UploadStatus.received || u.status == UploadStatus.validating)
                  _ValidationProgressView(u),
                if (u.status == UploadStatus.processing) _ExtractionProgressView(u),
                if ((u.status == UploadStatus.validated || u.status == UploadStatus.extracted) && u.validation != null)
                  _ValidSuccess(u.validation!, extracted: u.status == UploadStatus.extracted),
                if (u.hasPreview) ...[
                  const SizedBox(height: 12),
                  _ExtractionSummaryCard(u.extraction!),
                  const SizedBox(height: 8),
                  FilledButton.icon(
                    key: const ValueKey('view-timetable'),
                    icon: const Icon(Icons.calendar_view_week_outlined),
                    label: const Text('View the timetable'),
                    onPressed: () => context.go('${Routes.preview}?upload=${u.id}'),
                  ),
                  if (_version != null) ...[const SizedBox(height: 12), _VersionDetected(_version!)],
                  if (u.activatable &&
                      _version?.kind != VersionKind.duplicate &&
                      _version?.kind != VersionKind.sameContent) ...[
                    const SizedBox(height: 8),
                    FilledButton.icon(
                      key: const ValueKey('find-my-classes'),
                      icon: const Icon(Icons.person_search_outlined),
                      label: Text(_version?.current == null ? 'Create my timetable' : 'Continue: compare and confirm'),
                      onPressed: () => context.go('${Routes.match}?upload=${u.id}'),
                    ),
                  ],
                ],
                if (u.status == UploadStatus.invalid && u.validation != null) _InvalidDocument(u.validation!),
                if (u.status == UploadStatus.needsReview && u.validation != null) _Uncertain(u.validation!),
                if (u.status == UploadStatus.failed) _CheckFailed(u.failureMessage, stage: u.failedStage),
                if (u.status == UploadStatus.cancelled)
                  const ListTile(leading: Icon(Icons.cancel_outlined), title: Text('This upload was cancelled.')),
                if (u.validation != null && !u.status.inProgress) _StepDetails(u.validation!),
                const SizedBox(height: 16),
                if (u.canRetryValidation)
                  FilledButton.tonalIcon(
                    icon: const Icon(Icons.refresh),
                    label: const Text('Retry'),
                    onPressed: _busy ? null : () => _act(() => ref.read(apiSessionProvider).validateUpload(u.id)),
                  ),
                if (u.status == UploadStatus.invalid || u.status == UploadStatus.needsReview) ...[
                  const SizedBox(height: 8),
                  FilledButton.icon(
                    icon: const Icon(Icons.ios_share_outlined),
                    label: const Text('Share another file'),
                    onPressed: () => showDialog<void>(
                      context: context,
                      builder: (c) => AlertDialog(
                        title: const Text('Share your official timetable'),
                        content: const Text(
                          'Open the official university timetable (PDF, Excel, CSV or a clear photo) '
                          'in WhatsApp, Files, Google Drive or your Gallery, tap Share, and choose Smart Timetable AI.',
                        ),
                        actions: [TextButton(onPressed: () => Navigator.pop(c), child: const Text('OK'))],
                      ),
                    ),
                  ),
                ],
                if (u.status != UploadStatus.cancelled &&
                    u.status != UploadStatus.validated &&
                    u.status != UploadStatus.extracted) ...[
                  const SizedBox(height: 8),
                  OutlinedButton(
                    onPressed: _busy
                        ? null
                        : () => _act(() => ref.read(apiSessionProvider).cancelUpload(u.id)).then((_) {
                            if (context.mounted) context.go(Routes.home);
                          }),
                    child: Text(u.status.inProgress ? 'Cancel' : 'Discard this file'),
                  ),
                ],
                TextButton(onPressed: () => context.go(Routes.home), child: const Text('Go to home')),
              ],
            ),
    );
  }
}

class _FileHeader extends StatelessWidget {
  const _FileHeader(this.u);
  final UploadInfo u;
  @override
  Widget build(BuildContext context) => Card(
    child: ListTile(
      leading: Icon(fileIcon(u.fileType), size: 36),
      title: Text(u.originalFilename, maxLines: 2, overflow: TextOverflow.ellipsis),
      subtitle: Text('${u.fileType.toUpperCase()} · ${formatBytes(u.sizeBytes)} · ${statusLabel(u.status)}'),
    ),
  );
}

/// 1. Validation progress screen: the ten steps, live.
class _ValidationProgressView extends StatelessWidget {
  const _ValidationProgressView(this.u);
  final UploadInfo u;
  @override
  Widget build(BuildContext context) {
    final done = u.progress?.step ?? 0;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Checking that this is a university timetable…', style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 12),
        LinearProgressIndicator(value: u.progress?.fraction, minHeight: 6),
        const SizedBox(height: 8),
        for (final (i, (key, name)) in ValidationCopy.steps.indexed)
          ListTile(
            key: ValueKey('step-$key'),
            dense: true,
            leading: i < done
                ? Icon(Icons.check_circle, color: Theme.of(context).colorScheme.primary)
                : i == done
                ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                : const Icon(Icons.radio_button_unchecked),
            title: Text(name),
          ),
      ],
    );
  }
}

/// Extraction progress: the fourteen modules, live (modules that do not apply to the file type are skipped
/// quickly by the server and simply tick through).
class _ExtractionProgressView extends StatelessWidget {
  const _ExtractionProgressView(this.u);
  final UploadInfo u;
  @override
  Widget build(BuildContext context) {
    final p = u.extractionProgress;
    final done = p?.step ?? 0;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('Verified. Reading the timetable…', style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 4),
        const Text('Scanned pages and photos take longer. You can leave this screen; reading continues on the server.'),
        const SizedBox(height: 12),
        LinearProgressIndicator(value: p?.fraction, minHeight: 6),
        const SizedBox(height: 8),
        for (final (i, (key, name)) in ExtractionCopy.modules.indexed)
          ListTile(
            key: ValueKey('module-$key'),
            dense: true,
            leading: i < done
                ? Icon(Icons.check_circle, color: Theme.of(context).colorScheme.primary)
                : i == done
                ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                : const Icon(Icons.radio_button_unchecked),
            title: Text(name),
          ),
      ],
    );
  }
}

/// What was read from the file (counts, checks). Honest about OCR and about failed checks.
class _ExtractionSummaryCard extends StatelessWidget {
  const _ExtractionSummaryCard(this.e);
  final ExtractionSummary e;
  @override
  Widget build(BuildContext context) {
    final rows = <(String, String)>[
      ('Sections', '${e.sections}'),
      ('Classes', '${e.lectures}'),
      ('Labs', '${e.labs}${e.labsConsolidated > 0 ? ' (${e.labsConsolidated} over two slots, each shown once)' : ''}'),
      ('Teachers', '${e.faculty}'),
      ('Rooms', '${e.rooms}'),
      if (e.usedOcr) ('Read by OCR', '${e.pagesOcr} of ${e.pages} pages'),
    ];
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Timetable read from the file', style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 8),
            for (final (k, v) in rows)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 2),
                child: Row(
                  children: [
                    SizedBox(width: 110, child: Text(k)),
                    Expanded(child: Text(v)),
                  ],
                ),
              ),
            if (e.usedOcr) ...[
              const SizedBox(height: 8),
              const Text('Parts of this file were read from an image. Check names and rooms against the original.'),
            ],
            if (!e.validationPassed) ...[
              const SizedBox(height: 8),
              Text(
                'The timetable read from this file did not pass its consistency checks '
                '(${e.validationErrors} problems), so it cannot be used yet.',
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

/// 2. Success state.
class _ValidSuccess extends StatelessWidget {
  const _ValidSuccess(this.v, {this.extracted = false});
  final ValidationInfo v;
  final bool extracted;
  @override
  Widget build(BuildContext context) {
    final rows = <(String, String)>[
      if (v.institution != null) ('Institution', [v.institution!, if (v.campus != null) v.campus!].join(', ')),
      if (v.semester != null) ('Semester', v.semester!),
      if (v.versionLabel != null) ('Version', v.versionLabel!),
      if (v.documentDate != null) ('Dated', v.documentDate!),
      if (v.sectionCount > 0) ('Sections', '${v.sectionCount}'),
      ('Confidence', '${v.confidencePercent} %'),
    ];
    return Card(
      color: Theme.of(context).colorScheme.primaryContainer,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.verified_outlined, size: 32),
                const SizedBox(width: 8),
                Expanded(child: Text(v.title, style: Theme.of(context).textTheme.titleLarge)),
              ],
            ),
            const SizedBox(height: 8),
            if (v.reason != null) Text(v.reason!),
            const SizedBox(height: 8),
            for (final (k, val) in rows)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 2),
                child: Row(
                  children: [
                    SizedBox(width: 110, child: Text(k)),
                    Expanded(child: Text(val)),
                  ],
                ),
              ),
            const SizedBox(height: 8),
            Text(
              extracted
                  ? 'Next: find your classes and review your personal timetable. '
                        'Nothing changes in your current timetable until you confirm.'
                  : 'The timetable is being prepared. Nothing has been changed in your current timetable or reminders.',
            ),
          ],
        ),
      ),
    );
  }
}

/// 3. Invalid document screen (exact wording from the master prompt, plus the reason).
class _InvalidDocument extends StatelessWidget {
  const _InvalidDocument(this.v);
  final ValidationInfo v;
  @override
  Widget build(BuildContext context) => Card(
    color: Theme.of(context).colorScheme.errorContainer,
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(Icons.block_outlined, size: 32),
              const SizedBox(width: 8),
              Expanded(child: Text(ValidationCopy.invalidTitle, style: Theme.of(context).textTheme.titleLarge)),
            ],
          ),
          const SizedBox(height: 8),
          const Text(ValidationCopy.invalidMessage),
          if (v.reason != null) ...[
            const SizedBox(height: 8),
            Text('Reason: ${v.reason}', style: const TextStyle(fontWeight: FontWeight.w600)),
          ],
          const SizedBox(height: 8),
          const Text('Your current timetable, older versions and reminders were not changed.'),
        ],
      ),
    ),
  );
}

class _Uncertain extends StatelessWidget {
  const _Uncertain(this.v);
  final ValidationInfo v;
  @override
  Widget build(BuildContext context) => Card(
    color: Theme.of(context).colorScheme.tertiaryContainer,
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(Icons.help_outline, size: 32),
              const SizedBox(width: 8),
              Expanded(child: Text(v.title, style: Theme.of(context).textTheme.titleLarge)),
            ],
          ),
          const SizedBox(height: 8),
          Text(v.message),
          if (v.reason != null) ...[const SizedBox(height: 8), Text('Reason: ${v.reason}')],
          const SizedBox(height: 8),
          const Text('This file was not used. Your current timetable and reminders were not changed.'),
        ],
      ),
    ),
  );
}

class _CheckFailed extends StatelessWidget {
  const _CheckFailed(this.message, {this.stage});
  final String? message;
  final String? stage;
  @override
  Widget build(BuildContext context) => Card(
    child: ListTile(
      leading: const Icon(Icons.cloud_off_outlined),
      title: Text(stage == 'extraction' ? 'The timetable could not be read' : 'The file could not be checked'),
      subtitle: Text(message ?? 'Please try again.'),
    ),
  );
}

class _StepDetails extends StatelessWidget {
  const _StepDetails(this.v);
  final ValidationInfo v;
  @override
  Widget build(BuildContext context) => ExpansionTile(
    title: const Text('Details'),
    children: [
      for (final e in v.evidence) ListTile(dense: true, leading: const Icon(Icons.info_outline), title: Text(e)),
      for (final st in v.steps)
        ListTile(
          dense: true,
          leading: Icon(switch (st.status) {
            'passed' => Icons.check_circle_outline,
            'warning' => Icons.error_outline,
            'failed' => Icons.cancel_outlined,
            _ => Icons.remove_circle_outline,
          }),
          title: Text(st.name),
          subtitle: st.detail.isEmpty ? null : Text(st.detail),
        ),
    ],
  );
}

/// The upload workflow at a glance: file, upload, validation, AI processing, preview, version, confirmation.
class _WorkflowCard extends StatelessWidget {
  const _WorkflowCard(this.stages);
  final List<FlowStage> stages;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return Card(
      key: const ValueKey('workflow'),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Column(
          children: [
            for (final s in stages.skip(1)) // the file itself is the header above
              ListTile(
                key: ValueKey('stage-${s.key}'),
                dense: true,
                leading: switch (s.state) {
                  StageState.done => Icon(Icons.check_circle, color: cs.primary),
                  StageState.active => const SizedBox(
                    width: 20,
                    height: 20,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  ),
                  StageState.failed => Icon(Icons.error, color: cs.error),
                  StageState.skipped => Icon(Icons.remove_circle_outline, color: cs.outline),
                  StageState.pending => Icon(Icons.radio_button_unchecked, color: cs.outline),
                },
                title: Text(s.title),
                subtitle: s.detail == null ? null : Text(s.detail!),
              ),
          ],
        ),
      ),
    );
  }
}

/// Version detection result for an extracted file (before any timetable is generated from it).
class _VersionDetected extends StatelessWidget {
  const _VersionDetected(this.v);
  final VersionCheck v;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final nothingToDo = v.kind == VersionKind.duplicate || v.kind == VersionKind.sameContent;
    return Card(
      key: const ValueKey('version-detected'),
      color: nothingToDo ? cs.surfaceContainerHigh : cs.secondaryContainer,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(v.title, style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: 6),
            for (final l in v.lines) Padding(padding: const EdgeInsets.only(bottom: 2), child: Text(l)),
            if (nothingToDo) ...[
              const SizedBox(height: 8),
              OutlinedButton(onPressed: () => context.go(Routes.week), child: const Text('View my timetable')),
            ],
          ],
        ),
      ),
    );
  }
}
