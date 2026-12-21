"""Worker pool processes must see settings saved from the admin UI."""
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.config import settings
from app.workers import celery_app as wc


def _fake_session(rows):
    @contextmanager
    def factory():
        class Q:
            def all(self):
                return rows

        yield SimpleNamespace(query=lambda *_: Q())

    return factory


@pytest.fixture
def restore_settings():
    saved = settings.use_diarization
    yield
    settings.use_diarization = saved


def test_pool_process_init_applies_db_overrides(monkeypatch, restore_settings):
    settings.use_diarization = False
    rows = [SimpleNamespace(key="use_diarization", value="true")]
    monkeypatch.setattr("app.database.get_sync_session", _fake_session(rows))
    wc.apply_db_settings_in_child()
    assert settings.use_diarization is True


def test_empty_settings_table_is_not_an_error(monkeypatch, caplog, restore_settings):
    monkeypatch.setattr("app.database.get_sync_session", _fake_session([]))
    wc.apply_db_settings()
    assert "Could not load DB settings" not in caplog.text


def test_pool_process_init_is_registered():
    from celery.signals import worker_process_init

    receivers = [r[1]() for r in worker_process_init.receivers]
    assert wc.apply_db_settings_in_child in receivers
