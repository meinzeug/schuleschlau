// Synthetic subjects; opening and clearing the filter are read-only.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'notebook_test.dart' as fixture;
import 'page_tools_test_helpers.dart' as tools;

void main() {
  for (final (width, scale) in [
    (320.0, 1.0),
    (390.0, 1.0),
    (320.0, 2.0),
    (390.0, 2.0),
  ]) {
    testWidgets('Ein leerer Prüfungsfilter führt bei $width/$scale zurück', (
      tester,
    ) async {
      final (_, _, calls) = await fixture.open(
        tester,
        shelf: true,
        width: width,
        height: 700,
        textScale: scale,
        respond: (request) async {
          final subjects = fixture.subjects();
          for (final subject in subjects['items'] as List) {
            subject['review_count'] = 0;
          }
          return fixture.jsonReply(subjects);
        },
      );
      expect(find.text('Mathematik'), findsOneWidget);
      await tools.openPageTools(tester, 'notebook-shelf-tools');
      await fixture.tap(
        tester,
        find.widgetWithText(FilterChip, 'Hefter mit offenen Prüfungen'),
      );
      await tools.closePageTools(tester, 'notebook-shelf-tools');
      expect(find.text('Keine Hefte mit offenen Prüfungen.'), findsOneWidget);
      expect(find.text('Deine Hefte sind noch leer.'), findsNothing);
      await fixture.tap(tester, find.text('Alle Fächer zeigen'));
      expect(find.text('Mathematik'), findsOneWidget);
      expect(find.text('Biologie'), findsOneWidget);
      expect(find.text('Keine Hefte mit offenen Prüfungen.'), findsNothing);
      expect(calls.every((call) => call.method == 'GET'), isTrue);
      expect(tester.takeException(), isNull);
    });
  }

  for (final login in [true, false]) {
    testWidgets(
      'Alte Filteraktion bleibt nach Kontowechsel unwirksam: $login',
      (tester) async {
        final (state, _, calls) = await fixture.open(
          tester,
          shelf: true,
          respond: (request) async {
            final subjects = fixture.subjects();
            for (final subject in subjects['items'] as List) {
              subject['review_count'] = 0;
            }
            return fixture.jsonReply(subjects);
          },
        );
        await tools.openPageTools(tester, 'notebook-shelf-tools');
        await fixture.tap(
          tester,
          find.widgetWithText(FilterChip, 'Hefter mit offenen Prüfungen'),
        );
        await tools.closePageTools(tester, 'notebook-shelf-tools');
        final callback = tester
            .widget<TextButton>(
              find.widgetWithText(TextButton, 'Alle Fächer zeigen'),
            )
            .onPressed!;
        final before = calls.length;
        if (login) {
          final intent = state.beginAuthentication();
          callback();
          state.cancelAuthentication(intent);
        } else {
          state.user = {
            'id': 'anderes-kind',
            'role': 'child',
            'child_id': 'other',
          };
        }
        callback();
        await tester.pumpAndSettle();
        expect(calls, hasLength(before));
        expect(tester.takeException(), isNull);
      },
    );
  }
}
