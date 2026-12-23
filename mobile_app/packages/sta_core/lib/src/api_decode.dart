import 'api_envelope.dart';
import 'api_exception.dart';

/// THE single place where the app turns an HTTP response into a result.
///
/// Used by the Flutter `ApiClient` (Dio transport) and by the backend contract test (dart:io
/// transport), so the integration test exercises exactly the decoding the app ships with.
///
/// * success envelope -> `parse(data)` (any HTTP status: e.g. /health/ready answers 503 with a valid
///   "not_ready" body, which the app must be able to display)
/// * error envelope or non-envelope body -> throws [ApiException]
T decodeApiResponse<T>(int? statusCode, Object? body, T Function(Object? data) parse) {
  if (ApiResponse.isEnvelope(body)) {
    final env = ApiResponse<T>.fromJson(body, parse);
    if (env.success) {
      final data = env.data;
      if (data == null && null is! T) {
        throw ApiException(
          kind: ApiErrorKind.badResponse,
          code: 'missing_data',
          message: 'The server returned no data',
          statusCode: statusCode,
          requestId: env.meta.requestId.isEmpty ? null : env.meta.requestId,
        );
      }
      return data as T;
    }
  }
  throw ApiException.fromResponse(statusCode, body);
}
