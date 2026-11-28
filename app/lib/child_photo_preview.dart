import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'api.dart';
import 'ui.dart';

/// Only local, already selected photos. Opening this viewer never uploads.
Future<void> showChildPhotoPreview(
  BuildContext context,
  AppState state, {
  required List<Uint8List> photos,
  int initialIndex = 0,
  String title = 'Deine Fotos',
}) async {
  if (photos.isEmpty || photos.length > 8 || state.user == null) return;
  final owner = state.user, family = state.familyId;
  final identity = state.api.requestIdentity();
  bool current() =>
      context.mounted &&
      identical(state.user, owner) &&
      state.familyId == family &&
      state.api.ownsRequest(identity);
  late final DialogRoute<void> route;
  route = DialogRoute<void>(
    context: context,
    builder: (_) => ListenableBuilder(
      listenable: state,
      builder: (_, _) => current()
          ? _LocalPhotoPreview(
              photos: photos,
              initialIndex: initialIndex,
              title: title,
              isCurrent: current,
              close: () {
                if (route.isCurrent) route.navigator?.pop();
              },
            )
          : SizedBox.shrink(),
    ),
  );
  void changed() {
    if (!current()) {
      // Intent changes can arrive while Flutter is building another route.
      // Remove the stale viewer after that synchronous notification completes.
      Future<void>.microtask(() {
        if (!current() && route.isActive) route.navigator?.removeRoute(route);
      });
    }
  }

  state.addListener(changed);
  state.authenticationChanges.addListener(changed);
  try {
    await Navigator.of(context, rootNavigator: true).push(route);
  } finally {
    state.removeListener(changed);
    state.authenticationChanges.removeListener(changed);
  }
}

class _LocalPhotoPreview extends StatefulWidget {
  final List<Uint8List> photos;
  final int initialIndex;
  final String title;
  final bool Function() isCurrent;
  final VoidCallback close;
  const _LocalPhotoPreview({
    required this.photos,
    required this.initialIndex,
    required this.title,
    required this.isCurrent,
    required this.close,
  });
  @override
  State<_LocalPhotoPreview> createState() => _LocalPhotoPreviewState();
}

class _LocalPhotoPreviewState extends State<_LocalPhotoPreview> {
  late int index = widget.initialIndex.clamp(0, widget.photos.length - 1);
  final zoom = TransformationController();
  final Map<int, MemoryImage> images = {};
  void move(int delta) {
    if (!widget.isCurrent()) {
      widget.close();
      return;
    }
    final next = index + delta;
    if (next < 0 || next >= widget.photos.length) return;
    setState(() {
      index = next;
      zoom.value = Matrix4.identity();
    });
  }

  void scale(double delta) {
    if (!widget.isCurrent()) {
      widget.close();
      return;
    }
    final next = (zoom.value.getMaxScaleOnAxis() + delta).clamp(1.0, 8.0);
    zoom.value = Matrix4.diagonal3Values(next, next, 1);
  }

  void resetZoom() {
    if (!widget.isCurrent()) {
      widget.close();
      return;
    }
    zoom.value = Matrix4.identity();
  }

  @override
  void dispose() {
    zoom.dispose();
    for (final image in images.values) {
      image.evict();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Dialog.fullscreen(
    child: Scaffold(
      appBar: AppBar(
        title: Text(widget.title),
        leading: IconButton(
          tooltip: 'Zurück zu deinen Fotos',
          onPressed: widget.close,
          icon: Icon(Icons.close_rounded),
        ),
      ),
      body: CallbackShortcuts(
        bindings: {
          SingleActivator(LogicalKeyboardKey.arrowLeft): () => move(-1),
          SingleActivator(LogicalKeyboardKey.arrowRight): () => move(1),
          SingleActivator(LogicalKeyboardKey.equal, shift: true): () =>
              scale(1),
          SingleActivator(LogicalKeyboardKey.minus): () => scale(-1),
          SingleActivator(LogicalKeyboardKey.digit0): resetZoom,
        },
        child: Focus(
          autofocus: true,
          child: Column(
            children: [
              Padding(
                padding: EdgeInsets.all(8),
                child: Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  alignment: WrapAlignment.center,
                  children: [
                    if (widget.photos.length > 1) ...[
                      IconButton(
                        tooltip: 'Vorheriges Foto',
                        onPressed: index > 0 ? () => move(-1) : null,
                        icon: Icon(Icons.chevron_left_rounded),
                      ),
                      Semantics(
                        liveRegion: true,
                        child: Text('${index + 1} von ${widget.photos.length}'),
                      ),
                      IconButton(
                        tooltip: 'Nächstes Foto',
                        onPressed: index + 1 < widget.photos.length
                            ? () => move(1)
                            : null,
                        icon: Icon(Icons.chevron_right_rounded),
                      ),
                    ],
                    ValueListenableBuilder<Matrix4>(
                      valueListenable: zoom,
                      builder: (context, value, _) => IconButton(
                        tooltip: 'Foto vergrößern',
                        onPressed: value.getMaxScaleOnAxis() < 8
                            ? () => scale(1)
                            : null,
                        icon: Icon(Icons.zoom_in_rounded),
                      ),
                    ),
                    ValueListenableBuilder<Matrix4>(
                      valueListenable: zoom,
                      builder: (context, value, _) => Semantics(
                        liveRegion: true,
                        label:
                            'Vergrößerung ${(value.getMaxScaleOnAxis() * 100).round()} Prozent',
                        child: ExcludeSemantics(
                          child: Text(
                            '${(value.getMaxScaleOnAxis() * 100).round()} %',
                          ),
                        ),
                      ),
                    ),
                    ValueListenableBuilder<Matrix4>(
                      valueListenable: zoom,
                      builder: (context, value, _) => IconButton(
                        tooltip: 'Foto verkleinern',
                        onPressed: value.getMaxScaleOnAxis() > 1
                            ? () => scale(-1)
                            : null,
                        icon: Icon(Icons.zoom_out_rounded),
                      ),
                    ),
                    TextButton(
                      onPressed: resetZoom,
                      child: Text('Ganze Seite'),
                    ),
                  ],
                ),
              ),
              Text(
                'Nur auf diesem Gerät · noch nicht abgegeben',
                style: TextStyle(color: context.palette.muted),
              ),
              SizedBox(height: 8),
              Expanded(
                child: ClipRect(
                  child: InteractiveViewer(
                    transformationController: zoom,
                    minScale: 1,
                    maxScale: 8,
                    child: Center(
                      child: Image(
                        image: images.putIfAbsent(
                          index,
                          () => MemoryImage(widget.photos[index]),
                        ),
                        semanticLabel:
                            'Foto ${index + 1} von ${widget.photos.length}',
                        errorBuilder: (_, _, _) => Padding(
                          padding: EdgeInsets.all(24),
                          child: Text(
                            'Das Foto kann hier nicht angezeigt werden. Es bleibt auf diesem Gerät.',
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    ),
  );
}
