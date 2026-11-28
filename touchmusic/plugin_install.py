"""Install reviewed archive bundles into an immutable application-managed folder."""
import hashlib
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
from zipfile import ZipFile
from .plugin_catalog import DOWNLOADS


def install_reviewed(name, archive, directory):
    asset = DOWNLOADS[name]
    archive, root = Path(archive), Path(directory).resolve()
    if archive.stat().st_size > 256*1024*1024:
        raise ValueError('Plugin archive exceeds the install limit.')
    with archive.open('rb') as source:
        if hashlib.file_digest(source, 'sha256').hexdigest() != asset['sha256']:
            raise ValueError('Archive checksum changed. Download a reviewed archive first.')
    root.mkdir(parents=True, exist_ok=True)
    target = root/(name.replace(' ', '-')+'-'+asset['version']+'-'+asset['sha256'][:12])
    if target.exists():
        # Never overwrite a potentially loaded native DLL. Scanning still checks
        # its current binary fingerprint before the user explicitly loads it.
        return target
    stage = Path(tempfile.mkdtemp(prefix='install-', dir=root)).resolve()
    count, total, seen = 0, 0, set()
    try:
        with ZipFile(archive) as zipped:
            for item in zipped.infolist():
                parts = PurePosixPath(item.filename.replace('\\', '/')).parts
                if '..' in parts or any(':' in p for p in parts) or item.filename.startswith(('/', '\\')):
                    raise ValueError('Unsafe plugin archive path.')
                index = next((i for i, p in enumerate(parts) if p.lower().endswith('.vst3')), None)
                if index is None or item.is_dir():
                    continue
                if any(part.casefold() in ('win32', 'x86', 'i386') for part in parts[:index]):
                    continue  # TouchMusic currently hosts Windows x64 plugins.
                relative = Path(*parts[index:])
                destination = (stage/relative).resolve()
                key = str(relative).casefold()
                if not destination.is_relative_to(stage) or key in seen or (item.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError('Unsafe or duplicate plugin bundle member.')
                seen.add(key)
                count += 1
                total += item.file_size
                if count > 4096 or total > 256*1024*1024:
                    raise ValueError('Expanded plugin archive exceeds the install limit.')
                destination.parent.mkdir(parents=True, exist_ok=True)
                with zipped.open(item) as source, destination.open('wb') as output:
                    shutil.copyfileobj(source, output, 65536)
        if not count:
            raise ValueError('This archive contains no VST3 bundles. Use its official publisher installer.')
        if name == 'Surge XT':
            (stage/'SurgeXTUserData').mkdir(exist_ok=True)
        os.replace(stage, target)
        return target
    finally:
        if stage.exists():
            if stage.parent != root or not stage.is_relative_to(root):
                raise ValueError('Unexpected installation staging path.')
            shutil.rmtree(stage)
