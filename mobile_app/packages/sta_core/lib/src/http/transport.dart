import 'dart:async';

/// Transport abstraction: the Flutter app uses Dio; tests use dart:io. Everything above it
/// (envelope decoding, auth headers, refresh rotation) is shared and tested once.
class HttpResult {
  const HttpResult(this.statusCode, this.body, {this.headers = const {}});
  final int statusCode;
  final Object? body; // decoded JSON (or raw text when not JSON)
  final Map<String, String> headers;
}

/// A file on local storage to send as one multipart part (streamed from disk, never fully in memory).
class UploadPart {
  const UploadPart({required this.path, required this.filename, required this.contentType, required this.length});
  final String path;
  final String filename;
  final String contentType;
  final int length;
}

/// Cancels an in-flight upload. Transports must abort the request and throw
/// `ApiException.cancelled()` from [HttpTransport.upload].
class UploadCancelToken {
  final _completer = Completer<void>();
  bool get isCancelled => _completer.isCompleted;
  Future<void> get whenCancelled => _completer.future;
  void cancel() {
    if (!_completer.isCompleted) _completer.complete();
  }
}

/// `sent` / `total` in bytes of the request body.
typedef UploadProgress = void Function(int sent, int total);

abstract interface class HttpTransport {
  /// Must not throw for HTTP error statuses (return them); throw ApiException only for
  /// network-level failures (no connection, timeout, TLS).
  Future<HttpResult> send(String method, String path, {Object? jsonBody, Map<String, String> headers = const {}});

  /// `multipart/form-data` POST with one file part named `file` plus text [fields].
  /// Same error contract as [send]; additionally throws `ApiException.cancelled()` when [cancel] fires.
  Future<HttpResult> upload(
    String path, {
    required UploadPart file,
    Map<String, String> fields = const {},
    Map<String, String> headers = const {},
    UploadProgress? onProgress,
    UploadCancelToken? cancel,
  });
}
