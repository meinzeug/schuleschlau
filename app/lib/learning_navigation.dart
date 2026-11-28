import 'package:flutter/material.dart';

import 'api.dart';
import 'ui.dart';

String? automaticPreparationLabel(dynamic item) {
  final info = item['automatic_preparation'];
  if (item['kind'] != 'material' || info is! Map) return null;
  switch (info['status']) {
    case 'pending':
    case 'queued':
      return 'Runde wartet auf Vorbereitung';
    case 'running':
      return 'Deine Runde entsteht';
    case 'ready':
      return 'Runde ist bereit';
    case 'blocked':
      return info['job_id'] is String
          ? 'Vorbereitung angehalten'
          : 'Vorbereitung angehalten · Heftseite ansehen';
    default:
      return 'Vorbereitung prüfen';
  }
}

bool automaticPreparationCanOpen(dynamic item) {
  final info = item['automatic_preparation'];
  return info is Map &&
      ((info['job_id'] is String && (info['job_id'] as String).isNotEmpty) ||
          (info['status'] == 'ready' &&
              info['unit_id'] is String &&
              (info['unit_id'] as String).isNotEmpty) ||
          (info['status'] == 'blocked' &&
              item['id'] is String &&
              (item['id'] as String).isNotEmpty));
}

bool planItemDue(Json plan, dynamic item) {
  final scheduled = item['scheduled_for'];
  final date = plan['date'];
  return scheduled == null ||
      date is! String ||
      scheduled.toString().compareTo(date) <= 0;
}

/// Select a saved server suggestion, never inventing a task or a due date.
Json? nextLearningItem(Json data, {String? excludeUnitId}) {
  final plan = Json.from(data['plan'] as Map? ?? {});
  final feedback = data['feedback_resume'];
  if (feedback is Map &&
      feedback['id'] is String &&
      feedback['id'] != excludeUnitId &&
      feedback['pending_feedback'] == true) {
    return Json.from(feedback);
  }
  final seen = <String>{};
  final items = <Json>[];
  for (final raw in [
    if (data['next_learning_item'] is Map) data['next_learning_item'],
    ...plan['today'] as List? ?? [],
    if (plan['can_continue_voluntarily'] != false)
      ...plan['voluntary'] as List? ?? [],
  ]) {
    if (raw is! Map) continue;
    final item = Json.from(raw);
    if (item['automatic_unavailable'] == true ||
        automaticPreparationLabel(item) != null ||
        !planItemDue(plan, item) ||
        item['kind'] == 'unit' && item['id'] == excludeUnitId ||
        item['status'] == 'completed' ||
        !seen.add('${item['kind']}:${item['id']}')) {
      continue;
    }
    if (data['learning_preparation'] is Map && item['kind'] != 'unit') {
      continue;
    }
    items.add(item);
  }
  return items
          .where(
            (item) =>
                item['kind'] == 'unit' &&
                ['active', 'paused'].contains(item['status']),
          )
          .firstOrNull ??
      items.where((item) => item['mandatory'] == true).firstOrNull ??
      items.where((item) => item['kind'] == 'unit').firstOrNull ??
      items.firstOrNull;
}

Future<void> openPlanItem(
  BuildContext context,
  AppState state,
  Json data,
  dynamic item, {
  bool Function()? stillValid,
}) async {
  final owner = state.user, family = state.familyId;
  final requestIdentity = state.api.requestIdentity();
  final route = ModalRoute.of(context);
  bool currentAccount() =>
      owner != null &&
      identical(state.user, owner) &&
      state.familyId == family &&
      state.api.ownsRequest(requestIdentity) &&
      (stillValid == null || stillValid());
  bool currentRoute() => context.mounted && (route?.isCurrent ?? true);
  Future<Json?> requestInContext(Future<Json> Function() request) async {
    if (!currentAccount() || !currentRoute()) return null;
    try {
      return await request();
    } catch (_) {
      // Do not surface an old request's error in a different session or route.
      if (!currentAccount() || !currentRoute()) return null;
      rethrow;
    }
  }

  if (!currentAccount() || !currentRoute()) return;
  if (state.isChild && state.user?['child_id'] != data['child']?['id']) return;
  if (item['kind'] == 'unit' && item['pending_feedback'] == true) {
    openRoute(context, '/unit/${item['id']}');
    return;
  }
  // Collections do not carry a server calendar. Their fixed start dates are
  // enforced by the API; never guess the child's timezone from this device.
  final plan = data['plan'] is Map
      ? Json.from(data['plan'] as Map)
      : <String, dynamic>{};
  if (!planItemDue(plan, item)) {
    throw ApiError('Dieser Lernauftrag ist für einen späteren Tag eingeplant.');
  }
  final autoLabel = automaticPreparationLabel(item);
  if (autoLabel != null) {
    if (automaticPreparationCanOpen(item)) {
      final job = item['automatic_preparation']['job_id'];
      final unit = item['automatic_preparation']['unit_id'];
      openRoute(
        context,
        unit is String &&
                unit.isNotEmpty &&
                item['automatic_preparation']['status'] == 'ready'
            ? '/unit/$unit'
            : job is String && job.isNotEmpty
            ? '/learning-preparation/${data['child']['id']}/$job'
            : '/material/${item['id']}',
      );
    }
    return; // A read or tap never retries or starts an automatic preparation.
  }
  if (item['kind'] == 'study_path') {
    final dayId = item['id'], blockId = item['block_id'];
    if (dayId is! String || blockId is! String || blockId.isEmpty) {
      throw ApiError(
        'Diese Etappe ist nicht mehr verfügbar. Bitte lade die Themen erneut.',
      );
    }
    final queued = await requestInContext(
      () => state.api.post('/school-days/$dayId/blocks/$blockId', {}, {
        'Idempotency-Key':
            'learn-${DateTime.now().microsecondsSinceEpoch}-${identityHashCode(Object())}',
      }),
    );
    if (queued != null &&
        context.mounted &&
        currentAccount() &&
        currentRoute()) {
      openRoute(
        context,
        '/learning-preparation/${data['child']['id']}/${queued['id']}',
      );
    }
    return;
  }
  if (item['kind'] == 'vocabulary') {
    openRoute(
      context,
      '/vocabulary/${data['child']['id']}?locale=${item['target_locale'] ?? 'en-GB'}',
    );
    return;
  }
  String? unitId;
  if (item['kind'] == 'unit') {
    unitId = item['id'];
  } else {
    String? materialId = item['material_id'];
    if (item['kind'] == 'material') materialId = item['id'];
    if (item['kind'] == 'assignment' && materialId == null) {
      final matches = (data['materials'] as List? ?? [])
          .where(
            (m) =>
                m['confirmed'] == true &&
                m['subject'] == item['subject'] &&
                m['topic'] == item['topic'],
          )
          .toList();
      if (matches.isNotEmpty) {
        materialId = matches.first['id'];
      } else {
        final path = Uri(
          path: '/children/${data['child']['id']}/materials',
          queryParameters: {
            'subject': item['subject'].toString(),
            'topic': item['topic'].toString(),
            'status': 'confirmed',
            'sort': 'newest',
            'page_size': '1',
          },
        );
        final found = await requestInContext(
          () => state.api.get(path.toString()),
        );
        if (found == null ||
            !currentAccount() ||
            !context.mounted ||
            !currentRoute()) {
          return;
        }
        final items = found['items'] as List;
        if (items.isNotEmpty) materialId = items.first['id'];
      }
    }
    final queued = await requestInContext(
      () => state.api.post(
        '/children/${data['child']['id']}/units',
        {
          'material_id': materialId,
          'assignment_id': item['kind'] == 'assignment' ? item['id'] : null,
          'review_of': item['kind'] == 'review' ? item['id'] : null,
        },
        {
          'Idempotency-Key':
              'learn-${DateTime.now().microsecondsSinceEpoch}-${identityHashCode(Object())}',
        },
      ),
    );
    if (queued != null &&
        context.mounted &&
        currentAccount() &&
        currentRoute()) {
      openRoute(
        context,
        '/learning-preparation/${data['child']['id']}/${queued['id']}',
      );
    }
    return;
  }
  if (unitId != null) {
    if (!currentAccount() || !context.mounted || !currentRoute()) return;
    final started = await requestInContext(
      () => state.api.post('/units/$unitId/start'),
    );
    if (started == null) return;
    if (context.mounted && currentAccount() && currentRoute()) {
      openRoute(context, '/unit/$unitId');
    }
  }
}
