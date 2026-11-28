"""Owned native-plugin child process with bounded framing and a kill watchdog."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import logging
from collections import deque
from .plugin_worker import MAX_MESSAGE


class PluginProcess:
    def __init__(self):
        executable = Path(sys.executable)
        if executable.name.lower() == 'pythonw.exe':
            executable = executable.with_name('python.exe')
        env = os.environ.copy()
        env['PYTHONPATH'] = str(Path(__file__).resolve().parent.parent) + os.pathsep + env.get('PYTHONPATH', '')
        self.process = subprocess.Popen([str(executable), '-m', 'touchmusic.plugin_worker'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.lock = threading.Lock()
        self.editor_active = False
        self.editor_closing = False
        self.stderr_tail = deque(maxlen=16)
        self.stderr_thread = threading.Thread(target=self._read_stderr, daemon=True)
        self.stderr_thread.start()
        logging.getLogger(__name__).info('plugin_worker_started', extra={'details': {'worker_pid': self.process.pid}})

    def _read_stderr(self):
        try:
            while True:
                block = self.process.stderr.readline(2048)
                if not block:
                    break
                self.stderr_tail.append(block.decode('utf-8', errors='replace'))
        except (OSError, ValueError):
            pass

    def log_failure(self, action):
        logging.getLogger(__name__).error('plugin_worker_failure', extra={'details': {
            'action': action, 'worker_pid': self.process.pid, 'exit_code': self.process.poll(),
            'stderr_tail': ''.join(list(self.stderr_tail))[-8192:]}})

    def request(self, action, timeout=10, **values):
        payload = json.dumps({'action': action, **values}, allow_nan=False,
                             separators=(',', ':')).encode('utf-8') + b'\n'
        if len(payload) > MAX_MESSAGE:
            raise ValueError('Plugin request exceeds limit.')
        with self.lock:
            if self.process.poll() is not None:
                self.log_failure(action)
                raise RuntimeError('Plugin worker exited. Stop audio and restart the rack.')
            watchdog = threading.Timer(timeout, self.kill) if timeout is not None else None
            if watchdog:
                watchdog.daemon = True
                watchdog.start()
            try:
                self.process.stdin.write(payload)
                self.process.stdin.flush()
                if action == 'editor':
                    self.editor_active = True
                    if self.editor_closing:
                        self.close_editor()
                line = self.process.stdout.readline(MAX_MESSAGE + 1)
                if not line or len(line) > MAX_MESSAGE or not line.endswith(b'\n'):
                    self.log_failure(action)
                    self.kill()
                    raise RuntimeError('Plugin worker crashed, timed out, or returned invalid data.')
                response = json.loads(line)
                if not response.get('ok'):
                    logging.getLogger(__name__).error('plugin_rpc_rejected', extra={'details': {
                        'action': action, 'worker_pid': self.process.pid, 'error': response.get('error')}})
                    raise RuntimeError(response.get('error', 'Plugin worker failed.'))
                return response['result']
            except (OSError, ValueError) as exc:
                self.log_failure(action)
                self.kill()
                raise RuntimeError('Plugin communication failed: ' + str(exc)) from exc
            finally:
                if action == 'editor':
                    self.editor_active = False
                    self.editor_closing = False
                if watchdog:
                    watchdog.cancel()

    def close_editor(self):
        self.editor_closing = True
        if self.editor_active and self.process.poll() is None:
            try:
                self.process.stdin.write(b'{"action":"close_editor"}\n')
                self.process.stdin.flush()
            except OSError:
                pass

    def kill(self):
        if self.process.poll() is None:
            logging.getLogger(__name__).info('plugin_worker_stop_requested', extra={'details': {'worker_pid': self.process.pid}})
            try:
                self.process.kill()
            except OSError:
                pass

    def close(self):
        self.kill()
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        self.stderr_thread.join(timeout=1)
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            stream.close()
