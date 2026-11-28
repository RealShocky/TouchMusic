"""Reviewed publisher links. Listing is separate from compatibility certification."""
from pathlib import Path
import hashlib
import os
import tempfile
import logging
from urllib.parse import urlparse
from urllib.request import urlopen

CATALOG = [
    ('SnapTune', 'Pitch correction', 'AGPL-3.0', 'https://github.com/NicoFerni/snaptune'),
    ('Graillon 3', 'Pitch / formants', 'Proprietary free edition', 'https://www.auburnsounds.com/products/Graillon.html'),
    ('MAutoPitch', 'Pitch / formants', 'Proprietary freeware', 'https://www.meldaproduction.com/MAutoPitch'),
    ('LyraTune', 'Pitch correction', 'AGPL-3.0', 'https://github.com/333stack/LyraTune'),
    ('OpenVoxTuner', 'Pitch / harmony', 'AGPL-3.0', 'https://github.com/EiffelBS/OpenVoxTuner'),
    ('NoteForge', 'Pitch editor', 'AGPL-3.0', 'https://github.com/bighandfoot/NoteForge'),
    ('TDR Nova', 'Dynamic EQ / de-essing', 'Proprietary freeware', 'https://www.tokyodawn.net/tdr-nova/'),
    ('TDR Kotelnikov', 'Compressor', 'Proprietary freeware', 'https://www.tokyodawn.net/tdr-kotelnikov/'),
    ('Valhalla Supermassive', 'Reverb / delay', 'Proprietary freeware', 'https://valhalladsp.com/shop/reverb/valhalla-supermassive/'),
    ('Dragonfly Reverb', 'Reverb', 'GPL-3.0', 'https://github.com/michaelwillis/dragonfly-reverb'),
    ('ChowMatrix', 'Multi-tap delay', 'BSD-3-Clause', 'https://github.com/Chowdhury-DSP/ChowMatrix'),
    ('BYOD', 'Modular distortion', 'GPL-3.0', 'https://github.com/Chowdhury-DSP/BYOD'),
    ('MFreeFXBundle', 'Effects bundle', 'Proprietary free edition', 'https://www.meldaproduction.com/MFreeFXBundle'),
    ('Surge XT', 'Instrument candidate', 'GPL-3.0', 'https://github.com/surge-synthesizer/surge'),
    ('Cardinal', 'Modular instrument candidate', 'GPL-3.0', 'https://github.com/DISTRHO/Cardinal'),
]

# SHA256 observed from a developer-hosted archive, not an independent publisher signature.
# Assets are staged for manual installation. Never execute an installer or extract arbitrary ZIPs.
DOWNLOADS = {'TDR Nova': {
    'version': '2.2.3', 'filename': 'TDR-Nova-2.2.3.zip',
    'url': 'https://www.tokyodawn.net/labs/Nova/2.2.3/TDR%20Nova%20%28no%20installer%29.zip',
    'sha256': '9bb52d042bd95dd85456da66316347a00d865d9d3f6652333e1a2bc195cb8907'},
    'SnapTune': {
        'version': '2.4.0', 'filename': 'SnapTune-2.4.0-Windows.zip',
        'url': 'https://github.com/NicoFerni/snaptune/releases/download/v2.4.0/SnapTune-2.4.0-Windows.zip',
        'sha256': '57cb962fa66476f64dabd03016b7617d6ae35707c081f3c8091661bbf59e3791',
        'redirect_hosts': ['release-assets.githubusercontent.com']},
    'LyraTune': {
        'version': '0.6.7', 'filename': 'LyraTune-0.6.7-win-x64-vst3.zip',
        'url': 'https://github.com/333stack/LyraTune/releases/download/v0.6.7/LyraTune-0.6.7-win-x64-vst3.zip',
        'sha256': '4688b5e4174ffc98c3ba61d37abbfcd2cf6c4cf4f0e6eeef4ea9caa344702750',
        'redirect_hosts': ['release-assets.githubusercontent.com']},
    'Surge XT': {
        'version': '1.3.4', 'filename': 'surge-xt-win64-1.3.4-pluginsonly.zip',
        'url': 'https://github.com/surge-synthesizer/releases-xt/releases/download/1.3.4/surge-xt-win64-1.3.4-pluginsonly.zip',
        'sha256': '564e162c560af07ad4ed47fe1bfcd827cf97a575de30d06c48249aad2e7c35e6',
        'redirect_hosts': ['release-assets.githubusercontent.com']}}


def download_plugin(name, directory, opener=urlopen, *, allow_network=True):
    asset = DOWNLOADS[name]
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    target = root / asset['filename']
    logger = logging.getLogger(__name__)
    if target.is_file() and target.stat().st_size <= 256*1024*1024:
        with target.open('rb') as cached:
            valid = hashlib.file_digest(cached, 'sha256').hexdigest() == asset['sha256']
        if valid:
            logger.info('plugin_download_cache_verified', extra={'details': {'plugin': name, 'plugin_version': asset['version']}})
            return target
        logger.warning('plugin_download_cache_checksum_failed', extra={'details': {'plugin': name}})
    if not allow_network:
        raise RuntimeError('Offline launch: no verified archive is cached for this plugin. Start TouchMusic from your desktop shortcut for online downloads.')
    logger.info('plugin_download_network_started', extra={'details': {'plugin': name, 'plugin_version': asset['version']}})
    descriptor, temporary = tempfile.mkstemp(prefix='download-', suffix='.part', dir=root)
    digest, count = hashlib.sha256(), 0
    try:
        with os.fdopen(descriptor, 'wb') as output, opener(asset['url'], timeout=30) as source:
            final = urlparse(source.geturl())
            allowed = [urlparse(asset['url']).hostname, *asset.get('redirect_hosts', [])]
            if final.scheme != 'https' or final.hostname not in allowed:
                raise ValueError('Unexpected download redirect. Use the publisher link.')
            while True:
                block = source.read(65536)
                if not block:
                    break
                count += len(block)
                if count > 256 * 1024 * 1024:
                    raise ValueError('Plugin archive exceeds the download limit.')
                digest.update(block)
                output.write(block)
        if digest.hexdigest() != asset['sha256']:
            raise ValueError('Archive checksum changed. Publisher review is required.')
        os.replace(temporary, target)
        logger.info('plugin_download_verified', extra={'details': {'plugin': name, 'bytes': count}})
        return target
    finally:
        Path(temporary).unlink(missing_ok=True)
