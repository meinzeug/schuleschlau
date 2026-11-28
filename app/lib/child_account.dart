import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import 'api.dart';
import 'app_version.dart';
import 'child_section_ui.dart';
import 'child_photo_preview.dart';
import 'download_panel.dart';
import 'notification_panel.dart';
import 'ui.dart';
import 'profile_photo_settings.dart';

class ChildAccount extends StatefulWidget {
  final AppState state;
  final Widget? demoAccess;
  const ChildAccount(this.state, {super.key, this.demoAccess});
  @override
  State<ChildAccount> createState() => _ChildAccountState();
}

class _ChildAccountState extends State<ChildAccount> {
  String section = 'devices';
  int version = 0;
  String? pendingSession;
  bool deletingSession = false;
  late final Json? ownerAccount = widget.state.user;
  String? get owner => ownerAccount?['id'];
  AppState get state => widget.state;

  @override
  void initState() {
    super.initState();
    final memory = state.collectionViews['child_account'];
    final saved = identical(memory?['account'], ownerAccount)
        ? (memory?['section'])
        : null;
    if ([
      'devices',
      'profile',
      'notifications',
      'photos',
      'about',
    ].contains(saved)) {
      section = saved;
    }
  }

  bool ownsAccountRequest((Object?, String?, int?) identity) =>
      mounted &&
      ownerAccount != null &&
      identical(state.user, ownerAccount) &&
      state.api.ownsRequest(identity);

  Future<void> deviceDetails(
    Json session,
    (Object?, String?, int?) identity,
  ) async {
    final account = ownerAccount;
    if (account == null || !ownsAccountRequest(identity)) return;
    final navigator = Navigator.of(context, rootNavigator: true);
    late DialogRoute<void> route;
    String date(dynamic stamp) =>
        stamp is num &&
            stamp.isFinite &&
            stamp >= 946684800 &&
            stamp <= 4133980800
        ? DateFormat('dd.MM.yyyy · HH:mm').format(
            DateTime.fromMillisecondsSinceEpoch((stamp * 1000).toInt())
                .toLocal(),
          )
        : 'Nicht angegeben';
    route = DialogRoute<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        scrollable: true,
        title: Text(session['device'] ?? 'Angemeldetes Gerät'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              session['current'] == true
                  ? 'Auf diesem Gerät lernst du gerade.'
                  : 'Ein weiteres Gerät mit deinem Zugang.',
            ),
            SizedBox(height: 14),
            Text('Angemeldet seit: ${date(session['created'])}'),
            SizedBox(height: 10),
            Text('Zuletzt aktiv: ${date(session['seen'])}'),
            SizedBox(height: 14),
            Text(
              'Erkennst du dieses Gerät nicht? Schließe diese Infos und wähle bei genau diesem Gerät „Gerät abmelden“.',
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () {
              if (ctx.mounted && route.isCurrent) {
                Navigator.pop(ctx);
              }
            },
            child: Text('Zurück zu Geräte'),
          ),
        ],
      ),
    );
    void changed() {
      if (!ownsAccountRequest(identity)) {
        Future<void>.microtask(() {
          if (!ownsAccountRequest(identity) && route.isActive) {
            route.navigator?.removeRoute(route);
          }
        });
      }
    }

    state.addListener(changed);
    state.authenticationChanges.addListener(changed);
    try {
      await navigator.push(route);
    } finally {
      state.removeListener(changed);
      state.authenticationChanges.removeListener(changed);
    }
  }

  void openMessages() {
    final child = ownerAccount?['child_id'];
    if (!mounted ||
        !identical(state.user, ownerAccount) ||
        child is! String ||
        ModalRoute.of(context)?.isCurrent == false) {
      return;
    }
    openRoute(context, '/messages/$child');
  }

  Future<void> revokeSession(
    Json session,
    (Object?, String?, int?) identity,
  ) async {
    final account = state.user;
    if (!ownsAccountRequest(identity) ||
        account == null ||
        pendingSession != null) {
      return;
    }
    final current = session['current'] == true;
    setState(() => pendingSession = session['id']);
    try {
      if (!current) {
        ModalRoute<dynamic>? confirmationRoute;
        void accountChanged() {
          if (ownsAccountRequest(identity)) return;
          final route = confirmationRoute;
          if (route == null) return;
          Future<void>.microtask(() {
            if (!ownsAccountRequest(identity) && route.isActive) {
              route.navigator?.removeRoute(route);
            }
          });
        }

        bool? confirmed;
        state.addListener(accountChanged);
        state.authenticationChanges.addListener(accountChanged);
        try {
          confirmed = await showDialog<bool>(
            context: context,
            builder: (dialogContext) {
              confirmationRoute ??= ModalRoute.of(dialogContext);
              accountChanged();
              return AlertDialog(
                scrollable: true,
                title: const Text('Dieses Gerät abmelden?'),
                content: Text(
                  '„${session['device']}“ wird abgemeldet. Auf diesem Gerät bleibst du angemeldet.',
                ),
                actions: [
                  TextButton(
                    onPressed: () {
                      if (dialogContext.mounted &&
                          confirmationRoute?.isCurrent == true) {
                        Navigator.pop(dialogContext, false);
                      }
                    },
                    child: const Text('Abbrechen'),
                  ),
                  FilledButton(
                    onPressed: () {
                      if (dialogContext.mounted &&
                          confirmationRoute?.isCurrent == true) {
                        Navigator.pop(
                          dialogContext,
                          ownsAccountRequest(identity),
                        );
                      }
                    },
                    child: const Text('Gerät abmelden'),
                  ),
                ],
              );
            },
          );
        } finally {
          state.removeListener(accountChanged);
          state.authenticationChanges.removeListener(accountChanged);
        }
        if (confirmed != true || !ownsAccountRequest(identity)) {
          return;
        }
      }
      setState(() => deletingSession = true);
      await state.api.delete('/auth/sessions/${session['id']}');
      if (!ownsAccountRequest(identity)) return;
      if (current) {
        await state.clear(
          expectedUser: account,
          expectedToken: identity.$2,
          expectedAuthenticationRevision: identity.$3,
        );
        if (mounted && state.user == null) context.go('/login');
      } else if (mounted) {
        setState(() => version++);
        toast(context, 'Gerät abgemeldet. Hier bleibst du angemeldet.');
      }
    } catch (error) {
      if (mounted && ownsAccountRequest(identity)) showError(context, error);
    } finally {
      if (mounted) {
        setState(() {
          pendingSession = null;
          deletingSession = false;
        });
      }
    }
  }

  Future<void> revokeOthers(
    List<Json> sessions,
    (Object?, String?, int?) identity,
  ) async {
    if (!ownsAccountRequest(identity) ||
        pendingSession != null ||
        ModalRoute.of(context)?.isCurrent == false) {
      return;
    }
    final targets = sessions
        .where((session) => session['current'] != true)
        .toList();
    if (targets.isEmpty) return;
    final ids = targets
        .map((session) => session['id'])
        .whereType<String>()
        .toSet();
    late final DialogRoute<bool> route;
    route = DialogRoute<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        scrollable: true,
        title: Text('Andere Geräte abmelden?'),
        content: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Du bleibst hier angemeldet. Nur diese ${ids.length} weiteren Geräte werden abgemeldet:',
            ),
            SizedBox(height: 12),
            for (final session in targets)
              Padding(
                padding: EdgeInsets.symmetric(vertical: 4),
                child: Text('• ${session['device'] ?? 'Weiteres Gerät'}'),
              ),
            SizedBox(height: 12),
            Text(
              'Zum erneuten Anmelden brauchen sie wieder deine Zugangsdaten.',
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () {
              if (ctx.mounted && route.isCurrent) {
                Navigator.pop(ctx, false);
              }
            },
            child: Text('Behalten'),
          ),
          FilledButton(
            onPressed: () {
              if (ctx.mounted && route.isCurrent) {
                Navigator.pop(ctx, ownsAccountRequest(identity));
              }
            },
            child: Text('Andere Geräte abmelden'),
          ),
        ],
      ),
    );
    void changed() {
      if (!ownsAccountRequest(identity)) {
        Future<void>.microtask(() {
          if (!ownsAccountRequest(identity) && route.isActive) {
            route.navigator?.removeRoute(route);
          }
        });
      }
    }

    state.addListener(changed);
    state.authenticationChanges.addListener(changed);
    bool? accepted;
    try {
      accepted = await Navigator.of(context).push(route);
    } finally {
      state.removeListener(changed);
      state.authenticationChanges.removeListener(changed);
    }
    if (accepted != true || !ownsAccountRequest(identity)) {
      return;
    }
    setState(() {
      pendingSession = 'other-devices';
      deletingSession = true;
    });
    var removed = 0;
    try {
      final fresh = await state.api.list('/auth/sessions');
      if (!ownsAccountRequest(identity)) return;
      final stillOwn = fresh
          .where((s) => s['current'] != true && ids.contains(s['id']))
          .map((s) => s['id'].toString())
          .toList();
      for (final id in stillOwn) {
        if (!ownsAccountRequest(identity)) return;
        await state.api.delete('/auth/sessions/$id');
        if (!ownsAccountRequest(identity)) return;
        removed++;
      }
      if (mounted && ownsAccountRequest(identity)) {
        toast(
          context,
          '$removed weitere ${removed == 1 ? 'Gerät ist' : 'Geräte sind'} abgemeldet. Hier bleibst du angemeldet.',
        );
      }
    } catch (error) {
      if (mounted && ownsAccountRequest(identity)) {
        showError(
          context,
          ApiError(
            '$removed weitere Geräte wurden abgemeldet. Die übrigen bleiben in deiner Liste; du kannst sie einzeln prüfen.',
          ),
        );
      }
    } finally {
      if (mounted && identical(state.user, ownerAccount)) {
        setState(() {
          pendingSession = null;
          deletingSession = false;
          if (ownsAccountRequest(identity)) version++;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: state,
    builder: (context, _) =>
        !state.isChild || !identical(state.user, ownerAccount)
        ? const SizedBox.shrink()
        : PageFrame(
            state: state,
            title: 'Dein Konto',
            showTitle: false,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                ChildSectionHero(
                  eyebrow: 'Konto',
                  title:
                      state.user?['display_name'] ??
                      'Dein Platz bei SchuleSchlau',
                  description: 'Dein Zugang und deine Geräte.',
                  icon: Icons.face_rounded,
                  facts: [
                    const ChildHeroFact(
                      icon: Icons.lock_outline_rounded,
                      label: 'Dein persönlicher Zugang',
                    ),
                    if ((state.user?['username'] ?? '').toString().isNotEmpty)
                      ChildHeroFact(
                        icon: Icons.person_outline_rounded,
                        label: state.user!['username'],
                      ),
                  ],
                ),
                SizedBox(
                  height: MediaQuery.sizeOf(context).width < 720 ? 8 : 24,
                ),
                ChildSectionTabs(
                  tabs: const [
                    (
                      id: 'devices',
                      label: 'Geräte',
                      icon: Icons.devices_rounded,
                    ),
                    (
                      id: 'profile',
                      label: 'Profil',
                      icon: Icons.account_circle_outlined,
                    ),
                    (
                      id: 'notifications',
                      label: 'Mitteilungen',
                      icon: Icons.notifications_none_rounded,
                    ),
                    (
                      id: 'photos',
                      label: 'Lokale Fotos',
                      icon: Icons.photo_library_outlined,
                    ),
                    (
                      id: 'about',
                      label: 'Über die App',
                      icon: Icons.info_outline_rounded,
                    ),
                  ],
                  selected: section,
                  onSelected: (value) {
                    if (!identical(state.user, ownerAccount)) return;
                    FocusManager.instance.primaryFocus?.unfocus();
                    setState(() => section = value);
                    state.collectionViews['child_account'] = {
                      'account': ownerAccount,
                      'section': value,
                    };
                  },
                ),
                SizedBox(
                  height: MediaQuery.sizeOf(context).width < 720 ? 12 : 20,
                ),
                if (section == 'profile')
                  Panel(
                    child: ProfilePhotoSettings(
                      state,
                      key: ValueKey((
                        ObjectKey(state),
                        ObjectKey(state.user),
                        state.familyId,
                        state.api.token,
                      )),
                    ),
                  ),
                if (section == 'devices') ...[
                  if (kIsWeb && MediaQuery.sizeOf(context).width >= 720) ...[
                    AndroidDownload(state.api),
                    const SizedBox(height: 16),
                  ],
                  if (MediaQuery.sizeOf(context).width >= 720)
                    heading(
                      'Angemeldete Geräte',
                      subtitle:
                          'Erkennst du ein Gerät nicht? Melde es hier ab.',
                    ),
                  LoadView<(List<dynamic>, (Object?, String?, int?))>(
                    key: ValueKey('child-devices:$owner:$version'),
                    load: () async {
                      final identity = state.api.requestIdentity();
                      try {
                        final values = await state.api.list('/auth/sessions');
                        if (!ownsAccountRequest(identity)) {
                          throw ApiError('Bitte lade die Geräte erneut.');
                        }
                        return (values, identity);
                      } catch (_) {
                        if (!ownsAccountRequest(identity)) {
                          throw ApiError('Bitte lade die Geräte erneut.');
                        }
                        rethrow;
                      }
                    },
                    builder: (result, reload) {
                      final values = result.$1;
                      final identity = result.$2;
                      final sessions =
                          values.map((value) => Json.from(value)).toList()
                            ..sort((a, b) {
                              final current = (b['current'] == true ? 1 : 0)
                                  .compareTo(a['current'] == true ? 1 : 0);
                              if (current != 0) return current;
                              final recent = (b['seen'] as num? ?? 0).compareTo(
                                a['seen'] as num? ?? 0,
                              );
                              return recent != 0
                                  ? recent
                                  : '${a['id']}'.compareTo('${b['id']}');
                            });
                      return Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          if (MediaQuery.sizeOf(context).width < 720)
                            Row(
                              children: [
                                Expanded(
                                  child: Semantics(
                                    header: true,
                                    child: Text(
                                      'Angemeldete Geräte',
                                      style: TextStyle(
                                        fontSize: 18,
                                        fontWeight: FontWeight.w800,
                                      ),
                                    ),
                                  ),
                                ),
                                IconButton(
                                  tooltip: 'Geräte aktualisieren',
                                  onPressed: () {
                                    if (ownsAccountRequest(identity)) {
                                      reload();
                                    }
                                  },
                                  icon: Icon(Icons.refresh_rounded),
                                ),
                              ],
                            )
                          else
                            Align(
                              alignment: Alignment.centerLeft,
                              child: OutlinedButton.icon(
                                onPressed: () {
                                  if (ownsAccountRequest(identity)) {
                                    reload();
                                  }
                                },
                                icon: Icon(Icons.refresh_rounded),
                                label: Text('Geräte aktualisieren'),
                              ),
                            ),
                          if (sessions
                              .where((session) => session['current'] != true)
                              .isNotEmpty)
                            Padding(
                              padding: EdgeInsets.only(top: 8),
                              child: OutlinedButton.icon(
                                onPressed: pendingSession == null
                                    ? () => revokeOthers(sessions, identity)
                                    : null,
                                icon: Icon(Icons.devices_other_rounded),
                                label: Text(
                                  pendingSession == 'other-devices'
                                      ? 'Andere Geräte werden abgemeldet …'
                                      : 'Andere Geräte gemeinsam abmelden',
                                ),
                              ),
                            ),
                          SizedBox(height: 12),
                          if (sessions.isEmpty)
                            Panel(
                              tone: PanelTone.subtle,
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  const Text(
                                    'Gerade werden keine Geräte angezeigt.',
                                  ),
                                  const SizedBox(height: 8),
                                  const Text(
                                    'Lade die Liste erneut, um deine angemeldeten Geräte zu sehen.',
                                  ),
                                  const SizedBox(height: 12),
                                  OutlinedButton.icon(
                                    onPressed: () {
                                      if (ownsAccountRequest(identity)) {
                                        setState(() => version++);
                                      }
                                    },
                                    icon: const Icon(Icons.refresh_rounded),
                                    label: const Text('Geräte neu laden'),
                                  ),
                                ],
                              ),
                            ),
                          for (final (index, session) in sessions.indexed)
                            Padding(
                              padding: const EdgeInsets.only(bottom: 12),
                              child: Panel(
                                child: Column(
                                  crossAxisAlignment:
                                      CrossAxisAlignment.stretch,
                                  children: [
                                    Semantics(
                                      button: true,
                                      label: 'Geräteinfos ansehen',
                                      child: InkWell(
                                        onTap: () => deviceDetails(
                                          Json.from(session),
                                          identity,
                                        ),
                                        borderRadius: BorderRadius.circular(12),
                                        child: Padding(
                                          padding: EdgeInsets.symmetric(
                                            vertical: 8,
                                          ),
                                          child: Row(
                                            crossAxisAlignment:
                                                CrossAxisAlignment.start,
                                            children: [
                                              Padding(
                                                padding: EdgeInsets.only(
                                                  top: 4,
                                                ),
                                                child: Icon(
                                                  Icons.devices_rounded,
                                                  color: context.palette.teal,
                                                  size: 28,
                                                ),
                                              ),
                                              const SizedBox(width: 14),
                                              Expanded(
                                                child: Column(
                                                  crossAxisAlignment:
                                                      CrossAxisAlignment.start,
                                                  children: [
                                                    Text(
                                                      session['device'],
                                                      style: const TextStyle(
                                                        fontWeight:
                                                            FontWeight.w700,
                                                        fontSize: 17,
                                                      ),
                                                    ),
                                                    if (session['seen']
                                                            is num &&
                                                        (session['seen'] as num)
                                                            .isFinite &&
                                                        (session['seen']
                                                                as num) >=
                                                            946684800 &&
                                                        (session['seen']
                                                                as num) <=
                                                            4133980800)
                                                      Text(
                                                        'Zuletzt aktiv: ${DateFormat('dd.MM.yyyy · HH:mm').format(DateTime.fromMillisecondsSinceEpoch(((session['seen'] as num) * 1000).toInt()).toLocal())}',
                                                        style: TextStyle(
                                                          color: context
                                                              .palette
                                                              .muted,
                                                        ),
                                                      ),
                                                    const SizedBox(height: 5),
                                                    Text(
                                                      session['current'] == true
                                                          ? 'Dieses Gerät'
                                                          : 'Weiteres angemeldetes Gerät',
                                                      style: TextStyle(
                                                        color: context
                                                            .palette
                                                            .muted,
                                                      ),
                                                    ),
                                                  ],
                                                ),
                                              ),
                                              const SizedBox(width: 8),
                                              Tooltip(
                                                message: 'Geräteinfos ansehen',
                                                child: Icon(
                                                  Icons.info_outline_rounded,
                                                  color: context.palette.muted,
                                                  size: 20,
                                                ),
                                              ),
                                            ],
                                          ),
                                        ),
                                      ),
                                    ),
                                    if (session['current'] == true) ...[
                                      const SizedBox(height: 12),
                                      Text(
                                        'Nach dem Abmelden brauchst du deine Zugangsdaten, um hier weiterzulernen.',
                                        style: TextStyle(
                                          color: context.palette.muted,
                                        ),
                                      ),
                                    ],
                                    const SizedBox(height: 16),
                                    Align(
                                      alignment: Alignment.centerRight,
                                      child: OutlinedButton.icon(
                                        onPressed: pendingSession != null
                                            ? null
                                            : () => revokeSession(
                                                Json.from(session),
                                                identity,
                                              ),
                                        icon: Icon(
                                          deletingSession &&
                                                  pendingSession ==
                                                      session['id']
                                              ? Icons.hourglass_top_rounded
                                              : Icons.logout_rounded,
                                        ),
                                        label: Text(
                                          deletingSession &&
                                                  pendingSession ==
                                                      session['id']
                                              ? 'Wird abgemeldet …'
                                              : session['current'] == true
                                              ? 'Hier abmelden'
                                              : 'Gerät abmelden',
                                          semanticsLabel:
                                              deletingSession &&
                                                  pendingSession ==
                                                      session['id']
                                              ? 'Gerät ${index + 1} wird abgemeldet'
                                              : session['current'] == true
                                              ? 'Auf diesem Gerät abmelden'
                                              : 'Gerät ${index + 1}: ${session['device'] ?? 'Weiteres Gerät'} abmelden',
                                        ),
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                            ),
                        ],
                      );
                    },
                  ),
                  if (kIsWeb && MediaQuery.sizeOf(context).width < 720) ...[
                    const SizedBox(height: 16),
                    ExpansionTile(
                      title: const Text('Android-App herunterladen'),
                      children: [AndroidDownload(state.api)],
                    ),
                  ],
                ],
                if (section == 'photos') ...[
                  heading(
                    'Noch nicht gesendete Fotos',
                    subtitle: 'Nur auf diesem Gerät, höchstens 24 Stunden. Öffnen sendet kein Foto.',
                  ),
                  LoadView<(List<Json>, (Object?, String?, int?))>(
                    key: ValueKey(('pending-local', ObjectKey(ownerAccount))),
                    load: () async {
                      final identity = state.api.requestIdentity();
                      try {
                        if (!ownsAccountRequest(identity) ||
                            ownerAccount?['id'] is! String) {
                          throw ApiError(
                            'Bitte lade die lokalen Fotos erneut.',
                          );
                        }
                        final photos = await state.pendingUploads.read(
                          ownerAccount!['id'],
                        );
                        if (!ownsAccountRequest(identity)) {
                          throw ApiError(
                            'Bitte lade die lokalen Fotos erneut.',
                          );
                        }
                        return (
                          photos
                              .where(
                                (photo) =>
                                    photo['child'] == ownerAccount!['child_id'],
                              )
                              .toList(),
                          identity,
                        );
                      } catch (_) {
                        if (!ownsAccountRequest(identity)) {
                          throw ApiError(
                            'Bitte lade die lokalen Fotos erneut.',
                          );
                        }
                        rethrow;
                      }
                    },
                    builder: (result, reload) {
                      final photos = result.$1;
                      final identity = result.$2;
                      return Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          if (photos.isEmpty)
                            Notice(
                              'Hier warten keine Fotos auf das Senden. Deine gespeicherten Heftseiten findest du unter Hefte.',
                            ),
                          if (photos.isNotEmpty)
                            Text(
                              '${counted(photos.length, 'Foto', 'Fotos')} auf diesem Gerät · höchstens 8 Fotos möglich',
                            ),
                          for (final photo in photos)
                            Padding(
                              padding: EdgeInsets.only(top: 12),
                              child: Panel(
                                child: Column(
                                  crossAxisAlignment:
                                      CrossAxisAlignment.stretch,
                                  children: [
                                    Text(
                                      'Foto ${photos.indexOf(photo) + 1} · noch nicht gesendet',
                                      style: TextStyle(
                                        fontWeight: FontWeight.bold,
                                      ),
                                    ),
                                    if (photo['created'] is num)
                                      Text(
                                        'Gespeichert am ${DateFormat('dd.MM.yyyy · HH:mm').format(DateTime.fromMillisecondsSinceEpoch((photo['created'] as num).toInt()).toLocal())}',
                                      ),
                                    Wrap(
                                      spacing: 8,
                                      runSpacing: 8,
                                      children: [
                                        TextButton.icon(
                                          onPressed: () async {
                                            if (!ownsAccountRequest(identity) ||
                                                ModalRoute.of(context)
                                                        ?.isCurrent ==
                                                    false) {
                                              return;
                                            }
                                            try {
                                              await showChildPhotoPreview(
                                                context,
                                                state,
                                                photos: [
                                                  base64Decode(photo['image']),
                                                ],
                                                title: 'Dein lokales Heftfoto',
                                              );
                                            } catch (_) {
                                              if (context.mounted &&
                                                  ownsAccountRequest(
                                                    identity,
                                                  )) {
                                                toast(
                                                  context,
                                                  'Dieses lokale Foto konnte nicht geöffnet werden.',
                                                );
                                              }
                                            }
                                          },
                                          icon: Icon(Icons.zoom_in_rounded),
                                          label: Text('Foto ansehen'),
                                        ),
                                        OutlinedButton.icon(
                                          onPressed: () {
                                            if (ownsAccountRequest(identity) &&
                                                ModalRoute.of(context)
                                                        ?.isCurrent !=
                                                    false) {
                                              openRoute(
                                                context,
                                                '/after-school/${ownerAccount!['child_id']}?day=${Uri.encodeQueryComponent(photo['day'])}',
                                              );
                                            }
                                          },
                                          icon: Icon(
                                            Icons.arrow_forward_rounded,
                                          ),
                                          label: Text('Zum zugehörigen Tag'),
                                        ),
                                      ],
                                    ),
                                  ],
                                ),
                              ),
                            ),
                          SizedBox(height: 12),
                          TextButton.icon(
                            onPressed: () {
                              if (ownsAccountRequest(identity)) reload();
                            },
                            icon: Icon(Icons.refresh_rounded),
                            label: Text('Lokale Fotos aktualisieren'),
                          ),
                        ],
                      );
                    },
                  ),
                ],
                if (section == 'about') ...[
                  ActionPanel(
                    actionLabel: 'Datenschutz ansehen',
                    onPressed: () {
                      if (identical(state.user, ownerAccount)) {
                        openRoute(context, '/privacy');
                      }
                    },
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(
                          'Wer sieht meine Daten?',
                          style: TextStyle(
                            fontWeight: FontWeight.w800,
                            fontSize: 18,
                          ),
                        ),
                        SizedBox(height: 8),
                        Text(
                          'Lies nach, wie SchuleSchlau mit deinen Daten umgeht. Deine Lerninhalte werden nicht öffentlich geteilt.',
                        ),
                      ],
                    ),
                  ),
                  SizedBox(height: 16),
                ],
                if (section == 'notifications') ...[
                  ChildActionTile(
                    title: 'Deine Neuigkeiten',
                    subtitle:
                        'Nachrichten und neue Lernrunden in der App ansehen.',
                    icon: Icons.notifications_active_outlined,
                    onTap: () => openRoute(context, '/notifications'),
                  ),
                  const SizedBox(height: 18),
                  NotificationPanel(state),
                ],
                if (section == 'about')
                  Panel(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        heading('Dein Lernen bleibt persönlich'),
                        const Text(
                          'Deine Eltern verwalten deinen Zugang und die verbindlichen Lernziele. Bei Fragen kannst du ihnen eine Nachricht schicken.',
                        ),
                        const SizedBox(height: 16),
                        OutlinedButton.icon(
                          onPressed: openMessages,
                          icon: const Icon(Icons.forum_outlined),
                          label: const Text('Nachrichten & Wünsche'),
                        ),
                        const SizedBox(height: 12),
                        Text(
                          'SchuleSchlau · $appVersion',
                          style: TextStyle(color: context.palette.muted),
                        ),
                        TextButton(
                          onPressed: () => showLicensePage(
                            context: context,
                            applicationName: 'SchuleSchlau',
                            applicationVersion: appVersion,
                          ),
                          child: const Text('Open-Source-Lizenzen'),
                        ),
                      ],
                    ),
                  ),
                if (widget.demoAccess != null) ...[
                  const SizedBox(height: 16),
                  widget.demoAccess!,
                ],
                const SizedBox(height: 16),
                Align(
                  alignment: Alignment.centerLeft,
                  child: ActionButton(
                    label: 'Abmelden',
                    secondary: true,
                    icon: Icons.logout_rounded,
                    onPressed: () async {
                      await state.logout(expectedAccountId: owner);
                      if (context.mounted && state.user == null) {
                        context.go('/login');
                      }
                    },
                  ),
                ),
              ],
            ),
          ),
  );
}
