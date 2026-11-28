import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:schulpilot/learning_scene_player.dart';
import 'package:schulpilot/ui.dart';

// Exact public projection of testdata/biology_focused_scenes_synthetic.json.
final cases = jsonDecode(
  r'''[{"id":"water_roots","block":{"kind":"scene","title":"Wasser","disclosure":"solution","labels":["Wasser","Wurzeln"],"numbers":[],"connections":[],"marks":[],"unit":"","variant":"","scene":{"version":1,"layout":"row","objects":[{"id":"from","label":"Wasser","shape":"box","tone":"neutral"},{"id":"to","label":"Wurzeln","shape":"box","tone":"accent"}],"steps":[{"caption":"Wasser","placements":[{"object_id":"from","slot":0},{"object_id":"to","slot":1}],"highlight":["from"],"edges":[]},{"caption":"Wurzeln","placements":[{"object_id":"from","slot":0},{"object_id":"to","slot":1}],"highlight":["from","to"],"edges":[{"start":"from","end":"to","label":""}]}],"transition_ms":0},"text_probe":null,"lab":null}},{"id":"sugar_use","block":{"kind":"scene","title":"Zucker","disclosure":"solution","labels":["Zucker","Wachstum und Energie"],"numbers":[],"connections":[],"marks":[],"unit":"","variant":"","scene":{"version":1,"layout":"row","objects":[{"id":"from","label":"Zucker","shape":"box","tone":"neutral"},{"id":"to","label":"Wachstum und Energie","shape":"box","tone":"accent"}],"steps":[{"caption":"Zucker","placements":[{"object_id":"from","slot":0},{"object_id":"to","slot":1}],"highlight":["from"],"edges":[]},{"caption":"Wachstum und Energie","placements":[{"object_id":"from","slot":0},{"object_id":"to","slot":1}],"highlight":["from","to"],"edges":[{"start":"from","end":"to","label":""}]}],"transition_ms":0},"text_probe":null,"lab":null}},{"id":"light_pigment","block":{"kind":"scene","title":"Lichtenergie","disclosure":"solution","labels":["Lichtenergie","Blattfarbstoff"],"numbers":[],"connections":[],"marks":[],"unit":"","variant":"","scene":{"version":1,"layout":"row","objects":[{"id":"from","label":"Lichtenergie","shape":"box","tone":"neutral"},{"id":"to","label":"Blattfarbstoff","shape":"box","tone":"accent"}],"steps":[{"caption":"Lichtenergie","placements":[{"object_id":"from","slot":0},{"object_id":"to","slot":1}],"highlight":["from"],"edges":[]},{"caption":"Blattfarbstoff","placements":[{"object_id":"from","slot":0},{"object_id":"to","slot":1}],"highlight":["from","to"],"edges":[{"start":"from","end":"to","label":""}]}],"transition_ms":0},"text_probe":null,"lab":null}},{"id":"water_stem","block":{"kind":"scene","title":"Stängel","disclosure":"solution","labels":["Stängel","Blätter"],"numbers":[],"connections":[],"marks":[],"unit":"","variant":"","scene":{"version":1,"layout":"row","objects":[{"id":"from","label":"Stängel","shape":"box","tone":"neutral"},{"id":"to","label":"Blätter","shape":"box","tone":"accent"}],"steps":[{"caption":"Stängel","placements":[{"object_id":"from","slot":0},{"object_id":"to","slot":1}],"highlight":["from"],"edges":[]},{"caption":"Blätter","placements":[{"object_id":"from","slot":0},{"object_id":"to","slot":1}],"highlight":["from","to"],"edges":[{"start":"from","end":"to","label":"Wasser"}]}],"transition_ms":0},"text_probe":null,"lab":null}}]''',
) as List<dynamic>;

void main() {
  for (final row in cases) {
    testWidgets('synthetic ${row['id']} fits and changes state at 390px', (
      tester,
    ) async {
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = const Size(390, 844);
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final block = Map<String, dynamic>.from(row['block'] as Map);
      await tester.pumpWidget(
        MaterialApp(
          theme: appTheme(brightness: Brightness.dark),
          home: Scaffold(
            body: SingleChildScrollView(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: LearningScenePlayer(block),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.byType(LearningScenePlayer), findsOneWidget);
      expect(find.text('Schritt 1 von 2'), findsOneWidget);
      final next = find.byKey(const ValueKey('scene-direct-step-1'));
      await tester.ensureVisible(next);
      await tester.tap(next);
      await tester.pumpAndSettle();
      expect(find.text('Schritt 2 von 2'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }
}
