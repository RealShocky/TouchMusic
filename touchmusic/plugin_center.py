"""Installed effects, isolated scans and reviewed publisher downloads."""
import json
from pathlib import Path
import threading
import logging
import os
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QTabWidget, QWidget, QTextEdit, QFileDialog, QLineEdit)
from .plugin_catalog import CATALOG, DOWNLOADS, download_plugin
from .plugin_scan import discover, standard_folders, scan_plugin, fingerprint, save_scan
from .plugin_process import PluginProcess
from .plugin_install import install_reviewed


class PluginCenter(QDialog):
    def __init__(self, parent, data):
        super().__init__(parent)
        self.owner, self.data = parent, Path(data)
        self.setWindowTitle('Plugin Center')
        self.resize(850, 650)
        self.reports = {}
        self.task = None
        self.result = None
        self.clients = []
        self.cancelled = False
        self.offline = os.environ.get('TOUCHMUSIC_OFFLINE') == '1'
        self.operation = ''
        self.loading_fx_path = None
        self.loading_fx_task = None
        layout = QVBoxLayout(self)
        hint = QLabel('Discovery reads paths only. Scan before loading an effect. A failed scan quarantines '
                      'that entry until a successful rescan. Load instruments from the Instruments workspace.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        tabs = QTabWidget()
        self.tabs = tabs
        layout.addWidget(tabs)
        installed, catalog = QWidget(), QWidget()
        tabs.addTab(installed, 'Installed effects')
        tabs.addTab(catalog, 'Publisher catalog')
        pane = QVBoxLayout(installed)
        self.installed = QListWidget()
        self.installed.currentRowChanged.connect(self.describe)
        pane.addWidget(self.installed)
        row = QHBoxLayout()
        for title, callback in [('Discover', self.refresh), ('Add folder', self.add_folder),
                                ('Scan selected', self.scan), ('Load into FX rack', self.load)]:
            button = QPushButton(title)
            button.clicked.connect(callback)
            row.addWidget(button)
        pane.addLayout(row)
        self.version = QLineEdit()
        self.version.setPlaceholderText('Exact publisher version for scan report, if known')
        pane.addWidget(self.version)
        pane = QVBoxLayout(catalog)
        self.catalog = QListWidget()
        for name, purpose, license_name, url in CATALOG:
            item = QListWidgetItem(f'{name} | {purpose} | {license_name} | compatibility unverified')
            item.setData(Qt.UserRole, (name, url))
            self.catalog.addItem(item)
        pane.addWidget(self.catalog)
        for title, callback in [('Open official publisher', self.publisher),
                                ('Download reviewed archive', self.download),
                                ('Install reviewed VST3', self.install)]:
            button = QPushButton(title)
            button.clicked.connect(callback)
            pane.addWidget(button)
        pane.addWidget(QLabel('Reviewed archives: TDR Nova 2.2.3, SnapTune 2.4.0, LyraTune 0.6.7, Surge XT 1.3.4.\n'
                             'Download saves the ZIP. Install reviewed VST3 extracts supported bundles, then refreshes discovery.\n'
                             'Publisher installers are never executed automatically. No third-party binaries are bundled.'))
        if self.offline:
            pane.addWidget(QLabel('Offline launch: verified cached archives are available. Online downloads require launching your desktop shortcut.'))
        self.report = QTextEdit()
        self.report.setReadOnly(True)
        layout.addWidget(self.report)
        self.status = QLabel('Ready. No native plugins are loaded by discovery.')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)
        QTimer.singleShot(0, self.refresh)

    def selected(self):
        item = self.installed.currentItem()
        return item.data(Qt.UserRole) if item else None

    def refresh(self):
        if self.task or self.loading_fx_path or self.cancelled:
            return
        paths = [*standard_folders(), self.data/'plugins', *self.owner.settings.get('plugin_folders', [])]
        self.run(lambda: ('discovery', discover(paths)), 'Discovering installed VST3 paths...')

    def add_folder(self):
        path = QFileDialog.getExistingDirectory(self, 'Add VST3 search folder')
        if path:
            folders = self.owner.settings.setdefault('plugin_folders', [])
            if path not in folders:
                folders.append(path)
            self.refresh()

    def run(self, operation, message):
        if self.task or self.loading_fx_path:
            self.status.setText('Wait for the current operation to finish.')
            return
        self.status.setText(message)
        self.operation = message
        logging.getLogger(__name__).info('plugin_center_operation_started', extra={'details': {'operation': message}})
        self.result = None
        def execute():
            try:
                self.result = operation()
            except Exception as exc:
                logging.getLogger(__name__).exception('plugin_center_operation_failed', extra={'details': {'operation': message}})
                self.result = ('error', str(exc))
        self.task = threading.Thread(target=execute, daemon=True)
        self.task.start()

    def scan(self):
        path = self.selected()
        if not path or self.task:
            return
        version = self.version.text().strip() or 'Unknown'
        def factory():
            if self.cancelled:
                raise RuntimeError('Scan cancelled.')
            client = PluginProcess()
            self.clients.append(client)
            if self.cancelled:
                client.close()
                raise RuntimeError('Scan cancelled.')
            return client
        self.run(lambda: ('scan', scan_plugin(path, version, factory)),
                 'Testing in a separate process. Loading and processing have timeouts...')

    def describe(self, *_):
        path = self.selected()
        if not path:
            return
        report = self.reports.get(path)
        if report is None:
            try:
                cached = self.data/'plugin-scans'/(fingerprint(path)+'.json')
                if cached.is_file() and cached.stat().st_size < 65536:
                    parsed = json.loads(cached.read_text(encoding='utf-8'))
                    if isinstance(parsed, dict):
                        report = parsed
                        self.reports[path] = report
            except (OSError, ValueError):
                pass
        self.report.setPlainText(json.dumps(report, indent=2) if report else path+'\nNot scanned.')

    def load(self):
        path = self.selected()
        logger = logging.getLogger(__name__)
        if not path:
            self.status.setText('Select an installed effect first, then scan and load it.')
            return
        if self.task or self.loading_fx_path:
            self.status.setText('Wait for the current plugin operation to finish.')
            return
        dialog = self.owner.plugin_dialog
        if not dialog.stopped():
            self.status.setText(dialog.status.text())
            logger.info('plugin_fx_load_blocked', extra={'details': {'reason': dialog.status.text()}})
            return
        report = self.reports.get(path, {})
        try:
            valid = (report.get('status') == 'Passed smoke test'
                     and report.get('binary_sha256') == fingerprint(path))
        except (OSError, ValueError):
            valid = False
        if not valid:
            self.status.setText('Scan this binary successfully before loading it from Plugin Center.')
            logger.info('plugin_fx_load_blocked', extra={'details': {'reason': 'Missing or outdated successful scan'}})
            return
        dialog.add(path)
        self.status.setText(dialog.status.text())
        if dialog.task:
            self.loading_fx_path, self.loading_fx_task = path, dialog.task
            logger.info('plugin_fx_load_started', extra={'details': {'plugin': Path(path).name}})

    def publisher(self):
        item = self.catalog.currentItem()
        if item:
            if self.offline:
                self.status.setText('Online publisher links are disabled in this offline launch. Use your desktop shortcut for online access.')
                return
            QDesktopServices.openUrl(QUrl(item.data(Qt.UserRole)[1]))

    def download(self):
        item = self.catalog.currentItem()
        if not item:
            return
        name = item.data(Qt.UserRole)[0]
        logging.getLogger(__name__).info('plugin_download_clicked', extra={'details': {'plugin': name, 'offline': self.offline}})
        if name not in DOWNLOADS:
            self.status.setText('Use Open official publisher for this plugin. No reviewed archive is pinned yet.')
            return
        self.run(lambda: ('download', str(download_plugin(name, self.data/'plugin-downloads', allow_network=not self.offline))),
                 'Downloading official archive and checking the pinned SHA-256...')

    def install(self):
        item = self.catalog.currentItem()
        if not item or self.task:
            return
        name = item.data(Qt.UserRole)[0]
        if name not in DOWNLOADS:
            self.status.setText('This plugin requires its official publisher installer. Install it there, then click Discover.')
            return
        archive = self.data/'plugin-downloads'/DOWNLOADS[name]['filename']
        if not archive.is_file():
            self.status.setText('Click Download reviewed archive first, then Install reviewed VST3.')
            return
        def operation():
            folder = install_reviewed(name, archive, self.data/'plugins')
            return ('installed', discover([*standard_folders(), self.data/'plugins',
                              *self.owner.settings.get('plugin_folders', [])]))
        self.run(operation, 'Installing reviewed '+name+' VST3 bundles...')

    def poll(self):
        if self.loading_fx_path:
            dialog = self.owner.plugin_dialog
            dialog.poll()
            self.status.setText(dialog.status.text())
            if dialog.task:
                self.loading_fx_task = dialog.task
            elif not dialog.rack.loading:
                path, task = self.loading_fx_path, self.loading_fx_task
                self.loading_fx_path = self.loading_fx_task = None
                loaded = (task is not None and not task.error and
                          any(slot['path'] == path for slot in dialog.rack.slots))
                logging.getLogger(__name__).info('plugin_fx_load_finished', extra={'details': {
                    'plugin': Path(path).name, 'loaded': loaded, 'status': dialog.status.text()}})
                if loaded:
                    self.owner.workspaces.open('FX rack')
        if not self.task or self.task.is_alive():
            return
        kind, value = self.result
        self.task = None
        logging.getLogger(__name__).info('plugin_center_operation_finished', extra={'details': {'operation': self.operation, 'result': kind}})
        if kind in ('discovery', 'installed'):
            self.installed.clear()
            for path in value:
                item = QListWidgetItem(Path(path).name+' | '+path)
                item.setData(Qt.UserRole, path)
                self.installed.addItem(item)
            self.status.setText(f'{len(value)} VST3 paths discovered. Select one and scan before loading.'
                               + (' Installation completed in TouchMusic\'s managed plugin folder.' if kind == 'installed' else ''))
            if kind == 'installed':
                self.tabs.setCurrentIndex(0)
        elif kind == 'scan':
            self.clients.clear()
            self.reports[value['path']] = value
            self.report.setPlainText(json.dumps(value, indent=2))
            self.status.setText(value['status'] + ': ' + value.get('error', 'Automated smoke test only.'))
            if value.get('binary_sha256'):
                try:
                    save_scan(self.data/'plugin-scans'/(value['binary_sha256']+'.json'), value)
                except OSError as exc:
                    self.status.setText('Scan finished, but the report could not be saved: '+str(exc))
        elif kind == 'download':
            self.status.setText('Downloaded, not installed. Click Install reviewed VST3 to add its bundles: '+value)
        else:
            self.status.setText(value)

    def shutdown(self):
        self.cancelled = True
        self.timer.stop()
        for client in self.clients:
            client.kill()
