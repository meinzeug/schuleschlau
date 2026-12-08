// Device QA only. Emit fixed labels, never paths, request data, or error text.
import 'dart:async';
import 'dart:io';

import 'package:http/http.dart' as http;

// Exact messages emitted before headers by the pinned Dart HTTP stack.
// Never emit an exception message, even if it matches this allowlist.
const _closedBeforeHeaders = {
  'Connection closed before response was received',
  'Connection closed before full header was received',
};

final _subjects = RegExp(r'^/api/children/[^/]+/subjects$');
final _schoolDay = RegExp(
  r'^/api/(children/[^/]+/school-day/today|school-days/[^/]+)$',
);

class FractionTransportTraceClient extends http.BaseClient {
  FractionTransportTraceClient(this._inner, this._endpoint, this._report);

  final http.Client _inner;
  final Uri _endpoint;
  final void Function(String) _report;

  String? _label(http.BaseRequest request) {
    final url = request.url;
    if (request.method != 'GET' ||
        url.scheme != _endpoint.scheme ||
        url.host != _endpoint.host ||
        url.port != _endpoint.port) {
      return null;
    }
    if (_subjects.hasMatch(url.path)) return 'subjects';
    if (_schoolDay.hasMatch(url.path)) return 'school-day';
    return null;
  }

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    final label = _label(request);
    if (label == null) return _inner.send(request);
    _report('SchoolQaHttp $label started');
    try {
      final result = await _inner.send(request);
      final status = result.statusCode;
      final group = status >= 100 && status <= 599
          ? '${status ~/ 100}xx'
          : 'unknown';
      // Headers are not proof that the body reached the app.
      _report('SchoolQaHttp $label headers-$group');
      return result;
    } catch (error) {
      final failure = switch (error) {
        HandshakeException() || TlsException() => 'tls',
        SocketException() => 'socket',
        TimeoutException() => 'timeout',
        HttpException(:final message) || http.ClientException(:final message)
            when _closedBeforeHeaders.contains(message) =>
          'closed-before-headers',
        HttpException() || http.ClientException() => 'http-client',
        _ => 'other',
      };
      _report('SchoolQaHttp $label failed-$failure');
      rethrow;
    }
  }

  @override
  void close() => _inner.close();
}
