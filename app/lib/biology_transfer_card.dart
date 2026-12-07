import 'dart:async';

import 'package:flutter/material.dart';

import 'api.dart';
import 'ui.dart';

/// Optional application of a known rule; never changes the original result.
class BiologyTransferCard extends StatefulWidget {
  final Api api;
  final String unitId;
  final bool Function() isCurrent;

  const BiologyTransferCard({
    required this.api,
    required this.unitId,
    required this.isCurrent,
    super.key,
  });

  @override
  State<BiologyTransferCard> createState() => _BiologyTransferCardState();
}

class _BiologyTransferCardState extends State<BiologyTransferCard> {
  String? prompt, previewToken, notice;
  List<String> options = const [];
  int? selected;
  Json? response;
  bool busy = false;

  String get endpoint =>
      '/units/${Uri.encodeComponent(widget.unitId)}/biology-transfer';
  bool owns((Object?, String?, int?) identity) =>
      mounted && widget.isCurrent() && widget.api.ownsRequest(identity);

  @override
  void initState() {
    super.initState();
    unawaited(load());
  }

  bool validResponse(Json value) =>
      value['option'] is int &&
      (value['option'] as int) >= 0 &&
      (value['option'] as int) < 3 &&
      value['correct'] is bool &&
      value['explanation'] is String;

  Future<void> load() async {
    final identity = widget.api.requestIdentity();
    try {
      final result = await widget.api.get('$endpoint-preview');
      if (!owns(identity)) return;
      final rawOptions = result['options'];
      final rawPrompt = result['prompt'];
      final token = result['preview_token'];
      final rawResponse = result['response'];
      if (rawPrompt is! String ||
          rawPrompt.isEmpty ||
          token is! String ||
          token.isEmpty ||
          rawOptions is! List ||
          rawOptions.length != 3 ||
          rawOptions.any((value) => value is! String || value.isEmpty) ||
          (rawResponse != null &&
              (rawResponse is! Json || !validResponse(rawResponse)))) {
        setState(() => prompt = null);
        return;
      }
      setState(() {
        prompt = rawPrompt;
        previewToken = token;
        options = rawOptions.cast<String>();
        response = rawResponse as Json?;
        selected = response?['option'] as int?;
        notice = null;
      });
    } catch (error) {
      if (!owns(identity)) return;
      // Unavailable/disabled must not add an empty card to an ordinary round.
      if (error is ApiError && [401, 403, 404].contains(error.status)) {
        setState(() => prompt = null);
      } else if (prompt != null) {
        setState(
          () => notice = 'Die Folgeaufgabe konnte nicht geladen werden.',
        );
      }
    }
  }

  Future<void> submit() async {
    final identity = widget.api.requestIdentity();
    final index = selected;
    final token = previewToken;
    if (!owns(identity) ||
        index == null ||
        token == null ||
        busy ||
        response != null) {
      return;
    }
    setState(() {
      busy = true;
      notice = null;
    });
    try {
      final result = await widget.api.post('$endpoint-answer', {
        'preview_token': token,
        'option': index,
      });
      if (!owns(identity)) return;
      if (!validResponse(result) || result['option'] != index) {
        await load();
        return;
      }
      setState(() => response = result);
    } catch (error) {
      if (!owns(identity)) return;
      if (error is ApiError && [401, 403, 404, 409].contains(error.status)) {
        await load();
      } else {
        setState(
          () => notice =
              'Die Antwort konnte nicht bestätigt werden. Versuche es erneut.',
        );
      }
    } finally {
      if (owns(identity)) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final question = prompt;
    final saved = response;
    if (!widget.isCurrent() || question == null) return const SizedBox.shrink();
    return Panel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          heading('Probier es in einer neuen Situation'),
          const SizedBox(height: 8),
          Text(question),
          if (saved == null) ...[
            const SizedBox(height: 8),
            RadioGroup<int>(
              groupValue: selected,
              onChanged: (value) {
                if (!busy && widget.isCurrent()) {
                  setState(() => selected = value);
                }
              },
              child: Column(
                children: [
                  for (var index = 0; index < options.length; index++)
                    RadioListTile<int>(
                      title: Text(options[index]),
                      value: index,
                      enabled: !busy,
                      contentPadding: EdgeInsets.zero,
                    ),
                ],
              ),
            ),
            if (notice != null)
              Semantics(liveRegion: true, child: Text(notice!)),
            Align(
              alignment: AlignmentDirectional.centerStart,
              child: FilledButton(
                onPressed: busy || selected == null ? null : submit,
                child: Text(busy ? 'Speichert …' : 'Folgeantwort prüfen'),
              ),
            ),
          ] else ...[
            const SizedBox(height: 8),
            Semantics(
              liveRegion: true,
              child: Text(
                saved['correct'] == true
                    ? 'Das stimmt!'
                    : 'Das passt noch nicht.',
              ),
            ),
            Text('Deine Folgeantwort: ${options[saved['option'] as int]}'),
            Text(saved['explanation'] as String),
          ],
          const SizedBox(height: 8),
          const Text('Dein Ergebnis aus der vorherigen Runde bleibt gleich.'),
        ],
      ),
    );
  }
}
