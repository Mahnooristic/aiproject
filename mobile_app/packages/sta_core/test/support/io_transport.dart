import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:sta_core/sta_core.dart';

/// Real HTTP transport (dart:io) for tests against a live backend. The app uses Dio instead.
class IoTransport implements HttpTransport {
  IoTransport(String baseUrl) : base = Uri.parse(baseUrl.endsWith('/') ? baseUrl : '$baseUrl/');
  final Uri base;
  final HttpClient _client = HttpClient()..connectionTimeout = const Duration(seconds: 10);

  /// Send uploads with chunked transfer encoding (no Content-Length), as some proxies do.
  bool chunkedUploads = false;

  Uri _url(String path) => base.resolve(path.startsWith('/') ? path.substring(1) : path);

  @override
  Future<HttpResult> send(String method, String path,
      {Object? jsonBody, Map<String, String> headers = const {}}) async {
    try {
      final req = await _client.openUrl(method, _url(path));
      headers.forEach(req.headers.set);
      if (jsonBody != null) {
        req.headers.contentType = ContentType.json;
        req.write(jsonEncode(jsonBody));
      }
      return await _read(await req.close());
    } on SocketException catch (e) {
      throw ApiException.network(e.message);
    }
  }

  @override
  Future<HttpResult> upload(String path,
      {required UploadPart file,
      Map<String, String> fields = const {},
      Map<String, String> headers = const {},
      UploadProgress? onProgress,
      UploadCancelToken? cancel}) async {
    final boundary = 'sta${Random.secure().nextInt(1 << 32).toRadixString(16)}${DateTime.now().microsecondsSinceEpoch}';
    final head = StringBuffer();
    fields.forEach((k, v) => head.write('--$boundary\r\nContent-Disposition: form-data; name="$k"\r\n\r\n$v\r\n'));
    final safeName = file.filename.replaceAll('"', "'").replaceAll('\r', ' ').replaceAll('\n', ' ');
    head.write('--$boundary\r\nContent-Disposition: form-data; name="file"; filename="$safeName"\r\n'
        'Content-Type: ${file.contentType}\r\n\r\n');
    final pre = utf8.encode(head.toString());
    final post = utf8.encode('\r\n--$boundary--\r\n');
    final src = File(file.path);
    final total = pre.length + await src.length() + post.length;
    HttpClientRequest? req;
    var cancelled = false;
    final sub = cancel?.whenCancelled.then((_) {
      cancelled = true;
      req?.abort(ApiException.cancelled());
    });
    try {
      if (cancel?.isCancelled ?? false) throw ApiException.cancelled();
      req = await _client.postUrl(_url(path));
      headers.forEach(req.headers.set);
      req.headers.contentType = ContentType('multipart', 'form-data', parameters: {'boundary': boundary});
      if (chunkedUploads) {
        req.headers.chunkedTransferEncoding = true;
      } else {
        req.contentLength = total;
      }
      var sent = 0;
      void progress(int n) {
        sent += n;
        onProgress?.call(sent, total);
      }

      req.add(pre);
      progress(pre.length);
      await req.addStream(src.openRead().map((chunk) {
        if (cancelled) throw ApiException.cancelled();
        progress(chunk.length);
        return chunk;
      }));
      req.add(post);
      progress(post.length);
      return await _read(await req.close());
    } on ApiException {
      rethrow;
    } on Object catch (e) {
      if (cancelled) throw ApiException.cancelled();
      if (e is SocketException || e is HttpException) {
        // The server may answer (e.g. 413) and close while we are still sending: read that answer.
        final early = await _tryResponse(req);
        if (early != null) return early;
        throw ApiException.network(e.toString());
      }
      rethrow;
    } finally {
      unawaited(sub?.catchError((_) {}));
    }
  }

  Future<HttpResult?> _tryResponse(HttpClientRequest? req) async {
    if (req == null) return null;
    try {
      return await _read(await req.done.timeout(const Duration(seconds: 5)));
    } on Object {
      return null;
    }
  }

  Future<HttpResult> _read(HttpClientResponse res) async {
    final text = await res.transform(utf8.decoder).join();
    Object? body;
    try {
      body = text.isEmpty ? null : jsonDecode(text);
    } on FormatException {
      body = text;
    }
    final h = <String, String>{};
    res.headers.forEach((k, v) => h[k] = v.join(','));
    return HttpResult(res.statusCode, body, headers: h);
  }

  void close() => _client.close(force: true);
}
