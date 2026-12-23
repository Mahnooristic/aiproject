import 'dart:async';
import 'dart:io' show Platform;

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:sta_core/sta_core.dart';

import '../../core/network/providers.dart';
import '../../core/share/share_channel.dart';

final shareBridgeProvider = Provider<ShareBridge>(
  (ref) => !kIsWeb && Platform.isAndroid ? MethodChannelShareBridge() : const NoShareBridge(),
);

final documentPickerProvider = Provider<DocumentPicker>(
  (ref) => !kIsWeb && Platform.isAndroid ? MethodChannelDocumentPicker() : const NoDocumentPicker(),
);

/// Files received through "Share with" / "Open with" that are waiting to be uploaded.
/// The pure state transitions live in sta_core's ShareInbox (unit-tested).
class ShareController extends Notifier<ShareInbox> {
  StreamSubscription<ShareEvent>? _sub;

  /// Fires once per finished share so the UI can navigate to the receive screen.
  final _received = StreamController<ShareBatch>.broadcast();
  Stream<ShareBatch> get received => _received.stream;

  ShareBridge get _bridge => ref.read(shareBridgeProvider);

  @override
  ShareInbox build() {
    _sub = _bridge.events.listen((e) {
      switch (e) {
        case ShareImporting():
          state = state.startImport();
        case ShareReceived(:final batch):
          state = state.applyBatch(batch);
          _received.add(batch);
      }
    }, onError: (Object error, StackTrace stack) {
      debugPrint('Share import failed: $error\n$stack');
      // Never fail silently: report it the same way as a file Android rejected.
      const failed = ShareBatch(
        batchId: 'import-failed',
        accepted: [],
        rejected: [
          ShareRejectionInfo('import_failed', 'The file could not be imported. Please try sharing or choosing it again.', null),
        ],
        alreadyPending: {},
      );
      state = state.applyBatch(failed);
      _received.add(failed);
    });
    ref.onDispose(() {
      _sub?.cancel();
      _received.close();
    });
    unawaited(reload());
    return const ShareInbox();
  }

  Future<void> reload() async {
    try {
      // Await first: `state` cannot be read until build() has returned.
      final files = await _bridge.pending();
      state = state.withPending(files);
    } on Object {
      // channel unavailable (tests / non-Android): nothing pending
    }
  }

  Future<void> discard(Iterable<String> ids) async {
    final list = ids.toList();
    for (final id in list) {
      await _bridge.delete(id);
    }
    state = state.remove(list);
  }

  /// The user picked one file of a multi-file share: the others are discarded.
  Future<void> choose(SharedFile f) => discard(state.othersInBatch(f));

  /// Called on explicit logout / account deletion: files received for this account must not be
  /// uploaded into the next account that signs in on this phone.
  Future<void> discardAll() => discard(state.files.map((f) => f.id));

  void dismissNotices() => state = state.clearNotices();
}

final shareProvider = NotifierProvider<ShareController, ShareInbox>(ShareController.new);

// ---------------------------------------------------------------- uploading one file

enum UploadPhase { idle, uploading, done, failed }

class UploadState {
  const UploadState({this.phase = UploadPhase.idle, this.sent = 0, this.total = 0, this.result, this.error, this.file});
  final UploadPhase phase;
  final int sent;
  final int total;
  final UploadInfo? result;
  final ApiException? error;
  final SharedFile? file;

  double? get fraction => total > 0 ? (sent / total).clamp(0.0, 1.0) : null;
}

/// Uploads one shared file at a time. Lives as long as the app (not the screen), so leaving the upload
/// screen does not stop a running upload.
class UploadController extends Notifier<UploadState> {
  UploadCancelToken? _cancel;

  @override
  UploadState build() => const UploadState();

  Future<void> start(SharedFile f) async {
    if (state.phase == UploadPhase.uploading) return;
    final token = _cancel = UploadCancelToken();
    state = UploadState(phase: UploadPhase.uploading, total: f.sizeBytes, file: f);
    try {
      final info = await ref
          .read(apiSessionProvider)
          .uploadSharedFile(
            f,
            cancel: token,
            onProgress: (sent, total) {
              if (state.phase == UploadPhase.uploading) {
                state = UploadState(phase: UploadPhase.uploading, sent: sent, total: total, file: f);
              }
            },
          );
      // Stored on the server (or already there): the private copy is no longer needed.
      await ref.read(shareProvider.notifier).discard([f.id]);
      state = UploadState(phase: UploadPhase.done, sent: state.total, total: state.total, result: info, file: f);
    } on ApiException catch (e) {
      // The file is kept for a retry unless the server refused the file itself; even then the user
      // decides (Discard) so they can see what was refused.
      state = UploadState(phase: UploadPhase.failed, error: e, file: f, sent: state.sent, total: state.total);
    } finally {
      if (identical(_cancel, token)) _cancel = null;
    }
  }

  void cancel() => _cancel?.cancel();

  void reset() => state = const UploadState();
}

final uploadProvider = NotifierProvider<UploadController, UploadState>(UploadController.new);
