import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:schulpilot/api.dart';
import 'package:schulpilot/pending_uploads.dart';

class _ControlledDraftStorage extends FlutterSecureStorage {
  bool rejectWrites = false;
  final _values = <String, String>{};
  @override
  Future<String?> read({
    required String key,
    AppleOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    AppleOptions? mOptions,
    WindowsOptions? wOptions,
  }) async => _values[key];

  @override
  Future<void> write({
    required String key,
    required String? value,
    AppleOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    AppleOptions? mOptions,
    WindowsOptions? wOptions,
  }) async {
    if (rejectWrites && key == PendingUploads.storageKey) {
      throw const FileSystemException(
        'synthetic write',
        '',
        OSError('No space left on device', 28),
      );
    }
    if (value == null) {
      _values.remove(key);
    } else {
      _values[key] = value;
    }
  }
}

void main() {
  test('failed photo draft write preserves the saved photo and allows explicit retry', () async {
    final storage = _ControlledDraftStorage();
    final pending = PendingUploads(storage);
    final oldKey = await pending.add(
      'fixture',
      'child',
      'day',
      Uint8List.fromList([1, 2, 3]),
    );
    final oldValue = await storage.read(key: PendingUploads.storageKey);
    final nextImage = Uint8List.fromList([4, 5, 6]);
    storage.rejectWrites = true;
    await expectLater(
      pending.add('fixture', 'child', 'day', nextImage),
      throwsA(
        isA<ApiError>().having(
          (e) => e.message,
          'message',
          allOf(contains('nicht hochgeladen'), contains('Gerätespeicher')),
        ),
      ),
    );
    expect(await storage.read(key: PendingUploads.storageKey), oldValue);
    final reopened = PendingUploads(storage);
    expect((await reopened.read('fixture')).map((row) => row['key']), [oldKey]);
    storage.rejectWrites = false;
    final newKey = await reopened.add('fixture', 'child', 'day', nextImage);
    final rows = await reopened.read('fixture');
    expect(rows.map((row) => row['key']), [oldKey, newKey]);
    expect(rows.map((row) => row['image']), [
      base64Encode([1, 2, 3]),
      base64Encode(nextImage),
    ]);
  });

  test(
    'failed crop replacement retains original image, identity and receipt',
    () async {
      final storage = _ControlledDraftStorage();
      final pending = PendingUploads(storage);
      final oldKey = await pending.add(
        'fixture',
        'child',
        'day',
        Uint8List.fromList([1, 2, 3]),
        receiptId: 'original-receipt',
      );
      final before = await storage.read(key: PendingUploads.storageKey);
      final cropped = Uint8List.fromList([4, 5]);
      storage.rejectWrites = true;
      await expectLater(
        pending.replace(
          'fixture',
          'child',
          'day',
          oldKey,
          cropped,
          isCurrent: () => true,
        ),
        throwsA(isA<FileSystemException>()),
      );
      expect(await storage.read(key: PendingUploads.storageKey), before);
      storage.rejectWrites = false;
      await pending.replace(
        'fixture',
        'child',
        'day',
        oldKey,
        cropped,
        isCurrent: () => true,
      );
      final row = (await PendingUploads(storage).read('fixture')).single;
      expect(row['key'], oldKey);
      expect(row['receipt'], 'original-receipt');
      expect(row['image'], base64Encode(cropped));
    },
  );
}
