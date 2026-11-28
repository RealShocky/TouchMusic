import pytest
from touchmusic.model_files import configure_offline, model_file


def test_offline_launch_configures_both_model_libraries_before_loading(monkeypatch):
    monkeypatch.setenv('TOUCHMUSIC_OFFLINE', '1')
    monkeypatch.setenv('HF_HUB_OFFLINE', '0')
    monkeypatch.setenv('TRANSFORMERS_OFFLINE', '0')
    assert configure_offline()
    import os
    assert os.environ['HF_HUB_OFFLINE'] == os.environ['TRANSFORMERS_OFFLINE'] == '1'


def test_cached_model_is_returned_without_online_probe(tmp_path):
    calls = []
    def cached(*args, **kw):
        calls.append(kw['local_files_only'])
        assert kw['local_files_only']
        return 'cached-model'
    assert model_file('repo', 'file', tmp_path, cached) == 'cached-model'
    assert calls == [True]


def test_missing_offline_model_fails_before_network_attempt(tmp_path, monkeypatch):
    monkeypatch.setenv('TOUCHMUSIC_OFFLINE', '1')
    monkeypatch.setenv('HF_HUB_OFFLINE', '1')
    monkeypatch.setenv('TRANSFORMERS_OFFLINE', '1')
    calls = []
    def missing(*args, **kw):
        calls.append(kw['local_files_only'])
        assert kw['local_files_only']
        raise FileNotFoundError('no cache')
    with pytest.raises(RuntimeError, match='not cached'):
        model_file('repo', 'file', tmp_path, missing)
    assert calls == [True]


def test_online_setup_downloads_only_when_cache_is_missing(tmp_path, monkeypatch):
    monkeypatch.delenv('TOUCHMUSIC_OFFLINE', raising=False)
    monkeypatch.delenv('HF_HUB_OFFLINE', raising=False)
    calls = []
    def download(*args, **kw):
        calls.append(kw['local_files_only'])
        if kw['local_files_only']:
            raise FileNotFoundError('no cache')
        return 'downloaded-model'
    assert model_file('repo', 'file', tmp_path, download) == 'downloaded-model'
    assert calls == [True, False]
