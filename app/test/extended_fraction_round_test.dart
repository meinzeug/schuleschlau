import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import 'learning_room_test.dart' as room;

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  testWidgets('a saved five-question round resumes and shows every question', (
    tester,
  ) async {
    const fractions = ['5/2', '7/2', '4/3', '5/3', '8/3'];
    const answers = ['2 1/2', '3 1/2', '1 1/3', '1 2/3', '2 2/3'];
    final server = room.SavedRound(
      questions: [
        for (var index = 0; index < fractions.length; index++)
          room.question('q${index + 1}', type: 'short')
            ..['prompt'] = 'Schreibe ${fractions[index]} als gemischte Zahl.'
            ..['options'] = <String>[],
      ],
    );
    server.value['subject'] = 'Mathematik';
    server.value['topic'] = 'Gemischte Zahlen';
    for (var index = 0; index < answers.length; index++) {
      server.expected['q${index + 1}'] = answers[index];
    }
    var harness = await room.openRound(tester, server);

    for (var index = 0; index < fractions.length; index++) {
      expect(find.text('Üben · Aufgabe ${index + 1} von 5'), findsWidgets);
      expect(
        find.text('Schreibe ${fractions[index]} als gemischte Zahl.'),
        findsOneWidget,
      );
      await tester.enterText(find.byType(TextField).first, answers[index]);
      await room.tapText(tester, 'Antwort prüfen');
      await room.tapText(
        tester,
        index == fractions.length - 1 ? 'Ergebnis ansehen' : 'Weiter',
      );
      if (index == 1) {
        await harness.close();
        harness = await room.openRound(tester, server);
        expect(server.answers, 2);
      }
    }

    expect(server.answers, 5);
    expect(server.acknowledgements, 5);
    expect(find.text('Runde geschafft!'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
