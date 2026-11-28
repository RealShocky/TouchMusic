"""Apply offline policy before optional model imports and prefer cached files."""
import logging
import os


def configure_offline():
    offline = (os.environ.get('TOUCHMUSIC_OFFLINE') == '1' or
               os.environ.get('HF_HUB_OFFLINE', '').upper() in ('1', 'TRUE', 'YES', 'ON'))
    if offline:
        os.environ['HF_HUB_OFFLINE'] = '1'
        os.environ['TRANSFORMERS_OFFLINE'] = '1'
    return offline


def model_file(repo, filename, cache, downloader, cache_miss=FileNotFoundError):
    try:
        result = downloader(repo, filename, cache_dir=str(cache), local_files_only=True)
        logging.getLogger(__name__).info('model_cache_hit', extra={'details': {'repo': repo, 'file': filename}})
        return result
    except cache_miss as exc:
        if configure_offline():
            raise RuntimeError('A required singing model file is not cached: '+repo+'/'+filename+
                               '. Close this offline launch and use your desktop shortcut with internet to finish model setup.') from exc
    logging.getLogger(__name__).info('model_download_started', extra={'details': {'repo': repo, 'file': filename}})
    return downloader(repo, filename, cache_dir=str(cache), local_files_only=False)
