import 'api_envelope.dart';

enum ApiErrorKind {
  methodNotAllowed,
  network,
  timeout,
  unauthorized,
  forbidden,
  notFound,
  conflict,
  validation,
  rateLimited,
  payloadTooLarge,
  unsupportedMediaType,
  cancelled,
  server,
  badResponse,
  unknown,
}

/// The single error type the UI handles. Carries the backend request id for support.
class ApiException implements Exception {
  final ApiErrorKind kind;
  final String code;
  final String message;
  final int? statusCode;
  final String? requestId;
  final List<ApiErrorDetail> details;

  const ApiException({
    required this.kind,
    required this.code,
    required this.message,
    this.statusCode,
    this.requestId,
    this.details = const [],
  });

  static ApiErrorKind kindForStatus(int? status) => switch (status) {
        401 => ApiErrorKind.unauthorized,
        403 => ApiErrorKind.forbidden,
        404 => ApiErrorKind.notFound,
        405 => ApiErrorKind.methodNotAllowed,
        409 => ApiErrorKind.conflict,
        413 => ApiErrorKind.payloadTooLarge,
        415 => ApiErrorKind.unsupportedMediaType,
        422 => ApiErrorKind.validation,
        429 => ApiErrorKind.rateLimited,
        final int s when s >= 500 => ApiErrorKind.server,
        _ => ApiErrorKind.unknown,
      };

  /// Builds an exception from an HTTP status and a decoded body (envelope or anything else).
  factory ApiException.fromResponse(int? status, Object? body) {
    if (ApiResponse.isEnvelope(body)) {
      final env = ApiResponse<Object?>.fromJson(body, (d) => d);
      final err = env.error ?? const ApiErrorBody(code: 'unknown_error', message: 'Request failed');
      return ApiException(
        kind: kindForStatus(status),
        code: err.code,
        message: err.message,
        statusCode: status,
        requestId: env.meta.requestId.isEmpty ? null : env.meta.requestId,
        details: err.details,
      );
    }
    return ApiException(
      kind: status == null ? ApiErrorKind.badResponse : kindForStatus(status),
      code: 'bad_response',
      message: 'Unexpected response from the server${status != null ? ' (HTTP $status)' : ''}',
      statusCode: status,
    );
  }

  factory ApiException.network([String? detail]) => ApiException(
        kind: ApiErrorKind.network,
        code: 'network_error',
        message: detail ?? 'Cannot reach the server. Check your internet connection.',
      );

  factory ApiException.timeout() => const ApiException(
        kind: ApiErrorKind.timeout,
        code: 'timeout',
        message: 'The server took too long to respond. Please try again.',
      );

  /// The user (or the app) cancelled an upload.
  factory ApiException.cancelled() => const ApiException(
        kind: ApiErrorKind.cancelled,
        code: 'cancelled',
        message: 'The upload was cancelled.',
      );

  /// Short text suitable for a SnackBar; validation errors list their fields.
  String get userMessage {
    if (kind == ApiErrorKind.validation && details.isNotEmpty) {
      return details
          .map((d) => d.field == null || d.field!.isEmpty ? d.message : '${d.field}: ${d.message}')
          .join('\n');
    }
    if (kind == ApiErrorKind.server && requestId != null) return '$message (ref: $requestId)';
    return message;
  }

  @override
  String toString() => 'ApiException($kind, $code, $statusCode, $message, request=$requestId)';
}
