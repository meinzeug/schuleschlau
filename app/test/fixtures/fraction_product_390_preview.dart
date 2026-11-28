// Standalone browser preview: synthetic, already-disclosed solution; no API.
// flutter build web --no-pub -t test/fixtures/fraction_product_390_preview.dart
import 'package:flutter/material.dart';
import 'package:schulpilot/learning_explanation.dart';
import 'package:schulpilot/ui.dart';

void main() => runApp(const _Preview());

class _Preview extends StatelessWidget {
  const _Preview();

  @override
  Widget build(BuildContext context) {
    final step = <String, dynamic>{
      'id': 'synthetic-product-solution',
      'reference': {'id': 'math.fraction.integer_product', 'version': 1},
      'disclosure': 'solution',
      'text':
          'Multipliziere den Zähler: 6 · 5 = 30. Der Nenner bleibt 9. '
          'Das Ergebnis ist 30/9; die Abbildung zeigt 3 Ganze und 3/9.',
      'presentation': {
        'version': 1,
        'evidence_kind': 'knowledge',
        'blocks': [
          for (final n in [9, 9, 9, 3])
            {
              'kind': 'fraction',
              'title': n == 9 ? 'Ein Ganzes' : 'Verbleibender Bruchteil',
              'disclosure': 'solution',
              'numbers': [n, 9],
              'labels': <String>[],
              'connections': <dynamic>[],
              'marks': <dynamic>[],
              'unit': '',
              'variant': '',
            },
        ],
      },
    };
    return MaterialApp(
      theme: appTheme(brightness: Brightness.dark),
      home: Scaffold(
        body: Center(
          child: AlertDialog(
            insetPadding: const EdgeInsets.all(12),
            titlePadding: const EdgeInsets.fromLTRB(12, 16, 12, 0),
            contentPadding: const EdgeInsets.fromLTRB(12, 12, 12, 0),
            title: const Text('Kurz erklärt'),
            content: SizedBox(
              width: 720,
              child: SingleChildScrollView(
                padding: const EdgeInsets.only(right: 8),
                child: LearningExplanation(
                  text: 'Künstliche Beispielaufgabe: Die Antwort wurde abgegeben.',
                  steps: [step],
                  sourceKey: 'synthetic-product-preview',
                ),
              ),
            ),
            actions: [
              TextButton(onPressed: () {}, child: const Text('Weiter üben')),
            ],
          ),
        ),
      ),
    );
  }
}
