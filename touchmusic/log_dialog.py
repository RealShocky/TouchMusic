"""Local log viewer and explicit support-bundle export."""
from pathlib import Path
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QTextEdit, QPushButton, QFileDialog
from .logging_setup import export_support_bundle
from .diagnostics import diagnostics_report


class LogDialog(QDialog):
    def __init__(self, owner, directory):
        super().__init__(owner)
        self.owner, self.directory = owner, Path(directory)
        self.setWindowTitle('Logs and crash reports')
        self.resize(950, 650)
        layout = QVBoxLayout(self)
        hint = QLabel('Local application events, download errors and crash reports. Support ZIP includes log tails and runtime counters, not audio, models or settings. Nothing is uploaded automatically.\n'+str(self.directory))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.text = QTextEdit()
        self.text.setReadOnly(True)
        layout.addWidget(self.text)
        row = QHBoxLayout()
        for label, callback in [('Refresh', self.refresh), ('Open log folder', self.open_folder), ('Export support ZIP', self.export)]:
            button = QPushButton(label)
            button.clicked.connect(callback)
            row.addWidget(button)
        layout.addLayout(row)
        self.refresh()

    def refresh(self):
        path = self.directory/'touchmusic.log'
        try:
            with path.open('rb') as source:
                source.seek(max(0, path.stat().st_size-128*1024))
                self.text.setPlainText(source.read().decode('utf-8', errors='replace'))
        except OSError:
            self.text.setPlainText('No application log has been created for this launch yet.')

    def open_folder(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.directory.resolve())))

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Export local support bundle', 'TouchMusic-support.zip', 'ZIP archive (*.zip)')
        if path:
            try:
                export_support_bundle(path, self.directory, diagnostics_report(self.owner.engine, self.owner.camera is not None))
                self.owner.notice.setText('Support bundle saved: '+path)
            except Exception as exc:
                self.owner.error(exc)
