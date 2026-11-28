import time
from pathlib import Path
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QListWidgetItem
from touchmusic import ui, plugin_center
from touchmusic.library import VoiceLibrary
from touchmusic.plugin_scan import fingerprint


def make_window(tmp_path, monkeypatch):
    monkeypatch.setattr(ui, 'DATA', tmp_path)
    monkeypatch.setattr(ui, 'VoiceLibrary', lambda: VoiceLibrary(tmp_path/'voices'))
    monkeypatch.setattr(plugin_center, 'standard_folders', lambda: [])
    window = ui.MainWindow()
    window.plugin_center.timer.stop()
    path = tmp_path/'fixture.vst3'
    path.write_bytes(b'fixture native identity')
    item = QListWidgetItem('Fixture')
    item.setData(Qt.UserRole, str(path))
    center = window.plugin_center
    center.installed.addItem(item)
    center.reports[str(path)] = {'status': 'Passed smoke test', 'binary_sha256': fingerprint(path)}
    center.installed.setCurrentRow(0)
    return window, str(path)


@pytest.mark.parametrize('blocked,expected', [('audio', 'Stop audio'), ('editor', 'Close the native editor'), ('busy', 'Wait for')])
def test_load_explains_rack_blockers_in_the_visible_plugin_center(tmp_path, monkeypatch, blocked, expected):
    window, path = make_window(tmp_path, monkeypatch)
    try:
        if blocked == 'audio':
            window.engine.external = True
        elif blocked == 'editor':
            window.engine.rack.editor_open = True
        else:
            window.engine.rack.loading = True
        window.plugin_center.load()
        assert expected in window.plugin_center.status.text()
        assert not window.engine.rack.slots
    finally:
        window.engine.external = False
        window.engine.rack.editor_open = window.engine.rack.loading = False
        window.close()


def test_successful_background_load_opens_fx_rack_and_shows_completion(tmp_path, monkeypatch, qt_application):
    window, path = make_window(tmp_path, monkeypatch)
    monkeypatch.setattr(window.engine.rack, 'add', lambda path, name=None: window.engine.rack.slots.append(
        {'path': path, 'plugin_name': '', 'parameters': {'mix': .5}, 'bypass': False}))
    try:
        window.plugin_center.load()
        deadline = time.monotonic()+3
        while time.monotonic() < deadline:
            window.plugin_center.poll()
            if window.workspaces.navigation.currentItem().text() == 'FX rack':
                break
            time.sleep(.005)
        assert window.workspaces.navigation.currentItem().text() == 'FX rack'
        assert 'Effect loaded' in window.plugin_center.status.text()
        assert window.plugin_dialog.effects.count() == 1
    finally:
        window.close()


def test_failed_background_load_explains_failure_without_switching_pages(tmp_path, monkeypatch):
    window, path = make_window(tmp_path, monkeypatch)
    def fail(*args):
        raise RuntimeError('native load fixture failed')
    monkeypatch.setattr(window.engine.rack, 'add', fail)
    try:
        window.plugin_center.load()
        deadline = time.monotonic()+3
        while window.plugin_center.loading_fx_path and time.monotonic() < deadline:
            window.plugin_center.poll()
            time.sleep(.005)
        assert 'native load fixture failed' in window.plugin_center.status.text()
        assert window.workspaces.navigation.currentItem().text() != 'FX rack'
        assert not window.engine.rack.slots
    finally:
        window.close()


@pytest.mark.parametrize('state,text', [('stopped', 'Audio stopped'), ('editor', 'Native editor open'),
    ('dialogue', 'bypassed by Dialogue'), ('dry', 'Dry mic monitoring'), ('live', 'FX live: 1')])
def test_rack_explains_when_loaded_effects_are_audible(tmp_path, monkeypatch, state, text):
    window, path = make_window(tmp_path, monkeypatch)
    try:
        window.engine.rack.slots = [{'path': path, 'plugin_name': '', 'parameters': {'mix': .5}, 'bypass': False}]
        window.engine.params.update(dialogue=state == 'dialogue', monitor='Dry mic' if state == 'dry' else 'Processed vocal')
        window.engine.external = state != 'stopped'
        window.engine.rack.editor_open = state == 'editor'
        window.plugin_dialog.poll()
        assert text in window.plugin_dialog.live_status.text()
    finally:
        window.engine.external = False
        window.engine.rack.editor_open = False
        window.close()
