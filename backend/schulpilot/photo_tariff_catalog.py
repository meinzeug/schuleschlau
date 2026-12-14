"""Retrieve only the public Azure tariff metadata, outside application transactions."""
import json
from datetime import datetime, timezone

import httpx

from .photo_tariff_snapshot import _unique_pairs, book_from_snapshot

_MODELS = ('openai/gpt-6-luna', 'openai/gpt-6.1-sol')
_ROOT = 'https://openrouter.ai/api/v1/models/'
_MAX_CATALOG_BYTES = 256 * 1024
_FIELDS = ('tag', 'name', 'max_prompt_tokens', 'max_completion_tokens', 'pricing')


def _project(model, raw):
    if type(raw) is not bytes or not 1 <= len(raw) <= _MAX_CATALOG_BYTES:
        raise ValueError('Unexpected public catalog response size')
    body = json.loads(raw, object_pairs_hook=_unique_pairs)
    try:
        data = body['data']
        endpoints = data['endpoints']
        arch = data['architecture']
        if (data['id'] != model or type(endpoints) is not list
                or 'image' not in arch['input_modalities'] or 'text' not in arch['output_modalities']):
            raise ValueError
        [ep] = [e for e in endpoints if e.get('tag') == 'azure']
        if (ep['provider_name'] != 'Azure' or not ep['name'].startswith('Azure | ')
                or not {'structured_outputs', 'response_format'} <= set(ep['supported_parameters'])):
            raise ValueError
        return {'model_id': model, **{key: ep[key] for key in _FIELDS}}
    except (AttributeError, KeyError, TypeError, ValueError):
        raise ValueError('Catalog lacks the unique expected Azure route') from None


def fetch_public_snapshot(*, transport=None, clock=None):
    """Return a validated snapshot; caller decides delivery and file ownership."""
    clock = clock or (lambda: datetime.now(timezone.utc))
    observed = clock()
    endpoints = []
    with httpx.Client(timeout=7, follow_redirects=False, trust_env=False, transport=transport,
                      headers={'Accept': 'application/json', 'Cache-Control': 'no-cache'}) as client:
        for model in _MODELS:
            with client.stream('GET', _ROOT + model + '/endpoints') as response:
                response.raise_for_status()
                if response.headers.get('content-type', '').split(';', 1)[0].strip() != 'application/json':
                    raise ValueError('Unexpected public catalog response content type')
                content = bytearray()
                for chunk in response.iter_bytes(chunk_size=8192):
                    if len(content) + len(chunk) > _MAX_CATALOG_BYTES:
                        raise ValueError('Public catalog exceeded the response limit')
                    content.extend(chunk)
            endpoints.append(_project(model, bytes(content)))
    output = json.dumps({'version': 1, 'observed_at': observed.isoformat(), 'endpoints': endpoints},
                        allow_nan=False, sort_keys=True, separators=(',', ':')).encode()
    book_from_snapshot(output, now=clock())
    return output
