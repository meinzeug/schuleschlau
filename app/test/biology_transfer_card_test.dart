import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:schulpilot/api.dart';
import 'package:schulpilot/biology_transfer_card.dart';
import 'package:schulpilot/ui.dart';

http.Response jsonResponse(Json data, [int status = 200]) => http.Response(
  jsonEncode(data),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

const proposal = {
  'prompt': 'Bei welcher Pflanze ist Fotosynthese möglich?',
  'options': ['Bei beiden.', 'Bei der hellen.', 'Bei der dunklen.'],
  'preview_token': 'local-fixture',
};
const saved = {
  'option': 1,
  'correct': true,
  'explanation': 'Ohne Licht läuft die Fotosynthese nicht ab.',
};

Future<void> settleTransfer(WidgetTester tester) async {
  for (var index = 0; index < 6; index++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
  await tester.pumpAndSettle();
}

Widget surface(Api api, {Key? key, bool Function()? current}) => MaterialApp(
  theme: appTheme(),
  home: Scaffold(
    body: SingleChildScrollView(
      child: BiologyTransferCard(
        key: key,
        api: api,
        unitId: 'fixture',
        isCurrent: current ?? () => true,
      ),
    ),
  ),
);

void main() {
  testWidgets('child chooses explicitly and reopens the saved result', (
    tester,
  ) async {
    var posts = 0, gets = 0;
    final api = Api(
      base: 'https://test.invalid/api',
      client: MockClient((request) async {
        if (request.method == 'GET') {
          gets++;
          return jsonResponse({...proposal, if (posts == 1) 'response': saved});
        }
        expect(request.url.path, '/api/units/fixture/biology-transfer-answer');
        expect(jsonDecode(request.body), {
          'preview_token': 'local-fixture',
          'option': 1,
        });
        posts++;
        return jsonResponse(saved);
      }),
    );
    await tester.pumpWidget(surface(api, key: const ValueKey('first')));
    await settleTransfer(tester);
    expect(gets, 1);
    expect(find.text(proposal['prompt'] as String), findsOneWidget);
    final submit = find.widgetWithText(FilledButton, 'Folgeantwort prüfen');
    expect(tester.widget<FilledButton>(submit).onPressed, isNull);
    expect(find.text(saved['explanation'] as String), findsNothing);
    await tester.tap(find.text('Bei der hellen.'));
    await settleTransfer(tester);
    await tester.tap(submit);
    await settleTransfer(tester);
    expect(posts, 1);
    expect(find.text('Das stimmt!'), findsOneWidget);
    expect(find.text(saved['explanation'] as String), findsOneWidget);
    await tester.pumpWidget(surface(api, key: const ValueKey('second')));
    await settleTransfer(tester);
    expect(find.text('Deine Folgeantwort: Bei der hellen.'), findsOneWidget);
    expect(submit, findsNothing);
    expect(posts, 1);
  });

  testWidgets('an unavailable transfer adds nothing to the original result', (
    tester,
  ) async {
    final api = Api(
      base: 'https://test.invalid/api',
      client: MockClient(
        (_) async => jsonResponse({'detail': 'Unavailable'}, 404),
      ),
    );
    await tester.pumpWidget(surface(api));
    await settleTransfer(tester);
    expect(find.text('Probier es in einer neuen Situation'), findsNothing);
  });
}
