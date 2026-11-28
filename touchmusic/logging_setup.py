"""Bounded local logs and crash evidence. Nothing is uploaded automatically."""
from datetime import datetime, timezone
import faulthandler
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import threading
import uuid
from zipfile import ZIP_DEFLATED, ZipFile
from .runtime import VERSION


class EventFormatter(logging.Formatter):
    def format(self, record):
        entry = {'time': datetime.now(timezone.utc).isoformat(), 'level': record.levelname,
                 'version': VERSION, 'pid': os.getpid(), 'thread': record.threadName,
                 'event': record.getMessage(), **getattr(record, 'details', {})}
        if record.exc_info:
            entry['traceback'] = self.formatException(record.exc_info)[-32768:]
        return json.dumps(entry, ensure_ascii=False, default=str)


class LogStream:
    encoding = 'utf-8'
    errors = 'backslashreplace'
    def __init__(self, logger, level, original):
        self.logger, self.level, self.original = logger, level, original

    def write(self, value):
        text = str(value).strip('\r\n ')
        if text:
            self.logger.log(self.level, text[:8192])
        return len(value)

    def flush(self):
        for handler in self.logger.handlers:
            handler.flush()

    def isatty(self):
        return False

    def fileno(self):
        return self.logger.handlers[0].stream.fileno()


class SessionLog:
    def __init__(self, data, *, capture_streams=True, install_hooks=True,
                 max_bytes=2*1024*1024, backups=3):
        self.directory = Path(data)/'logs'
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory/'touchmusic.log'
        worker_logs = sorted(self.directory.glob('worker-*-crash.log'), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in worker_logs[12:]:
            try:
                old.unlink()
            except OSError:
                pass
        self.marker = self.directory/'session.json'
        self.session = uuid.uuid4().hex
        self.closed, self.previous_unclean = False, False
        try:
            self.previous_unclean = json.loads(self.marker.read_text('utf-8')).get('clean') is False
        except (OSError, ValueError, AttributeError):
            pass
        self.logger = logging.getLogger('touchmusic')
        self.old_level, self.old_propagate = self.logger.level, self.logger.propagate
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        self.handler = RotatingFileHandler(self.path, maxBytes=max_bytes, backupCount=backups,
                                           encoding='utf-8', errors='backslashreplace')
        self.handler.setFormatter(EventFormatter())
        self.logger.addHandler(self.handler)
        self.stdout, self.stderr = sys.stdout, sys.stderr
        self.hooks = install_hooks
        self.capture_streams = capture_streams
        self.old_exception, self.old_thread, self.old_unraisable = sys.excepthook, threading.excepthook, sys.unraisablehook
        self.old_log_dir = os.environ.get('TOUCHMUSIC_LOG_DIR')
        os.environ['TOUCHMUSIC_LOG_DIR'] = str(self.directory.resolve())
        self.crash_file = None
        if capture_streams:
            sys.stdout = LogStream(self.logger, logging.INFO, self.stdout)
            sys.stderr = LogStream(self.logger, logging.WARNING, self.stderr)
        if install_hooks:
            sys.excepthook = self.exception_hook
            threading.excepthook = self.thread_exception_hook
            sys.unraisablehook = self.unraisable_hook
            crash = self.directory/'native-crash.log'
            if crash.exists() and crash.stat().st_size > 2*1024*1024:
                os.replace(crash, self.directory/'native-crash.previous.log')
            self.crash_file = crash.open('ab', buffering=0)
            faulthandler.enable(file=self.crash_file, all_threads=True)
        if self.previous_unclean:
            self.logger.warning('previous_session_unclean')
        self._mark(False)
        self.logger.info('session_started', extra={'details': {'session': self.session}})

    def _mark(self, clean):
        temporary = self.marker.with_suffix('.tmp')
        temporary.write_text(json.dumps({'session': self.session, 'pid': os.getpid(),
            'version': VERSION, 'clean': clean, 'time': datetime.now(timezone.utc).isoformat()}), encoding='utf-8')
        os.replace(temporary, self.marker)

    def exception_hook(self, kind, value, trace):
        self.logger.critical('unhandled_exception', exc_info=(kind, value, trace))

    def thread_exception_hook(self, args):
        self.logger.error('background_thread_exception', exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    def unraisable_hook(self, args):
        self.logger.error('unraisable_exception', exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    def qt_message(self, kind, context, message):
        self.logger.warning('qt_message', extra={'details': {'qt_type': str(kind), 'message': message[:8192]}})

    def close(self, clean=True):
        if self.closed:
            return
        self.closed = True
        try:
            self.logger.info('session_finished', extra={'details': {'session': self.session, 'clean': clean}})
            self._mark(clean)
        finally:
            if self.capture_streams:
                sys.stdout, sys.stderr = self.stdout, self.stderr
            if self.hooks:
                sys.excepthook, threading.excepthook, sys.unraisablehook = self.old_exception, self.old_thread, self.old_unraisable
                faulthandler.disable()
            if self.crash_file:
                self.crash_file.close()
            self.logger.removeHandler(self.handler)
            self.handler.close()
            self.logger.setLevel(self.old_level)
            self.logger.propagate = self.old_propagate
            if self.old_log_dir is None:
                os.environ.pop('TOUCHMUSIC_LOG_DIR', None)
            else:
                os.environ['TOUCHMUSIC_LOG_DIR'] = self.old_log_dir


def export_support_bundle(target, directory, diagnostics):
    """Explicit local export: log tails and counters, never settings or audio."""
    directory = Path(directory)
    files = [p for p in directory.glob('*') if p.is_file() and
             (p.name.startswith('touchmusic.log') or p.name.endswith('crash.log') or p.name == 'native-crash.previous.log')]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    with ZipFile(target, 'w', ZIP_DEFLATED) as archive:
        archive.writestr('diagnostics.json', json.dumps(diagnostics, indent=2, default=str))
        for path in files[:8]:
            with path.open('rb') as source:
                source.seek(max(0, path.stat().st_size-1024*1024))
                archive.writestr('logs/'+path.name, source.read(1024*1024))
