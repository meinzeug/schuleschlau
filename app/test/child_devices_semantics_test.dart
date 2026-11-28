// Synthetic sessions only; no device logout is sent.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:schulpilot/child_account.dart';

import 'child_local_tools_ux88_test.dart' as fixture;

void main() {
  for (final (width, scale) in [
    (320.0, 1.0),
    (390.0, 1.0),
    (320.0, 2.0),
    (390.0, 2.0),
  ]) {
    testWidgets('Geräteaktionen sind einzeln benannt bei $width/$scale', (
      tester,
    ) async {
      final calls = <String>[];
      final state = fixture.account((request) async {
        calls.add('${request.method} ${request.url.path}');
        return fixture.reply([
          {'id': 'current', 'device': 'Mein Handy', 'current': true},
          {'id': 'a', 'device': 'Tablet', 'current': false},
          {'id': 'b', 'device': 'Tablet', 'current': false},
        ]);
      });
      final semantics = tester.ensureSemantics();
      await fixture.show(
        tester,
        ChildAccount(state),
        size: Size(width, 700),
        scale: scale,
      );
      final buttons = find.widgetWithText(OutlinedButton, 'Gerät abmelden');
      expect(buttons, findsNWidgets(2));
      await tester.ensureVisible(buttons.first);
      await tester.pumpAndSettle();
      expect(find.bySemanticsLabel('Gerät 2: Tablet abmelden'), findsOneWidget);
      await tester.ensureVisible(buttons.last);
      await tester.pumpAndSettle();
      expect(find.bySemanticsLabel('Gerät 3: Tablet abmelden'), findsOneWidget);
        await tester.tap(find.bySemanticsLabel('Gerät 3: Tablet abmelden'));
      await tester.pumpAndSettle();
      expect(find.text('Dieses Gerät abmelden?'), findsOneWidget);
      expect(calls.every((call) => call.startsWith('GET ')), isTrue);
      expect(tester.takeException(), isNull);
      semantics.dispose();
      await tester.pumpWidget(const SizedBox.shrink());
      state.dispose();
    });
  }
}
