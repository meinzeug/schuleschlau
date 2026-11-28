import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:schulpilot/api.dart';
import 'package:schulpilot/study_path_panel.dart';
import 'package:schulpilot/ui.dart';

http.Response _json(Object value) => http.Response(
  jsonEncode(value),
  200,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

void sessionReplacementTest() {
  testWidgets('a changed session cannot display a delayed study path', (
    tester,
  ) async {
    final delayed = Completer<http.Response>();
    final calls = <String>[];
    final state = _state(
      MockClient((request) async {
        calls.add('${request.method} ${request.url.path}');
        return delayed.future;
      }),
    );
    state.api.token = 'old-session';
    final router = await _open(tester, state);
    addTearDown(() async {
      await tester.pumpWidget(const SizedBox());
      router.dispose();
      state.dispose();
    });
    state.api.token = 'new-session';
    // Simulate the account-state notification after replacing a session.
    // ignore: invalid_use_of_protected_member, invalid_use_of_visible_for_testing_member
    state.notifyListeners();
    await tester.pump();
    delayed.complete(_json(_path()));
    await tester.pump();
    await tester.pump();
    expect(find.text('Brüche first'), findsNothing);
    expect(calls, ['GET /api/school-days/day/study-path']);
    expect(tester.takeException(), isNull);
  });
  testWidgets('study path opened during sign-in does not read or show data', (
    tester,
  ) async {
    final calls = <String>[];
    final state = _state(
      MockClient((request) async {
        calls.add('${request.method} ${request.url.path}');
        return _json(_path());
      }),
    );
    state.beginAuthentication();
    final router = await _open(tester, state);
    addTearDown(() async {
      await tester.pumpWidget(const SizedBox());
      router.dispose();
      state.dispose();
    });
    await tester.pumpAndSettle();
    expect(calls, isEmpty);
    expect(find.text('Brüche first'), findsNothing);
    expect(find.text('Anmeldung läuft …'), findsOneWidget);
    final reload = tester.widget<IconButton>(
      find.byWidgetPredicate(
        (widget) =>
            widget is IconButton && widget.tooltip == 'Lernweg aktualisieren',
      ),
    );
    expect(reload.onPressed, isNull);
    expect(tester.takeException(), isNull);
  });

  testWidgets('replacing state during sign-in does not read the new path', (
    tester,
  ) async {
    final oldCalls = <String>[];
    final newCalls = <String>[];
    final oldState = _state(
      MockClient((request) async {
        oldCalls.add(request.url.path);
        return _json(_path());
      }),
    );
    final newState = _state(
      MockClient((request) async {
        newCalls.add(request.url.path);
        return _json(_path());
      }),
    );
    Widget screen(AppState state) => MaterialApp(
      home: Scaffold(body: StudyPathPanel(state, 'child', 'day')),
    );
    await tester.pumpWidget(screen(oldState));
    await tester.pumpAndSettle();
    expect(oldCalls, hasLength(1));
    newState.beginAuthentication();
    await tester.pumpWidget(screen(newState));
    await tester.pumpAndSettle();
    expect(newCalls, isEmpty);
    expect(find.text('Brüche first'), findsNothing);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
    oldState.dispose();
    newState.dispose();
  });

  testWidgets('new sign-in intent discards a delayed study path', (
    tester,
  ) async {
    final delayed = Completer<http.Response>();
    final calls = <String>[];
    final state = _state(
      MockClient((request) async {
        calls.add('${request.method} ${request.url.path}');
        return delayed.future;
      }),
    );
    final router = await _open(tester, state);
    addTearDown(() async {
      await tester.pumpWidget(const SizedBox());
      router.dispose();
      state.dispose();
    });
    state.beginAuthentication();
    delayed.complete(_json(_path()));
    await tester.pump();
    await tester.pump();
    expect(find.text('Brüche first'), findsNothing);
    expect(calls, ['GET /api/school-days/day/study-path']);
    expect(tester.takeException(), isNull);
  });
  testWidgets('new sign-in intent blocks the captured preparation action', (
    tester,
  ) async {
    final calls = <String>[];
    final state = _state(
      MockClient((request) async {
        calls.add('${request.method} ${request.url.path}');
        return _json(_path());
      }),
    );
    final router = await _open(tester, state);
    addTearDown(() async {
      await tester.pumpWidget(const SizedBox());
      router.dispose();
      state.dispose();
    });
    await tester.pumpAndSettle();
    final action = tester.widget<FilledButton>(
      find.widgetWithText(FilledButton, 'Runde vorbereiten'),
    );
    state.beginAuthentication();
    action.onPressed!();
    await tester.pumpAndSettle();
    expect(calls, ['GET /api/school-days/day/study-path']);
    expect(find.text('Brüche first'), findsNothing);
    expect(tester.takeException(), isNull);
  });
  testWidgets(
    'changing the day during sign-in does not rebind the old account',
    (tester) async {
      final calls = <String>[];
      final state = _state(
        MockClient((request) async {
          calls.add('${request.method} ${request.url.path}');
          return _json(_path());
        }),
      );
      Widget screen(String day) => MaterialApp(
        home: Scaffold(body: StudyPathPanel(state, 'child', day)),
      );
      await tester.pumpWidget(screen('day'));
      await tester.pumpAndSettle();
      state.beginAuthentication();
      await tester.pumpWidget(screen('next-day'));
      await tester.pumpAndSettle();
      expect(calls, ['GET /api/school-days/day/study-path']);
      expect(find.text('Brüche first'), findsNothing);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
      state.dispose();
    },
  );
}

AppState _state(MockClient client, {String role = 'child'}) => AppState(
  api: Api(base: 'https://example.invalid/api', client: client),
)..user = {'id': role, 'role': role, 'child_id': 'child'};

Json _block(
  String id, {
  String status = 'planned',
  String phase = 'understand',
  String? unit,
  String? job,
}) => {
  'id': id,
  'title': 'Brüche $id',
  'phase': phase,
  'label': switch (phase) {
    'detective' => 'Fehlerdetektiv',
    'recall' => 'Erinnern',
    _ => 'Verstehen',
  },
  'question_count': 4,
  'status': status,
  'unit_id': unit,
  'job_id': job,
};

Json _path({bool available = true, List<Json>? blocks, bool stale = false}) {
  final items = available ? blocks ?? [_block('first')] : <Json>[];
  return {
    'available': available,
    'id': 'day',
    'day_id': 'day',
    'total_questions': items.length * 4,
    'completed_questions':
        items.where((b) => b['status'] == 'completed').length * 4,
    'ready_questions': items.where((b) => b['status'] == 'ready').length * 4,
    'blocks': items,
    'next_block_id': items
        .where((b) => b['status'] != 'completed')
        .firstOrNull?['id'],
    'can_continue': !stale && items.any((b) => b['status'] != 'completed'),
    'stale': stale,
    'block_reason': stale
        ? 'Die Heftseiten wurden geändert. Bitte die Lernreise neu planen. Deine Antworten bleiben erhalten.'
        : null,
  };
}

void _viewport(WidgetTester tester) {
  tester.view.physicalSize = const Size(320, 844);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Future<GoRouter> _open(
  WidgetTester tester,
  AppState state, {
  VoidCallback? onChanged,
}) async {
  final router = GoRouter(
    routes: [
      GoRoute(
        path: '/',
        builder: (_, _) => Scaffold(
          body: SingleChildScrollView(
            child: StudyPathPanel(state, 'child', 'day', onChanged: onChanged),
          ),
        ),
      ),
      GoRoute(
        path: '/unit/:id',
        builder: (_, state) =>
            Scaffold(body: Text('Einheit ${state.pathParameters['id']}')),
      ),
      GoRoute(
        path: '/learn/:childId',
        builder: (_, state) => Scaffold(
          body: Text(
            'Gespeicherte Runden für ${state.pathParameters['childId']}',
          ),
        ),
      ),
      GoRoute(
        path: '/other',
        builder: (_, _) => const Scaffold(body: Text('Andere Ansicht')),
      ),
      GoRoute(
        path: '/material/:id',
        builder: (_, state) =>
            Scaffold(body: Text('Seitenprüfung ${state.pathParameters['id']}')),
      ),
    ],
  );
  await tester.pumpWidget(
    MaterialApp.router(routerConfig: router, theme: appTheme()),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 350));
  await tester.pump();
  return router;
}

Future<void> _tap(WidgetTester tester, String label) async {
  final target = find.text(label);
  await tester.ensureVisible(target);
  await tester.pump(const Duration(milliseconds: 100));
  await tester.tap(target);
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 300));
}

Future<void> _dispose(WidgetTester tester, GoRouter router) async {
  await tester.pumpWidget(const SizedBox());
  router.dispose();
}

void _resume(WidgetTester tester) {
  if (tester.binding.lifecycleState == AppLifecycleState.paused) {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
  }
  if (tester.binding.lifecycleState == AppLifecycleState.hidden) {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
  }
  if (tester.binding.lifecycleState != AppLifecycleState.resumed) {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
  }
}

void _pause(WidgetTester tester) {
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
}

void main() {
  testWidgets('a stopped automatic preparation is visible without a retry', (
    tester,
  ) async {
    _viewport(tester);
    final requests = <String>[];
    final state = _state(
      MockClient((request) async {
        requests.add(request.method);
        return _json(
          _path()
            ..['automatic_rounds'] = {
              'status': 'blocked',
              'prepared': 0,
              'total': 1,
            },
        );
      }),
    );
    final router = await _open(tester, state);
    expect(
      find.text(
        'Eine Runde ist noch nicht bereit. Fertige Runden bleiben für dich da.',
      ),
      findsOneWidget,
    );
    expect(requests, ['GET']);
    await _dispose(tester, router);
    state.dispose();
  });

  testWidgets('Unclear photo is routed to parents rather than child review', (
    tester,
  ) async {
    _viewport(tester);
    final state = _state(
      MockClient((request) async {
        if (request.method == 'POST') {
          return http.Response(
            jsonEncode({
              'detail': 'Die ausgewählten Seiten enthalten nur ungeklärte Lesestellen, Schülerantworten oder Korrekturen. Bitte zuerst das Original fachlich prüfen; daraus wurden keine neuen Aufgaben erzeugt.',
            }),
            409,
            headers: {'content-type': 'application/json'},
          );
        }
        return _json(_path(available: false));
      }),
    );
    final router = await _open(tester, state);
    await _tap(tester, 'Lernweg planen');
    expect(
      find.text(
        'Dein Foto ist gespeichert. Deine Eltern können die Seite noch einmal ansehen.',
      ),
      findsOneWidget,
    );
    expect(
      find.textContaining('Bitte zuerst das Original fachlich prüfen'),
      findsNothing,
    );
    await _dispose(tester, router);
  });
  for (final deferred in [true, false]) {
    testWidgets('related round labels deferral=$deferred without starting it', (
      tester,
    ) async {
      _viewport(tester);
      final requests = <String>[];
      final round = <String, dynamic>{
        'id': 'u',
        'topic': 'Mein Thema',
        'round_kind': 'repair',
        if (deferred) 'round_deferred': true,
      };
      final data = _path()..['related_rounds'] = [round];
      final state = _state(
        MockClient((request) async {
          requests.add(request.method);
          return _json(data);
        }),
      );
      final router = await _open(tester, state);
      expect(
        find.text(
          deferred
              ? 'Zur Seite gelegt'
              : 'Gehört zu diesen Heftseiten. Bereits vorbereitet.',
        ),
        findsOneWidget,
      );
      expect(requests, ['GET']);
      await _tap(tester, 'Gespeicherte Runde öffnen');
      expect(find.text('Einheit u'), findsOneWidget);
      expect(requests, ['GET']);
      await _dispose(tester, router);
      state.dispose();
    });
  }

  testWidgets('a deferred round is not offered as next or reported complete', (
    tester,
  ) async {
    _viewport(tester);
    final requests = <String>[];
    final deferred = _block('first', status: 'ready', unit: 'u')
      ..['round_deferred'] = true;
    final data = _path(blocks: [deferred, _block('dependent')])
      ..['next_block_id'] = null;
    final state = _state(
      MockClient((request) async {
        requests.add(request.method);
        return _json(data);
      }),
    );
    final router = await _open(tester, state);
    expect(find.textContaining('Eine Runde liegt zur Seite'), findsOneWidget);
    expect(find.text('Weiterlernen'), findsNothing);
    expect(find.text('Runde vorbereiten'), findsNothing);
    expect(find.text('Deine Lernschritte sind bearbeitet.'), findsNothing);
    expect(requests, ['GET']);
    await _dispose(tester, router);
    state.dispose();
  });

  testWidgets(
    'legacy paths without a next id still offer their first open block',
    (tester) async {
      final data = _path()..remove('next_block_id');
      final state = _state(MockClient((_) async => _json(data)));
      final router = await _open(tester, state);
      expect(find.text('Brüche first'), findsOneWidget);
      expect(find.text('Runde vorbereiten'), findsOneWidget);
      await _dispose(tester, router);
      state.dispose();
    },
  );

  sessionReplacementTest();
  testWidgets('resuming while the first path read is pending revalidates it', (
    tester,
  ) async {
    _viewport(tester);
    final first = Completer<http.Response>();
    final methods = <String>[];
    var reads = 0;
    final state = _state(
      MockClient((request) async {
        methods.add(request.method);
        reads++;
        if (reads == 1) return first.future;
        return _json(_path(blocks: [_block('new')]));
      }),
    );
    final router = await _open(tester, state);
    addTearDown(() => _resume(tester));
    _pause(tester);
    await tester.pump();
    _resume(tester);
    await tester.pump();
    first.complete(_json(_path()));
    await tester.pump();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    expect(reads, 2);
    expect(methods, ['GET', 'GET']);
    expect(find.text('Brüche new'), findsOneWidget);
    expect(find.text('Brüche first'), findsNothing);
    expect(tester.takeException(), isNull);
    await _dispose(tester, router);
  });
  for (final status in [403, 404, 429]) {
    testWidgets('resumed path respects HTTP $status and does not retry', (
      tester,
    ) async {
      _viewport(tester);
      var reads = 0;
      final methods = <String>[];
      final state = _state(
        MockClient((request) async {
          methods.add(request.method);
          reads++;
          if (reads == 1) {
            return _json(_path(blocks: [_block('first')]));
          }
          return http.Response(
            jsonEncode({'detail': 'Nicht verfügbar'}),
            status,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }),
      );
      final router = await _open(tester, state);
      addTearDown(() => _resume(tester));
      expect(find.text('Brüche first'), findsOneWidget);
      _pause(tester);
      await tester.pump();
      _resume(tester);
      await tester.pump();
      await tester.pump();
      await tester.pump(const Duration(seconds: 6));
      expect(reads, 2);
      expect(methods, ['GET', 'GET']);
      if (status != 429) {
        expect(find.text('Brüche first'), findsNothing);
      }
      _pause(tester);
      await tester.pump();
      _resume(tester);
      await tester.pump();
      expect(reads, 2);
      expect(tester.takeException(), isNull);
      await _dispose(tester, router);
    });
  }
  testWidgets('resumed path read never follows an old session', (tester) async {
    _viewport(tester);
    final first = Completer<http.Response>();
    final methods = <String>[];
    final state = _state(
      MockClient((request) async {
        methods.add(request.method);
        return first.future;
      }),
    )..api.token = 'session-a';
    final router = await _open(tester, state);
    addTearDown(() => _resume(tester));
    _pause(tester);
    await tester.pump();
    _resume(tester);
    await tester.pump();
    state.api.token = 'session-b';
    state.refreshState();
    await tester.pump();
    first.complete(_json(_path()));
    await tester.pump();
    await tester.pump();
    expect(methods, ['GET']);
    expect(find.text('Brüche first'), findsNothing);
    expect(tester.takeException(), isNull);
    await _dispose(tester, router);
  });
  testWidgets('A completed prior check offers the actual topic explicitly', (
    tester,
  ) async {
    _viewport(tester);
    final requests = <String>[];
    final before = _path(
      blocks: [_block('first', status: 'completed', unit: 'u')],
    )..['application_missing'] = true;
    final after = _path(
      blocks: [
        _block('first', status: 'completed', unit: 'u'),
        _block('apply', phase: 'apply'),
      ],
    );
    final state = _state(
      MockClient((request) async {
        requests.add(request.method);
        return _json(request.method == 'POST' ? after : before);
      }),
    );
    final router = await _open(tester, state);
    expect(find.text('Deine Lernschritte sind bearbeitet.'), findsNothing);
    expect(find.text('Mit dem Thema weiter'), findsOneWidget);
    expect(requests.where((method) => method == 'POST'), isEmpty);
    await _tap(tester, 'Mit dem Thema weiter');
    expect(requests.where((method) => method == 'POST'), hasLength(1));
    expect(find.text('Mit dem Thema weiter'), findsNothing);
    await _dispose(tester, router);
  });

  for (final available in [false, true]) {
    testWidgets(
      'Pending source review replaces impossible planning: $available',
      (tester) async {
        _viewport(tester);
        const material = '11111111111111111111111111111111';
        var posts = 0;
        final data = _path(
          available: available,
          stale: true,
          blocks: [_block('first')..['error'] = 'KI-Anbieter meldet HTTP 400.'],
        );
        data.addAll({
          'pending_review_count': 6,
          'next_review_material_id': material,
        });
        final state = _state(
          MockClient((request) async {
            if (request.method == 'POST') posts++;
            return _json(data);
          }),
        );
        final router = await _open(tester, state);
        expect(find.text('Fotos warten auf Prüfung'), findsOneWidget);
        expect(
          find.text('Deine Eltern können offene Stellen prüfen.'),
          findsOneWidget,
        );
        expect(find.text('Lernweg neu planen'), findsNothing);
        expect(find.text('Lernweg planen'), findsNothing);
        expect(
          find.text(
            'Diese Etappe konnte gerade nicht vorbereitet werden. Deine gespeicherten Runden bleiben erhalten.',
          ),
          findsNothing,
        );
        expect(find.text('Gespeicherte Runden ansehen'), findsOneWidget);
        await tester.pump(const Duration(seconds: 12));
        expect(posts, 0);
        expect(find.text('Seiten prüfen'), findsNothing);
        expect(posts, 0);
        expect(tester.takeException(), isNull);
        await _dispose(tester, router);
      },
    );
  }
  for (final permission in ['owner', 'view']) {
    testWidgets(
      'Parents with $permission access see the correct source-review action',
      (tester) async {
        _viewport(tester);
        const material = '11111111111111111111111111111111';
        final data = _path(available: false)
          ..addAll({
            'pending_review_count': 1,
            'next_review_material_id': material,
          });
        final methods = <String>[];
        final state = _state(
          MockClient((request) async {
            methods.add(request.method);
            return _json(data);
          }),
          role: 'parent',
        );
        state.familyId = 'family';
        state.user = {
          ...state.user!,
          'families': [
            {'id': 'family', 'permission': permission},
          ],
        };
        final router = await _open(tester, state);
        expect(find.text('Eine Heftseite noch prüfen'), findsOneWidget);
        if (permission == 'owner') {
          await _tap(tester, 'Seiten prüfen');
          expect(find.text('Seitenprüfung $material'), findsOneWidget);
        } else {
          expect(find.text('Seiten prüfen'), findsNothing);
        }
        expect(methods.every((method) => method == 'GET'), isTrue);
        expect(tester.takeException(), isNull);
        await _dispose(tester, router);
      },
    );
  }
  const technicalFailures = <(String, String)>[
    (
      'HTTP',
      'KI-Anbieter meldet HTTP 400. Schlüssel, Modell, Freigabe oder Kontingent prüfen.',
    ),
    (
      'length',
      'Die KI hat die begrenzte Ausgabelänge erreicht. Die unvollständige Antwort wurde verworfen; kein automatischer Wiederholungsversuch.',
    ),
    (
      'invalid output',
      'Die KI-Ausgabe erfüllt die Aufgabenprüfung nicht. Es wurden keine Ersatzaufgaben erstellt. Prüfstellen: units.0.questions.0',
    ),
  ];
  for (final invalidId in [null, '', '  ', ' job ', 42]) {
    testWidgets(
      'Unvollständige Auftragsantwort $invalidId verwirrt Kinder nicht',
      (tester) async {
        _viewport(tester);
        final requests = <http.Request>[];
        final state = _state(
          MockClient((request) async {
            requests.add(request);
            if (request.method == 'POST') return _json({'id': invalidId});
            expect(request.url.path, '/api/school-days/day/study-path');
            return _json(_path());
          }),
        );
        final router = await _open(tester, state);
        await _tap(tester, 'Runde vorbereiten');
        expect(
          find.text(
            'Das hat gerade nicht geklappt. Versuch es später noch einmal.',
          ),
          findsOneWidget,
        );
        expect(find.textContaining('Prüfe kurz deinen Lernweg'), findsNothing);
        expect(
          requests.where((request) => request.method == 'POST'),
          hasLength(1),
        );
        await tester.pump(const Duration(seconds: 5));
        expect(
          requests.where((request) => request.method == 'POST'),
          hasLength(1),
        );
        expect(
          requests.where(
            (request) => request.url.path.startsWith('/api/jobs/'),
          ),
          isEmpty,
        );
        expect(tester.takeException(), isNull);
        await _dispose(tester, router);
        state.dispose();
      },
    );
  }
  testWidgets(
    'Planning and preparing are explicit; a completed job opens its real unit',
    (tester) async {
      _viewport(tester);
      var current = _path(available: false);
      final posts = <http.Request>[];
      var jobReads = 0;
      final state = _state(
        MockClient((request) async {
          if (request.method == 'POST') {
            posts.add(request);
            expect(request.headers['Idempotency-Key'], isNotEmpty);
            if (request.url.path.endsWith('/study-path')) {
              current = _path(
                blocks: [
                  _block('first'),
                  _block('second', phase: 'detective'),
                  _block('third', phase: 'recall'),
                ],
              );
              return _json(current);
            }
            expect(request.url.path, '/api/school-days/day/blocks/first');
            current = _path(
              blocks: [
                _block('first', status: 'generating', job: 'job'),
                _block('second', phase: 'detective'),
                _block('third', phase: 'recall'),
              ],
            );
            return _json({'id': 'job', 'status': 'queued'});
          }
          if (request.url.path == '/api/jobs/job') {
            jobReads++;
            current = _path(
              blocks: [
                _block('first', status: 'ready', unit: 'unit', job: 'job'),
                _block('second', phase: 'detective'),
                _block('third', phase: 'recall'),
              ],
            );
            return _json({
              'id': 'job',
              'status': 'completed',
              'result': {'unit_id': 'unit'},
            });
          }
          expect(request.url.path, '/api/school-days/day/study-path');
          return _json(current);
        }),
      );
      final router = await _open(tester, state);
      expect(posts, isEmpty);
      expect(find.text('Lernweg planen'), findsOneWidget);
      await _tap(tester, 'Lernweg planen');
      expect(posts.length, 1);
      expect(find.text('0 von 12 Aufgaben bearbeitet'), findsOneWidget);
      expect(
        find.text('0 bereit · verteilt auf mehrere Lerntage'),
        findsNothing,
      );
      await _tap(tester, 'Alle Lernschritte');
      expect(find.text('Geplant'), findsNWidgets(3));
      expect(find.text('Brüche second'), findsOneWidget);
      await _tap(tester, 'Runde vorbereiten');
      expect(posts.length, 2);
      expect(
        find.text('Deine nächste Runde wird vorbereitet.'),
        findsOneWidget,
      );
      await tester.pump(const Duration(seconds: 2));
      expect(jobReads, 0);
      await tester.pump(const Duration(seconds: 1));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(jobReads, 1);
      expect(find.text('Einheit unit'), findsOneWidget);
      expect(
        GoRouterState.of(tester.element(find.text('Einheit unit'))).uri.path,
        '/unit/unit',
      );
      expect(posts.length, 2);
      expect(tester.takeException(), isNull);
      await _dispose(tester, router);
    },
  );

  testWidgets('A planned child step is short and does not generate tasks', (
    tester,
  ) async {
    _viewport(tester);
    final methods = <String>[];
    final state = _state(
      MockClient((request) async {
        methods.add(request.method);
        return _json(_path(blocks: [_block('first'), _block('later')]));
      }),
    );
    final router = await _open(tester, state);
    await _tap(tester, 'Alle Lernschritte');
    final step = find.widgetWithText(TextButton, 'Brüche later');
    await tester.ensureVisible(step);
    await tester.tap(step);
    await tester.pumpAndSettle();
    expect(
      find.text('Diesen Schritt kannst du später bearbeiten.'),
      findsOneWidget,
    );
    expect(find.textContaining('Lernschritt:'), findsNothing);
    expect(find.textContaining('Stand:'), findsNothing);
    expect(find.textContaining('geplante Aufgaben'), findsNothing);
    expect(methods.every((method) => method == 'GET'), isTrue);
    await _tap(tester, 'Zurück zum Lernweg');
    expect(tester.takeException(), isNull);
    await _dispose(tester, router);
  });

  testWidgets('A deferred child step remains clearly identified', (
    tester,
  ) async {
    _viewport(tester);
    final state = _state(
      MockClient(
        (_) async =>
            _json(_path(blocks: [_block('later')..['round_deferred'] = true])),
      ),
    );
    final router = await _open(tester, state);
    await _tap(tester, 'Alle Lernschritte');
    final step = find.widgetWithText(TextButton, 'Brüche later');
    await tester.ensureVisible(step);
    await tester.tap(step);
    await tester.pumpAndSettle();
    expect(find.text('Dieser Schritt ist zur Seite gelegt.'), findsOneWidget);
    expect(
      find.text('Diesen Schritt kannst du später bearbeiten.'),
      findsNothing,
    );
    expect(tester.takeException(), isNull);
    await _dispose(tester, router);
  });

  testWidgets(
    'Parents see truthful planned, ready and completed stages without generation controls',
    (tester) async {
      _viewport(tester);
      final methods = <String>[];
      final state = _state(
        MockClient((request) async {
          methods.add(request.method);
          return _json(
            _path(
              blocks: [
                _block('first', status: 'completed', unit: 'finished'),
                _block('second', status: 'ready', unit: 'ready'),
                _block('third', phase: 'recall'),
              ],
            ),
          );
        }),
        role: 'parent',
      );
      final router = await _open(tester, state);
      expect(find.text('4 von 12 Aufgaben bearbeitet'), findsOneWidget);
      expect(find.text('4 Aufgaben bereit'), findsOneWidget);
      expect(find.text('Lernweg planen'), findsNothing);
      expect(find.text('Runde vorbereiten'), findsNothing);
      expect(find.text('Weiterlernen'), findsNothing);
      await _tap(tester, 'Alle Etappen');
      expect(find.textContaining('4 Aufgaben · Bearbeitet'), findsOneWidget);
      expect(find.textContaining('4 Aufgaben · Bereit'), findsOneWidget);
      expect(find.textContaining('4 Aufgaben · Geplant'), findsOneWidget);
      final stage = find.widgetWithText(TextButton, 'Brüche second');
      await tester.ensureVisible(stage);
      await tester.tap(stage);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(find.text('Einheit ready'), findsOneWidget);
      expect(methods, ['GET']);
      expect(tester.takeException(), isNull);
      await _dispose(tester, router);
    },
  );

  testWidgets(
    'A previously queued stage is read to completion without resubmitting or unexpected navigation',
    (tester) async {
      _viewport(tester);
      var current = _path(
        blocks: [_block('first', status: 'generating', job: 'job')],
      );
      final methods = <String>[];
      var reads = 0;
      final state = _state(
        MockClient((request) async {
          methods.add(request.method);
          reads++;
          if (request.url.path == '/api/jobs/job') {
            current = _path(
              blocks: [_block('first', status: 'ready', unit: 'saved')],
            );
            return _json({
              'id': 'job',
              'status': 'completed',
              'result': {'unit_id': 'saved'},
            });
          }
          return _json(current);
        }),
      );
      final router = await _open(tester, state);
      expect(reads, 1);
      await tester.pump(const Duration(seconds: 3));
      await tester.pump();
      expect(reads, 3);
      expect(router.routeInformationProvider.value.uri.path, '/');
      expect(find.text('Weiterlernen'), findsOneWidget);
      expect(
        find.text('4 bereit · verteilt auf mehrere Lerntage'),
        findsNothing,
      );
      await tester.pump(const Duration(seconds: 9));
      expect(reads, 3);
      expect(methods.every((method) => method == 'GET'), isTrue);
      expect(tester.takeException(), isNull);
      await _dispose(tester, router);
    },
  );

  testWidgets(
    'Background, a covering route and disposal stop pending-job polling',
    (tester) async {
      _viewport(tester);
      var reads = 0;
      final state = _state(
        MockClient((request) async {
          expectSync(request.method, 'GET');
          reads++;
          return _json(
            _path(
              blocks: [_block('first', status: 'generating', job: 'job')],
            ),
          );
        }),
      );
      addTearDown(() => _resume(tester));
      final router = await _open(tester, state);
      expect(reads, 1);
      _pause(tester);
      await tester.pump(const Duration(seconds: 9));
      expect(reads, 1);
      _resume(tester);
      await tester.pump();
      await tester.pump();
      await tester.pump();
      expect(reads, 2);
      router.push('/other');
      await tester.pump();
      await tester.pump(const Duration(seconds: 9));
      expect(reads, 2);
      await _dispose(tester, router);
      await tester.pump(const Duration(seconds: 9));
      expect(reads, 2);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'Transport retries keep their key; a confirmed failed job gets one fresh manual retry key',
    (tester) async {
      _viewport(tester);
      var current = _path();
      final posts = <http.Request>[];
      final state = _state(
        MockClient((request) async {
          if (request.method == 'POST') {
            posts.add(request);
            if (posts.length == 1) {
              throw http.ClientException('Artificial interrupted response');
            }
            current = _path(
              blocks: [_block('first', status: 'generating', job: 'job')],
            );
            return _json({'id': 'job', 'status': 'queued'});
          }
          if (request.url.path == '/api/jobs/job') {
            current = _path(blocks: [_block('first', job: 'job')]);
            return _json({
              'id': 'job',
              'status': 'failed',
              'error': 'Die künstliche Vorbereitung ist fehlgeschlagen.',
            });
          }
          return _json(current);
        }),
      );
      final router = await _open(tester, state);
      await _tap(tester, 'Runde vorbereiten');
      expect(posts.length, 1);
      await tester.pump(const Duration(seconds: 9));
      expect(posts.length, 1);
      await _tap(tester, 'Erneut vorbereiten');
      expect(posts.length, 2);
      expect(posts[1].body, posts[0].body);
      expect(
        posts[1].headers['Idempotency-Key'],
        posts[0].headers['Idempotency-Key'],
      );
      await tester.pump(const Duration(seconds: 3));
      await tester.pump();
      expect(find.text('Erneut vorbereiten'), findsOneWidget);
      await _tap(tester, 'Erneut vorbereiten');
      expect(posts.length, 3);
      expect(
        posts[2].headers['Idempotency-Key'],
        isNot(posts[1].headers['Idempotency-Key']),
      );
      expect(tester.takeException(), isNull);
      await _dispose(tester, router);
    },
  );

  testWidgets(
    'Changed sources offer explicit replanning without silently replacing progress',
    (tester) async {
      _viewport(tester);
      var posts = 0;
      var changed = 0;
      final state = _state(
        MockClient((request) async {
          if (request.method == 'POST') {
            posts++;
            expect(request.url.path, '/api/school-days/day/study-path');
            return _json(
              _path(
                blocks: [
                  _block('first', status: 'completed', unit: 'saved'),
                  _block('new'),
                ],
              ),
            );
          }
          return _json(
            _path(
              stale: true,
              blocks: [
                _block('first', status: 'completed', unit: 'saved'),
                _block('old'),
              ],
            ),
          );
        }),
      );
      final router = await _open(tester, state, onChanged: () => changed++);
      expect(posts, 0);
      expect(find.text('Lernweg neu planen'), findsOneWidget);
      expect(find.text('Runde vorbereiten'), findsNothing);
      expect(find.text('4 von 8 Aufgaben bearbeitet'), findsOneWidget);
      await _tap(tester, 'Lernweg neu planen');
      expect(posts, 1);
      expect(changed, 1);
      expect(find.text('Lernweg neu planen'), findsNothing);
      expect(find.text('4 von 8 Aufgaben bearbeitet'), findsOneWidget);
      expect(find.text('Runde vorbereiten'), findsOneWidget);
      await _tap(tester, 'Alle Lernschritte');
      expect(find.text('Brüche new'), findsNWidgets(2));
      expect(find.text('Brüche old'), findsNothing);
      expect(find.text('Bearbeitet'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await _dispose(tester, router);
    },
  );

  for (final failure in technicalFailures) {
    testWidgets(
      'Persisted ${failure.$1} error is child-friendly and saved rounds remain reachable',
      (tester) async {
        _viewport(tester);
        final technical = failure.$2;
        const friendly =
            'Diese Etappe konnte gerade nicht vorbereitet werden. Deine gespeicherten Runden bleiben erhalten.';
        final requests = <http.Request>[];
        final current = _path(
          blocks: [
            _block('finished', status: 'completed', unit: 'finished'),
            _block('saved', status: 'ready', unit: 'saved'),
            _block('failed', job: 'failed-job')..['error'] = technical,
          ],
        )..['next_block_id'] = 'failed';
        final state = _state(
          MockClient((r) async {
            requests.add(r);
            return _json(current);
          }),
        );
        final router = await _open(tester, state);
        expect(find.text(friendly), findsOneWidget);
        expect(find.text(technical), findsNothing);
        expect(find.text('4 von 12 Aufgaben bearbeitet'), findsOneWidget);
        expect(
          find.text('4 bereit · verteilt auf mehrere Lerntage'),
          findsNothing,
        );
        await _tap(tester, 'Alle Lernschritte');
        final details = find.widgetWithText(TextButton, 'Brüche failed');
        await tester.ensureVisible(details);
        await tester.tap(details);
        await tester.pumpAndSettle();
        expect(find.byType(AlertDialog), findsOneWidget);
        expect(find.text(friendly), findsNWidgets(2));
        expect(find.text(technical), findsNothing);
        await _tap(tester, 'Zurück zum Lernweg');
        await tester.pump(const Duration(seconds: 9));
        expect(requests.every((r) => r.method == 'GET'), isTrue);
        await _tap(tester, 'Gespeicherte Runden ansehen');
        expect(find.text('Gespeicherte Runden für child'), findsOneWidget);
        expect(
          GoRouterState.of(
            tester.element(find.text('Gespeicherte Runden für child')),
          ).uri.path,
          '/learn/child',
        );
        expect(find.text('Gespeicherte Runden für child'), findsOneWidget);
        expect(requests.every((r) => r.method == 'GET'), isTrue);
        expect(tester.takeException(), isNull);
        await _dispose(tester, router);
      },
    );
  }

  for (final failure in technicalFailures) {
    testWidgets(
      'Polled ${failure.$1} failure offers saved work and retries only after a conscious click',
      (tester) async {
        _viewport(tester);
        final technical = failure.$2;
        final posts = <http.Request>[];
        var current = _path(
          blocks: [
            _block('saved', status: 'ready', unit: 'saved'),
            _block('failed', status: 'generating', job: 'job'),
          ],
        )..['next_block_id'] = 'failed';
        final state = _state(
          MockClient((r) async {
            if (r.method == 'POST') {
              posts.add(r);
              expect(r.url.path, '/api/school-days/day/blocks/failed');
              current = _path(
                blocks: [
                  _block('failed', status: 'generating', job: 'new-job'),
                ],
              );
              return _json({'id': 'new-job', 'status': 'queued'});
            }
            if (r.url.path == '/api/jobs/job') {
              current = _path(
                blocks: [
                  _block('saved', status: 'ready', unit: 'saved'),
                  _block('failed', job: 'job')..['error'] = technical,
                ],
              )..['next_block_id'] = 'failed';
              return _json({
                'id': 'job',
                'status': 'failed',
                'error': technical,
              });
            }
            return _json(current);
          }),
        );
        final router = await _open(tester, state);
        await tester.pump(const Duration(seconds: 3));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 400));
        expect(find.text(technical), findsNothing);
        expect(
          find.text(
            'Diese Etappe konnte gerade nicht vorbereitet werden. Deine gespeicherten Runden bleiben erhalten.',
          ),
          findsOneWidget,
        );
        expect(find.text('Gespeicherte Runden ansehen'), findsOneWidget);
        expect(find.text('Erneut vorbereiten'), findsOneWidget);
        await tester.pump(const Duration(seconds: 9));
        expect(posts, isEmpty);
        await _tap(tester, 'Stand prüfen');
        expect(posts, isEmpty);
        await _tap(tester, 'Erneut vorbereiten');
        expect(posts, hasLength(1));
        expect(posts.single.headers['Idempotency-Key'], isNotEmpty);
        expect(
          find.text('Deine nächste Runde wird vorbereitet.'),
          findsOneWidget,
        );
        expect(tester.takeException(), isNull);
        await _dispose(tester, router);
      },
    );
  }

  for (final failure in technicalFailures) {
    testWidgets(
      'Immediate ${failure.$1} API failure keeps the saved-round exit and never automatically posts again',
      (tester) async {
        _viewport(tester);
        final methods = <String>[];
        final state = _state(
          MockClient((r) async {
            methods.add(r.method);
            if (r.method == 'POST') {
              return http.Response(
                jsonEncode({'detail': failure.$2}),
                400,
                headers: {'content-type': 'application/json'},
              );
            }
            return _json(_path());
          }),
        );
        final router = await _open(tester, state);
        await _tap(tester, 'Runde vorbereiten');
        expect(find.text(failure.$2), findsNothing);
        expect(
          find.text(
            'Diese Etappe konnte gerade nicht vorbereitet werden. Deine gespeicherten Runden bleiben erhalten.',
          ),
          findsOneWidget,
        );
        expect(find.textContaining('invalid_schema'), findsNothing);
        expect(find.text('Gespeicherte Runden ansehen'), findsOneWidget);
        await tester.pump(const Duration(seconds: 9));
        expect(methods.where((m) => m == 'POST'), hasLength(1));
        await _tap(tester, 'Stand prüfen');
        expect(methods.where((m) => m == 'POST'), hasLength(1));
        await _tap(tester, 'Gespeicherte Runden ansehen');
        expect(find.text('Gespeicherte Runden für child'), findsOneWidget);
        expect(
          GoRouterState.of(
            tester.element(find.text('Gespeicherte Runden für child')),
          ).uri.path,
          '/learn/child',
        );
        expect(methods.where((m) => m == 'POST'), hasLength(1));
        expect(tester.takeException(), isNull);
        await _dispose(tester, router);
      },
    );
  }
  testWidgets(
    'Read API invalid-output failure remains neutral and opens saved work without another preparation',
    (tester) async {
      _viewport(tester);
      final requests = <http.Request>[];
      final state = _state(
        MockClient((r) async {
          requests.add(r);
          return http.Response(
            jsonEncode({'detail': 'invalid_output'}),
            503,
            headers: {'content-type': 'application/json'},
          );
        }),
      );
      final router = await _open(tester, state);
      expect(find.text('invalid_output'), findsNothing);
      expect(
        find.text(
          'Diese Etappe konnte gerade nicht vorbereitet werden. Deine gespeicherten Runden bleiben erhalten.',
        ),
        findsOneWidget,
      );
      await tester.pump(const Duration(seconds: 9));
      expect(requests, hasLength(1));
      expect(requests.single.method, 'GET');
      await _tap(tester, 'Gespeicherte Runden ansehen');
      expect(find.text('Gespeicherte Runden für child'), findsOneWidget);
      expect(requests, hasLength(1));
      expect(tester.takeException(), isNull);
      await _dispose(tester, router);
    },
  );

  testWidgets(
    'Parent technical details stay unchanged and never start a preparation',
    (tester) async {
      _viewport(tester);
      final technical = technicalFailures[1].$2;
      final requests = <http.Request>[];
      final state = _state(
        MockClient((r) async {
          requests.add(r);
          return _json(
            _path(blocks: [_block('failed')..['error'] = technical]),
          );
        }),
        role: 'parent',
      );
      final router = await _open(tester, state);
      expect(find.text(technical), findsOneWidget);
      expect(
        find.text(
          'Diese Etappe konnte gerade nicht vorbereitet werden. Deine gespeicherten Runden bleiben erhalten.',
        ),
        findsNothing,
      );
      expect(find.text('Runde vorbereiten'), findsNothing);
      await tester.pump(const Duration(seconds: 9));
      expect(requests.every((r) => r.method == 'GET'), isTrue);
      expect(tester.takeException(), isNull);
      await _dispose(tester, router);
    },
  );

  testWidgets(
    '125 a bound new job hides only the old stage error until a fresh failure',
    (tester) async {
      _viewport(tester);
      const technical = 'Die KI hat die begrenzte Ausgabelänge erreicht.';
      const limit = 'Dein persönlicher Kostenrahmen bleibt erhalten.';
      var current = _path(blocks: [_block('first')..['error'] = technical]);
      var posts = 0;
      final state = _state(
        MockClient((request) async {
          if (request.method == 'POST') {
            posts++;
            current = _path(
              blocks: [
                _block('first', status: 'generating', job: 'new-job')
                  ..['error'] = technical,
              ],
            )..['block_reason'] = limit;
            return _json({'id': 'new-job', 'status': 'queued'});
          }
          if (request.url.path == '/api/jobs/new-job') {
            current = _path(
              blocks: [_block('first', job: 'new-job')..['error'] = technical],
            );
            return _json({
              'id': 'new-job',
              'status': 'failed',
              'error': technical,
            });
          }
          return _json(current);
        }),
      );
      final router = await _open(tester, state);
      expect(
        find.textContaining(
          'Diese Etappe konnte gerade nicht vorbereitet werden.',
        ),
        findsOneWidget,
      );
      await _tap(tester, 'Runde vorbereiten');
      expect(
        find.text('Deine nächste Runde wird vorbereitet.'),
        findsOneWidget,
      );
      expect(
        find.textContaining(
          'Diese Etappe konnte gerade nicht vorbereitet werden.',
        ),
        findsNothing,
      );
      expect(find.text(limit), findsOneWidget);
      await tester.pump(const Duration(seconds: 3));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(find.text('Deine nächste Runde wird vorbereitet.'), findsNothing);
      expect(
        find.textContaining(
          'Diese Etappe konnte gerade nicht vorbereitet werden.',
        ),
        findsOneWidget,
      );
      expect(posts, 1);
      await _dispose(tester, router);
    },
  );

  for (final capMessage in [
    'Die Vorbereitung hat mehrfach nicht geklappt. Bitte deine Eltern um Hilfe bitten.',
    'Die Vorbereitung dieser Etappe muss technisch geprüft werden. Weitere Versuche sind vorerst gesperrt. Deine gespeicherten Runden bleiben verfügbar.',
  ]) {
    testWidgets(
      '125 exact technical retry cap $capMessage leads to saved rounds without another retry or parental blame',
      (tester) async {
        _viewport(tester);
        var posts = 0;
        final state = _state(
          MockClient((request) async {
            if (request.method == 'POST') {
              posts++;
              return http.Response(
                jsonEncode({'detail': capMessage}),
                409,
                headers: {'content-type': 'application/json'},
              );
            }
            return _json(_path());
          }),
        );
        final router = await _open(tester, state);
        await _tap(tester, 'Runde vorbereiten');
        expect(
          find.text(
            'Diese Etappe braucht eine technische Prüfung. Deine gespeicherten Runden kannst du weiter nutzen.',
          ),
          findsOneWidget,
        );
        expect(find.textContaining('Eltern um Hilfe'), findsNothing);
        expect(find.text('Erneut vorbereiten'), findsNothing);
        expect(find.text('Runde vorbereiten'), findsNothing);
        expect(
          find.text('Deine nächste Runde wird vorbereitet.'),
          findsNothing,
        );
        await _tap(tester, 'Stand prüfen');
        expect(find.text('Runde vorbereiten'), findsNothing);
        expect(posts, 1);
        await _tap(tester, 'Gespeicherte Runden ansehen');
        expect(
          GoRouterState.of(
            tester.element(find.text('Gespeicherte Runden für child')),
          ).uri.path,
          '/learn/child',
        );
        expect(posts, 1);
        await _dispose(tester, router);
      },
    );
  }
  testWidgets(
    '125 a fresh bound saved unit remains openable after a prior retry cap',
    (tester) async {
      var posts = 0;
      var current = _path();
      final state = _state(
        MockClient((request) async {
          if (request.method == 'POST') {
            posts++;
            return http.Response(
              jsonEncode({
                'detail': 'Die Vorbereitung hat mehrfach nicht geklappt. Bitte deine Eltern um Hilfe bitten.',
              }),
              409,
              headers: {'content-type': 'application/json'},
            );
          }
          if (request.url.path == '/api/jobs/new-allowed-job') {
            current = _path(
              blocks: [
                _block(
                  'first',
                  status: 'ready',
                  unit: 'existing',
                  job: 'new-allowed-job',
                ),
              ],
            );
            return _json({
              'id': 'new-allowed-job',
              'status': 'completed',
              'result': {'unit_id': 'existing'},
            });
          }
          return _json(current);
        }),
      );
      final router = await _open(tester, state);
      await _tap(tester, 'Runde vorbereiten');
      current = _path(
        blocks: [_block('first', status: 'generating', job: 'new-allowed-job')],
      );
      await _tap(tester, 'Stand prüfen');
      expect(
        find.text('Deine nächste Runde wird vorbereitet.'),
        findsOneWidget,
      );
      expect(
        find.textContaining('Diese Etappe braucht eine technische Prüfung.'),
        findsNothing,
      );
      await tester.pump(const Duration(seconds: 3));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(find.text('Weiterlernen'), findsOneWidget);
      await _tap(tester, 'Weiterlernen');
      expect(
        GoRouterState.of(tester.element(find.text('Einheit existing')))
            .uri
            .path,
        '/unit/existing',
      );
      expect(posts, 1);
      await _dispose(tester, router);
    },
  );

  testWidgets(
    '125 reload-persistent technical review status opens saved rounds without a wasted retry',
    (tester) async {
      final methods = <String>[];
      final state = _state(
        MockClient((request) async {
          methods.add(request.method);
          return _json(
            _path()
              ..['technical_review_required'] = true
              ..['can_continue'] = false
              ..['block_reason'] = 'Die Vorbereitung dieser Etappe muss technisch geprüft werden. Weitere Versuche sind vorerst gesperrt. Deine gespeicherten Runden bleiben verfügbar.',
          );
        }),
      );
      final router = await _open(tester, state);
      expect(find.text('Runde vorbereiten'), findsNothing);
      expect(find.text('Erneut vorbereiten'), findsNothing);
      expect(find.text('Gespeicherte Runden ansehen'), findsOneWidget);
      expect(find.textContaining('Eltern um Hilfe'), findsNothing);
      expect(methods.every((method) => method == 'GET'), isTrue);
      await _tap(tester, 'Gespeicherte Runden ansehen');
      expect(find.text('Gespeicherte Runden für child'), findsOneWidget);
      expect(methods.every((method) => method == 'GET'), isTrue);
      await _dispose(tester, router);
    },
  );

  testWidgets(
    '125 parent pending view retains its full technical detail and existing quantities',
    (tester) async {
      const technical = 'Die KI hat die begrenzte Ausgabelänge erreicht.';
      final requests = <String>[];
      final state = _state(
        MockClient((request) async {
          requests.add(request.method);
          return _json(
            _path(
              blocks: [
                _block('first', status: 'generating', job: 'job')
                  ..['error'] = technical,
              ],
            ),
          );
        }),
        role: 'parent',
      );
      final router = await _open(tester, state);
      expect(find.text(technical), findsOneWidget);
      expect(find.textContaining('Insgesamt geplant:'), findsOneWidget);
      expect(requests.every((method) => method == 'GET'), isTrue);
      await _dispose(tester, router);
    },
  );
}
