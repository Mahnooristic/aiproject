import 'dart:async';

import 'package:flutter/services.dart';
import 'package:sta_core/sta_core.dart';

/// Events from Android's share handling (MainActivity.kt).
sealed class ShareEvent {
  const ShareEvent();
}

/// Android started copying [count] shared item(s); large files take a moment.
class ShareImporting extends ShareEvent {
  const ShareImporting(this.count);
  final int count;
}

/// Android finished one share action.
class ShareReceived extends ShareEvent {
  const ShareReceived(this.batch);
  final ShareBatch batch;
}

/// What the app needs from the platform. The Android implementation is [MethodChannelShareBridge];
/// widget tests substitute their own.
abstract interface class ShareBridge {
  Stream<ShareEvent> get events;

  /// Files received earlier (also while the app was not running or the user was logged out).
  Future<List<SharedFile>> pending();

  /// Deletes the private copy of a received file (after upload, or when the user discards it).
  Future<void> delete(String id);
}

class MethodChannelShareBridge implements ShareBridge {
  static const _methods = MethodChannel('pk.edu.smarttimetable/share');
  static const _events = EventChannel('pk.edu.smarttimetable/share/events');

  @override
  late final Stream<ShareEvent> events = _events.receiveBroadcastStream().map(_decode).where((e) => e != null).cast();

  static ShareEvent? _decode(Object? raw) {
    final m = asMap(raw);
    return switch (m['type']) {
      'importing' => ShareImporting((m['count'] as num?)?.toInt() ?? 1),
      'batch' => ShareReceived(ShareBatch.fromMap(m)),
      _ => null,
    };
  }

  @override
  Future<List<SharedFile>> pending() async {
    final list = await _methods.invokeListMethod<Object?>('getPending') ?? const [];
    final out = <SharedFile>[];
    for (final item in list) {
      try {
        out.add(SharedFile.fromMap(item));
      } on Object {
        // A record from an older app version that no longer parses is skipped (Android expires it).
      }
    }
    return out;
  }

  @override
  Future<void> delete(String id) => _methods.invokeMethod<bool>('delete', {'id': id});
}

/// Platforms without the Android share integration (desktop runs of the app during development).
class NoShareBridge implements ShareBridge {
  const NoShareBridge();
  @override
  Stream<ShareEvent> get events => const Stream.empty();
  @override
  Future<List<SharedFile>> pending() async => const [];
  @override
  Future<void> delete(String id) async {}
}

/// Android's system file chooser (Files, Downloads, Drive, Gallery). The chosen file is NOT returned here: it
/// arrives as a [ShareReceived] event (origin `picker`), after Android copied and checked it exactly like a file
/// shared from WhatsApp. Kept separate from [ShareBridge] so the share-side fakes in tests stay valid.
abstract interface class DocumentPicker {
  /// True when the chooser was opened; false when this phone has no file chooser or the call failed.
  Future<bool> pick();
}

class MethodChannelDocumentPicker implements DocumentPicker {
  static const _methods = MethodChannel('pk.edu.smarttimetable/share');

  @override
  Future<bool> pick() async {
    try {
      return await _methods.invokeMethod<bool>('pick') ?? false;
    } on PlatformException {
      return false;
    } on MissingPluginException {
      return false;
    }
  }
}

/// Platforms without the Android integration (desktop development runs, widget tests).
class NoDocumentPicker implements DocumentPicker {
  const NoDocumentPicker();
  @override
  Future<bool> pick() async => false;
}
