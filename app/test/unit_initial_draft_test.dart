import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:schulpilot/api.dart';
import 'package:schulpilot/learning_drafts.dart';

import 'adaptive_learning_room_test.dart' show GuidedRound;
import 'learning_room_test.dart' as room;

class DraftRound extends GuidedRound {
  DraftRound({super.status});

  final writes = <Json>[];
  Completer<void>? firstWrite;

  @override
  Future<http.Response> handle(http.Request request) async {
    final path = request.url.path;
    if (path.endsWith('/learning-session/draft')) {
      expect(request.method, 'PUT');
      final body = Json.from(jsonDecode(request.body));
      expect(body['revision'], session['draft_revision']);
      writes.add(body);
      if (writes.length == 1) await firstWrite?.future;
      session['draft_revision']++;
      session['revision']++;
      session['working_memory']['draft'] = body;
      return room.jsonReply(session);
    }
    if (path.endsWith('/learning-session/action')) {
      expect(request.method, 'POST');
      final body = Json.from(jsonDecode(request.body));
      expect(body['kind'], 'check_prior');
      expect(body['revision'], session['revision']);
      controllerActions.add(body);
      value['introduction_seen'] = true;
      session['revision']++;
      session['action']['kind'] = 'practice';
      return room.jsonReply(value);
    }
    return super.handle(request);
  }
}

Future<void> settleDraft(WidgetTester tester) async {
  await tester.pump(const Duration(milliseconds: 1100));
  await tester.pumpAndSettle();
}

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  testWidgets(
    'Reading the introduction leaves the first action revision intact',
    (tester) async {
      final server = DraftRound(status: 'not_started');
      server.value['introduction_seen'] = false;
      server.session['action']['kind'] = 'check_prior';
      final h = await room.openRound(tester, server);
      await room.tapText(tester, 'Einheit starten');
      await settleDraft(tester);
      expect(server.starts, 1);
      expect(server.writes, isEmpty);
      expect(await h.state.learningDrafts.get('own-child', 'unit'), isNull);
      await room.tapText(tester, 'Erst selbst probieren');
      await settleDraft(tester);
      expect(server.controllerActions.single['revision'], 7);
      expect(find.text('Was bedeutet cat?'), findsOneWidget);
      expect(server.writes, isEmpty);
      expect(server.answers, 0);
    },
  );

  testWidgets('An untouched matching board has no draft made of separators', (
    tester,
  ) async {
    final server = DraftRound();
    server.value['questions'] = [
      room.question('cat', type: 'match')..['choices'] = ['cat', 'dog'],
    ];
    await room.openRound(tester, server);
    const first = ValueKey('match-cat-Katze');
    await tester.ensureVisible(find.byKey(first));
    await tester.tap(find.byKey(first));
    await settleDraft(tester);
    expect(server.writes, isEmpty);
    await room.tapText(tester, 'cat');
    await settleDraft(tester);
    expect(server.writes.single['answer'], 'cat;');
    expect(server.answers, 0);
  });

  testWidgets('Clearing a restored draft persists the deletion once', (
    tester,
  ) async {
    final server = DraftRound();
    server.value['questions'] = [room.question('cat', type: 'short')];
    server.session['draft_revision'] = 1;
    server.session['working_memory']['draft'] = {
      'question_id': 'cat',
      'answer': 'Katze',
      'input_method': 'typed',
    };
    await room.openRound(tester, server);
    expect(find.text('Katze'), findsOneWidget);
    await tester.enterText(find.byType(TextField).first, '');
    await settleDraft(tester);
    await settleDraft(tester);
    expect(server.writes.single['answer'], '');
    expect(server.writes.single['revision'], 1);
    expect(server.answers, 0);
  });

  testWidgets(
    'Clearing while the first draft is in flight uses the next revision',
    (tester) async {
      final server = DraftRound();
      server.value['questions'] = [room.question('cat', type: 'short')];
      final pending = server.firstWrite = Completer<void>();
      addTearDown(() {
        if (!pending.isCompleted) pending.complete();
      });
      await room.openRound(tester, server);
      final field = find.byType(TextField).first;
      await tester.enterText(field, 'Katze');
      await settleDraft(tester);
      expect(server.writes.single['answer'], 'Katze');
      await tester.enterText(field, '');
      await settleDraft(tester);
      pending.complete();
      await settleDraft(tester);
      expect(server.writes.map((w) => w['answer']), ['Katze', '']);
      expect(server.writes.map((w) => w['revision']), [0, 1]);
      expect(server.answers, 0);
    },
  );

  testWidgets('A local recovery draft can be cleared before the first sync', (
    tester,
  ) async {
    final server = DraftRound();
    server.value['questions'] = [room.question('cat', type: 'short')];
    const storage = FlutterSecureStorage();
    await LearningDraftStore(storage).save('own-child', 'unit', {
      'source_signature': server.session['source_signature'],
      'question_id': 'cat',
      'answer': 'Katze',
      'input_method': 'typed',
    });
    final h = await room.openRound(tester, server, storage: storage);
    expect(find.text('Katze'), findsOneWidget);
    await tester.enterText(find.byType(TextField).first, '');
    await settleDraft(tester);
    expect(server.writes.single['answer'], '');
    expect(server.writes.single['revision'], 0);
    expect(
      (await h.state.learningDrafts.get('own-child', 'unit'))?['answer'],
      '',
    );
    expect(server.answers, 0);
  });

  testWidgets(
    'A saved first answer does not create a draft for the next question',
    (tester) async {
      final server = DraftRound();
      await room.openRound(tester, server);
      await room.tapText(tester, 'Katze');
      await settleDraft(tester);
      expect(server.writes.single['question_id'], 'cat');
      await room.tapText(tester, 'Antwort prüfen');
      await room.tapText(tester, 'Weiter');
      await settleDraft(tester);
      expect(find.text('Was bedeutet dog?'), findsOneWidget);
      expect(server.writes, hasLength(1));
      expect(server.answers, 1);
    },
  );
}
