import 'package:dio/dio.dart';
import 'package:sta_core/sta_core.dart';

/// Dio implementation of sta_core's [HttpTransport]. Auth headers, refresh rotation and envelope
/// decoding live in sta_core's ApiSession (tested against the live backend); this class only moves bytes.
class DioTransport implements HttpTransport {
  DioTransport(this.dio);

  final Dio dio;

  /// Uploads stream from disk; a 25 MB file on a slow mobile connection needs minutes, not seconds.
  static const uploadSendTimeout = Duration(minutes: 10);
  static const uploadReceiveTimeout = Duration(minutes: 2);

  static Dio createDio(AppEnvConfig config) => Dio(
    BaseOptions(
      baseUrl: config.apiBaseUrl.toString(),
      connectTimeout: config.connectTimeout,
      receiveTimeout: config.receiveTimeout,
      sendTimeout: config.receiveTimeout,
      responseType: ResponseType.json,
      validateStatus: (_) => true, // HTTP errors are returned, then decoded from the envelope
    ),
  );

  @override
  Future<HttpResult> send(
    String method,
    String path, {
    Object? jsonBody,
    Map<String, String> headers = const {},
  }) async {
    try {
      final res = await dio.request<Object?>(
        path,
        data: jsonBody,
        options: Options(method: method, headers: headers),
      );
      return _result(res);
    } on DioException catch (e) {
      throw _map(e);
    }
  }

  @override
  Future<HttpResult> upload(
    String path, {
    required UploadPart file,
    Map<String, String> fields = const {},
    Map<String, String> headers = const {},
    UploadProgress? onProgress,
    UploadCancelToken? cancel,
  }) async {
    final token = CancelToken();
    cancel?.whenCancelled.then((_) => token.cancel('cancelled'));
    if (cancel?.isCancelled ?? false) throw ApiException.cancelled();
    try {
      final form = FormData.fromMap({
        ...fields,
        // MultipartFile.fromFile streams from disk (never loads the file into memory) and sets Content-Length.
        'file': await MultipartFile.fromFile(
          file.path,
          filename: file.filename,
          contentType: DioMediaType.parse(file.contentType),
        ),
      });
      final res = await dio.post<Object?>(
        path,
        data: form,
        cancelToken: token,
        onSendProgress: onProgress,
        options: Options(headers: headers, sendTimeout: uploadSendTimeout, receiveTimeout: uploadReceiveTimeout),
      );
      return _result(res);
    } on DioException catch (e) {
      throw _map(e);
    }
  }

  static HttpResult _result(Response<Object?> res) => HttpResult(
    res.statusCode ?? 0,
    res.data,
    headers: {for (final e in res.headers.map.entries) e.key: e.value.join(',')},
  );

  static ApiException _map(DioException e) => switch (e.type) {
    DioExceptionType.cancel => ApiException.cancelled(),
    DioExceptionType.connectionTimeout ||
    DioExceptionType.sendTimeout ||
    DioExceptionType.receiveTimeout => ApiException.timeout(),
    DioExceptionType.badCertificate => ApiException.network('The server certificate is not trusted.'),
    _ => ApiException.network(),
  };
}
