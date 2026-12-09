import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:schulpilot/math_content.dart';
import 'package:schulpilot/scientific_notation.dart';

import 'learning_room_test.dart' as room;
import 'render_fonts.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(loadFormulaFonts);
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));
  const prompt =
      r'Ergänze ein Vergleichszeichen: \(\frac{3}{5}\;\text{___}\;\frac{1}{2}\). Wähle <, > oder =.';

  testWidgets('A count in a fraction prompt accepts a single number', (
    t,
  ) async {
    const prompt =
        'Jetzt andersherum: Du hast 2 Ganze und 1/4. '
        'Wie viele Teile der Größe 1/4 sind das insgesamt?';
    final question = room.question('count', type: 'short')
      ..['prompt'] = prompt
      ..['input_kind'] = 'number';
    expect(expectsFraction(question), isFalse);
    expect(expectsFraction({...question}..remove('input_kind')), isTrue);
    final server = room.SavedRound(questions: [question]);
    final harness = await room.openRound(t, server, textScale: 2);
    t.view.physicalSize = const Size(390, 844);
    await t.pumpAndSettle();
    expect(find.byType(FractionAnswerInput), findsNothing);
    final field = find.byKey(const ValueKey('answer-count'));
    expect(
      t.widget<TextField>(field).keyboardType,
      TextInputType.numberWithOptions(decimal: true, signed: true),
    );
    await t.enterText(field, '9');
    await t.pumpAndSettle();
    await room.tapText(t, 'Antwort prüfen');
    expect(server.answers, 1);
    expect(t.takeException(), isNull);
    await harness.close();
  });

  for (final (width, scale) in [
    (320.0, 1.0),
    (390.0, 1.0),
    (320.0, 2.0),
    (390.0, 2.0),
  ]) {
    testWidgets('Bruchnenner erklärt gesperrte Eingabe bei $width/$scale', (
      t,
    ) async {
      final question = room.question('fraction', type: 'short')
        ..['prompt'] = 'Berechne 2 mal 3/4. Gib das Ergebnis als vollständig gekürzten Bruch in der Form Zähler/Nenner an.'
        ..['options'] = <String>[];
      final server = room.SavedRound(questions: [question]);
      final harness = await room.openRound(t, server, textScale: scale);
      t.view.physicalSize = Size(width, 844);
      await t.pumpAndSettle();
      await t.enterText(find.widgetWithText(TextField, 'Zähler'), '1');
      await t.enterText(find.widgetWithText(TextField, 'Nenner'), '00');
      await t.pumpAndSettle();
      expect(find.text('Der Nenner muss größer als 0 sein.'), findsOneWidget);
      expect(
        t
            .widget<FilledButton>(
              find.byKey(const ValueKey('learning-primary-action')),
            )
            .onPressed,
        isNull,
      );
      await t.enterText(find.widgetWithText(TextField, 'Nenner'), '02');
      await t.pumpAndSettle();
      expect(
        find.text('Schreibe den Nenner ohne Null am Anfang.'),
        findsOneWidget,
      );
      await t.enterText(find.widgetWithText(TextField, 'Nenner'), '2');
      await t.pumpAndSettle();
      expect(
        t
            .widget<FilledButton>(
              find.byKey(const ValueKey('learning-primary-action')),
            )
            .onPressed,
        isNotNull,
      );
      await room.tapText(t, 'Mit / tippen');
      await t.enterText(
        find.widgetWithText(TextField, 'Dein Bruch mit /'),
        '1/0',
      );
      await t.pumpAndSettle();
      expect(find.text('Der Nenner muss größer als 0 sein.'), findsOneWidget);
      expect(
        t
            .widget<FilledButton>(
              find.byKey(const ValueKey('learning-primary-action')),
            )
            .onPressed,
        isNull,
      );
      await t.enterText(
        find.widgetWithText(TextField, 'Dein Bruch mit /'),
        '1/02',
      );
      await t.pumpAndSettle();
      expect(
        find.text('Schreibe den Nenner ohne Null am Anfang.'),
        findsOneWidget,
      );
      await t.enterText(
        find.widgetWithText(TextField, 'Dein Bruch mit /'),
        '1/2',
      );
      await t.pumpAndSettle();
      expect(find.text('Der Nenner muss größer als 0 sein.'), findsNothing);
      expect(server.answers, 0);
      expect(t.takeException(), isNull);
      await harness.close();
    });
  }

  for (final (width, scale) in [
    (320.0, 1.0),
    (390.0, 1.0),
    (320.0, 2.0),
    (390.0, 2.0),
  ]) {
    testWidgets('Bruchschreibweise erklärt offene Eingaben bei $width/$scale', (
      t,
    ) async {
      final question = room.question('fraction', type: 'short')
        ..['prompt'] = 'Berechne 2 mal 3/4. Gib das Ergebnis als vollständig gekürzten Bruch in der Form Zähler/Nenner an.'
        ..['options'] = <String>[];
      final server = room.SavedRound(questions: [question]);
      final harness = await room.openRound(t, server, textScale: scale);
      t.view.physicalSize = Size(width, 844);
      await t.pumpAndSettle();
      expect(
        find.text('Gib für den Zähler eine ganze Zahl ein.'),
        findsNothing,
      );
      await t.enterText(find.widgetWithText(TextField, 'Zähler'), '--2');
      await t.enterText(find.widgetWithText(TextField, 'Nenner'), '3');
      await t.pumpAndSettle();
      expect(
        find.text('Gib für den Zähler eine ganze Zahl ein.'),
        findsOneWidget,
      );
      expect(
        t
            .widget<FilledButton>(
              find.byKey(const ValueKey('learning-primary-action')),
            )
            .onPressed,
        isNull,
      );
      await room.tapText(t, 'Mit / tippen');
      final slash = find.widgetWithText(TextField, 'Dein Bruch mit /');
      await t.enterText(slash, '');
      await t.pumpAndSettle();
      expect(t.widget<TextField>(slash).decoration!.helperText, isNull);
      expect(t.widget<TextField>(slash).decoration!.errorText, isNull);
      await t.enterText(slash, '--2');
      await t.pumpAndSettle();
      expect(
        find.text('Gib für den Zähler eine ganze Zahl ein.'),
        findsOneWidget,
      );
      await t.enterText(slash, '1/');
      await t.pumpAndSettle();
      expect(find.text('Es fehlt noch der Nenner.'), findsOneWidget);
      expect(t.widget<TextField>(slash).decoration!.errorText, isNull);
      await t.enterText(slash, '1/2/3');
      await t.pumpAndSettle();
      expect(find.text('Ein Bruch hat nur einen Bruchstrich.'), findsOneWidget);
      await t.enterText(slash, '1/2');
      await t.pumpAndSettle();
      expect(find.text('Ein Bruch hat nur einen Bruchstrich.'), findsNothing);
      expect(
        t
            .widget<FilledButton>(
              find.byKey(const ValueKey('learning-primary-action')),
            )
            .onPressed,
        isNotNull,
      );
      expect(server.answers, 0);
      expect(t.takeException(), isNull);
      await harness.close();
    });
  }

  test('Only an explicit sign choice changes the answer control', () {
    expect(expectsComparisonSign({'type': 'short', 'prompt': prompt}), isTrue);
    expect(expectsFraction({'type': 'short', 'prompt': prompt}), isFalse);
    expect(
      expectsComparisonSign({'type': 'choice', 'prompt': prompt}),
      isFalse,
    );
    expect(
      expectsComparisonSign({
        'type': 'short',
        'prompt': 'Welcher Bruch ist größer: 1/2 oder 3/4?',
      }),
      isFalse,
    );
    expect(
      expectsFraction({
        'type': 'short',
        'prompt': 'Welcher Bruch ist größer: 1/2 oder 3/4?',
      }),
      isTrue,
    );
  });

  test('A requested numerator/denominator form uses a fraction input', () {
    expect(
      expectsFraction({
        'type': 'short',
        'prompt': 'Berechne 2 mal 3/4. Gib das Ergebnis als vollständig gekürzten Bruch in der Form Zähler/Nenner an.',
      }),
      isTrue,
    );
    expect(
      expectsFraction({
        'type': 'short',
        'prompt': 'Ein Ganzes ist in 10 gleich große Teile geteilt. 1 Teil ist ausgewählt. Welchen Bruch beschreibt das? Schreibe Zähler/Nenner.',
      }),
      isTrue,
    );
    expect(
      expectsFraction({
        'type': 'short',
        'prompt': 'Wie lautet der Zähler des Bruchs in der Form Zähler/Nenner?',
      }),
      isFalse,
    );
    expect(
      expectsFraction({
        'type': 'short',
        'prompt': 'Berechne 2 mal 3/8. Gib das Ergebnis als vollständig gekürzten Bruch an.',
      }),
      isTrue,
    );
  });

  testWidgets('Explicit fraction form can be answered in the learning round', (
    t,
  ) async {
    final question = room.question('fraction', type: 'short')
      ..['prompt'] = 'Berechne 2 mal 3/4. Gib das Ergebnis als vollständig gekürzten Bruch in der Form Zähler/Nenner an.'
      ..['options'] = <String>[];
    final server = room.SavedRound(questions: [question]);
    server.expected['fraction'] = '3/2';
    final harness = await room.openRound(t, server);
    expect(find.byType(FractionAnswerInput), findsOneWidget);
    await t.enterText(find.widgetWithText(TextField, 'Zähler'), '3');
    await t.enterText(find.widgetWithText(TextField, 'Nenner'), '2');
    await room.tapText(t, 'Antwort prüfen');
    expect(server.answers, 1);
    expect(find.text('Richtig!'), findsOneWidget);
    await harness.close();
  });

  testWidgets(
    'Instruction to write numerator/denominator offers the fraction input',
    (t) async {
      final question = room.question('fraction2', type: 'short')
        ..['prompt'] = 'Ein Ganzes ist in 10 gleich große Teile geteilt. 1 Teil ist ausgewählt. Welchen Bruch beschreibt das? Schreibe Zähler/Nenner.'
        ..['options'] = <String>[];
      final server = room.SavedRound(questions: [question]);
      server.expected['fraction2'] = '1/10';
      final harness = await room.openRound(t, server);
      expect(find.byType(FractionAnswerInput), findsOneWidget);
      await t.enterText(find.widgetWithText(TextField, 'Zähler'), '1');
      await t.enterText(find.widgetWithText(TextField, 'Nenner'), '10');
      await room.tapText(t, 'Antwort prüfen');
      expect(server.answers, 1);
      expect(find.text('Richtig!'), findsOneWidget);
      await harness.close();
    },
  );

  for (final scale in [1.0, 2.0]) {
    testWidgets('A sign answer can be selected and submitted at $scale', (
      t,
    ) async {
      final question = room.question('cmp', type: 'short')
        ..['prompt'] = prompt
        ..['options'] = <String>[];
      final server = room.SavedRound(questions: [question]);
      server.expected['cmp'] = '>';
      final harness = await room.openRound(t, server, textScale: scale);
      expect(find.byType(ComparisonSignAnswerInput), findsOneWidget);
      expect(find.byType(FractionAnswerInput), findsNothing);
      for (final sign in ['<', '=', '>']) {
        final chip = find.widgetWithText(ChoiceChip, sign);
        expect(t.getSize(chip).shortestSide, greaterThanOrEqualTo(48));
      }
      expect(find.byTooltip('Formel als Text'), findsNothing);
      expect(
        spokenFormula(r'\frac{3}{5}\;\text{___}\;\frac{1}{2}'),
        contains('Lücke'),
      );
      expect(
        spokenFormula(r'\frac{3}{5}\;\text{___}\;\frac{1}{2}'),
        isNot(contains('Index')),
      );
      await room.tapText(t, '>');
      await room.tapText(t, 'Antwort prüfen');
      expect(server.answers, 1);
      expect(find.text('Richtig!'), findsOneWidget);
      expect(t.takeException(), isNull);
      await harness.close();
    });
  }
}
