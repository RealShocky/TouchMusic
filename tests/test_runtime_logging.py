import json
import logging
from touchmusic.logging_setup import SessionLog, export_support_bundle
from zipfile import ZipFile
import subprocess
import sys


def test_unclean_session_and_exceptions_survive_restart(tmp_path):
    first = SessionLog(tmp_path, capture_streams=False, install_hooks=False)
    try:
        raise ValueError('download fixture failed')
    except ValueError as exc:
        first.exception_hook(type(exc), exc, exc.__traceback__)
    first.close(clean=False)
    second = SessionLog(tmp_path, capture_streams=False, install_hooks=False)
    try:
        assert second.previous_unclean
        content = second.path.read_text('utf-8')
        assert 'download fixture failed' in content and 'previous_session_unclean' in content
        assert all(json.loads(line)['version'] for line in content.splitlines())
    finally:
        second.close()
    assert json.loads((tmp_path/'logs/session.json').read_text('utf-8'))['clean']


def test_rotated_support_logs_exclude_voice_and_settings_assets(tmp_path):
    session = SessionLog(tmp_path, capture_streams=False, install_hooks=False, max_bytes=1024, backups=2)
    try:
        for _ in range(80):
            logging.getLogger('touchmusic.test').info('bounded fixture '+100*'x')
        assert len(list(session.directory.glob('touchmusic.log*'))) <= 3
        (tmp_path/'private.wav').write_bytes(b'private audio')
        (tmp_path/'settings.json').write_text('{"secret":"private"}')
        out = tmp_path/'support.zip'
        export_support_bundle(out, session.directory, {'version': 'fixture', 'audio_running': False})
        with ZipFile(out) as zipped:
            assert 'diagnostics.json' in zipped.namelist()
            assert not any('private.wav' in name or 'settings.json' in name for name in zipped.namelist())
            assert sum(item.file_size for item in zipped.infolist()) < 12*1024*1024
    finally:
        session.close()


def test_real_process_unhandled_exception_leaves_persistent_evidence(tmp_path):
    code = ('import sys; from touchmusic.logging_setup import SessionLog; '
            'session=SessionLog(sys.argv[1]); raise RuntimeError("unhandled child fixture")')
    result = subprocess.run([sys.executable, '-c', code, str(tmp_path)], capture_output=True, timeout=10)
    assert result.returncode != 0
    assert 'unhandled child fixture' in (tmp_path/'logs/touchmusic.log').read_text('utf-8')
    assert not json.loads((tmp_path/'logs/session.json').read_text('utf-8'))['clean']
