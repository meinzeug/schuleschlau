import 'dart:async';

import 'package:flutter/material.dart';

import 'api.dart';
import 'processing_trace_panel.dart';
import 'study_path_panel.dart' show isTechnicalPreparationFailure;
import 'ui.dart';

/// Observes a single already reserved job. Opening/reloading never creates one.
class LearningPreparationScreen extends StatelessWidget {
  final AppState state;
  final String childId;
  final String jobId;
  const LearningPreparationScreen(
    this.state, {
    super.key,
    required this.childId,
    required this.jobId,
  });

  @override
  Widget build(BuildContext context) => _LearningPreparationBody(
    state,
    childId: childId,
    jobId: jobId,
    key: ValueKey((
      state,
      ObjectKey(state.user),
      state.familyId,
      childId,
      jobId,
    )),
  );
}

class _LearningPreparationBody extends StatefulWidget {
  final AppState state;
  final String childId, jobId;
  const _LearningPreparationBody(
    this.state, {
    super.key,
    required this.childId,
    required this.jobId,
  });
  @override
  State<_LearningPreparationBody> createState() =>
      _LearningPreparationScreenState();
}

class _LearningPreparationScreenState extends State<_LearningPreparationBody>
    with WidgetsBindingObserver {
  Json? job;
  Timer? poll;
  Object? error;
  Object? startError;
  bool startTargetUnavailable = false;
  String? readingJob;
  bool refreshAfterRead = false;
  late final Json? owner;
  late final String? family, session;
  bool foreground = true;
  bool authenticationPaused = false;
  int authenticationEpoch = 0;
  bool get sameOwner =>
      mounted &&
      owner != null &&
      identical(widget.state.user, owner) &&
      widget.state.familyId == family &&
      widget.state.api.token == session;
  bool get canRead =>
      sameOwner && !widget.state.authenticationPending && !authenticationPaused;
  bool get waiting =>
      job == null || ['queued', 'running'].contains(job?['status']);
  bool get recoverableReadError =>
      error == null ||
      (error is ApiError &&
          ((error as ApiError).status == 0 ||
              (error as ApiError).status >= 500));

  @override
  void initState() {
    super.initState();
    owner = widget.state.user;
    family = widget.state.familyId;
    session = widget.state.api.token;
    foreground =
        WidgetsBinding.instance.lifecycleState == null ||
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
    WidgetsBinding.instance.addObserver(this);
    widget.state.addListener(accountChanged);
    widget.state.authenticationChanges.addListener(authenticationChanged);
    authenticationPaused = widget.state.authenticationPending;
    if (canRead) {
      load();
      startPolling();
    }
  }

  void startPolling() {
    poll?.cancel();
    if (!canRead) return;
    poll = Timer.periodic(Duration(seconds: 3), (_) {
      if (foreground &&
          canRead &&
          waiting &&
          error == null &&
          (ModalRoute.of(context)?.isCurrent ?? true)) {
        load();
      }
    });
  }

  void authenticationChanged() {
    if (!mounted) return;
    poll?.cancel();
    authenticationEpoch++;
    refreshAfterRead = false;
    setState(() {
      authenticationPaused = true;
      job = null;
      error = null;
      startError = null;
      startTargetUnavailable = false;
    });
  }

  void resumeStatus() {
    if (!sameOwner || widget.state.authenticationPending) return;
    setState(() => authenticationPaused = false);
    startPolling();
    if (readingJob != null) {
      refreshAfterRead = true;
    } else {
      unawaited(load());
    }
  }

  void accountChanged() {
    if (!sameOwner) {
      poll?.cancel();
      if (mounted) {
        setState(() {
          job = null;
          error = null;
          startError = null;
          startTargetUnavailable = false;
        });
      }
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState lifecycle) {
    foreground = lifecycle == AppLifecycleState.resumed;
    if (foreground &&
        canRead &&
        waiting &&
        recoverableReadError &&
        (ModalRoute.of(context)?.isCurrent ?? true)) {
      if (readingJob != null) {
        refreshAfterRead = true;
      } else {
        unawaited(load());
      }
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    widget.state.removeListener(accountChanged);
    widget.state.authenticationChanges.removeListener(authenticationChanged);
    poll?.cancel();
    super.dispose();
  }

  Future<void> load() async {
    final id = widget.jobId;
    if (readingJob == id || !canRead) return;
    final epoch = authenticationEpoch;
    final requestIdentity = widget.state.api.requestIdentity();
    bool currentRequest() =>
        canRead &&
        epoch == authenticationEpoch &&
        widget.state.api.ownsRequest(requestIdentity);
    readingJob = id;
    try {
      var result = await widget.state.api.get('/jobs/$id');
      final recovery = result['recovery_job_id'];
      if (result['kind'] == 'unit' &&
          result['status'] == 'failed' &&
          recovery is String &&
          recovery != id &&
          RegExp(r'^[a-f0-9]{32}$').hasMatch(recovery) &&
          currentRequest()) {
        result = await widget.state.api.get('/jobs/$recovery');
      }
      if (![
        'unit',
        'study_block',
        'controller_check',
        'decision',
      ].contains(result['kind'])) {
        throw ApiError('Diese Vorbereitung gehört zu einem anderen Schritt.');
      }
      if (mounted && currentRequest() && id == widget.jobId) {
        setState(() {
          job = result;
          error = null;
          startTargetUnavailable = false;
        });
      }
    } catch (e) {
      if (mounted && currentRequest() && id == widget.jobId) {
        setState(() => error = e);
      }
    } finally {
      if (readingJob == id) readingJob = null;
      if (canRead &&
          epoch == authenticationEpoch &&
          !widget.state.api.ownsRequest(requestIdentity)) {
        setState(() {
          job = null;
          error = ApiError(
            'Der Stand hat sich möglicherweise geändert. Bitte lade ihn erneut.',
            409,
          );
        });
      }
      if (refreshAfterRead) {
        refreshAfterRead = false;
        if (mounted &&
            foreground &&
            canRead &&
            waiting &&
            recoverableReadError &&
            (ModalRoute.of(context)?.isCurrent ?? true)) {
          unawaited(load());
        }
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!sameOwner) return SizedBox.shrink();
    if (!canRead) {
      return PageFrame(
        state: widget.state,
        title: 'Deine Lernrunde',
        child: Panel(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                widget.state.authenticationPending
                    ? 'Anmeldung läuft …'
                    : 'Lade den Status erneut.',
              ),
              if (!widget.state.authenticationPending)
                ActionButton(
                  label: 'Status neu laden',
                  icon: Icons.refresh_rounded,
                  onPressed: () async => resumeStatus(),
                ),
            ],
          ),
        ),
      );
    }
    final checking = job == null && error == null;
    final hold = job?['notebook_hold'];
    final held = widget.state.isChild && hold is Map;
    final ready =
        !held &&
        job?['status'] == 'completed' &&
        job?['result']?['unit_id'] is String;
    final failed = job != null && !waiting && !ready && !held;
    final missingVisual =
        failed &&
        error == null &&
        widget.state.isChild &&
        job?['error_code'] == 'visual_unavailable';
    final exhaustedPractice =
        failed &&
        error == null &&
        widget.state.isChild &&
        job?['error_code'] == 'practice_exhausted';
    final reviewMaterial = job?['review_material_id'];
    final validMaterial =
        reviewMaterial is String &&
        RegExp(r'^[0-9a-f]{32}$').hasMatch(reviewMaterial);
    final retryMaterial = held
        ? hold['material_id']
        : job?['notebook_retry_material_id'];
    final validRetryMaterial =
        retryMaterial is String &&
        RegExp(r'^[0-9a-f]{32}$').hasMatch(retryMaterial);
    final planning = job?['kind'] == 'decision';
    final failure = error ?? job?['error'];
    final unavailablePreparation =
        widget.state.isChild &&
        (startTargetUnavailable ||
            (error is ApiError && (error as ApiError).status == 404));
    final technicalFailure =
        (failed || error != null) &&
        widget.state.isChild &&
        isTechnicalPreparationFailure(
          failure,
          code: error == null ? (job?['error_code'] as String?) : null,
        );
    return PageFrame(
      state: widget.state,
      title: planning ? 'Dein nächster Lernschritt' : 'Deine Lernrunde',
      child: Center(
        child: ConstrainedBox(
          constraints: BoxConstraints(maxWidth: 660),
          child: Panel(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Center(
                  child: Container(
                    width: 82,
                    height: 82,
                    padding: const EdgeInsets.all(10),
                    decoration: BoxDecoration(
                      color: context.palette.mint,
                      borderRadius: BorderRadius.circular(26),
                    ),
                    child:
                        widget.state.isChild &&
                            !ready &&
                            !failed &&
                            error == null
                        ? Image.asset(
                            'assets/brand/schulbuddy-mark.png',
                            semanticLabel: 'Schulbuddy',
                          )
                        : Icon(
                            ready
                                ? Icons.auto_stories_rounded
                                : failed || error != null
                                ? Icons.cloud_off_rounded
                                : Icons.auto_awesome_rounded,
                            color: context.palette.teal,
                            size: 32,
                          ),
                  ),
                ),
                SizedBox(height: 16),
                Text(
                  ready
                      ? planning
                            ? 'Dein Lernplan ist bereit.'
                            : 'Deine Runde ist bereit.'
                      : held
                      ? 'Diese Runde ist gerade nicht verfügbar.'
                      : exhaustedPractice
                      ? 'Hier gibt es gerade keine passenden neuen Aufgaben.'
                      : failed
                      ? planning
                            ? 'Dein Lernplan konnte nicht vorbereitet werden.'
                            : 'Diese Runde konnte nicht vorbereitet werden.'
                      : error != null
                      ? startTargetUnavailable
                            ? 'Diese Runde ist nicht mehr verfügbar.'
                            : unavailablePreparation
                            ? 'Vorbereitung nicht gefunden.'
                            : 'Wir können gerade nicht nachsehen.'
                      : checking
                      ? 'Status wird geladen …'
                      : job?['status'] == 'queued'
                      ? widget.state.isChild
                            ? planning
                                  ? 'Dein Lernplan wartet.'
                                  : 'Deine Runde wartet.'
                            : 'Deine Vorbereitung wartet auf ihren Start.'
                      : planning
                      ? 'Dein Lernplan entsteht …'
                      : 'Deine Runde entsteht …',
                  style: TextStyle(fontWeight: FontWeight.w800, fontSize: 22),
                ),
                SizedBox(height: 14),
                if (waiting && error == null) ...[
                  Semantics(
                    liveRegion: true,
                    label: checking
                        ? 'Status wird geladen'
                        : job?['status'] == 'queued'
                        ? 'Vorbereitung wartet'
                        : 'Vorbereitung läuft',
                    child: LinearProgressIndicator(),
                  ),
                  if (!checking) ...[
                    SizedBox(height: 16),
                    Text(
                      widget.state.isChild
                          ? (job?['status'] == 'queued'
                                ? 'Du kannst später zurückkommen.'
                                : planning
                                ? 'Deine Lernhilfe plant den nächsten Schritt. Du kannst später zurückkommen.'
                                : 'Deine Lernhilfe bereitet passende Aufgaben vor. Du kannst später zurückkommen.')
                          : 'Du kannst die App schließen. Wir arbeiten weiter.',
                    ),
                  ],
                ],
                if (held) ...[
                  const Text(
                    'Deine gespeicherten Runden und Heftseiten bleiben erhalten.',
                  ),
                  const SizedBox(height: 12),
                ],
                if (failed || error != null) ...[
                  Text(
                    missingVisual
                        ? 'Die Erklärung für diese Runde ist noch nicht fertig. Deine Heftseiten bleiben gespeichert.'
                        : exhaustedPractice
                        ? 'Wähle ein anderes Heftthema. Deine bisherigen Antworten bleiben gespeichert.'
                        : technicalFailure
                        ? failed
                              ? 'Deine Hefte und gespeicherten Runden bleiben erhalten.'
                              : 'Wir können den Stand gerade nicht laden. Deine Heftseiten und gespeicherten Runden bleiben erhalten.'
                        : error is ApiError
                        ? (error as ApiError).message
                        : job?['error'] as String? ??
                              'Deine Heftseiten bleiben gespeichert.',
                  ),
                  SizedBox(height: 12),
                ],
                if (ready && startError != null) ...[
                  Semantics(
                    liveRegion: true,
                    child: Text(
                      startError is ApiError &&
                              (startError as ApiError).status == 409
                          ? (startError as ApiError).message
                          : 'Das Öffnen hat nicht geklappt. Versuche es noch einmal.',
                    ),
                  ),
                  SizedBox(height: 12),
                ],
                SizedBox(height: 16),
                if (ready)
                  ActionButton(
                    label: widget.state.isChild
                        ? 'Los geht’s'
                        : 'Übungen ansehen',
                    icon: widget.state.isChild
                        ? Icons.play_arrow_rounded
                        : Icons.visibility_outlined,
                    onPressed: () async {
                      if (!canRead) return;
                      final route = ModalRoute.of(context);
                      if (route?.isCurrent == false) return;
                      final requestIdentity = widget.state.api
                          .requestIdentity();
                      bool currentRequest() =>
                          canRead &&
                          widget.state.api.ownsRequest(requestIdentity);
                      final requestJob = widget.jobId;
                      final id = job!['result']['unit_id'];
                      if (widget.state.isChild) {
                        setState(() => startError = null);
                        try {
                          await widget.state.api.post('/units/$id/start');
                        } catch (e) {
                          if (context.mounted &&
                              currentRequest() &&
                              (route?.isCurrent ?? true) &&
                              widget.jobId == requestJob) {
                            setState(() {
                              if (e is ApiError &&
                                  (e.status == 403 || e.status == 404)) {
                                job = null;
                                error = e;
                                startTargetUnavailable = true;
                              } else {
                                startError = e;
                              }
                            });
                          }
                          return;
                        }
                      }
                      if (context.mounted &&
                          currentRequest() &&
                          (route?.isCurrent ?? true) &&
                          widget.jobId == requestJob) {
                        openRoute(context, '/unit/$id');
                      }
                    },
                  )
                else if (held)
                  ActionButton(
                    label: 'Status neu laden',
                    icon: Icons.refresh_rounded,
                    onPressed: load,
                  )
                else if (missingVisual)
                  ActionButton(
                    label: 'Zum Lernen',
                    icon: Icons.auto_stories_outlined,
                    onPressed: () async {
                      if (!canRead) return;
                      openRoute(context, '/learn/${widget.childId}');
                    },
                  )
                else if (unavailablePreparation)
                  ActionButton(
                    label: 'Zum Lernen',
                    icon: Icons.auto_stories_outlined,
                    onPressed: () async {
                      if (canRead) {
                        openRoute(context, '/learn/${widget.childId}');
                      }
                    },
                  )
                else if (error != null)
                  ActionButton(
                    label: 'Status neu laden',
                    icon: Icons.refresh_rounded,
                    onPressed: load,
                  ),
                if (missingVisual)
                  TextButton.icon(
                    onPressed: () {
                      if (!canRead) return;
                      openRoute(
                        context,
                        validMaterial
                            ? '/material/$reviewMaterial'
                            : '/library/${widget.childId}',
                      );
                    },
                    icon: const Icon(Icons.menu_book_outlined),
                    label: Text(
                      validMaterial ? 'Heftseite ansehen' : 'Zu meinen Heften',
                    ),
                  ),
                if ((failed || held) && !missingVisual && validRetryMaterial)
                  TextButton.icon(
                    onPressed: () {
                      if (canRead &&
                          ModalRoute.of(context)?.isCurrent != false) {
                        openRoute(context, '/material/$retryMaterial');
                      }
                    },
                    icon: const Icon(Icons.menu_book_outlined),
                    label: const Text('Heftseite ansehen'),
                  ),
                if ((failed || held || error != null) &&
                    widget.state.isChild &&
                    !unavailablePreparation &&
                    !missingVisual) ...[
                  SizedBox(height: 12),
                  OutlinedButton.icon(
                    onPressed: () {
                      if (canRead) {
                        openRoute(context, '/learn/${widget.childId}');
                      }
                    },
                    icon: Icon(Icons.auto_stories_outlined),
                    label: Text('Zum Lernen'),
                  ),
                ],
                if (widget.state.isParent && job?['id'] is String)
                  ProcessingTracePanel(
                    key: ValueKey((widget.state, job!['id'])),
                    state: widget.state,
                    jobId: job!['id'] as String,
                  ),
                SizedBox(height: 12),
                TextButton.icon(
                  onPressed: () {
                    if (!canRead) return;
                    openRoute(
                      context,
                      widget.state.isParent
                          ? '/parent-plan/${widget.childId}'
                          : '/app',
                    );
                  },
                  icon: Icon(Icons.home_outlined),
                  label: Text(
                    widget.state.isParent ? 'Zum Lernplan' : 'Zur Startseite',
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
