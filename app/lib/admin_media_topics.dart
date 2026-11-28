import 'package:flutter/material.dart';

import 'api.dart';
import 'ui.dart';

/// Explicit editing of shared, sourced curriculum mappings only.
class AdminMediaTopics extends StatefulWidget {
  final AppState state;
  final String resourceId;
  final int resourceRevision;
  final bool Function() parentCurrent;
  const AdminMediaTopics({
    super.key,
    required this.state,
    required this.resourceId,
    required this.resourceRevision,
    required this.parentCurrent,
  });

  @override
  State<AdminMediaTopics> createState() => _AdminMediaTopicsState();
}

bool _topicId(Object? value) =>
    value is String && RegExp(r'^[A-Za-z0-9._:-]{1,140}$').hasMatch(value);
bool _digest(Object? value) =>
    value is String && RegExp(r'^[a-f0-9]{64}$').hasMatch(value);

class _AdminMediaTopicsState extends State<AdminMediaTopics> {
  late final Json? owner;
  late final String? ownerToken, ownerFamily;
  late final (Object?, String?, int?) identity;
  final search = TextEditingController();
  final lower = TextEditingController();
  final upper = TextEditingController();
  final sectionKey = GlobalKey();
  final previewKey = GlobalKey();
  Json? assignments, results, preview;
  String? selected, error, notice, assignmentCursor, searchCursor, query;
  final assignmentPrevious = <String?>[], searchPrevious = <String?>[];
  bool expanded = false,
      busy = false,
      writing = false,
      paused = false,
      routeCovered = false;
  int generation = 0;
  DialogRoute<bool>? confirmation;

  bool get sameOwner =>
      mounted &&
      owner != null &&
      widget.state.isAdmin &&
      identical(widget.state.user, owner) &&
      widget.state.api.token == ownerToken &&
      widget.state.familyId == ownerFamily;
  bool get current =>
      sameOwner &&
      !paused &&
      !widget.state.authenticationPending &&
      widget.state.api.ownsRequest(identity) &&
      widget.parentCurrent();
  bool get visible => current && ModalRoute.of(context)?.isCurrent != false;
  String get resourcePath =>
      '/admin/media-explorer/${widget.resourceId}/topics';
  String topicPath(String id) => '$resourcePath/${Uri.encodeComponent(id)}';

  @override
  void initState() {
    super.initState();
    owner = widget.state.user;
    ownerToken = widget.state.api.token;
    ownerFamily = widget.state.familyId;
    identity = widget.state.api.requestIdentity();
    paused = widget.state.authenticationPending;
    widget.state.addListener(accountChanged);
    widget.state.authenticationChanges.addListener(authenticationChanged);
  }

  void closeConfirmation() {
    final route = confirmation;
    confirmation = null;
    if (route?.isActive == true) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (route!.isActive) route.navigator?.removeRoute(route);
      });
      WidgetsBinding.instance.ensureVisualUpdate();
    }
  }

  void invalidate() {
    generation++;
    closeConfirmation();
    search.clear();
    lower.clear();
    upper.clear();
    if (!mounted) return;
    setState(() {
      assignments = results = preview = null;
      selected = error = notice = query = assignmentCursor = searchCursor =
          null;
      assignmentPrevious.clear();
      searchPrevious.clear();
      expanded = busy = writing = false;
      paused = true;
    });
  }

  void accountChanged() {
    if (!sameOwner) invalidate();
  }

  void authenticationChanged() => invalidate();

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final covered = ModalRoute.of(context)?.isCurrent == false;
    if (covered && !routeCovered && busy) {
      generation++;
      if (writing) {
        assignments = preview = null;
        selected = null;
        error = 'Der Speicherstand ist unklar. Bitte lade die Zuordnungen neu.';
      }
      busy = writing = false;
    }
    routeCovered = covered;
  }

  @override
  void didUpdateWidget(covariant AdminMediaTopics oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.state, widget.state) ||
        oldWidget.resourceId != widget.resourceId ||
        oldWidget.resourceRevision != widget.resourceRevision) {
      oldWidget.state.removeListener(accountChanged);
      oldWidget.state.authenticationChanges.removeListener(
        authenticationChanged,
      );
      widget.state.addListener(accountChanged);
      widget.state.authenticationChanges.addListener(authenticationChanged);
      invalidate();
    }
  }

  @override
  void dispose() {
    generation++;
    closeConfirmation();
    widget.state.removeListener(accountChanged);
    widget.state.authenticationChanges.removeListener(authenticationChanged);
    search.dispose();
    lower.dispose();
    upper.dispose();
    super.dispose();
  }

  String failure(Object e, {bool write = false}) {
    if (e is ApiError && e.status == 409) {
      return 'Die Zuordnung oder Quelle hat sich geändert. Bitte lade sie neu.';
    }
    if (write && (e is! ApiError || e.status == 0 || e.status >= 500)) {
      return 'Der Speicherstand ist unklar. Bitte lade die Zuordnungen neu.';
    }
    if (e is ApiError && e.status == 422) {
      return 'Bitte wähle einen belegten Klassenbereich und eine passende Region.';
    }
    return 'Die Themen konnten nicht geladen werden. Bitte versuche es erneut.';
  }

  void showAt(GlobalKey key, int ticket) {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final target = key.currentContext;
      if (visible && ticket == generation && target != null) {
        Scrollable.ensureVisible(
          target,
          alignment: 0.05,
          duration: const Duration(milliseconds: 180),
        );
      }
    });
  }

  Future<void> loadAssignments({String? after, int navigation = 0}) async {
    if (!visible || busy) return;
    final ticket = ++generation;
    setState(() {
      busy = true;
      error = notice = null;
      preview = null;
      selected = null;
    });
    try {
      final params = <String, String>{'limit': '20'};
      if (after != null) params['after'] = after;
      final value = await widget.state.api.get(
        Uri(path: resourcePath, queryParameters: params).toString(),
      );
      if (!visible || ticket != generation) return;
      if (value['resource_revision'] != widget.resourceRevision ||
          value['items'] is! List) {
        setState(() {
          assignments = null;
          error = 'Das Medium hat sich geändert. Bitte öffne es erneut.';
        });
        return;
      }
      setState(() {
        if (navigation == 1) assignmentPrevious.add(assignmentCursor);
        if (navigation == -1 && assignmentPrevious.isNotEmpty) {
          assignmentPrevious.removeLast();
        }
        assignments = value;
        assignmentCursor = after;
      });
    } catch (e) {
      if (visible && ticket == generation) setState(() => error = failure(e));
    } finally {
      if (visible && ticket == generation) setState(() => busy = false);
    }
  }

  Future<void> findTopics({
    String? after,
    int navigation = 0,
    String? newQuery,
  }) async {
    if (!visible || busy) return;
    final searched = newQuery ?? query;
    if (searched == null || searched.trim().isEmpty) {
      setState(() {
        error = 'Bitte gib ein öffentliches Lehrplanthema ein.';
        results = preview = null;
        query = searchCursor = selected = null;
        searchPrevious.clear();
      });
      return;
    }
    final ticket = ++generation;
    setState(() {
      busy = true;
      error = notice = null;
      preview = null;
      selected = null;
      if (newQuery != null) {
        results = null;
        query = searchCursor = null;
        searchPrevious.clear();
      }
    });
    try {
      final params = <String, String>{'limit': '20', 'query': searched.trim()};
      if (after != null) params['cursor'] = after;
      final value = await widget.state.api.get(
        Uri(path: '/curriculum/topics', queryParameters: params).toString(),
      );
      if (!visible || ticket != generation) return;
      if (value['items'] is! List) throw ApiError('Ungültige Liste.');
      setState(() {
        if (newQuery != null) {
          searchPrevious.clear();
          query = searched.trim();
        }
        if (navigation == 1) searchPrevious.add(searchCursor);
        if (navigation == -1 && searchPrevious.isNotEmpty) {
          searchPrevious.removeLast();
        }
        results = value;
        searchCursor = after;
      });
    } catch (e) {
      if (visible && ticket == generation) setState(() => error = failure(e));
    } finally {
      if (visible && ticket == generation) setState(() => busy = false);
    }
  }

  Future<void> inspect(Object? id) async {
    if (!visible || busy || !_topicId(id)) return;
    final topic = id as String, ticket = ++generation;
    setState(() {
      busy = true;
      error = notice = null;
      preview = null;
      selected = topic;
      lower.clear();
      upper.clear();
    });
    try {
      final value = await widget.state.api.get(topicPath(topic));
      if (!visible || ticket != generation || selected != topic) return;
      if (value['resource_revision'] != widget.resourceRevision ||
          value['topic_id'] != topic ||
          !_digest(value['topic_digest']) ||
          value['grades'] is! List ||
          (value['grades'] as List).isEmpty ||
          (value['grades'] as List).any(
            (grade) => grade is! int || grade < 1 || grade > 13,
          ) ||
          value['region_matches'] is! bool ||
          value['source'] is! Map ||
          (value['source'] as Map)['title'] is! String ||
          ((value['source'] as Map)['title'] as String).trim().isEmpty ||
          (value['source'] as Map)['section'] is! String ||
          ((value['source'] as Map)['section'] as String).trim().isEmpty) {
        throw ApiError('Ungültiger Prüfstand.', 409);
      }
      final existing = value['assignment'];
      if (existing != null &&
          (existing is! Map ||
              existing['revision'] is! int ||
              (existing['revision'] as int) < 1 ||
              existing['active'] is! bool ||
              existing['min_level'] is! int ||
              existing['max_level'] is! int ||
              !_digest(existing['topic_digest']))) {
        throw ApiError('Ungültiger Zuordnungsstand.', 409);
      }
      setState(() {
        preview = value;
        if (existing is Map) {
          lower.text = '${existing['min_level'] ?? ''}';
          upper.text = '${existing['max_level'] ?? ''}';
        }
      });
      showAt(previewKey, ticket);
    } catch (e) {
      if (visible && ticket == generation) {
        setState(() {
          preview = null;
          error = failure(e);
        });
      }
    } finally {
      if (visible && ticket == generation) setState(() => busy = false);
    }
  }

  Future<bool> confirm(String title, String body, String action) async {
    if (!visible) return false;
    final parent = ModalRoute.of(context), ticket = generation;
    late final DialogRoute<bool> route;
    route = DialogRoute<bool>(
      context: context,
      builder: (dialog) => AlertDialog(
        title: Text(title),
        scrollable: true,
        content: Text(body),
        actions: [
          TextButton(
            onPressed: () {
              if (current && route.isCurrent) Navigator.pop(dialog, false);
            },
            child: const Text('Abbrechen'),
          ),
          FilledButton(
            onPressed: () {
              if (current && route.isCurrent) Navigator.pop(dialog, true);
            },
            child: Text(action),
          ),
        ],
      ),
    );
    confirmation = route;
    final result = await Navigator.of(context, rootNavigator: true).push(route);
    await route.completed;
    if (identical(confirmation, route)) confirmation = null;
    return current &&
        parent?.isCurrent != false &&
        ticket == generation &&
        result == true;
  }

  Future<void> save() async {
    final shown = preview, topic = selected;
    if (!visible ||
        busy ||
        shown == null ||
        !_topicId(topic) ||
        shown['topic_id'] != topic) {
      return;
    }
    final grades = shown['grades'];
    final min = int.tryParse(lower.text), max = int.tryParse(upper.text);
    if (shown['region_matches'] != true) {
      setState(() => error = 'Die Medienregion passt nicht zum Lehrplanthema.');
      return;
    }
    if (min == null ||
        max == null ||
        min < 1 ||
        max > 13 ||
        min > max ||
        grades is! List ||
        grades.any((value) => value is! int) ||
        List.generate(
          max - min + 1,
          (i) => min + i,
        ).any((value) => !grades.contains(value))) {
      setState(
        () => error = 'Bitte wähle nur Klassen, die der Lehrplan für dieses Thema belegt.',
      );
      return;
    }
    final existing = shown['assignment'];
    if (existing != null &&
        (existing is! Map ||
            existing['revision'] is! int ||
            existing['active'] is! bool)) {
      setState(
        () => error =
            'Der Zuordnungsstand ist unvollständig. Bitte lade das Thema neu.',
      );
      return;
    }
    final oldRevision = existing is Map ? existing['revision'] as int : null;
    if (existing is Map && existing['active'] == false) {
      final approved = await confirm(
        'Zuordnung wiederherstellen?',
        'Das Thema kann danach wieder berücksichtigt werden. Die separate Inhaltsprüfung und Verfügbarkeit gelten weiterhin.',
        'Wiederherstellen',
      );
      if (!approved || !visible || !identical(shown, preview)) return;
    }
    final ticket = generation;
    setState(() {
      busy = writing = true;
      error = notice = null;
    });
    try {
      final body = <String, dynamic>{
        'resource_revision': widget.resourceRevision,
        'topic_digest': shown['topic_digest'],
        'min_level': min,
        'max_level': max,
      };
      if (oldRevision != null) body['assignment_revision'] = oldRevision;
      final value = await widget.state.api.post(
        '${topicPath(topic!)}${oldRevision == null ? '' : '/change'}',
        body,
      );
      if (!visible || ticket != generation || !identical(shown, preview)) {
        return;
      }
      final returned = value['assignment_revision'];
      final valid = oldRevision == null
          ? value['created'] is bool &&
                returned is int &&
                returned >= 1 &&
                value['topic_id'] == topic &&
                value['resource_revision'] == widget.resourceRevision
          : value['changed'] is bool &&
                value['active'] == true &&
                returned is int &&
                returned == oldRevision + (value['changed'] == true ? 1 : 0);
      if (!valid) throw ApiError('Speicherstand unklar.');
      setState(() {
        busy = writing = false;
        preview = null;
        selected = null;
      });
      await loadAssignments(after: assignmentCursor);
      if (visible && ticket + 1 == generation && error == null) {
        setState(() => notice = 'Zuordnung gespeichert.');
        showAt(sectionKey, generation);
      }
    } catch (e) {
      if (!visible || ticket != generation) return;
      setState(() {
        preview = null;
        assignments = null;
        selected = null;
        error = failure(e, write: true);
      });
    } finally {
      if (visible && ticket == generation) {
        setState(() => busy = writing = false);
      }
    }
  }

  Future<void> remove(Json row) async {
    final topic = row['topic_id'], version = row['revision'];
    if (!visible ||
        busy ||
        !_topicId(topic) ||
        version is! int ||
        version < 1 ||
        row['active'] != true) {
      return;
    }
    final agreed = await confirm(
      'Zuordnung entfernen?',
      'Das Thema wird für dieses Medium nicht mehr berücksichtigt. Die Inhaltsprüfung bleibt erhalten.',
      'Entfernen',
    );
    if (!agreed || !visible) return;
    final ticket = generation;
    setState(() {
      busy = writing = true;
      error = notice = null;
    });
    try {
      final value = await widget.state.api.post(
        '${topicPath(topic as String)}/remove',
        {
          'resource_revision': widget.resourceRevision,
          'assignment_revision': version,
        },
      );
      if (!visible || ticket != generation) return;
      if (value['changed'] != true ||
          value['active'] != false ||
          value['assignment_revision'] != version + 1) {
        throw ApiError('Speicherstand unklar.');
      }
      setState(() {
        busy = writing = false;
        preview = null;
        selected = null;
      });
      await loadAssignments(after: assignmentCursor);
      if (visible && ticket + 1 == generation && error == null) {
        setState(() => notice = 'Zuordnung entfernt.');
        showAt(sectionKey, generation);
      }
    } catch (e) {
      if (!visible || ticket != generation) return;
      setState(() {
        preview = null;
        assignments = null;
        selected = null;
        error = failure(e, write: true);
      });
    } finally {
      if (visible && ticket == generation) {
        setState(() => busy = writing = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!sameOwner || paused || !widget.parentCurrent()) {
      return const SizedBox.shrink();
    }
    final rows = assignments?['items'] is List
        ? (assignments!['items'] as List)
              .whereType<Map>()
              .map(Json.from)
              .toList()
        : <Json>[];
    final topics = results?['items'] is List
        ? (results!['items'] as List).whereType<Map>().map(Json.from).toList()
        : <Json>[];
    return ExpansionTile(
      key: sectionKey,
      title: const Text('Lehrplanthemen'),
      subtitle: const Text('Öffentliche Themen und belegte Klassen zuordnen'),
      onExpansionChanged: (value) {
        if (!visible) return;
        setState(() => expanded = value);
        if (value && assignments == null) loadAssignments();
      },
      children: [
        if (busy) const LinearProgressIndicator(),
        if (error != null) Semantics(liveRegion: true, child: Notice(error!)),
        if (notice != null) Semantics(liveRegion: true, child: Notice(notice!)),
        const Text(
          'Nur öffentliche Lehrplanthemen wählen. Die Zuordnung ersetzt keine Inhaltsfreigabe.',
        ),
        if (assignments == null && !busy)
          OutlinedButton(
            onPressed: visible ? () => loadAssignments() : null,
            child: const Text('Zuordnungen laden'),
          ),
        if (assignments != null && rows.isEmpty)
          const Text('Keine Zuordnungen auf dieser Seite.'),
        for (final row in rows) _assignment(row),
        if (assignments != null)
          Wrap(
            spacing: 8,
            children: [
              TextButton(
                onPressed: busy || assignmentPrevious.isEmpty
                    ? null
                    : () {
                        if (visible) {
                          loadAssignments(
                            after: assignmentPrevious.last,
                            navigation: -1,
                          );
                        }
                      },
                child: const Text('Vorherige Zuordnungen'),
              ),
              TextButton(
                onPressed: busy || !_topicId(assignments?['next'])
                    ? null
                    : () {
                        if (visible) {
                          loadAssignments(
                            after: assignments!['next'] as String,
                            navigation: 1,
                          );
                        }
                      },
                child: const Text('Weitere Zuordnungen'),
              ),
            ],
          ),
        TextField(
          controller: search,
          enabled: !busy && visible,
          maxLength: 120,
          decoration: const InputDecoration(
            labelText: 'Öffentliches Lehrplanthema suchen',
          ),
          onSubmitted: (_) {
            if (visible) findTopics(newQuery: search.text);
          },
        ),
        OutlinedButton.icon(
          onPressed: busy || !visible
              ? null
              : () => findTopics(newQuery: search.text),
          icon: const Icon(Icons.search_rounded),
          label: const Text('Themen suchen'),
        ),
        if (results != null && topics.isEmpty)
          const Text('Keine passenden Themen auf dieser Seite.'),
        for (final topic in topics) _topic(topic),
        if (results != null)
          Wrap(
            spacing: 8,
            children: [
              TextButton(
                onPressed: busy || searchPrevious.isEmpty
                    ? null
                    : () {
                        if (visible) {
                          findTopics(
                            after: searchPrevious.last,
                            navigation: -1,
                          );
                        }
                      },
                child: const Text('Vorherige Themen'),
              ),
              TextButton(
                onPressed: busy || !_topicId(results?['next_cursor'])
                    ? null
                    : () {
                        if (visible) {
                          findTopics(
                            after: results!['next_cursor'] as String,
                            navigation: 1,
                          );
                        }
                      },
                child: const Text('Weitere Themen'),
              ),
            ],
          ),
        if (preview != null) _preview(preview!),
      ],
    );
  }

  Widget _assignment(Json row) {
    final active = row['active'] == true, id = row['topic_id'];
    final label = active
        ? 'Aktiv'
        : row['active'] == false
        ? 'Entfernt'
        : 'Status offen';
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              '${row['topic_title'] ?? 'Lehrplanbeleg nicht verfügbar'}',
              style: const TextStyle(fontWeight: FontWeight.w700),
            ),
            Text(
              'Klasse ${row['min_level'] ?? '?'} bis ${row['max_level'] ?? '?'} · $label · Stand ${row['revision'] ?? 'offen'}',
            ),
            if (row['state_code'] != null)
              Text('${row['state_code']} · ${row['school_form_id']}'),
            if (row['source_matches'] != true)
              const Text(
                'Die Zuordnung oder Lehrplanfassung ist nicht aktuell geprüft.',
              ),
            if (row['topic_title'] == null)
              SelectableText('Themenkennung: $id'),
            Wrap(
              spacing: 8,
              children: [
                TextButton(
                  onPressed: busy || !_topicId(id) ? null : () => inspect(id),
                  child: const Text('Thema prüfen'),
                ),
                if (active)
                  TextButton(
                    onPressed:
                        busy ||
                            !_topicId(id) ||
                            row['revision'] is! int ||
                            (row['revision'] as int) < 1
                        ? null
                        : () => remove(row),
                    child: const Text('Zuordnung entfernen'),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _topic(Json topic) => Card(
    child: Padding(
      padding: const EdgeInsets.all(12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '${topic['title'] ?? 'Thema ohne Titel'}',
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
          Text(
            '${topic['subject_key'] ?? 'Fach offen'} · ${topic['state_code'] ?? 'Region offen'} · ${topic['school_form_id'] ?? 'Schulform offen'}',
          ),
          if (topic['grades'] is List)
            Text('Belegte Klassen: ${(topic['grades'] as List).join(', ')}'),
          if (topic['source'] is Map)
            Text(
              'Angegebene Quelle: ${(topic['source'] as Map)['title'] ?? 'offen'}',
            ),
          if (topic['source'] is Map &&
              (topic['source'] as Map)['section'] is String)
            Text('Abschnitt: ${(topic['source'] as Map)['section']}'),
          TextButton(
            onPressed: busy || !_topicId(topic['id'])
                ? null
                : () => inspect(topic['id']),
            child: const Text('Zuordnung prüfen'),
          ),
        ],
      ),
    ),
  );

  Widget _preview(Json shown) {
    final old = shown['assignment'];
    final active = old is Map ? old['active'] : null;
    final source = shown['source'] as Map;
    return Card(
      key: previewKey,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              '${shown['title']}',
              style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
            ),
            Text('${shown['state_code']} · ${shown['school_form_id']}'),
            Text('Belegte Klassen: ${(shown['grades'] as List).join(', ')}'),
            Text('Lehrplan: ${source['title']}'),
            Text('Abschnitt: ${source['section']}'),
            if (source['page'] is int) Text('Seite: ${source['page']}'),
            if (source['status'] == 'version_not_verified')
              const Text('Version des Lehrplans noch nicht bestätigt'),
            Text(
              shown['region_matches'] == true
                  ? 'Medienregion passt'
                  : 'Medienregion passt nicht',
            ),
            Text(
              old == null
                  ? 'Noch nicht zugeordnet'
                  : active == true
                  ? 'Bestehende Zuordnung'
                  : 'Entfernte Zuordnung',
            ),
            if (old is Map && old['topic_digest'] != shown['topic_digest'])
              const Text(
                'Die bisherige Zuordnung bezieht sich auf eine andere Lehrplanfassung.',
              ),
            TextField(
              controller: lower,
              enabled: !busy && visible,
              keyboardType: TextInputType.number,
              maxLength: 2,
              decoration: const InputDecoration(labelText: 'Von Klasse'),
            ),
            TextField(
              controller: upper,
              enabled: !busy && visible,
              keyboardType: TextInputType.number,
              maxLength: 2,
              decoration: const InputDecoration(labelText: 'Bis Klasse'),
            ),
            FilledButton(
              onPressed: busy || !visible || shown['region_matches'] != true
                  ? null
                  : save,
              child: Text(
                old == null
                    ? 'Thema zuordnen'
                    : active == true
                    ? 'Zuordnung ändern'
                    : 'Zuordnung wiederherstellen',
              ),
            ),
          ],
        ),
      ),
    );
  }
}
