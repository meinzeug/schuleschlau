// Synthetic unit and transport; no real answers or provider requests.
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

import 'learning_room_test.dart' as fixture;

void main() {
  for (final (width, scale) in [
    (320.0, 1.0),
    (390.0, 1.0),
    (320.0, 2.0),
    (390.0, 2.0),
  ]) {
    testWidgets(
      'Pause ist bei $width/$scale gegen Doppeltipp und Fehler geschützt',
      (tester) async {
        final server = fixture.SavedRound();
        server.value['break_recommended'] = true;
        final pending = Completer<http.Response>();
        var pauses = 0;
        final harness = await fixture.openRound(
          tester,
          server,
          textScale: scale,
          handle: (request) async {
          if (request.url.path.endsWith('/heartbeat')) {
            return fixture.jsonReply({
              'status': 'active',
              'active_seconds_approx': 120,
              'learning_time': server.value['learning_time'],
              'break_recommended': true,
              'break_minutes': 5,
            });
          }
            if (request.url.path.endsWith('/pause')) {
              pauses++;
              if (pauses == 1) return pending.future;
              server.value['status'] = 'paused';
              return fixture.jsonReply(server.value);
            }
            return server.handle(request);
          },
        );
        tester.view.physicalSize = Size(width, 844);
        await tester.pumpAndSettle();
        final pause = find.widgetWithText(TextButton, 'Pause machen');
        await tester.ensureVisible(pause);
      final oldAction = tester.widget<TextButton>(pause).onPressed!;
        await tester.tap(pause);
        await tester.pump();
        expect(tester.widget<TextButton>(pause).onPressed, isNull);
      oldAction();
        for (var i = 0; i < 5 && pauses == 0; i++) {
          await tester.pump();
        }
        expect(pauses, 1);
        pending.complete(
          fixture.jsonReply({
            'detail': 'Pause konnte nicht gespeichert werden.',
          }, 503),
        );
        await tester.pumpAndSettle();
        expect(
          find.text('Pause konnte nicht gespeichert werden.'),
          findsOneWidget,
        );
        expect(tester.widget<TextButton>(pause).onPressed, isNotNull);
        expect(server.answers, 0);
        await tester.ensureVisible(pause);
        await tester.tap(pause);
        await tester.pumpAndSettle();
        expect(pauses, 2);
        expect(find.text('Lernen fortsetzen'), findsOneWidget);
        expect(server.answers, 0);
        expect(tester.takeException(), isNull);
        await harness.close();
      },
    );
  }
}
