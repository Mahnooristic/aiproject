/// Mirror of the backend's common response structure:
///   {"success": bool, "data": T?, "error": {"code","message","details":[...]}?, "meta": {"request_id","timestamp"}}
library;

class ResponseMeta {
  final String requestId;
  final DateTime? timestamp;
  const ResponseMeta({required this.requestId, this.timestamp});

  factory ResponseMeta.fromJson(Object? json) {
    final m = json is Map<String, Object?> ? json : const <String, Object?>{};
    final ts = m['timestamp'];
    return ResponseMeta(
      requestId: (m['request_id'] as String?) ?? '',
      timestamp: ts is String ? DateTime.tryParse(ts) : null,
    );
  }
}

class ApiErrorDetail {
  final String? field;
  final String message;
  final String? type;
  const ApiErrorDetail({this.field, required this.message, this.type});

  factory ApiErrorDetail.fromJson(Object? json) {
    final m = json is Map<String, Object?> ? json : const <String, Object?>{};
    return ApiErrorDetail(
      field: m['field'] as String?,
      message: (m['message'] as String?) ?? '',
      type: m['type'] as String?,
    );
  }
}

class ApiErrorBody {
  final String code;
  final String message;
  final List<ApiErrorDetail> details;
  const ApiErrorBody({required this.code, required this.message, this.details = const []});

  factory ApiErrorBody.fromJson(Object? json) {
    final m = json is Map<String, Object?> ? json : const <String, Object?>{};
    final d = m['details'];
    return ApiErrorBody(
      code: (m['code'] as String?) ?? 'unknown_error',
      message: (m['message'] as String?) ?? 'Unknown error',
      details: d is List<Object?> ? d.map(ApiErrorDetail.fromJson).toList() : const [],
    );
  }
}

class EnvelopeFormatError implements Exception {
  final String message;
  EnvelopeFormatError(this.message);
  @override
  String toString() => 'EnvelopeFormatError: $message';
}

class ApiResponse<T> {
  final bool success;
  final T? data;
  final ApiErrorBody? error;
  final ResponseMeta meta;
  const ApiResponse({required this.success, this.data, this.error, required this.meta});

  /// True when [json] looks like the backend envelope.
  static bool isEnvelope(Object? json) =>
      json is Map<String, Object?> && json['success'] is bool && json.containsKey('meta');

  /// [parse] converts the raw `data` value into T (called only when success is true and data is non-null).
  factory ApiResponse.fromJson(Object? json, T Function(Object? data) parse) {
    if (!isEnvelope(json)) throw EnvelopeFormatError('response is not an API envelope');
    final m = json as Map<String, Object?>;
    final success = m['success'] as bool;
    return ApiResponse<T>(
      success: success,
      data: success && m['data'] != null ? parse(m['data']) : null,
      error: m['error'] == null ? null : ApiErrorBody.fromJson(m['error']),
      meta: ResponseMeta.fromJson(m['meta']),
    );
  }
}

/// Helpers for strongly-typed parsing of `data` maps.
/// Android platform channels deliver maps typed `Map<Object?, Object?>`, so any map whose keys are all
/// strings is accepted, not only one already typed `Map<String, Object?>`.
Map<String, Object?> asMap(Object? v) {
  if (v is Map<String, Object?>) return v;
  if (v is Map && v.keys.every((k) => k is String)) return v.cast<String, Object?>();
  throw EnvelopeFormatError('expected an object, got ${v.runtimeType}');
}
