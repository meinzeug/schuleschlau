import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:image/image.dart' as image;
import 'package:http/http.dart' as http;
import 'package:schulpilot/api.dart';
import 'package:schulpilot/child_account.dart';
import 'package:schulpilot/child_photo_preview.dart';
import 'package:schulpilot/school_day_screen.dart';
import 'package:schulpilot/ui.dart';

import 'school_day_background_test.dart' as d;
import 'child_school_day_actions_ux88_test.dart' as old;
import 'child_local_tools_ux88_test.dart' as f;

Uint8List bytes(int value) => Uint8List.fromList(
  image.encodePng(image.Image(width: value, height: value)),
);
Future<GoRouter> showDay(
  WidgetTester tester,
  AppState state, {
  double scale = 1,
  double width = 320,
}) async {
  tester.view.physicalSize = Size(width, 1000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final router = GoRouter(
    initialLocation: '/after-school/child',
    routes: [
      GoRoute(
        path: '/after-school/:id',
        builder: (_, _) => SchoolDayScreen(state, childId: 'child'),
      ),
      for (final route in ['/material/:id', '/unit/:id'])
        GoRoute(
          path: route,
          builder: (_, r) => Scaffold(body: Text('Ziel ${r.uri.path}')),
        ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    MaterialApp.router(
      theme: appTheme(),
      routerConfig: router,
      builder: (ctx, child) => MediaQuery(
        data: MediaQuery.of(ctx).copyWith(textScaler: TextScaler.linear(scale)),
        child: child!,
      ),
    ),
  );
  await d.settleUi(tester);
  return router;
}

class LostUploadReplyServer extends d.PreparationServer {
  LostUploadReplyServer() : super(pages: []) {
    realUploads = true;
    duplicateUploadAt = 2;
  }
  final uploadKeys = <String?>[];
  final dayIds = <String?>[];

  @override
  Future<http.Response> handle(http.Request request) async {
    final isUpload =
        request.method == 'POST' && request.url.path.endsWith('/materials');
    if (!isUpload) return super.handle(request);
    uploadKeys.add(request.headers['Idempotency-Key']);
    dayIds.add(request.url.queryParameters['school_day_id']);
    final response = await super.handle(request);
    if (uploadKeys.length == 1) {
      expect(response.statusCode, 201);
      expect(pages, hasLength(1));
      throw http.ClientException('Synthetic lost acknowledgement');
    }
    return response;
  }
}

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));
  testWidgets(
    'A lost upload reply reuses the already committed notebook page',
    (tester) async {
      final server = LostUploadReplyServer();
      final state = server.state();
      const id = 'lost-reply';
      await state.pendingUploads.receipt('kid', id, {
        'child': 'child',
        'day': 'day',
        'name': 'Künstliches Testfoto',
        'stage': 'queued',
      });
      final key = await state.pendingUploads.add(
        'kid',
        'child',
        'day',
        bytes(2),
        receiptId: id,
      );
      final draft = (await state.pendingUploads.read('kid')).single;
      await showDay(tester, state);
      Future<void> waitFor(bool Function() finished) async {
        for (var i = 0; i < 180 && !finished(); i++) {
          await tester.runAsync(
            () => Future<void>.delayed(const Duration(milliseconds: 25)),
          );
          await d.settleUi(tester);
        }
      }

      await old.tap(tester, 'Fotos abgeben');
      await waitFor(
        () => find
            .textContaining('Bild konnte nicht hochgeladen werden')
            .evaluate()
            .isNotEmpty,
      );
      expect(
        find.textContaining('Bild konnte nicht hochgeladen werden'),
        findsOneWidget,
      );
      expect(server.pages, hasLength(1));
      expect(server.submissions, 0);
      expect(await state.pendingUploads.read('kid'), [draft]);
      expect(
        (await state.pendingUploads.receipts('kid')).single['stage'],
        'queued',
      );
      await tester.pump(const Duration(seconds: 2));
      expect(server.uploadKeys, [key]);

      await old.tap(tester, 'Fotos abgeben');
      await waitFor(() => server.submissions == 1);
      expect(server.uploadKeys, [key, key]);
      expect(server.dayIds, ['day', 'day']);
      expect(server.pages, hasLength(1));
      expect(server.submissions, 1);
      expect(await state.pendingUploads.read('kid'), isEmpty);
      final receipt = (await state.pendingUploads.receipts('kid')).single;
      expect(receipt['stage'], 'already_saved');
      expect(receipt['material_id'], server.pages.single['id']);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('Synthetic interrupted upload waits for an explicit retry', (
    tester,
  ) async {
    final server = d.PreparationServer(pages: [])
      ..realUploads = true
      ..failUploadAt = 1;
    final state = server.state();
    await state.pendingUploads.receipt('kid', 'retry-receipt', {
      'child': 'child',
      'day': 'day',
      'name': 'Künstliches Testfoto',
      'stage': 'queued',
    });
    final key = await state.pendingUploads.add(
      'kid',
      'child',
      'day',
      bytes(2),
      receiptId: 'retry-receipt',
    );
    await showDay(tester, state);
    Future<void> waitFor(bool Function() finished) async {
      for (var i = 0; i < 180 && !finished(); i++) {
        await tester.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 25)),
        );
        await d.settleUi(tester);
      }
    }

    await old.tap(tester, 'Fotos abgeben');
    await waitFor(() => server.uploads == 1);
    expect(
      find.text('Nur auf diesem Gerät – noch nicht abgegeben.'),
      findsOneWidget,
    );
    expect(server.pages, isEmpty);
    expect(server.submissions, 0);
    expect((await state.pendingUploads.read('kid')).map((r) => r['key']), [
      key,
    ]);
    expect(
      (await state.pendingUploads.receipts('kid')).single['stage'],
      'queued',
    );
    await tester.pump(const Duration(seconds: 2));
    expect(server.uploads, 1);
    await old.tap(tester, 'Fotos abgeben');
    await waitFor(() => server.submissions == 1);
    expect(server.uploads, 2);
    expect(server.submissions, 1);
    expect(server.pages, hasLength(1));
    expect(await state.pendingUploads.read('kid'), isEmpty);
    final receipt = (await state.pendingUploads.receipts('kid')).single;
    expect(receipt['stage'], 'saved');
    expect(receipt['material_id'], server.pages.single['id']);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'CK011 removing one local photo keeps its neighbour and other days',
    (tester) async {
      final server = d.PreparationServer(pages: []),
          state = d.PreparationServer(pages: []).state();
      final first = await state.pendingUploads.add(
        'kid',
        'child',
        'day',
        bytes(2),
      );
      final second = await state.pendingUploads.add(
        'kid',
        'child',
        'day',
        bytes(3),
      );
      final other = await state.pendingUploads.add(
        'kid',
        'child',
        'other',
        bytes(4),
      );
      await old.open(tester, state);
      await f.tap(tester, find.byTooltip('Foto 1 entfernen'));
      expect(find.text('Dieses Foto entfernen?'), findsOneWidget);
      expect(
        find.textContaining('Nur dieses noch nicht gesendete Foto'),
        findsOneWidget,
      );
      await old.tap(tester, 'Dieses Foto entfernen');
      final remaining = await state.pendingUploads.read('kid');
      expect(remaining.map((p) => p['key']), [second, other]);
      expect(remaining.any((p) => p['key'] == first), isFalse);
      expect(server.requests, isEmpty);
    },
  );
  testWidgets('CK012 local preview zoom and reset work without any upload', (
    tester,
  ) async {
    final state = f.account(
      (r) async => throw StateError('No network expected'),
    );
    await tester.pumpWidget(
      MaterialApp(
        theme: appTheme(),
        home: Scaffold(
          body: Builder(
            builder: (ctx) => TextButton(
              onPressed: () =>
                  showChildPhotoPreview(ctx, state, photos: [bytes(2)]),
              child: Text('Foto ansehen'),
            ),
          ),
        ),
      ),
    );
    await f.tap(tester, find.text('Foto ansehen'));
    expect(find.text('Deine Fotos'), findsOneWidget);
    expect(
      find.text('Nur auf diesem Gerät · noch nicht abgegeben'),
      findsOneWidget,
    );
    final viewer = tester.widget<InteractiveViewer>(
      find.byType(InteractiveViewer),
    );
    await f.tap(tester, find.byTooltip('Foto vergrößern'));
    expect(viewer.transformationController!.value.getMaxScaleOnAxis(), 2);
    await f.tap(tester, find.text('Ganze Seite'));
    expect(viewer.transformationController!.value.getMaxScaleOnAxis(), 1);
    await tester.sendKeyEvent(LogicalKeyboardKey.equal, character: '+');
    expect(tester.takeException(), isNull);
  });
  testWidgets(
    'CK013 pending album shows actual position and obeys both boundaries',
    (tester) async {
      final state = f.account(
        (r) async => throw StateError('No network expected'),
      );
      await tester.pumpWidget(
        MaterialApp(
          theme: appTheme(),
          home: Scaffold(
            body: Builder(
              builder: (ctx) => TextButton(
                onPressed: () => showChildPhotoPreview(
                  ctx,
                  state,
                  photos: [bytes(2), bytes(3)],
                  initialIndex: 0,
                ),
                child: Text('Foto ansehen'),
              ),
            ),
          ),
        ),
      );
      await f.tap(tester, find.text('Foto ansehen'));
      expect(
        tester
            .widget<IconButton>(
              find.byWidgetPredicate(
                (w) => w is IconButton && w.tooltip == 'Vorheriges Foto',
              ),
            )
            .onPressed,
        isNull,
      );
      await f.tap(
        tester,
        find.byWidgetPredicate(
          (w) => w is IconButton && w.tooltip == 'Nächstes Foto',
        ),
      );
      expect(find.text('2 von 2'), findsOneWidget);
      final actual =
          tester.widget<Image>(find.byType(Image)).image as MemoryImage;
      expect(actual.bytes, bytes(3));
      expect(
        tester
            .widget<IconButton>(
              find.byWidgetPredicate(
                (w) => w is IconButton && w.tooltip == 'Nächstes Foto',
              ),
            )
            .onPressed,
        isNull,
      );
    },
  );
  testWidgets(
    'CK014 collected page strip remains readable at 320px double text',
    (tester) async {
      final server = d.PreparationServer();
      await showDay(tester, server.state(), scale: 2);
      expect(find.text('Seite 1'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );
  testWidgets(
    'CK015 saved text pages lead to their source instead of broken photo zoom',
    (tester) async {
      final server = d.PreparationServer(pages: [d.source(1, confirmed: true)]);
      server.pages[0]['has_image'] = false;
      await showDay(tester, server.state());
      await old.tap(tester, '1 gespeicherte Seite ansehen');
      await old.tap(tester, 'Seite 1');
      expect(find.text('Ziel /material/page1'), findsOneWidget);
      expect(server.requests.any((r) => r.endsWith('/image')), isFalse);
    },
  );
  testWidgets(
    'CK016 reorder menu uses real positions including already confirmed pages',
    (tester) async {
      final server = d.PreparationServer(
        pages: [d.source(1, confirmed: true), d.source(2)],
      );
      await showDay(tester, server.state());
      await f.tap(tester, find.byTooltip('Seite 2 bearbeiten'));
      expect(find.text('Nach vorn'), findsOneWidget);
      expect(find.text('Nach hinten'), findsNothing);
      expect(server.requests.every((r) => r.startsWith('GET ')), isTrue);
    },
  );
  testWidgets(
    'CK017 package search finds sources and restores the real loaded packet',
    (tester) async {
      final server = d.PreparationServer(
        stage: 'ready',
        pages: [d.source(1, confirmed: true), d.source(2, confirmed: true)],
      );
      server.units = [
        {
          'id': 'unit',
          'subject': 'Mathematik',
          'topic': 'Andere Runde',
          'status': 'completed',
        },
      ];
      await showDay(tester, server.state());
      await old.tap(tester, 'Was ist im Paket?');
      expect(f.input('Seiten und Runden suchen'), findsNothing);
      await old.tap(tester, 'Suchen und filtern');
      await tester.enterText(
        f.input('Seiten und Runden suchen'),
        'Bruchaufgabe 2',
      );
      await tester.pump();
      expect(find.text('Künstliche Bruchaufgabe 2'), findsOneWidget);
      expect(find.text('Künstliche Bruchaufgabe 1'), findsNothing);
      await tester.enterText(f.input('Seiten und Runden suchen'), 'Nichts');
      await tester.pump();
      await old.tap(tester, 'Alle Inhalte dieses Pakets zeigen');
      expect(find.text('Künstliche Bruchaufgabe 1'), findsOneWidget);
      await tester.showKeyboard(f.input('Seiten und Runden suchen'));
      final searchFocus = FocusManager.instance.primaryFocus;
      expect(searchFocus, isNotNull);
      await old.tap(tester, 'Suchen und filtern');
      expect(searchFocus!.hasPrimaryFocus, isFalse);
      expect(server.requests.every((r) => r.startsWith('GET ')), isTrue);
    },
  );
  testWidgets(
    'CK018 packet kind filter separates saved units and sources honestly',
    (tester) async {
      final server = d.PreparationServer(
        stage: 'ready',
        pages: [d.source(1, confirmed: true)],
      );
      server.units = [
        {
          'id': 'unit',
          'subject': 'Mathematik',
          'topic': 'Andere Runde',
          'status': 'completed',
        },
      ];
      await showDay(tester, server.state());
      await old.tap(tester, 'Was ist im Paket?');
      await old.tap(tester, 'Suchen und filtern');
      await f.tap(tester, find.widgetWithText(ChoiceChip, 'Lernrunden'));
      expect(find.text('0 Heftseiten · 1 Lernrunde'), findsOneWidget);
      await f.tap(tester, find.widgetWithText(ChoiceChip, 'Heftseiten'));
      expect(find.text('1 Heftseite · 0 Lernrunden'), findsOneWidget);
      expect(find.text('Mathematik · Andere Runde'), findsNothing);
      expect(find.text('Suchen und filtern · aktiv'), findsOneWidget);
      await old.tap(tester, 'Suchen und filtern · aktiv');
      expect(find.text('Suchen und filtern · aktiv'), findsOneWidget);
      expect(find.text('1 Heftseite · 0 Lernrunden'), findsOneWidget);
      expect(server.requests.every((r) => r.startsWith('GET ')), isTrue);
    },
  );
  testWidgets('CK019 import receipt links only a current saved source', (
    tester,
  ) async {
    final server = d.PreparationServer();
    final state = server.state();
    await state.pendingUploads.receipt('kid', 'receipt', {
      'child': 'child',
      'day': 'day',
      'name': 'Künstliches Foto',
      'stage': 'saved',
      'material_id': 'page1',
    });
    await showDay(tester, state);
    await old.tap(tester, 'Deine Fotoauswahl');
    await old.tap(tester, 'Gespeicherte Seite ansehen');
    expect(find.text('Ziel /material/page1'), findsOneWidget);
  });
  testWidgets('Exact duplicate receipt explains the existing page', (
    tester,
  ) async {
    final server = d.PreparationServer();
    final state = server.state();
    await state.pendingUploads.receipt('kid', 'receipt', {
      'child': 'child',
      'day': 'day',
      'name': 'Künstliches Foto',
      'stage': 'already_saved',
      'material_id': 'page1',
    });
    await showDay(tester, state);
    await old.tap(tester, 'Deine Fotoauswahl');
    expect(find.text('Schon gespeichert · keine zweite Seite'), findsOneWidget);
    expect(server.requests.every((r) => r.startsWith('GET ')), isTrue);
    await old.tap(tester, 'Gespeicherte Seite ansehen');
    expect(find.text('Ziel /material/page1'), findsOneWidget);
  });
  testWidgets('Duplicate upload records one page without another failure', (
    tester,
  ) async {
    final server = d.PreparationServer(pages: [])
      ..realUploads = true
      ..duplicateUploadAt = 2;
    final state = server.state();
    for (var i = 1; i <= 2; i++) {
      final id = 'receipt$i';
      await state.pendingUploads.receipt('kid', id, {
        'child': 'child',
        'day': 'day',
        'name': 'Künstliches Foto $i',
        'stage': 'queued',
      });
      await state.pendingUploads.add(
        'kid',
        'child',
        'day',
        bytes(2),
        receiptId: id,
      );
    }
    await showDay(tester, state);
    await old.tap(tester, 'Fotos abgeben');
    for (var i = 0; i < 300 && server.submissions < 1; i++) {
      await tester.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 30)),
      );
      await d.settleUi(tester);
    }
    expect(server.uploads, 2);
    expect(server.pages, hasLength(1));
    expect(server.submissions, 1);
    final receipts = await state.pendingUploads.receipts('kid');
    expect(receipts.map((r) => r['stage']), ['saved', 'already_saved']);
    expect(receipts.map((r) => r['material_id']).toSet(), {'page1'});
    expect(await state.pendingUploads.read('kid'), isEmpty);
  });
  testWidgets('Deleted duplicate source is not shown as still saved', (
    tester,
  ) async {
    final server = d.PreparationServer(pages: []);
    final state = server.state();
    await state.pendingUploads.receipt('kid', 'receipt', {
      'child': 'child',
      'day': 'day',
      'name': 'Künstliches Foto',
      'stage': 'already_saved',
      'material_id': 'page1',
    });
    await showDay(tester, state);
    await old.tap(tester, 'Deine Fotoauswahl');
    expect(
      find.text('War schon gespeichert · Seite nicht mehr vorhanden'),
      findsOneWidget,
    );
    expect(find.text('Gespeicherte Seite ansehen'), findsNothing);
    expect(server.requests.every((r) => r.startsWith('GET ')), isTrue);
  });
  testWidgets('A running countercheck is not presented as a parent task', (
    tester,
  ) async {
    final page = d.source(1)
      ..['material_review'] = {'mode': 'automatic', 'status': 'checking'};
    final server = d.PreparationServer(pages: [page]);
    final state = server.state();
    await state.pendingUploads.receipt('kid', 'receipt', {
      'child': 'child',
      'day': 'day',
      'name': 'Künstliches Foto',
      'stage': 'saved',
      'material_id': 'page1',
    });
    await showDay(tester, state);
    await old.tap(tester, 'Deine Fotoauswahl');
    expect(find.text('Gespeichert · KI gleicht ab'), findsOneWidget);
    expect(find.text('Gespeichert · Elternprüfung offen'), findsNothing);
    expect(server.requests.every((r) => r.startsWith('GET ')), isTrue);
  });
  for (final (mode, wanted, unwanted) in [
    ('automatic', 'KI-Abgleich nicht abgeschlossen', 'Elternprüfung offen'),
    ('manual', 'Elternprüfung offen', 'KI-Abgleich nicht abgeschlossen'),
  ]) {
    testWidgets('A stalled $mode check offers the correct next step', (
      tester,
    ) async {
      final page = d.source(1)
        ..['material_review'] = {'mode': mode, 'status': 'failed'};
      final server = d.PreparationServer(pages: [page]);
      final state = server.state();
      await state.pendingUploads.receipt('kid', 'receipt', {
        'child': 'child',
        'day': 'day',
        'name': 'Künstliches Foto',
        'stage': 'saved',
        'material_id': 'page1',
      });
      await showDay(tester, state);
      await old.tap(tester, 'Deine Fotoauswahl');
      expect(find.text('Gespeichert · $wanted'), findsOneWidget);
      expect(find.text('Gespeichert · $unwanted'), findsNothing);
      expect(server.requests.every((r) => r.startsWith('GET ')), isTrue);
      expect(server.starts, 0);
      expect(server.submissions, 0);
    });
  }
  testWidgets(
    'A completed countercheck with gaps does not hide the open reading issues',
    (tester) async {
      final page = d.source(1, confirmed: true)
        ..['material_review'] = {
          'mode': 'automatic',
          'status': 'checked_with_gaps',
        };
      final server = d.PreparationServer(pages: [page]);
      final state = server.state();
      await state.pendingUploads.receipt('kid', 'receipt', {
        'child': 'child',
        'day': 'day',
        'name': 'Künstliches Foto',
        'stage': 'saved',
        'material_id': 'page1',
      });
      await showDay(tester, state);
      await old.tap(tester, 'Deine Fotoauswahl');
      expect(find.text('Gespeichert · offene Lesestellen'), findsOneWidget);
      expect(find.text('Gespeichert · erkannt · geprüft'), findsNothing);
    },
  );
  testWidgets(
    'New unusable sources remain visible beside an older completed learning path',
    (tester) async {
      final server = d.PreparationServer(
        stage: 'ready',
        pages: [d.source(1, confirmed: true), d.source(2, confirmed: true)],
      );
      server.realUploads = true;
      server.todayOverride = {
        ...server.day,
        'plan': {
          'groups': [
            {
              'subject': 'Mathematik',
              'new_material_ids': ['page2'],
              'eligible_new_material_ids': <String>[],
              'excluded_sources': [
                {'material_id': 'page2', 'usable': false},
              ],
            },
          ],
          'notices': <String>[],
          'estimated_minutes': 0,
        },
      };
      await showDay(tester, server.state());
      expect(find.text('3 Fertig'), findsNothing);
      expect(
        find.textContaining('Deine Fotos sind gespeichert.'),
        findsOneWidget,
      );
      expect(
        find.textContaining('Deine Eltern können offene Stellen prüfen'),
        findsOneWidget,
      );
      expect(server.requests.every((r) => r.startsWith('GET ')), isTrue);
    },
  );
  testWidgets(
    'CK020 receipt problem filter hides successes without retrying them',
    (tester) async {
      final server = d.PreparationServer();
      final state = server.state();
      await state.pendingUploads.receipt('kid', 'good', {
        'child': 'child',
        'day': 'day',
        'name': 'Gutes Foto',
        'stage': 'saved',
      });
      await state.pendingUploads.receipt('kid', 'bad', {
        'child': 'child',
        'day': 'day',
        'name': 'Unlesbares Foto',
        'stage': 'not_accepted',
        'reason': 'Bitte noch einmal auswählen.',
      });
      await showDay(tester, state);
      expect(find.text('Fotoverlauf · 1 nicht übernommen'), findsOneWidget);
      expect(
        find.text('Dieser Auswahlversuch wurde nicht übernommen'),
        findsNothing,
      );
      await old.tap(tester, 'Fotoverlauf · 1 nicht übernommen');
      expect(
        find.text('Dieser Auswahlversuch wurde nicht übernommen'),
        findsOneWidget,
      );
      await old.tap(tester, 'Nur fehlgeschlagene Versuche');
      expect(find.text('Unlesbares Foto'), findsOneWidget);
      expect(find.text('Gutes Foto'), findsNothing);
      expect(server.requests.every((r) => r.startsWith('GET ')), isTrue);
    },
  );
  testWidgets(
    'A later same-name photo does not silently resolve an earlier failed selection',
    (tester) async {
      final server = d.PreparationServer();
      final state = server.state();
      await state.pendingUploads.receipt('kid', 'first', {
        'child': 'child',
        'day': 'day',
        'name': 'Gleicher Name.jpg',
        'stage': 'not_accepted',
        'reason': 'Bitte erneut auswählen.',
      });
      await state.pendingUploads.receipt('kid', 'second', {
        'child': 'child',
        'day': 'day',
        'name': 'Gleicher Name.jpg',
        'stage': 'saved',
        'material_id': 'page1',
      });
      await showDay(tester, state);
      expect(find.text('Fotoverlauf · 1 nicht übernommen'), findsOneWidget);
      expect(find.text('Gleicher Name.jpg'), findsNothing);
      await old.tap(tester, 'Fotoverlauf · 1 nicht übernommen');
      expect(find.text('Gleicher Name.jpg'), findsNWidgets(2));
      expect(
        find.text('Dieser Auswahlversuch wurde nicht übernommen'),
        findsOneWidget,
      );
      expect(server.requests.every((r) => r.startsWith('GET ')), isTrue);
    },
  );
  testWidgets(
    'CK048 account finds own unsent photos across days and resumes the right day',
    (tester) async {
      final state = f.account((r) async => f.reply([]));
      await state.pendingUploads.add(
        'child-user',
        'child',
        'first-day',
        bytes(2),
      );
      await state.pendingUploads.add(
        'child-user',
        'child',
        'second-day',
        bytes(3),
      );
      await state.pendingUploads.add(
        'child-user',
        'sibling',
        'sibling-day',
        bytes(4),
      );
      await f.show(tester, ChildAccount(state));
      await f.tap(tester, find.text('Lokale Fotos'));
      expect(
        find.text('2 Fotos auf diesem Gerät · höchstens 8 Fotos möglich'),
        findsOneWidget,
      );
      await f.tap(tester, find.text('Zum zugehörigen Tag').last);
      expect(find.text('Ziel /after-school/child'), findsOneWidget);
    },
  );
}
