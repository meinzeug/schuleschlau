import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:schulpilot/learning_content.dart';

import 'homework_screen_test.dart' as fixtures;

void main() {
  for (final width in [320.0, 390.0]) {
    testWidgets('Homework clarification remains understandable at $width px', (
      tester,
    ) async {
      final semantics = tester.ensureSemantics();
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
      Map<String, dynamic>? sent;
      final state = fixtures.account(
        MockClient((request) async {
          if (request.url.path.endsWith('/materials/photo/image')) {
            return http.Response.bytes(
              base64Decode(
                'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aXcAAAAASUVORK5CYII=',
              ),
              200,
              headers: {'content-type': 'image/png'},
            );
          }
          if (request.method == 'POST') {
            posts++;
            sent = jsonDecode(request.body) as Map<String, dynamic>;
            return fixtures.reply({'id': 'clarification'}, 202);
          }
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
      expect(find.text('Foto ansehen'), findsOneWidget);
      final photoAction = find.widgetWithText(OutlinedButton, 'Foto ansehen');
      await tester.ensureVisible(photoAction);
      await tester.pumpAndSettle();
      expect(
        tester
            .getSemantics(photoAction)
            .getSemanticsData()
            .flagsCollection
            .isButton,
        isTrue,
      );
      semantics.dispose();
      await fixtures.tap(tester, 'Foto ansehen');
      expect(find.text('Heftfoto'), findsOneWidget);
      await tester.tap(find.byTooltip('Schließen'));
      await tester.pumpAndSettle();
      expect(find.text('Ich brauche noch eine Angabe'), findsOneWidget);
      expect(find.text('0 von 0 selbst abgehakt'), findsNothing);
      expect(posts, 0);
      final answerField = find.byWidgetPredicate(
        (widget) =>
            widget is TextField &&
            widget.decoration?.labelText == 'Deine Antwort',
      );
      await tester.ensureVisible(answerField);
      await tester.enterText(answerField, 'Die erste Zeile');
      await tester.pump();
      await fixtures.tap(tester, 'Foto ansehen');
      await tester.tap(find.byTooltip('Schließen'));
      await tester.pumpAndSettle();
      expect(
        tester.widget<TextField>(answerField).controller?.text,
        'Die erste Zeile',
      );
      await fixtures.tap(tester, 'Antwort senden');
      expect(posts, 1);
      expect(sent?['question'], 'Die erste Zeile');
      expect(sent?['homework']['action'], 'clarify');
      expect(sent?['homework']['analysis_id'], 'analysis');
      expect(sent?['homework'].containsKey('task_id'), isFalse);
      expect(sent?.containsKey('reply_to'), isFalse);
      expect(tester.takeException(), isNull);
    });
  }
  for (final hasAnalysis in [false, true]) {
    for (final hasImage in [false, true]) {
      testWidgets(
        'Photo action reflects availability with analysis=$hasAnalysis image=$hasImage',
        (tester) async {
          final data = fixtures.fixture(
            turns: hasAnalysis ? [fixtures.analysisTurn()] : [],
          );
          (data['material'] as Map<String, dynamic>)['has_image'] = hasImage;
          final state = fixtures.account(
            MockClient((_) async => fixtures.reply(data)),
          );
          await fixtures.open(tester, state, width: 320, scale: 1.3);
          expect(
            find.text('Foto ansehen'),
            hasImage ? findsOneWidget : findsNothing,
          );
          expect(tester.takeException(), isNull);
        },
      );
    }
  }
  testWidgets('An unavailable homework photo has no photo action', (
    tester,
  ) async {
    final state = fixtures.account(
      MockClient(
        (_) async => fixtures.reply({'detail': 'Nicht gefunden'}, 404),
      ),
    );
    await fixtures.open(tester, state, width: 320, scale: 1.3);
    expect(find.text('Foto ansehen'), findsNothing);
    expect(find.text('Gespeicherten Stand laden'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
  testWidgets('Parents also get one action beside a clarification', (
    tester,
  ) async {
    final analysis = fixtures.analysisTurn();
    analysis['reply'] = {
      'phase': 'clarify',
      'tasks': [],
      'next_question': 'Welche Zeile?',
    };
    final data = fixtures.fixture(turns: [analysis]);
    (data['material'] as Map<String, dynamic>)['has_image'] = true;
    final state = fixtures.account(
      MockClient((_) async => fixtures.reply(data)),
      role: 'parent',
    );
    await fixtures.open(tester, state, width: 320, scale: 1.3);
    expect(find.text('Foto ansehen'), findsOneWidget);
    expect(find.widgetWithText(OutlinedButton, 'Foto ansehen'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
  testWidgets('A lost clarification response is resumed with the same key', (
    tester,
  ) async {
    final analysis = fixtures.analysisTurn();
    analysis['reply'] = {
      'phase': 'clarify',
      'answer': 'Ich brauche noch eine Angabe.',
      'next_step': 'Schau noch einmal auf das Foto.',
      'next_question': 'Welche Zeile?',
      'tasks': [],
      'more_tasks': false,
    };
    final keys = <String?>[];
    final bodies = <String>[];
    final state = fixtures.account(
      MockClient((request) async {
        if (request.method == 'POST') {
          keys.add(request.headers['idempotency-key']);
          bodies.add(request.body);
          if (keys.length == 1) {
            throw TimeoutException('synthetic interruption');
          }
          return fixtures.reply({'id': 'clarification'}, 202);
        }
        return fixtures.reply(fixtures.fixture(turns: [analysis]));
      }),
    );
    final router = await fixtures.open(tester, state, width: 390);
    Finder answer() => find.byWidgetPredicate(
      (widget) =>
          widget is TextField &&
          widget.decoration?.labelText == 'Deine Antwort',
    );
    await tester.ensureVisible(answer());
    await tester.enterText(answer(), 'Die erste Zeile');
    await tester.pump();
    await fixtures.tap(tester, 'Antwort senden');
    expect(keys, hasLength(1));
    router.go('/homework/child');
    await tester.pumpAndSettle();
    router.go('/homework/child/photo');
    await tester.pumpAndSettle();
    expect(
      tester.widget<TextField>(answer()).controller?.text,
      'Die erste Zeile',
    );
    expect(keys, hasLength(1));
    await fixtures.tap(tester, 'Nachsehen, ob die Frage angekommen ist');
    expect(keys, hasLength(2));
    expect(keys[0], isNotNull);
    expect(keys[1], keys[0]);
    expect(bodies[1], bodies[0]);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Clarification shows progress and keeps the answer on failure', (
    tester,
  ) async {
    final analysis = fixtures.analysisTurn();
    analysis['reply'] = {
      'phase': 'clarify',
      'answer': 'Ich brauche eine Angabe.',
      'next_step': 'Schau auf das Foto.',
      'next_question': 'Welche Zeile?',
      'tasks': [],
      'more_tasks': false,
    };
    String? status;
    var posts = 0;
    final state = fixtures.account(
      MockClient((request) async {
        if (request.method == 'POST') {
          posts++;
          status = 'queued';
          return fixtures.reply({'id': 'followup'}, 202);
        }
        return fixtures.reply(
          fixtures.fixture(
            turns: [
              analysis,
              if (status != null)
                {
                  'id': 'followup',
                  'status': status,
                  'source_changed': false,
                  'question': 'Die erste Zeile',
                  'homework': {
                    'action': 'clarify',
                    'analysis_id': 'analysis',
                    'sequence': 2,
                  },
                  if (status == 'ready')
                    'reply': {
                      'phase': 'analyzed',
                      'tasks': [
                        {
                          'id': 't1',
                          'title': 'Rechteckfläche',
                          'source_quote': fixtures.taskText,
                        },
                      ],
                      'more_tasks': false,
                    },
                },
            ],
          ),
        );
      }),
    );
    await fixtures.open(tester, state, width: 390);
    final answer = find.byWidgetPredicate(
      (widget) =>
          widget is TextField &&
          widget.decoration?.labelText == 'Deine Antwort',
    );
    await tester.ensureVisible(answer);
    await tester.enterText(answer, 'Die erste Zeile');
    await tester.pump();
    await tester.ensureVisible(find.text('Antwort senden'));
    await tester.pump();
    await tester.tap(find.text('Antwort senden'));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(
      find.text('Schulbuddy schaut sich deine Antwort an …'),
      findsOneWidget,
    );
    expect(
      tester.widget<TextField>(answer).controller?.text,
      'Die erste Zeile',
    );
    status = 'failed';
    await tester.pump(const Duration(seconds: 4));
    await tester.pumpAndSettle();
    expect(
      find.text('Schulbuddy schaut sich deine Antwort an …'),
      findsNothing,
    );
    expect(
      find.text(
        'Das hat noch nicht geklappt. Deine Antwort ist noch da. Du kannst es erneut versuchen.',
      ),
      findsOneWidget,
    );
    expect(
      tester.widget<TextField>(answer).controller?.text,
      'Die erste Zeile',
    );
    expect(posts, 1);
    await tester.ensureVisible(find.text('Antwort senden'));
    await tester.pump();
    await tester.tap(find.text('Antwort senden'));
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 50));
    }
    expect(posts, 2);
    status = 'ready';
    await tester.pump(const Duration(seconds: 4));
    await tester.pumpAndSettle();
    expect(
      find.text('Schulbuddy schaut sich deine Antwort an …'),
      findsNothing,
    );
    expect(find.text('Rechteckfläche'), findsWidgets);
    expect(posts, 2);
    expect(tester.takeException(), isNull);
  });
}
