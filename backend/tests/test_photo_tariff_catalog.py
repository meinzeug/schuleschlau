import json

import httpx
import pytest
from schulpilot.photo_tariff_catalog import fetch_public_snapshot
from schulpilot.photo_tariff_snapshot import book_from_snapshot
from test_photo_tariff_binding import ENDPOINT, NOW
from test_photo_tariff_snapshot import LUNA


@pytest.mark.parametrize('bad', [None, 'redirect', 'oversize', 'wrong_model', 'duplicate', 'no_images', 'wrong_azure'])
def test_catalog_only_accepts_bounded_public_azure_metadata(bad):
    calls = []
    by_model = {ep['model_id']: ep for ep in (LUNA, ENDPOINT)}

    def reply(request):
        model = request.url.path.removeprefix('/api/v1/models/').removesuffix('/endpoints')
        assert request.method == 'GET' and request.url.host == 'openrouter.ai' and model in by_model
        assert not request.content and 'authorization' not in request.headers and not request.url.query
        calls.append(model)
        endpoint = {**by_model[model], 'provider_name': 'Azure',
                    'supported_parameters': ['response_format', 'structured_outputs'], 'not_persisted': True}
        arch = {'input_modalities': ['image', 'text'], 'output_modalities': ['text']}
        if bad == 'redirect':
            return httpx.Response(302, headers={'location': 'https://example.org/'})
        if bad == 'oversize':
            return httpx.Response(200, headers={'content-type': 'application/json'}, content=b' ' * 262145)
        if bad == 'wrong_azure':
            endpoint['provider_name'] = 'another provider'
        if bad == 'no_images':
            arch['input_modalities'] = ['text']
        return httpx.Response(200, json={'data': {'id': 'wrong' if bad == 'wrong_model' else model,
            'architecture': arch, 'endpoints': [endpoint, endpoint] if bad == 'duplicate' else [endpoint]}})

    args = {'transport': httpx.MockTransport(reply), 'clock': lambda: NOW}
    if bad:
        with pytest.raises((ValueError, httpx.HTTPStatusError)):
            fetch_public_snapshot(**args)
        assert len(calls) == 1
    else:
        result = fetch_public_snapshot(**args)
        assert len(book_from_snapshot(result, now=NOW).records) == 2
        assert set(calls) == set(by_model)
        assert all('not_persisted' not in ep for ep in json.loads(result)['endpoints'])
