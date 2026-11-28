import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/testing.dart';
import 'package:schulpilot/learning_content.dart';

import 'homework_screen_test.dart' as fixtures;

void main() {
  for (final width in [320.0, 390.0]) {
    testWidgets('Homework clarification remains understandable at $width px', (
      tester,
    ) async {
      final analysis = fixtures.analysisTurn();
      analysis['reply'] = {
        'phase': 'clarify',
        'answer': 'Ich kann die Aufgabe noch nicht eindeutig erkennen.',
        'next_step': 'Schau bitte mit deinen Eltern auf das Foto.',
        'next_question': 'Welche Aufgabe ist gemeint?',
        'tasks': [],
        'more_tasks': false,
      };
      var posts = 0;
      final state = fixtures.account(
        MockClient((request) async {
          if (request.method == 'POST') posts++;
          final data = fixtures.fixture(turns: [analysis]);
          (data['material'] as Map<String, dynamic>)['has_image'] = true;
          return fixtures.reply(data);
        }),
      );
      await fixtures.open(tester, state, width: width, scale: 1.3);
      Finder content(String text) => find.byWidgetPredicate(
        (widget) => widget is LearningContent && widget.text == text,
      );
      expect(find.text('Ich brauche noch eine Angabe'), findsOneWidget);
      expect(
        content('Ich kann die Aufgabe noch nicht eindeutig erkennen.'),
        findsOneWidget,
      );
      expect(
        content('Schau bitte mit deinen Eltern auf das Foto.'),
        findsOneWidget,
      );
      expect(content('Welche Aufgabe ist gemeint?'), findsOneWidget);
      expect(
        find.widgetWithText(OutlinedButton, 'Foto ansehen'),
        findsOneWidget,
      );
      expect(find.text('0 von 0 selbst abgehakt'), findsNothing);
      expect(posts, 0);
      expect(tester.takeException(), isNull);
    });
  }
}
