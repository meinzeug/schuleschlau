import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'learning_room_test.dart' as room;

Finder field(String label) => find.byWidgetPredicate(
  (widget) => widget is TextField && widget.decoration?.labelText == label,
);

void main() {
  for (final (width, scale) in [
    (320.0, 1.0),
    (411.0, 1.0),
    (320.0, 1.8),
    (1280.0, 1.0),
  ]) {
    testWidgets(
      'The first digit keeps the denominator tappable at $width / $scale',
      (tester) async {
        final q = room.question('part', type: 'short')
          ..['prompt'] = 'Zwei von fünf Teilen. Schreibe Zähler/Nenner.';
        final server = room.SavedRound(questions: [q]);
        await room.openRound(tester, server, height: 1150, textScale: scale);
        tester.view.physicalSize = Size(width, 1150);
        tester.view.viewInsets = const FakeViewPadding(bottom: 280);
        addTearDown(tester.view.resetViewInsets);
        await tester.pumpAndSettle();

        final numerator = field('Zähler');
        final denominator = field('Nenner');
        await tester.showKeyboard(numerator);
        await tester.pumpAndSettle();
        if (denominator.hitTestable().evaluate().isEmpty) {
          await Scrollable.ensureVisible(
            tester.element(denominator),
            alignment: 0.7,
          );
          await tester.pumpAndSettle();
        }
        final first = tester.getRect(numerator);
        final next = tester.getRect(denominator);
        expect(denominator.hitTestable(), findsOneWidget);
        await tester.enterText(numerator, '2');
        await tester.pumpAndSettle();
        expect(tester.getRect(numerator), first);
        expect(tester.getRect(denominator), next);

        await tester.tapAt(next.center);
        await tester.pumpAndSettle();
        tester.testTextInput.enterText('5');
        await tester.pumpAndSettle();
        String value(Finder f) => tester.widget<TextField>(f).controller!.text;
        expect(value(numerator), '2');
        expect(value(denominator), '5');
        final reset = find.text('Eingabe zurücksetzen');
        expect(tester.getTopLeft(reset).dy, greaterThan(next.bottom));
        await room.tapText(tester, 'Eingabe zurücksetzen');
        expect(value(numerator), isEmpty);
        expect(value(denominator), isEmpty);
        await room.tapText(tester, 'Eingabe wiederherstellen');
        expect(value(numerator), '2');
        expect(value(denominator), '5');
        expect(server.answers, 0);
        expect(tester.takeException(), isNull);
      },
    );
  }
}
