import 'dart:async';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/io_client.dart';
import 'package:http/testing.dart';

import '../qa/fraction_transport_trace.dart';

void main() {
  final endpoint = Uri.parse('https://127.0.0.1:18443/api');
  final subjects = endpoint.replace(
    path: '/api/children/private-child/subjects',
    queryParameters: {'q': 'private-query'},
  );

  test('preserves response and reports only route and header status', () async {
    final lines = <String>[];
    final client = FractionTransportTraceClient(
      MockClient((request) async {
        expect(request.headers['authorization'], 'Bearer private-token');
        return http.Response('private-response', 200);
      }),
      endpoint,
      lines.add,
    );
    final response = await client.get(
      subjects,
      headers: {'authorization': 'Bearer private-token'},
    );
    expect(response.body, 'private-response');
    expect(lines, [
      'SchoolQaHttp subjects started',
      'SchoolQaHttp subjects headers-2xx',
    ]);
  });

  for (final (error, label) in [
    (const SocketException('private socket message'), 'socket'),
    (const HandshakeException('private TLS message'), 'tls'),
    (TimeoutException('private timeout'), 'timeout'),
    (http.ClientException('private HTTP message', subjects), 'http-client'),
    (
      http.ClientException(
        'Connection closed before response was received',
        subjects,
      ),
      'closed-before-headers',
    ),
    (
      http.ClientException(
        'Connection closed before response was received: private-detail',
        subjects,
      ),
      'http-client',
    ),
    (StateError('private state'), 'other'),
  ]) {
    test('reports only fixed failure label: $label', () async {
      final lines = <String>[];
      final client = FractionTransportTraceClient(
        MockClient((_) async => throw error),
        endpoint,
        lines.add,
      );
      await expectLater(client.get(subjects), throwsA(same(error)));
      expect(lines, [
        'SchoolQaHttp subjects started',
        'SchoolQaHttp subjects failed-$label',
      ]);
    });
  }

  test('classifies a real loopback response closed mid-header', () async {
    final server = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
    addTearDown(server.close);
    var requests = 0;
    final socketLoads = <Socket>[];
    addTearDown(() {
      for (final socket in socketLoads) {
        socket.destroy();
      }
    });
    final incoming = server.listen((socket) {
      socketLoads.add(socket);
      socket.listen((bytes) async {
        if (requests != 0) return;
        requests += 1;
        socket.write('HTTP/1.1 200 OK\r\nIncomplete');
        await socket.flush();
        await socket.close();
      });
    });
    addTearDown(incoming.cancel);
    final endpoint = Uri.parse('http://127.0.0.1:${server.port}/api');
    final lines = <String>[];
    final client = FractionTransportTraceClient(
      IOClient(HttpClient()..findProxy = (_) => 'DIRECT'),
      endpoint,
      lines.add,
    );
    addTearDown(client.close);
    await expectLater(
      client
          .get(endpoint.replace(path: '/api/children/test/subjects'))
          .timeout(const Duration(seconds: 5)),
      throwsA(isA<http.ClientException>()),
    );
    expect(requests, 1);
    expect(lines, [
      'SchoolQaHttp subjects started',
      'SchoolQaHttp subjects failed-closed-before-headers',
    ]);
  });

  test(
    'ignores writes and different targets; measures day header status',
    () async {
      final lines = <String>[];
      final client = FractionTransportTraceClient(
        MockClient((_) async => http.Response('', 403)),
        endpoint,
        lines.add,
      );
      await client.post(subjects);
      await client.get(subjects.replace(port: 18888));
      await client.get(endpoint.replace(path: '/api/auth/private-session'));
      await client.get(endpoint.replace(path: '/api/school-days/private-day'));
      expect(lines, [
        'SchoolQaHttp school-day started',
        'SchoolQaHttp school-day headers-4xx',
      ]);
    },
  );
}
