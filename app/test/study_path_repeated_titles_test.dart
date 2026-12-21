import 'dart:ui' show SemanticsAction;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:schulpilot/learning_plan_ui.dart';
import 'package:schulpilot/study_path_panel.dart';

import 'child_local_tools_ux88_test.dart' as fixture;
import 'child_study_path_ux90_test.dart' as paths;

void main() {
  for (final (width, scale) in [(320.0, 2.0), (390.0, 1.0), (1280.0, 1.0)]) {
    testWidgets('Gleichnamige Schritte bei ${width}px getrennt öffnen', (
      tester,
    ) async {
      final semantics = tester.ensureSemantics();
      try {
        final requests = <http.Request>[];
        final data = paths.path([
          {
            ...paths.block('a', 'ready'),
            'title': 'Brüche',
            'completed_questions': 1,
          },
          {...paths.block('b', 'ready'), 'title': 'Brüche', 'phase': 'apply'},
        ])..addAll({'completed_questions': 1, 'ready_questions': 7});
        final state = fixture.account((request) async {
          requests.add(request);
          return fixture.reply(data);
        });
        await fixture.show(
          tester,
          StudyPathPanel(state, 'child', 'day'),
          size: Size(width, 844),
          scale: scale,
        );
        expect(find.text('Schritt 1 · Brüche'), findsOneWidget);
        await fixture.tap(tester, find.text('Alle Lernschritte'));
        final first = find.widgetWithText(PlanRow, 'Schritt 1 · Brüche');
        final second = find.widgetWithText(PlanRow, 'Schritt 2 · Brüche');
        for (final (row, step, label) in [
          (first, 1, '1 von 4 bearbeitet'),
          (second, 2, 'Bereit'),
        ]) {
          await tester.ensureVisible(row);
          await tester.pumpAndSettle();
          final info = tester
              .getSemantics(
                find.descendant(of: row, matching: find.text(label)),
              )
              .getSemanticsData();
          expect(info.label, contains('Schritt $step · Brüche'));
          expect(info.label, contains(label));
          expect(info.hasAction(SemanticsAction.tap), isTrue);
        }
        await fixture.tap(tester, find.text('Suchen und filtern'));
        await tester.enterText(
          fixture.input('Lernschritte suchen'),
          'Anwenden',
        );
        await tester.pumpAndSettle();
        expect(first, findsNothing);
        expect(second, findsOneWidget);
        await fixture.tap(tester, second);
        expect(find.text('Ziel /unit/unit-b'), findsOneWidget);
        expect(requests.map((r) => r.method), ['GET']);
        expect(tester.takeException(), isNull);
      } finally {
        semantics.dispose();
      }
    });
  }
}
