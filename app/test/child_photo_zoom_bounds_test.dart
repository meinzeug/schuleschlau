// Synthetic local images only: preview and zoom never upload photos.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:schulpilot/child_photo_preview.dart';

import 'child_local_tools_ux88_test.dart' as fixture;
import 'child_photos_day_ux90_test.dart' as photo;

void main() {
  for (final (width, scale) in [
    (320.0, 1.0),
    (390.0, 1.0),
    (320.0, 2.0),
    (390.0, 2.0),
  ]) {
    testWidgets('Fotozoom zeigt seine Grenzen bei $width/$scale', (
      tester,
    ) async {
      final state = fixture.account(
        (_) async => throw StateError('no network'),
      );
      final semantics = tester.ensureSemantics();
      await fixture.show(
        tester,
        Builder(
          builder: (context) => TextButton(
            onPressed: () => showChildPhotoPreview(
              context,
              state,
              photos: [photo.bytes(2), photo.bytes(3)],
            ),
            child: const Text('Foto öffnen'),
          ),
        ),
        size: Size(width, 700),
        scale: scale,
      );
      await fixture.tap(tester, find.text('Foto öffnen'));
      final minus = find.byWidgetPredicate(
        (w) => w is IconButton && w.tooltip == 'Foto verkleinern',
      );
      final plus = find.byWidgetPredicate(
        (w) => w is IconButton && w.tooltip == 'Foto vergrößern',
      );
      expect(tester.widget<IconButton>(minus).onPressed, isNull);
      expect(find.text('100 %'), findsOneWidget);
      expect(find.bySemanticsLabel('Vergrößerung 100 Prozent'), findsOneWidget);
      final viewer = tester.widget<InteractiveViewer>(
        find.byType(InteractiveViewer),
      );
      viewer.transformationController!.value = Matrix4.diagonal3Values(
        2.5,
        2.5,
        1,
      );
      await tester.pumpAndSettle();
      expect(find.text('250 %'), findsOneWidget);
      await fixture.tap(tester, find.text('Ganze Seite'));
      expect(find.text('100 %'), findsOneWidget);
      for (var i = 0; i < 7; i++) {
        await fixture.tap(tester, plus);
      }
      expect(find.text('800 %'), findsOneWidget);
      expect(find.bySemanticsLabel('Vergrößerung 800 Prozent'), findsOneWidget);
      expect(tester.widget<IconButton>(plus).onPressed, isNull);
      expect(tester.widget<IconButton>(minus).onPressed, isNotNull);
      await fixture.tap(tester, find.byTooltip('Nächstes Foto'));
      expect(find.text('100 %'), findsOneWidget);
      expect(tester.widget<IconButton>(minus).onPressed, isNull);
      expect(tester.takeException(), isNull);
      semantics.dispose();
      await tester.pumpWidget(const SizedBox.shrink());
      state.dispose();
    });
  }
}
