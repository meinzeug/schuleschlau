import io
import json
import random
import subprocess
import sys
import tracemalloc
import weakref
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from fastapi import HTTPException
from PIL import Image, ImageFilter, ImageOps, ImageStat
from schulpilot import main
from schulpilot.db import DB, Material
from schulpilot.photo_isolation import normalize_photo
from sqlalchemy import func, select
from test_school_day import allow_synthetic_test_transport


def original_normalize(raw):
    with Image.open(io.BytesIO(raw)) as source:
        image = ImageOps.exif_transpose(source).convert('RGB')
        image.thumbnail((3200, 3200))
        warnings = []
        if min(image.size) < 600:
            warnings.append('Das Foto ist klein. Bitte prüfen, ob der Text gut lesbar ist.')
        probe = image.copy()
        probe.thumbnail((320, 320))
        probe = probe.convert('L').filter(ImageFilter.FIND_EDGES)
        if min(probe.size) > 4 and ImageStat.Stat(probe.crop((2, 2, probe.width - 2, probe.height - 2))).var[0] < 70:
            warnings.append('Das Foto enthält wenig erkennbare Details und könnte unscharf oder leer sein. Bitte prüfen.')
        output = io.BytesIO()
        image.save(output, format='JPEG', quality=95)
        return output.getvalue(), warnings


def fixture(fmt, *, orientation=1):
    image = Image.new('RGBA' if fmt == 'PNG' else 'RGB', (733, 501), 'green')
    for x in range(0, image.width, 17):
        for y in range(0, image.height, 19):
            image.putpixel((x, y), (x % 255, y % 255, 128, 70) if fmt == 'PNG' else (x % 255, y % 255, 128))
    output = io.BytesIO()
    exif = Image.Exif()
    exif[274] = orientation
    exif[270] = 'SYNTHETIC PRIVATE METADATA'
    image.save(output, format=fmt, exif=exif)
    return output.getvalue()


@pytest.mark.parametrize('fmt,orientation', [('JPEG', 1), ('JPEG', 3), ('JPEG', 6), ('PNG', 1), ('WEBP', 1)])
def test_photo_decoder_preserves_original_pixels_orientation_and_warning(fmt, orientation):
    raw = fixture(fmt, orientation=orientation)
    expected, warnings = original_normalize(raw)
    actual, geometry, actual_warnings = normalize_photo(raw)
    assert actual.readonly and actual == expected
    assert actual_warnings == warnings
    assert geometry['input_width'] == 733 and geometry['input_height'] == 501
    assert geometry['output_bytes'] == len(expected)
    with Image.open(io.BytesIO(expected)) as result:
        assert result.size == ((501, 733) if orientation == 6 else (733, 501))
        assert not result.getexif()


def test_decompression_bomb_is_rejected_by_decoder():
    image = Image.new('RGB', (4001, 4000), 'white')
    output = io.BytesIO()
    image.save(output, format='PNG')
    with pytest.raises(HTTPException) as exc:
        normalize_photo(output.getvalue())
    assert exc.value.status_code == 422


def test_real_decoder_rejects_oversized_normalized_jpeg():
    # A valid, bounded input can grow past the output limit when normalized to
    # quality 95. Check the actual encoding separately so a status-only fake or
    # a change to the output limit cannot make this regression pass by itself.
    pixels = random.Random(1304).randbytes(3200 * 3200 * 3)
    image = Image.frombytes('RGB', (3200, 3200), pixels)
    del pixels
    source = io.BytesIO()
    image.save(source, format='JPEG', quality=80)
    image.close()
    raw = source.getvalue()
    assert 0 < len(raw) <= 10 * 1024 * 1024
    with Image.open(io.BytesIO(raw)) as decoded:
        output = io.BytesIO()
        decoded.save(output, format='JPEG', quality=95)
        assert len(output.getbuffer()) > 10 * 1024 * 1024
    decoder = Path(__file__).resolve().parents[1] / 'schulpilot/photo_decoder.py'
    result = subprocess.run([sys.executable, '-I', str(decoder)], input=raw, capture_output=True,
                            timeout=30, check=True, env={'LANG': 'C.UTF-8', 'PATH': '/usr/bin:/bin'})
    length = int.from_bytes(result.stdout[:4], 'big')
    assert json.loads(result.stdout[4:4 + length]) == {'status': 'output_too_large'}
    assert result.stdout[4 + length:] == b''


def test_invalid_photo_and_decoder_failure_are_safe(monkeypatch):
    with pytest.raises(HTTPException) as exc:
        normalize_photo(b'not an image')
    assert exc.value.status_code == 422
    def timed_out(*args, **kwargs):
        assert kwargs['env'] == {'LANG': 'C.UTF-8', 'PATH': '/usr/bin:/bin'}
        assert kwargs['close_fds'] is True
        raise subprocess.TimeoutExpired('synthetic-command', 30)
    monkeypatch.setattr(subprocess, 'run', timed_out)
    with pytest.raises(HTTPException) as exc:
        normalize_photo(b'synthetic')
    assert exc.value.status_code == 503 and exc.value.headers['Retry-After'] == '2'


@pytest.mark.parametrize('buffer_type', [bytes, bytearray])
@pytest.mark.parametrize('case', ['valid', 'bad_signature', 'wrong_length'])
def test_photo_response_buffer_preserves_output_and_validation(monkeypatch, buffer_type, case):
    from schulpilot import photo_isolation

    raw = b'synthetic input'
    image = b'\xff\xd8\xffsynthetic' if case != 'bad_signature' else b'BADsynthetic'
    geometry = {'width': 1, 'height': 1, 'input_width': 1, 'input_height': 1,
                'input_bytes': len(raw), 'output_bytes': len(image) + (case == 'wrong_length'),
                'orientation': 'baked'}
    metadata = json.dumps({'status': 'ok', 'geometry': geometry, 'warnings': []}).encode()
    payload = buffer_type(len(metadata).to_bytes(4, 'big') + metadata + image)
    monkeypatch.setattr(photo_isolation, '_isolated_test_result', lambda _raw: payload)
    if case == 'valid':
        actual, actual_geometry, warnings = normalize_photo(raw)
        assert actual.readonly and actual == image and actual_geometry == geometry and warnings == []
    else:
        with pytest.raises(HTTPException) as exc:
            normalize_photo(raw)
        assert exc.value.status_code == 503


def test_large_normalized_response_is_not_copied_in_api(monkeypatch):
    from schulpilot import photo_isolation

    raw = b'synthetic input'
    image = b'\xff\xd8\xff' + b'x' * (9 * 1024 * 1024)
    geometry = {'width': 1, 'height': 1, 'input_width': 1, 'input_height': 1,
                'input_bytes': len(raw), 'output_bytes': len(image), 'orientation': 'baked'}
    metadata = json.dumps({'status': 'ok', 'geometry': geometry, 'warnings': []}).encode()
    payload = bytearray(len(metadata).to_bytes(4, 'big') + metadata + image)
    monkeypatch.setattr(photo_isolation, '_isolated_test_result', lambda _raw: payload)
    tracemalloc.start()
    try:
        result, actual_geometry, _ = normalize_photo(raw)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert result.readonly and result.obj is payload
    assert result == image and actual_geometry == geometry
    # Allow interpreter overhead, but not another copy of the JPEG.
    assert peak < len(image) // 2


def test_parallel_responses_and_invalid_buffer_are_released(monkeypatch):
    from schulpilot import photo_isolation

    class TrackedBuffer(bytearray):
        pass

    references = []
    barrier = Barrier(2)

    def response(raw):
        image = b'\xff\xd8\xff' + raw
        geometry = {'width': 1, 'height': 1, 'input_width': 1, 'input_height': 1,
                    'input_bytes': len(raw), 'output_bytes': len(image), 'orientation': 'baked'}
        metadata = json.dumps({'status': 'ok', 'geometry': geometry, 'warnings': []}).encode()
        payload = TrackedBuffer(len(metadata).to_bytes(4, 'big') + metadata + image)
        references.append(weakref.ref(payload))
        if raw != b'invalid':
            barrier.wait(timeout=5)
        else:
            payload[-len(image)] = 0
        return payload

    monkeypatch.setattr(photo_isolation, '_isolated_test_result', response)

    def normalize_and_discard(raw):
        result, _, _ = normalize_photo(raw)
        assert result.readonly and result == b'\xff\xd8\xff' + raw

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(normalize_and_discard, [b'first', b'second']))
    assert len(references) == 2 and all(ref() is None for ref in references)

    def reject_and_discard():
        try:
            normalize_photo(b'invalid')
        except HTTPException as error:
            assert error.status_code == 503
        else:
            pytest.fail('Invalid JPEG signature was accepted')

    reject_and_discard()
    assert len(references) == 3 and all(ref() is None for ref in references)


def test_busy_intake_preserves_upload_and_idempotent_retry(api, household):
    allow_synthetic_test_transport()
    _, child = household
    path = f"/api/children/{child['id']}/materials"
    headers = {'Idempotency-Key': 'photo-capacity-test-0001'}
    image = fixture('JPEG')
    assert main._PHOTO_REQUEST_SLOT.acquire(blocking=False)
    try:
        refused = api.post(path, files={'file': ('test.jpg', image, 'image/jpeg')}, headers=headers)
        assert refused.status_code == 503 and refused.headers['Retry-After'] == '2'
        with DB() as db:
            assert db.scalar(select(func.count()).select_from(Material)) == 0
    finally:
        main._PHOTO_REQUEST_SLOT.release()
    first = api.post(path, files={'file': ('test.jpg', image, 'image/jpeg')}, headers=headers)
    second = api.post(path, files={'file': ('test.jpg', image, 'image/jpeg')}, headers=headers)
    assert first.status_code == second.status_code == 201
    assert first.json()['id'] == second.json()['id']
    with DB() as db:
        assert db.scalar(select(func.count()).select_from(Material)) == 1
