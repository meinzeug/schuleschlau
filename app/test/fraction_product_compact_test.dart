// Only synthetic saved product graphics. No learner data or provider calls.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:schulpilot/api.dart';
import 'package:schulpilot/fraction_composition_widget.dart';
import 'package:schulpilot/fraction_explorer.dart';
import 'package:schulpilot/learning_explanation.dart';

import 'fraction_composition_127_test.dart' as composition;
import 'saved_visual_explanation_107_test.dart' as visual;

Json product({int wholes = 3, int rest = 3, int denominator = 9}) =>
    composition.composition(
      wholes: wholes,
      rest: rest,
      denominator: denominator,
    )..['reference'] = {'id': 'math.fraction.integer_product', 'version': 1};

Widget explained(Json step) => LearningExplanation(
  text: 'Die gespeicherte Erklärung.',
  steps: [step],
  sourceKey: 'synthetic-product',
);

void main() {
  testWidgets('product 30/9 is compact, exact and accessible at 390px', (
    tester,
  ) async {
    final semantics = tester.ensureSemantics();
    try {
      await visual.mount(tester, explained(product()), width: 390);
      expect(find.byType(FractionCompositionWidget), findsOneWidget);
      expect(find.byType(FractionExplorer), findsNothing);
      expect(find.text('30 Neuntel = 3 Ganze + 3 Neuntel'), findsOneWidget);
      for (var i = 0; i < 4; i++) {
        final part = find.byKey(ValueKey('fraction-composition-part-$i'));
        expect(part, findsOneWidget);
        expect(tester.getRect(part).right, lessThanOrEqualTo(390));
      }
      expect(
        find.bySemanticsLabel('30 Neuntel sind 3 Ganze und 3 Neuntel'),
        findsOneWidget,
      );
      expect(
        find.bySemanticsLabel('3 Neuntel: 3 von 9 Teilen markiert.'),
        findsOneWidget,
      );
      expect(
        tester
            .getSize(find.byKey(const ValueKey('fraction-composition')))
            .height,
        lessThan(500),
      );
      final toggle = find.byKey(const ValueKey('fraction-composition-toggle'));
      await tester.ensureVisible(toggle);
      await tester.tap(toggle);
      await tester.pumpAndSettle();
      expect(find.text('30 Neuntel = 3 Ganze + 3 Neuntel'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('fraction-composition-tile-29')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('fraction-composition-tile-30')),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    } finally {
      semantics.dispose();
    }
  });

  testWidgets('four whole products and large text remain correctly grouped', (
    tester,
  ) async {
    await visual.mount(
      tester,
      explained(product(wholes: 4, rest: 0, denominator: 3)),
      width: 320,
      scale: 2,
    );
    expect(find.text('12 Drittel = 4 Ganze'), findsOneWidget);
    expect(
      find.byKey(const ValueKey('fraction-composition-part-3')),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  test('only the disclosed exact product recipe and valid sequence group', () {
    expect(FractionCompositionWidget.supports(product()), isTrue);
    expect(
      FractionCompositionWidget.supports(product(wholes: 4, rest: 0)),
      isTrue,
    );
    final invalid = <Json>[
      product()..['disclosure'] = 'given',
      product()..['reference']['version'] = 2,
      product()..['reference']['id'] = 'math.fraction.part_whole',
      product()..['presentation']['blocks'][0]['disclosure'] = 'hint1',
      product()..['presentation']['blocks'][3]['numbers'] = [3, 8],
      product()..['presentation']['blocks'][0]['numbers'] = [3, 9],
      product()..['presentation']['blocks'][3]['numbers'] = [10, 9],
      product(wholes: 4, rest: 1),
      product(wholes: 0, rest: 3),
    ];
    for (final step in invalid) {
      expect(FractionCompositionWidget.supports(step), isFalse);
    }
  });

  testWidgets('proper product remains a single existing fraction explorer', (
    tester,
  ) async {
    await visual.mount(
      tester,
      explained(product(wholes: 0, rest: 3, denominator: 7)),
    );
    expect(find.byType(FractionCompositionWidget), findsNothing);
    expect(find.byType(FractionExplorer), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
