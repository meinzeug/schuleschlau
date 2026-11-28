import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/testing.dart';

import 'homework_screen_test.dart' as fixtures;

void main() {
  for (final width in [320.0, 390.0]) {
    testWidgets(
      'Keine passenden Aufgaben bei $width px verständlich anzeigen',
      (tester) async {
        final analysis = fixtures.analysisTurn();
        (analysis['reply'] as Map<String, dynamic>)['tasks'] = [
          for (var i = 1; i <= 6; i++)
            {'id': 't$i', 'title': 'Aufgabe $i', 'source_quote': 'Aufgabe $i'},
        ];
        final methods = <String>[];
        final state = fixtures.account(
          MockClient((request) async {
            methods.add(request.method);
            return fixtures.reply(fixtures.fixture(turns: [analysis]));
          }),
        );
        await fixtures.open(tester, state, width: width, scale: 1.3);
        final overview = find.text('Alle 6 Aufgaben ansehen');
        await tester.ensureVisible(overview);
        await tester.tap(overview);
        await tester.pumpAndSettle();
        final search = find.widgetWithText(
          TextField,
          'Auf diesem Aufgabenfoto suchen',
        );
        await tester.ensureVisible(search);
        await tester.enterText(search, 'KeinTreffer');
        await tester.pumpAndSettle();
        expect(find.text('Keine passende Aufgabe gefunden.'), findsOneWidget);
        final reset = find.text('Aufgabenfilter zurücksetzen');
        await tester.ensureVisible(reset);
        await tester.tap(reset);
        await tester.pumpAndSettle();
        expect(find.text('Keine passende Aufgabe gefunden.'), findsNothing);
        expect(find.widgetWithText(ChoiceChip, 'Aufgabe 1'), findsOneWidget);
        expect(methods.every((method) => method == 'GET'), isTrue);
        expect(tester.takeException(), isNull);
      },
    );
  }
}
