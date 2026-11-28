import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:schulpilot/admin_media_topics.dart';
import 'package:schulpilot/api.dart';
import 'package:schulpilot/ui.dart';

const media = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
const topic = 'de-st.sek.math.brueche';
const digest =
    'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
final path = '/api/admin/media-explorer/$media/topics';

http.Response reply(Object body, [int status = 200]) => http.Response(
  jsonEncode(body),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

class Fixture {
  final calls = <http.Request>[];
  int? revision;
  int min = 5, max = 6;
  bool active = true,
      conflict = false,
      uncertain = false,
      badSource = false,
      wrongRegion = false;
  bool missingPreviewSource = false;
  bool staleSource = false;
  bool malformedRevision = false;
  Completer<http.Response>? latePreview, lateWrite;
  bool parentCurrent = true;
  late final state =
      AppState(
          api: Api(
            base: 'https://example.invalid/api',
            client: MockClient(handle),
          ),
        )
        ..user = {
          'id': '11111111111111111111111111111111',
          'role': 'admin',
          'display_name': 'Test',
        }
        ..api.token = 'synthetic-session';
  late GoRouter router;

  Json get assignment => {
    'topic_id': topic,
    'topic_digest': staleSource ? 'b' * 64 : digest,
    'level_kind': 'klasse',
    'min_level': min,
    'max_level': max,
    'active': active,
    'revision': malformedRevision ? 'invalid' : revision,
    'topic_title': badSource ? null : 'Brüche',
    'source_matches': !badSource && !staleSource,
    'state_code': 'DE-ST',
    'school_form_id': 'de-st.sekundarschule',
  };
  Json get topicPreview => {
    'resource_revision': 1,
    'topic_id': topic,
    'topic_digest': digest,
    'title': 'Brüche',
    'subject_id': 'b' * 32,
    'state_code': 'DE-ST',
    'school_form_id': 'de-st.sekundarschule',
    'grades': [5, 6],
    'source': missingPreviewSource
        ? null
        : {
            'title': 'Künstlicher öffentlicher Lehrplan',
            'section': 'Beispielabschnitt',
            'page': 7,
          },
    'region_matches': !wrongRegion,
    'assignment': revision == null ? null : assignment,
  };
  Json get publicTopic => {
    'id': topic,
    'title': 'Brüche',
    'subject_key': 'mathematik',
    'state_code': 'DE-ST',
    'school_form_id': 'de-st.sekundarschule',
    'grade_kind': 'band',
    'grades': [5, 6],
    'source': {
      'title': 'Künstlicher öffentlicher Lehrplan',
      'section': 'Beispielabschnitt',
    },
  };

  Future<http.Response> handle(http.Request request) async {
    calls.add(request);
    if (request.method == 'GET' && request.url.path == path) {
      return reply({
        'resource_revision': 1,
        'items': [if (revision != null) assignment],
        'next': null,
      });
    }
    if (request.method == 'GET' &&
        request.url.path == '/api/curriculum/topics') {
      if (request.url.queryParameters['query'] == 'Fehler') {
        return reply({'detail': 'offline'}, 503);
      }
      return reply({
        'items': [publicTopic],
        'next_cursor': null,
      });
    }
    if (request.method == 'GET' && request.url.path == '$path/$topic') {
      if (latePreview != null) return latePreview!.future;
      if (badSource) return reply({'detail': 'bad source'}, 409);
      return reply(topicPreview);
    }
    if (request.method == 'POST' &&
        request.url.path.startsWith('$path/$topic')) {
      if (lateWrite != null) return lateWrite!.future;
      if (conflict) return reply({'detail': 'changed'}, 409);
      if (uncertain) return reply({'detail': 'offline'}, 503);
      final body = jsonDecode(request.body) as Map;
      if (request.url.path.endsWith('/remove')) {
        if (body['assignment_revision'] != revision) {
          return reply({'detail': 'changed'}, 409);
        }
        active = false;
        revision = revision! + 1;
        return reply({
          'changed': true,
          'active': false,
          'assignment_revision': revision,
        });
      }
      if (request.url.path.endsWith('/change')) {
        if (body['assignment_revision'] != revision) {
          return reply({'detail': 'changed'}, 409);
        }
        active = true;
        revision = revision! + 1;
        min = body['min_level'];
        max = body['max_level'];
        return reply({
          'changed': true,
          'active': true,
          'assignment_revision': revision,
        });
      }
      revision = 1;
      active = true;
      min = body['min_level'];
      max = body['max_level'];
      return reply({
        'created': true,
        'assignment_revision': 1,
        'topic_id': topic,
        'resource_revision': 1,
      });
    }
    throw StateError('Unexpected ${request.method} ${request.url}');
  }

  Iterable<http.Request> get writes =>
      calls.where((request) => request.method == 'POST');

  Future<void> mount(
    WidgetTester tester, {
    double width = 390,
    double scale = 1,
  }) async {
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = Size(width, 844);
    router = GoRouter(
      initialLocation: '/',
      routes: [
        GoRoute(
          path: '/',
          builder: (_, _) => Scaffold(
            body: SingleChildScrollView(
              child: AdminMediaTopics(
                state: state,
                resourceId: media,
                resourceRevision: 1,
                parentCurrent: () => parentCurrent,
              ),
            ),
          ),
        ),
        GoRoute(
          path: '/foreign',
          builder: (_, _) => const Scaffold(body: Text('Andere Ansicht')),
        ),
      ],
    );
    addTearDown(() async {
      await tester.pumpWidget(const SizedBox());
      router.dispose();
      state.inbox.dispose();
      state.dispose();
      tester.view.resetPhysicalSize();
      tester.view.resetDevicePixelRatio();
    });
    await tester.pumpWidget(
      MaterialApp.router(
        routerConfig: router,
        theme: appTheme(),
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context)
              .copyWith(textScaler: TextScaler.linear(scale)),
          child: child!,
        ),
      ),
    );
    await tester.pumpAndSettle();
  }
}

Future<void> tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  expect(finder.hitTestable(), findsOneWidget);
  await tester.tap(finder.hitTestable());
  await tester.pumpAndSettle();
}

Future<void> expand(WidgetTester tester) async =>
    tap(tester, find.text('Lehrplanthemen'));
Future<void> searchTopic(WidgetTester tester) async {
  await tester.enterText(
    find.widgetWithText(TextField, 'Öffentliches Lehrplanthema suchen'),
    'Brüche',
  );
  tester.testTextInput.hide();
  await tester.pumpAndSettle();
  await tap(tester, find.text('Themen suchen'));
  await tap(tester, find.text('Zuordnung prüfen'));
}

Future<void> fillGrades(
  WidgetTester tester, {
  String lower = '5',
  String upper = '6',
}) async {
  await tester.enterText(find.widgetWithText(TextField, 'Von Klasse'), lower);
  await tester.enterText(find.widgetWithText(TextField, 'Bis Klasse'), upper);
  tester.testTextInput.hide();
  await tester.pumpAndSettle();
}

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  testWidgets('finds sourced topic and creates no approval or provider call', (
    tester,
  ) async {
    final f = Fixture();
    await f.mount(tester);
    await expand(tester);
    expect(f.writes, isEmpty);
    await searchTopic(tester);
    expect(
      find.text('Lehrplan: Künstlicher öffentlicher Lehrplan'),
      findsOneWidget,
    );
    await fillGrades(tester);
    await tap(tester, find.text('Thema zuordnen'));
    final request = f.writes.single;
    final body = jsonDecode(request.body) as Map;
    expect(request.url.path, '$path/$topic');
    expect(body['resource_revision'], 1);
    expect(body['topic_digest'], digest);
    expect(body['min_level'], 5);
    expect(body['max_level'], 6);
    expect(find.text('Zuordnung gespeichert.'), findsOneWidget);
    expect(
      f.calls.every((request) => request.url.host == 'example.invalid'),
      isTrue,
    );
    expect(f.writes.length, 1);
  });

  testWidgets('explicitly removes and restores an existing revision', (
    tester,
  ) async {
    final f = Fixture()..revision = 2;
    await f.mount(tester);
    await expand(tester);
    await tap(tester, find.text('Zuordnung entfernen'));
    expect(f.writes, isEmpty);
    await tap(tester, find.widgetWithText(FilledButton, 'Entfernen'));
    expect((jsonDecode(f.writes.single.body) as Map)['assignment_revision'], 2);
    expect(find.textContaining('Entfernt'), findsOneWidget);
    await tap(tester, find.text('Thema prüfen'));
    await tap(tester, find.text('Zuordnung wiederherstellen'));
    expect(f.writes.length, 1);
    await tap(tester, find.widgetWithText(FilledButton, 'Wiederherstellen'));
    expect((jsonDecode(f.writes.last.body) as Map)['assignment_revision'], 3);
    expect(find.text('Zuordnung gespeichert.'), findsOneWidget);
    expect(f.writes.length, 2);
  });

  testWidgets('corrects a linked range using the current revision', (
    tester,
  ) async {
    final f = Fixture()..revision = 3;
    await f.mount(tester);
    await expand(tester);
    await tap(tester, find.text('Thema prüfen'));
    await fillGrades(tester, lower: '6', upper: '6');
    await tap(tester, find.text('Zuordnung ändern'));
    final sent = jsonDecode(f.writes.single.body) as Map;
    expect(sent['assignment_revision'], 3);
    expect(sent['min_level'], 6);
    expect(sent['max_level'], 6);
    expect(f.writes.single.url.path, '$path/$topic/change');
  });

  testWidgets('grades and region must be verified before sending', (
    tester,
  ) async {
    final f = Fixture();
    await f.mount(tester);
    await expand(tester);
    await searchTopic(tester);
    await fillGrades(tester, lower: '4', upper: '6');
    await tap(tester, find.text('Thema zuordnen'));
    expect(find.textContaining('nur Klassen'), findsOneWidget);
    expect(f.writes, isEmpty);
  });

  testWidgets('a preview without its verified public source cannot be used', (
    tester,
  ) async {
    final f = Fixture()..missingPreviewSource = true;
    await f.mount(tester);
    await expand(tester);
    await searchTopic(tester);
    expect(find.text('Thema zuordnen'), findsNothing);
    expect(find.textContaining('hat sich geändert'), findsOneWidget);
    expect(f.writes, isEmpty);
  });

  testWidgets('a malformed assignment version cannot be used', (tester) async {
    final f = Fixture()
      ..revision = 2
      ..malformedRevision = true;
    await f.mount(tester);
    await expand(tester);
    final remove = tester.widget<TextButton>(
      find.widgetWithText(TextButton, 'Zuordnung entfernen'),
    );
    expect(remove.onPressed, isNull);
    await tap(tester, find.text('Thema prüfen'));
    expect(find.text('Zuordnung ändern'), findsNothing);
    expect(f.writes, isEmpty);
  });

  testWidgets('a wrong region prevents writing', (tester) async {
    final f = Fixture()..wrongRegion = true;
    await f.mount(tester);
    await expand(tester);
    await searchTopic(tester);
    expect(find.text('Medienregion passt nicht'), findsOneWidget);
    expect(
      tester
          .widget<FilledButton>(
            find.widgetWithText(FilledButton, 'Thema zuordnen'),
          )
          .onPressed,
      isNull,
    );
    expect(f.writes, isEmpty);
  });

  testWidgets(
    'an old mapping is labelled until the current source is inspected',
    (tester) async {
      final f = Fixture()
        ..revision = 2
        ..staleSource = true;
      await f.mount(tester);
      await expand(tester);
      expect(
        find.textContaining('Lehrplanfassung ist nicht aktuell geprüft'),
        findsOneWidget,
      );
      await tap(tester, find.text('Thema prüfen'));
      expect(find.textContaining('andere Lehrplanfassung'), findsOneWidget);
      expect(f.writes, isEmpty);
    },
  );

  testWidgets(
    'a broken source can be explicitly removed without being displayed as valid',
    (tester) async {
      final f = Fixture()
        ..revision = 2
        ..badSource = true;
      await f.mount(tester);
      await expand(tester);
      expect(find.text('Lehrplanbeleg nicht verfügbar'), findsOneWidget);
      await tap(tester, find.text('Zuordnung entfernen'));
      await tap(tester, find.widgetWithText(FilledButton, 'Entfernen'));
      expect(f.writes.length, 1);
      expect(find.textContaining('Entfernt'), findsOneWidget);
    },
  );

  testWidgets('conflict clears stale editor without retry', (tester) async {
    final f = Fixture()
      ..revision = 2
      ..conflict = true;
    await f.mount(tester);
    await expand(tester);
    await tap(tester, find.text('Thema prüfen'));
    await fillGrades(tester, lower: '5', upper: '5');
    await tap(tester, find.text('Zuordnung ändern'));
    expect(find.textContaining('hat sich geändert'), findsOneWidget);
    expect(f.writes.length, 1);
    expect(find.text('Zuordnung ändern'), findsNothing);
  });

  testWidgets('uncertain response requires reload and is not retried', (
    tester,
  ) async {
    final f = Fixture()
      ..revision = 2
      ..uncertain = true;
    await f.mount(tester);
    await expand(tester);
    await tap(tester, find.text('Thema prüfen'));
    await fillGrades(tester, lower: '5', upper: '5');
    await tap(tester, find.text('Zuordnung ändern'));
    expect(find.textContaining('Speicherstand ist unklar'), findsOneWidget);
    expect(f.writes.length, 1);
    expect(find.text('Zuordnungen laden'), findsOneWidget);
  });

  testWidgets(
    'new authentication closes removal confirmation and invalidates old action',
    (tester) async {
      final f = Fixture()..revision = 2;
      await f.mount(tester);
      await expand(tester);
      await tap(tester, find.text('Zuordnung entfernen'));
      final callback = tester
          .widget<FilledButton>(find.widgetWithText(FilledButton, 'Entfernen'))
          .onPressed!;
      f.state.beginAuthentication();
      await tester.pumpAndSettle();
      expect(find.text('Zuordnung entfernen?'), findsNothing);
      callback();
      await tester.pump();
      expect(f.writes, isEmpty);
    },
  );

  testWidgets('old preview does not arrive into a new login', (tester) async {
    final f = Fixture()..latePreview = Completer<http.Response>();
    await f.mount(tester);
    await expand(tester);
    await tester.enterText(
      find.widgetWithText(TextField, 'Öffentliches Lehrplanthema suchen'),
      'Brüche',
    );
    tester.testTextInput.hide();
    await tester.pumpAndSettle();
    await tap(tester, find.text('Themen suchen'));
    await tester.tap(find.text('Zuordnung prüfen'));
    await tester.pump();
    f.state.beginAuthentication();
    await tester.pump();
    f.latePreview!.complete(reply(f.topicPreview));
    await tester.pumpAndSettle();
    expect(find.text('Thema zuordnen'), findsNothing);
    expect(f.writes, isEmpty);
  });

  testWidgets(
    'late write after navigation is reported as uncertain and not repeated',
    (tester) async {
      final f = Fixture()
        ..revision = 2
        ..lateWrite = Completer<http.Response>();
      await f.mount(tester);
      await expand(tester);
      await tap(tester, find.text('Thema prüfen'));
      await fillGrades(tester, lower: '5', upper: '5');
      final button = find.text('Zuordnung ändern');
      await tester.ensureVisible(button);
      await tester.pumpAndSettle();
      await tester.tap(button);
      await tester.pump();
      f.router.push('/foreign');
      await tester.pumpAndSettle();
      f.lateWrite!.complete(
        reply({'changed': true, 'active': true, 'assignment_revision': 3}),
      );
      await tester.pump();
      f.router.pop();
      await tester.pumpAndSettle();
      expect(find.textContaining('Speicherstand ist unklar'), findsOneWidget);
      expect(find.text('Zuordnung gespeichert.'), findsNothing);
      expect(f.writes.length, 1);
    },
  );

  testWidgets('a covered route cannot use an old topic action', (tester) async {
    final f = Fixture()..revision = 2;
    await f.mount(tester);
    await expand(tester);
    final old = tester
        .widget<TextButton>(find.widgetWithText(TextButton, 'Thema prüfen'))
        .onPressed!;
    final before = f.calls.length;
    f.router.push('/foreign');
    await tester.pumpAndSettle();
    old();
    await tester.pump();
    expect(f.calls.length, before);
    expect(f.writes, isEmpty);
  });

  testWidgets('late write from an earlier sign-in cannot report success', (
    tester,
  ) async {
    final f = Fixture()
      ..revision = 2
      ..lateWrite = Completer<http.Response>();
    await f.mount(tester);
    await expand(tester);
    await tap(tester, find.text('Thema prüfen'));
    await fillGrades(tester, lower: '5', upper: '5');
    final button = find.text('Zuordnung ändern');
    await tester.ensureVisible(button);
    await tester.pumpAndSettle();
    await tester.tap(button);
    await tester.pump();
    f.state.beginAuthentication();
    await tester.pump();
    f.lateWrite!.complete(
      reply({'changed': true, 'active': true, 'assignment_revision': 3}),
    );
    await tester.pumpAndSettle();
    expect(find.text('Zuordnung gespeichert.'), findsNothing);
    expect(f.writes.length, 1);
  });

  testWidgets(
    'a failed new search cannot leave old results as if they matched',
    (tester) async {
      final f = Fixture();
      await f.mount(tester);
      await expand(tester);
      await tester.enterText(
        find.widgetWithText(TextField, 'Öffentliches Lehrplanthema suchen'),
        'Brüche',
      );
      tester.testTextInput.hide();
      await tester.pumpAndSettle();
      await tap(tester, find.text('Themen suchen'));
      expect(find.text('Zuordnung prüfen'), findsOneWidget);
      await tester.enterText(
        find.widgetWithText(TextField, 'Öffentliches Lehrplanthema suchen'),
        'Fehler',
      );
      tester.testTextInput.hide();
      await tester.pumpAndSettle();
      await tap(tester, find.text('Themen suchen'));
      expect(find.text('Zuordnung prüfen'), findsNothing);
      expect(find.textContaining('konnten nicht geladen'), findsOneWidget);
      expect(f.writes, isEmpty);
    },
  );

  testWidgets('mapping controls expose descriptive semantics', (tester) async {
    final handle = tester.ensureSemantics();
    final f = Fixture()..revision = 2;
    await f.mount(tester);
    await expand(tester);
    expect(find.bySemanticsLabel('Zuordnung entfernen'), findsOneWidget);
    expect(find.bySemanticsLabel('Thema prüfen'), findsOneWidget);
    expect(find.bySemanticsLabel('Themen suchen'), findsOneWidget);
    handle.dispose();
  });

  testWidgets('parent and child never request the admin mapping', (
    tester,
  ) async {
    final f = Fixture();
    f.state.user = {'id': 'parent', 'role': 'parent'};
    await f.mount(tester);
    expect(find.text('Lehrplanthemen'), findsNothing);
    expect(f.calls, isEmpty);
  });

  for (final size in [(320.0, 1.0), (390.0, 1.0), (320.0, 2.0)]) {
    testWidgets('mapping editor works at ${size.$1} and ${size.$2}×', (
      tester,
    ) async {
      final f = Fixture();
      await f.mount(tester, width: size.$1, scale: size.$2);
      await expand(tester);
      await searchTopic(tester);
      await fillGrades(tester);
      await tap(tester, find.text('Thema zuordnen'));
      expect(f.writes.length, 1);
      expect(tester.takeException(), isNull);
    });
  }
}
