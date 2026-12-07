import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:schulpilot/subject_graphic.dart';

Map<String, dynamic> circuit(String variant) => {
  'kind': 'circuit',
  'title': 'Stromkreis',
  'disclosure': 'solution',
  'labels': ['Batterie', 'Lampe', 'Leitungen', 'Schalter'],
  'numbers': <num>[],
  'variant': variant,
};

void main() {
  testWidgets('contact and bulb rays agree in the painted diagram', (
    tester,
  ) async {
    await tester.runAsync(() async {
      const width = 300, height = 220;
      for (final (variant, closed) in [('open', false), ('closed', true)]) {
        final recorder = ui.PictureRecorder();
        SubjectVectorPainter(
          circuit(variant),
          Colors.black,
          1,
          null,
        ).paint(Canvas(recorder), const Size(300, 220));
        final picture = recorder.endRecording();
        final image = await picture.toImage(width, height);
        final data = (await image.toByteData())!;
        image.dispose();
        picture.dispose();

        bool paintedNear(int x, int y) => [
          for (var dy = -1; dy <= 1; dy++)
            for (var dx = -1; dx <= 1; dx++)
              data.getUint8(((y + dy) * width + x + dx) * 4 + 3),
        ].any((alpha) => alpha > 127);

        expect(paintedNear(150, 45), closed, reason: 'contact bridge');
        expect(paintedNear(150, 31), !closed, reason: 'raised open lever');
        expect(paintedNear(201, 155), closed, reason: 'rays above the bulb');
        expect(paintedNear(201, 185), isTrue, reason: 'bulb present in both');
      }
    });
  });

  testWidgets('solution circuit and its spoken state stay out until shown', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(390, 844);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final semantics = tester.ensureSemantics();

    final solutionOn = RegExp('Leitung ist verbunden und die Lampe leuchtet');
    final solutionOff = RegExp(
      'Leitung ist unterbrochen und die Lampe bleibt aus',
    );
    Future<void> mount(String variant, Set<String> stages) async {
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SubjectPresentation({
              'version': 1,
              'blocks': [circuit(variant)],
            }, stages: stages),
          ),
        ),
      );
    }

    try {
      await mount('closed', {'given'});
      expect(find.byType(SubjectGraphic), findsNothing);
      expect(find.bySemanticsLabel(solutionOn), findsNothing);
      expect(find.bySemanticsLabel(solutionOff), findsNothing);

      await mount('closed', {'solution'});
      expect(find.byType(SubjectGraphic), findsOneWidget);
      expect(find.bySemanticsLabel(solutionOn), findsWidgets);
      expect(find.bySemanticsLabel(solutionOff), findsNothing);

      await mount('open', {'solution'});
      expect(find.bySemanticsLabel(solutionOn), findsNothing);
      expect(find.bySemanticsLabel(solutionOff), findsWidgets);
      expect(tester.takeException(), isNull);
    } finally {
      semantics.dispose();
    }
  });
}
