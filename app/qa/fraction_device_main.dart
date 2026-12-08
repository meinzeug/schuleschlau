// Device QA only. The release entrypoint is lib/main.dart.
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:http/io_client.dart';
import 'package:schulpilot/main.dart' as app;

import 'fraction_transport_trace.dart';

class _FixtureTrust extends HttpOverrides {
  final SecurityContext trust;
  _FixtureTrust(this.trust);

  @override
  HttpClient createHttpClient(SecurityContext? context) =>
      super.createHttpClient(trust)..findProxy = (_) => 'DIRECT';
}

Future<void> main() async {
  const api = String.fromEnvironment('API_URL');
  const certificate = String.fromEnvironment('SCHOOL_NATIVE_QA_CERT');
  final endpoint = Uri.tryParse(api);
  if (!kDebugMode ||
      endpoint == null ||
      endpoint.scheme != 'https' ||
      endpoint.host != '127.0.0.1' ||
      !endpoint.hasPort ||
      endpoint.userInfo.isNotEmpty ||
      endpoint.path != '/api' ||
      endpoint.hasQuery ||
      endpoint.hasFragment ||
      certificate.isEmpty) {
    throw StateError('The native QA build requires its local HTTPS fixture.');
  }
  final trust = SecurityContext(withTrustedRoots: false)
    ..setTrustedCertificatesBytes(base64.decode(certificate));
  await HttpOverrides.runWithHttpOverrides(
    () => http.runWithClient(
      app.main,
      () => FractionTransportTraceClient(
        IOClient(HttpClient()),
        endpoint,
        (line) => debugPrint(line),
      ),
    ),
    _FixtureTrust(trust),
  );
}
