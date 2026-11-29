"""Compare real 8/15/25-second conditioning with one private reference source.

No audio or private file names are written to the metrics report.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import soundfile as sf
from touchmusic.library import read_audio
from touchmusic.neural import SeedSingingBackend
from benchmark_audio import memory_bytes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', required=True)
    parser.add_argument('--start', type=float, default=0.)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    if not np.isfinite(args.start) or args.start < 0:
        parser.error('--start must be finite and nonnegative')
    with sf.SoundFile(args.reference) as stream:
        rate = stream.samplerate
        stream.seek(round(args.start * rate))
        audio = stream.read(25 * rate, dtype='float32', always_2d=True).mean(axis=1)
    if len(audio) < 25 * rate:
        raise ValueError('Choose a source with 25 seconds available. References are never repeated or padded.')
    backend = SeedSingingBackend()
    torch = backend.torch
    cuda = str(backend.device).startswith('cuda')
    results = []
    with tempfile.TemporaryDirectory() as temporary:
        for seconds in (8, 15, 25):
            path = Path(temporary) / f'{seconds}.wav'
            sf.write(path, audio[:seconds * rate], rate)
            source = read_audio(path, 48000)[:96000]
            backend.reference = None
            backend.reference_cache.clear()
            if cuda:
                torch.cuda.synchronize()
                torch.cuda.empty_cache()
                torch.cuda.reset_peak_memory_stats()
            started = time.perf_counter()
            backend.set_reference(path)
            if cuda:
                torch.cuda.synchronize()
            prepared = time.perf_counter() - started
            timings = []
            cpu = time.process_time()
            for _ in range(2):
                started = time.perf_counter()
                output = backend.convert(source, steps=4)
                if cuda:
                    torch.cuda.synchronize()
                timings.append(time.perf_counter() - started)
                if len(output) != len(source) or not np.isfinite(output).all():
                    raise ValueError('Invalid model output')
            results.append({'reference_seconds': seconds, 'prepare_seconds': prepared,
                            'conversion_seconds': timings, 'source_seconds': len(source)/48000,
                            'reference_mel_frames': backend.reference[1].size(-1),
                            'conversion_cpu_seconds': time.process_time()-cpu,
                            'process_peak_memory_bytes': memory_bytes(),
                            'gpu_peak_allocated_bytes': torch.cuda.max_memory_allocated() if cuda else None,
                            'gpu_peak_reserved_bytes': torch.cuda.max_memory_reserved() if cuda else None})
    report = {'device': str(backend.device), 'gpu': torch.cuda.get_device_name() if cuda else None,
              'results': results, 'steps': 4, 'real_model_tested': True,
              'hardware_audio_tested': False, 'daw_tested': False, 'listening_tested': False,
              'scope': 'Sequential model-only render, two conversions per length, not a sustained live dropout benchmark.'}
    Path(args.output).write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
