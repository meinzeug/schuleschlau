import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:schulpilot/api.dart';

import 'learning_room_test.dart' show SavedRound, jsonReply, openRound, tapText;

/// Mimics the real endpoint: replaying a request returns the existing attempt
/// together with today's unit state, including already acknowledged feedback.
class AttemptServer {
  final round = SavedRound();
  final keys = <String>[];
  final saved = <String, Json>{};
  final bool guided;
  bool loseNextAnswer = false, refuseNextAck = false;
  Completer<void>? answerDelay;

  AttemptServer({this.guided = true}) {
    round.value['supports_answer_idempotency'] = true;
    if (!guided) round.value.remove('pending_feedback');
  }

  Future<http.Response> handle(http.Request request) async {
    if (request.url.path.endsWith('/feedback/acknowledge') && refuseNextAck) {
      refuseNextAck = false;
      return jsonReply({'detail': 'Künstlicher Quittierungsfehler.'}, 409);
    }
    if (!request.url.path.endsWith('/answer')) return round.handle(request);
    final body = jsonDecode(request.body) as Json;
    final key = body['request_id'] as String;
    keys.add(key);
    if (!saved.containsKey(key)) {
      if (guided) {
        final response = await round.handle(request);
        saved[key] = Json.from(jsonDecode(response.body));
      } else {
        expect(body.containsKey('guided_feedback'), false);
        round.answers++;
        final question = (round.value['questions'] as List).first as Json;
        final attempt = {
          'answer': body['answer'],
          'outcome': 'incorrect',
          'assisted': round.answers > 1,
        };
        (question['attempts'] as List).add(attempt);
        saved[key] = {...attempt, 'explanation': null};
      }
    }
    final delay = answerDelay;
    if (delay != null) await delay.future;
    if (loseNextAnswer) {
      loseNextAnswer = false;
      throw http.ClientException('Synthetic lost response after storing.');
    }
    return jsonReply({...saved[key]!, 'unit': round.value});
  }
}

void main() {
  for (final conflicts in [false, true]) {
    testWidgets(
      'Submitting waits for autosave and ${conflicts ? 'preserves a real conflict' : 'avoids a false conflict'}',
      (tester) async {
        FlutterSecureStorage.setMockInitialValues({});
        final server = AttemptServer();
        final pendingDraft = Completer<http.Response>();
        addTearDown(() {
          if (!pendingDraft.isCompleted) {
            pendingDraft.complete(jsonReply({}, 500));
          }
        });
        final session = <String, dynamic>{
          'draft_revision': 0,
          'source_signature': 'synthetic-source',
        };
        server.round.value['learning_session'] = session;
        var drafts = 0;
        await openRound(
          tester,
          server.round,
          handle: (request) {
            if (request.method == 'PUT' &&
                request.url.path.endsWith('/learning-session/draft')) {
              drafts++;
              expect(jsonDecode(request.body)['revision'], 0);
              return pendingDraft.future;
            }
            return server.handle(request);
          },
        );
        await tapText(tester, 'Hund');
        await tester.pump(const Duration(seconds: 1));
        expect(drafts, 1);
        await tester.ensureVisible(find.text('Antwort prüfen'));
        await tester.pump();
        await tester.tap(find.text('Antwort prüfen'));
        await tester.pump(const Duration(seconds: 1));
        expect(server.keys, isEmpty);
        expect(drafts, 1);
        pendingDraft.complete(
          conflicts
              ? jsonReply({'detail': 'Künstlicher Gerätekonflikt.'}, 409)
              : jsonReply({...session, 'draft_revision': 1}),
        );
        await tester.pumpAndSettle();
        if (conflicts) {
          expect(server.keys, isEmpty);
          expect(find.text('Meine Eingabe hier behalten'), findsOneWidget);
        } else {
          expect(server.keys, hasLength(1));
          expect(find.text('Noch nicht ganz'), findsOneWidget);
          expect(find.text('Meine Eingabe hier behalten'), findsNothing);
        }
        expect(drafts, 1);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'Reopening restores the latest input if a pending answer fails before saving',
    (tester) async {
      FlutterSecureStorage.setMockInitialValues({});
      final server = AttemptServer();
      server.round.value['learning_session'] = {
        'draft_revision': 4,
        'source_signature': 'synthetic-source',
      };
      final pending = Completer<http.Response>();
      final sent = <String>[];
      Future<http.Response> handle(http.Request request) async {
        if (request.url.path.endsWith('/answer')) {
          sent.add(jsonDecode(request.body)['answer'] as String);
          if (sent.length == 1) return pending.future;
        }
        return server.handle(request);
      }

      final first = await openRound(tester, server.round, handle: handle);
      await tapText(tester, 'Katze');
      await tapText(tester, 'Hund');
      await tester.ensureVisible(find.text('Antwort prüfen'));
      await tester.pump();
      await tester.tap(find.text('Antwort prüfen'));
      await tester.pump();
      expect(sent, ['Hund']);
      expect(server.round.answers, 0);
      await first.close();
      pending.complete(jsonReply({'detail': 'Künstlicher Ausfall.'}, 503));
      await tester.pumpAndSettle();

      await openRound(tester, server.round, handle: handle);
      expect(find.text('Noch nicht ganz'), findsNothing);
      await tapText(tester, 'Antwort prüfen');
      expect(sent, ['Hund', 'Hund']);
      expect(server.round.answers, 1);
      expect(find.text('Noch nicht ganz'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  for (final guided in [true, false]) {
    testWidgets(
      'The same deliberate wrong answer gets a fresh attempt after ${guided ? 'saved' : 'legacy'} feedback',
      (tester) async {
        final server = AttemptServer(guided: guided);
        await openRound(tester, server.round, handle: server.handle);
        await tapText(tester, 'Hund');
        await tapText(tester, 'Antwort prüfen');
        expect(find.text('Noch nicht ganz'), findsOneWidget);
        expect(server.round.answers, 1);
        await tapText(tester, 'Noch einmal versuchen');
        expect(server.round.acknowledgements, guided ? 1 : 0);
        // Deliberately submit the retained, identical answer without editing.
        await tapText(tester, 'Antwort prüfen');
        expect(server.keys.length, 2);
        expect(server.keys.toSet().length, 2);
        expect(server.round.answers, 2);
        expect(find.text('Noch nicht ganz'), findsOneWidget);
        expect(
          find.byKey(const ValueKey('feedback-own-answer')),
          findsOneWidget,
        );
        expect(tester.takeException(), isNull);
      },
    );
  }

  Future<void> answerBeforeAutosave(WidgetTester tester) async {
    await tester.ensureVisible(find.text('Hund'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Hund'));
    await tester.pump();
    await tester.ensureVisible(find.text('Antwort prüfen'));
    await tester.pump();
    await tester.tap(find.text('Antwort prüfen'));
    await tester.pumpAndSettle();
    await tester.pump(const Duration(seconds: 2));
    await tester.pumpAndSettle();
  }

  for (final reload in [true, false]) {
    testWidgets(
      'Lost feedback skips stale autosave before explicit ${reload ? 'reload' : 'retry'}',
      (tester) async {
        FlutterSecureStorage.setMockInitialValues({});
        final server = AttemptServer()..loseNextAnswer = !reload;
        final session = <String, dynamic>{
          'draft_revision': 0,
          'source_signature': 'synthetic-source',
        };
        server.round.value['learning_session'] = session;
        final drafts = <String>[];
        final harness = await openRound(
          tester,
          server.round,
          handle: (request) async {
            if (request.url.path.endsWith('/learning-session/draft')) {
              final body = jsonDecode(request.body) as Json;
              drafts.add(body['answer']);
              if (body['revision'] != session['draft_revision']) {
                return jsonReply({'detail': 'Veraltete Eingabe.'}, 409);
              }
              session['draft_revision']++;
              return jsonReply(session);
            }
            if (request.url.path.endsWith('/answer') && server.keys.isEmpty) {
              // The answer clears the draft before its response is lost.
              session['draft_revision'] = 1;
              final response = await server.handle(request);
              expect(response.statusCode, 200);
              return http.Response('', 502);
            }
            return server.handle(request);
          },
        );
        await answerBeforeAutosave(tester);
        expect(server.round.answers, 1);
        expect(server.keys, hasLength(1));
        expect(drafts, isEmpty);
        expect(
          find.textContaining('Vielleicht ist deine Antwort'),
          findsOneWidget,
        );
        expect(find.text('Meine Eingabe hier behalten'), findsNothing);
        expect(find.text('Noch nicht ganz'), findsNothing);
        final local = await harness.state.learningDrafts.get(
          'own-child',
          'unit',
        );
        expect(local?['answer'], 'Hund');
        await tapText(
          tester,
          reload ? 'Gespeicherten Stand laden' : 'Antwort prüfen',
        );
        expect(server.keys, hasLength(reload ? 1 : 2));
        expect(server.keys.toSet(), hasLength(1));
        expect(server.round.answers, 1);
        expect(find.text('Noch nicht ganz'), findsOneWidget);
        expect(server.round.acknowledgements, 0);
        expect(drafts, isEmpty);
        await tapText(tester, 'Noch einmal versuchen');
        await tapText(tester, 'Katze');
        await tester.pump(const Duration(seconds: 2));
        await tester.pumpAndSettle();
        expect(server.round.acknowledgements, 1);
        expect(drafts.where((value) => value == 'Katze'), ['Katze']);
        expect(drafts.last, 'Katze');
        expect(find.text('Meine Eingabe hier behalten'), findsNothing);
        expect(tester.takeException(), isNull);
      },
    );
  }

  for (final status in [408, 422]) {
    testWidgets('Autosave after an answer failed with HTTP $status', (
      tester,
    ) async {
      FlutterSecureStorage.setMockInitialValues({});
      final server = AttemptServer();
      final session = <String, dynamic>{
        'draft_revision': 0,
        'source_signature': 'synthetic-source',
      };
      server.round.value['learning_session'] = session;
      final drafts = <String>[];
      await openRound(
        tester,
        server.round,
        handle: (request) async {
          if (request.url.path.endsWith('/answer')) {
            return jsonReply({'detail': 'Antwort abgelehnt.'}, status);
          }
          if (request.url.path.endsWith('/learning-session/draft')) {
            drafts.add(jsonDecode(request.body)['answer']);
            session['draft_revision']++;
            return jsonReply(session);
          }
          return server.handle(request);
        },
      );
      await answerBeforeAutosave(tester);
      expect(drafts, status == 422 ? ['Hund'] : isEmpty);
      if (status == 422) {
        expect(find.text('Antwort abgelehnt.'), findsOneWidget);
      }
      await tapText(tester, 'Katze');
      await tester.pump(const Duration(seconds: 2));
      await tester.pumpAndSettle();
      expect(drafts, status == 422 ? ['Hund', 'Katze'] : ['Katze']);
      expect(server.round.answers, 0);
    });
  }

  testWidgets(
    'A lost answer response reuses the same key without a second attempt',
    (tester) async {
      final server = AttemptServer()..loseNextAnswer = true;
      await openRound(tester, server.round, handle: server.handle);
      await tapText(tester, 'Hund');
      await tapText(tester, 'Antwort prüfen');
      expect(server.round.answers, 1);
      expect(find.text('Noch nicht ganz'), findsNothing);
      await tapText(tester, 'Antwort prüfen');
      expect(server.keys.length, 2);
      expect(server.keys.toSet().length, 1);
      expect(server.round.answers, 1);
      expect(find.text('Noch nicht ganz'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'Failed acknowledgement retains feedback until a successful explicit retry',
    (tester) async {
      final server = AttemptServer()..refuseNextAck = true;
      await openRound(tester, server.round, handle: server.handle);
      await tapText(tester, 'Hund');
      await tapText(tester, 'Antwort prüfen');
      await tapText(tester, 'Noch einmal versuchen');
      expect(find.text('Noch nicht ganz'), findsOneWidget);
      expect(find.text('Künstlicher Quittierungsfehler.'), findsOneWidget);
      expect(server.keys.length, 1);
      expect(server.round.answers, 1);
      await tapText(tester, 'Noch einmal versuchen');
      await tapText(tester, 'Antwort prüfen');
      expect(server.keys.toSet().length, 2);
      expect(server.round.answers, 2);
      expect(find.text('Noch nicht ganz'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'An in-flight answer disables another tap and preserves its identity',
    (tester) async {
      final delayed = Completer<void>();
      addTearDown(() {
        if (!delayed.isCompleted) delayed.complete();
      });
      final server = AttemptServer()..answerDelay = delayed;
      await openRound(tester, server.round, handle: server.handle);
      await tapText(tester, 'Hund');
      await tester.tap(find.text('Antwort prüfen'));
      await tester.pump();
      final primary = find.byKey(const ValueKey('learning-primary-action'));
      expect(tester.widget<FilledButton>(primary).onPressed, isNull);
      await tester.tap(primary);
      await tester.pump();
      expect(server.keys.length, 1);
      delayed.complete();
      await tester.pumpAndSettle();
      expect(server.round.answers, 1);
      expect(find.text('Noch nicht ganz'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );
}
