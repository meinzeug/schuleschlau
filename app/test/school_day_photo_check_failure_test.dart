import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:schulpilot/ui.dart';

import 'child_local_tools_ux88_test.dart' as fixture;
import 'school_day_background_test.dart' as background;

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  for (final (failed, confirmed, saved) in [
    (1, false, false),
    (2, false, false),
    (1, true, false),
    (0, true, false),
    (1, false, true),
  ]) {
    testWidgets(
      'Ready day: $failed failed checks, confirmed=$confirmed, saved=$saved',
      (tester) async {
        final server = background.PreparationServer(
          stage: 'ready',
          pages: [
            for (var i = 0; i < failed; i++)
              {
                ...background.source(i + 1),
                'material_review': {
                  'mode': 'automatic',
                  'status': 'failed',
                  'message': 'Ein technischer interner Fehler',
                },
              },
            if (confirmed) background.source(failed + 1, confirmed: true),
          ],
          preparation: {'status': 'ready', 'phase': 'complete'},
        )..realUploads = true;
        final requests = <String>[];
        final state = fixture.account((request) async {
          requests.add(request.method);
          if (request.url.path.endsWith('/study-path')) {
            return fixture.reply({
              'available': saved,
              'related_rounds': [
                if (saved)
                  {
                    'id': 'saved-round',
                    'round_kind': 'practice',
                    'topic': 'Gespeicherte Testübung',
                  },
              ],
              'blocks': [],
              'pending_review_count': 0,
            });
          }
          return server.handle(request);
        });
        final semantics = tester.ensureSemantics();
        background.mobile(tester, 320);
        final router = background.router(state);
        addTearDown(router.dispose);
        try {
          await tester.pumpWidget(
            MaterialApp.router(
              theme: appTheme(),
              routerConfig: router,
              builder: (context, child) => MediaQuery(
                data: MediaQuery.of(context)
                    .copyWith(textScaler: const TextScaler.linear(2)),
                child: child!,
              ),
            ),
          );
          await tester.pumpAndSettle();
          final notice = find.textContaining('automatische Prüfung ist');
          expect(notice, failed == 0 ? findsNothing : findsOneWidget);
          if (failed > 0) {
            await tester.ensureVisible(notice);
            await tester.pumpAndSettle();
            expect(
              find.bySemanticsLabel(
                RegExp(
                  failed == 1 ? 'Dein Foto ist gespeichert' : 'mehreren Seiten',
                ),
              ),
              findsOneWidget,
            );
          }
          expect(
            find.textContaining('Ein technischer interner Fehler'),
            findsNothing,
          );
          expect(find.textContaining('Deine Eltern können'), findsNothing);
          expect(
            find.text('Lernweg planen'),
            confirmed && !saved ? findsOneWidget : findsNothing,
          );
          expect(
            find.text('Aus deinen Heftseiten entsteht dein Lernweg.'),
            confirmed && !saved ? findsOneWidget : findsNothing,
          );
          expect(
            find.text('Gespeicherte Testübung'),
            saved ? findsOneWidget : findsNothing,
          );
          expect(requests, isNotEmpty);
          expect(requests.every((method) => method == 'GET'), isTrue);
          expect(tester.takeException(), isNull);
        } finally {
          semantics.dispose();
        }
      },
    );
  }
}
