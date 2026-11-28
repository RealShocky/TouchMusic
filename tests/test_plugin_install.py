import hashlib
from io import BytesIO
import time
from zipfile import ZipFile
import pytest
from touchmusic.plugin_catalog import DOWNLOADS, download_plugin
from touchmusic.plugin_install import install_reviewed
from touchmusic.plugin_scan import discover


def fixture_archive(tmp_path, monkeypatch, unsafe=False):
    archive = tmp_path/'reviewed.zip'
    with ZipFile(archive, 'w') as zipped:
        zipped.writestr('../escaped.vst3' if unsafe else 'Publisher/Fixture.vst3/Contents/x86_64-win/Fixture.vst3', b'native fixture')
        zipped.writestr('setup.exe', b'never execute')
    monkeypatch.setitem(DOWNLOADS, 'SnapTune', {**DOWNLOADS['SnapTune'],
                       'sha256': hashlib.sha256(archive.read_bytes()).hexdigest()})
    return archive


def test_reviewed_install_is_discoverable_and_never_executes_or_overwrites(tmp_path, monkeypatch):
    archive = fixture_archive(tmp_path, monkeypatch)
    root = tmp_path/'plugins'
    target = install_reviewed('SnapTune', archive, root)
    assert discover([root]) == [str((target/'Fixture.vst3').resolve())]
    assert not list(root.rglob('setup.exe'))
    assert install_reviewed('SnapTune', archive, root) == target


def test_unsafe_or_modified_archive_leaves_no_install(tmp_path, monkeypatch):
    archive = fixture_archive(tmp_path, monkeypatch, unsafe=True)
    root = tmp_path/'plugins'
    with pytest.raises(ValueError, match='Unsafe'):
        install_reviewed('SnapTune', archive, root)
    assert not list(root.iterdir())
    assert not (tmp_path/'escaped.vst3').exists()
    archive.write_bytes(b'tampered')
    with pytest.raises(ValueError, match='checksum'):
        install_reviewed('SnapTune', archive, root)


def test_verified_cache_and_offline_failure_never_make_network_requests(tmp_path, monkeypatch):
    archive = fixture_archive(tmp_path, monkeypatch)
    cached = tmp_path/DOWNLOADS['SnapTune']['filename']
    cached.write_bytes(archive.read_bytes())
    def forbidden(*a, **kw):
        raise AssertionError('Network must not be called.')
    assert download_plugin('SnapTune', tmp_path, forbidden, allow_network=False) == cached
    cached.write_bytes(b'corrupt cache')
    with pytest.raises(RuntimeError, match='Offline'):
        download_plugin('SnapTune', tmp_path, forbidden, allow_network=False)


def test_multi_architecture_archive_selects_x64_without_overwriting(tmp_path, monkeypatch):
    archive = tmp_path/'two-architectures.zip'
    with ZipFile(archive, 'w') as zipped:
        zipped.writestr('VST3/Win32/Fixture.vst3', b'32-bit')
        zipped.writestr('VST3/x64/Fixture.vst3', b'64-bit')
    monkeypatch.setitem(DOWNLOADS, 'SnapTune', {**DOWNLOADS['SnapTune'],
                       'sha256': hashlib.sha256(archive.read_bytes()).hexdigest()})
    installed = install_reviewed('SnapTune', archive, tmp_path/'plugins')
    assert (installed/'Fixture.vst3').read_bytes() == b'64-bit'


def test_download_failure_is_logged_and_install_refreshes_ui_without_closing(tmp_path, monkeypatch, qt_application, caplog):
    from touchmusic import ui, plugin_center
    from touchmusic.library import VoiceLibrary
    monkeypatch.setattr(ui, 'DATA', tmp_path)
    monkeypatch.setattr(ui, 'VoiceLibrary', lambda: VoiceLibrary(tmp_path/'voices'))
    monkeypatch.setattr(plugin_center, 'standard_folders', lambda: [])
    window = ui.MainWindow()
    def complete():
        deadline = time.monotonic()+5
        while time.monotonic() < deadline:
            qt_application.processEvents()
            window.plugin_center.poll()
            if not window.plugin_center.task:
                return
            time.sleep(.005)
        pytest.fail('Plugin operation did not finish.')
    try:
        window.show()
        complete()
        center = window.plugin_center
        center.catalog.setCurrentRow(0)
        def fail(*a, **kw):
            raise OSError('blocked download fixture')
        monkeypatch.setattr(plugin_center, 'download_plugin', fail)
        center.download()
        complete()
        assert window.isVisible() and 'blocked download fixture' in center.status.text()
        assert 'plugin_center_operation_failed' in caplog.text
        archive = fixture_archive(tmp_path, monkeypatch)
        downloads = tmp_path/'plugin-downloads'
        downloads.mkdir()
        (downloads/DOWNLOADS['SnapTune']['filename']).write_bytes(archive.read_bytes())
        center.install()
        complete()
        assert window.isVisible() and center.installed.count() == 1
        assert 'Installation completed' in center.status.text()
    finally:
        window.close()
