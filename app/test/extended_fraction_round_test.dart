import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import 'learning_room_test.dart' as room;

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  for (final count in [3, 4, 5]) {
    testWidgets(
      'a saved $count-question round resumes and shows every question',
      (tester) async {
        const fractions = ['5/2', '7/2', '4/3', '5/3', '8/3'];
        const answers = ['2 1/2', '3 1/2', '1 1/3', '1 2/3', '2 2/3'];
        final scale = count == 4 ? 2.0 : 1.0;
        final server = room.SavedRound(
          questions: [
            for (var index = 0; index < count; index++)
              room.question('q${index + 1}', type: 'short')
                ..['prompt'] =
                    'Schreibe ${fractions[index]} als gemischte Zahl.'
                ..['options'] = <String>[],
          ],
        );
        server.value['subject'] = 'Mathematik';
        server.value['topic'] = 'Gemischte Zahlen';
        for (var index = 0; index < count; index++) {
          server.expected['q${index + 1}'] = answers[index];
        }
        var harness = await room.openRound(tester, server, textScale: scale);

        for (var index = 0; index < count; index++) {
          expect(
            find.text('Üben · Aufgabe ${index + 1} von $count'),
            findsWidgets,
          );
          expect(
            find.text('Schreibe ${fractions[index]} als gemischte Zahl.'),
            findsOneWidget,
          );
          final field = find.byType(TextField).first;
          await tester.ensureVisible(field);
          await tester.pumpAndSettle();
          await tester.enterText(field, answers[index]);
          await room.tapText(tester, 'Antwort prüfen');
          await room.tapText(
            tester,
            index == count - 1 ? 'Ergebnis ansehen' : 'Weiter',
          );
          if (index == 1) {
            await harness.close();
            harness = await room.openRound(tester, server, textScale: scale);
            expect(server.answers, 2);
            expect(server.acknowledgements, 2);
          }
        }

        expect(server.answers, count);
        expect(server.acknowledgements, count);
        expect(find.text('Runde geschafft!'), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  }
}
