"""Synthetic adapter tests; underlying database and transport tests are separate."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from schulpilot import private_pilot_worker as worker
from schulpilot.providers import ProviderError


def test_ordinary_photo_does_not_read_credential(monkeypatch):
    load = Mock(side_effect=AssertionError)
    select = Mock(return_value=None)
    monkeypatch.setattr(worker, "operator_record", load)
    monkeypatch.setattr(worker, "select_photo_transport", select)
    assert worker.prepare_transport("database", "job", countercheck=False) is None
    load.assert_not_called()
    select.assert_called_once_with("database", "job", countercheck=False, load_record=load)


def test_scoped_rejection_is_a_safe_error(monkeypatch):
    select = Mock(side_effect=worker.PrivatePhotoNotPermitted())
    monkeypatch.setattr(worker, "select_photo_transport", select)
    with pytest.raises(ProviderError, match="Foto bleibt gespeichert"):
        worker.prepare_transport("database", "job", countercheck=True)


@pytest.mark.parametrize("countercheck", [False, True])
def test_exact_phase_and_job_are_passed_to_writer(countercheck):
    writer = Mock(return_value="exact job")
    transport = SimpleNamespace(job_id="job", publication_job=writer)
    assert worker.publication_job("db", "job", "config", transport, countercheck=countercheck) == "exact job"
    writer.assert_called_once_with("db", "config", countercheck=countercheck)
    with pytest.raises(ProviderError):
        worker.publication_job("db", "other", "config", transport, countercheck=countercheck)
    writer.assert_called_once()


def test_denied_writer_cannot_return_a_job():
    writer = Mock(return_value=None)
    transport = SimpleNamespace(job_id="job", publication_job=writer)
    with pytest.raises(ProviderError):
        worker.publication_job("db", "job", "config", transport, countercheck=False)
