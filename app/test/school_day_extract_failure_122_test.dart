import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import 'school_day_background_test.dart' as background;
import 'school_day_parts_113_test.dart' as parts;

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  for (final width in [320.0, 390.0]) {
    testWidgets(
      'An interrupted transcription keeps its own phase and saved page count at $width px',
      (tester) async {
        final server = background.PreparationServer(
          stage: 'review',
          preparation: {
            'status': 'failed',
            'phase': 'extract',
            'error_code': 'invalid_output',
            'error': 'Synthetic bounded-output failure',
            'can_retry': true,
            'completed_pages': 10,
            'total_pages': 19,
          },
        );
        await parts.openParts(tester, server, width: width, textScale: 2);
        expect(find.text('Lesen unterbrochen'), findsOneWidget);
        expect(
          find.text('10 von 19 Fotos wurden bereits verarbeitet.'),
          findsOneWidget,
        );
        expect(find.textContaining('unvollständige Aufgaben'), findsNothing);
        expect(server.submissions, 0);
        await background.tapText(tester, 'Lesen fortsetzen');
        expect(server.submissions, 1);
        expect(server.starts, 0);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'A failed package keeps the package message instead of claiming a photo failure',
    (tester) async {
      final server = background.PreparationServer(
        stage: 'review',
        preparation: {
          'status': 'failed',
          'phase': 'package',
          'error_code': 'invalid_output',
          'error': 'Synthetic schema failure',
          'can_retry': true,
        },
      );
      await parts.openParts(tester, server);
      expect(find.textContaining('Aufgaben oder Grafiken'), findsOneWidget);
      expect(
        find.textContaining('Seiten und Runden bleiben erhalten'),
        findsOneWidget,
      );
      expect(find.text('Lesen fortsetzen'), findsNothing);
      expect(server.submissions, 0);
    },
  );

  for (final (label, current, expected) in [
    ('restored', {'retry_blocker': null}, true),
    (
      'still blocked',
      {
        'retry_blocker': {'code': 'access_changed', 'message': 'Zugang fehlt.'},
      },
      false,
    ),
    ('legacy response without a live decision', <String, Object?>{}, false),
  ]) {
    testWidgets('A historic access failure can retry only when $label', (
      tester,
    ) async {
      final server = background.PreparationServer(
        stage: 'review',
        preparation: {
          'status': 'blocked',
          'phase': 'extract',
          'error_code': 'access_changed',
          'error': 'Der KI-Lernzugang war nicht freigeschaltet.',
          'can_retry': true,
          'retry_kind': 'extract',
          'completed_pages': 1,
          'total_pages': 1,
          ...current,
        },
      );
      await parts.openParts(tester, server);
      expect(
        find.text('Lesen fortsetzen'),
        expected ? findsOneWidget : findsNothing,
      );
      expect(server.submissions, 0);
      expect(find.text('Zur Startseite'), findsOneWidget);
      expect(find.textContaining('1 von 1 Fotos'), findsNothing);
      if (expected) {
        expect(
          find.text('Die Prüfung deines Fotos steht noch aus.'),
          findsOneWidget,
        );
        await background.tapText(tester, 'Lesen fortsetzen');
        expect(server.submissions, 1);
      }
    });
  }

  for (final (label, decision, action) in [
    (
      'remaining page',
      {'retry_kind': 'extract', 'retry_blocker': null},
      'Lesen fortsetzen',
    ),
    (
      'confirmed page',
      {'retry_kind': 'package', 'retry_blocker': null},
      'Erneut vorbereiten',
    ),
    (
      'access still missing',
      {
        'retry_kind': 'package',
        'retry_blocker': {'code': 'access_changed', 'message': 'Zugang fehlt.'},
      },
      null,
    ),
    ('no preflight', {'retry_kind': 'package'}, null),
    ('unknown next step', {'retry_kind': null, 'retry_blocker': null}, null),
  ]) {
    testWidgets('After a countercheck and fresh login with $label', (
      tester,
    ) async {
      final server = background.PreparationServer(
        stage: 'review',
        preparation: {
          'status': 'blocked',
          'phase': 'material_check',
          'error_code': 'access_changed',
          'can_retry': true,
          ...decision,
        },
      );
      await parts.openParts(tester, server, width: 390, textScale: 2);
      expect(server.submissions, 0);
      expect(find.text('Zur Startseite'), findsOneWidget);
      if (action == null) {
        expect(find.text('Lesen fortsetzen'), findsNothing);
        expect(find.text('Erneut vorbereiten'), findsNothing);
      } else {
        if (action == 'Erneut vorbereiten') {
          expect(
            find.text('Du kannst jetzt die Aufgaben vorbereiten.'),
            findsOneWidget,
          );
        }
        await background.tapText(tester, action);
        expect(server.submissions, 1);
      }
      expect(server.starts, 0);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets(
    'A server retry refusal never offers another transcription request',
    (tester) async {
      final server = background.PreparationServer(
        stage: 'review',
        preparation: {
          'status': 'failed',
          'phase': 'extract',
          'error_code': 'invalid_output',
          'can_retry': false,
        },
      );
      await parts.openParts(tester, server);
      expect(find.text('Lesen fortsetzen'), findsNothing);
      expect(server.submissions, 0);
      expect(server.starts, 0);
    },
  );
}
