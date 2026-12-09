"""Pause a real synthetic workload at a model request or an inpainting operation."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

import psutil

from app.imaging import inspect_source
from app.resources import Monitor, OwnedJob, terminate_owned_tree, worker_python
from app.store import Store
from tests.benchmark import OFFLINE_ENTRY
from tests.fixtures import create_fixtures


MARK_INFERENCE = '''
import os
from pathlib import Path
import sys

def model_request(event, args):
    if event == 'http.client.send' and isinstance(args[1], bytes) and args[1].startswith(b'POST /v1/chat/completions'):
        Path(os.environ['MIKA_CONTROL_MARKER']).touch()

sys.addaudithook(model_request)
'''

MARK_RENDERING = '''
import os
from pathlib import Path
import time
from app import imaging

original_patch = imaging._glyph_patch
marker = Path(os.environ['MIKA_CONTROL_MARKER'])
release = marker.with_suffix('.continue')

def observed_patch(*args, **kwargs):
    result = original_patch(*args, **kwargs)
    if not marker.exists():
        marker.touch()
        deadline = time.monotonic() + 4
        while not release.exists() and time.monotonic() < deadline:
            time.sleep(0.03)
    return result

imaging._glyph_patch = observed_patch
'''


def wait_run(store, identifier, entry, marker=None):
    program, overrides = worker_python()
    env = os.environ | overrides | {'MIKA_DATA_DIR': str(store.directory)}
    if marker:
        env['MIKA_CONTROL_MARKER'] = str(marker)
    before = Monitor().sample()
    options = store.project(identifier)['options']
    if options['backend'] != 'marian' and before['ram_free'] < 3900:
        raise RuntimeError(f"RAM libre insuficiente para esta prueba nativa: {before['ram_free']} MiB")
    flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == 'nt' else 0
    store.status(identifier, 'queued', ('ready', 'paused'))
    process = subprocess.Popen([program, '-c', entry, identifier], env=env, creationflags=flags)
    observed = []
    requested = False
    stamp = time.monotonic()
    monitor = Monitor()
    owned = None
    try:
        if os.name == 'nt':
            owned = OwnedJob(process.pid)
        worker = psutil.Process(process.pid)
        while process.poll() is None:
            metrics = monitor.sample()
            if metrics['ram_free'] < 1800 or time.monotonic() - stamp > 100:
                terminate_owned_tree(process.pid)
                raise RuntimeError('La prueba nativa se detuvo para liberar recursos.')
            if marker and not requested and marker.exists():
                observed = [child for child in worker.children(recursive=True)
                            if child.is_running() and child.name().casefold() in ('llama-server.exe', 'llama-server')]
                if observed:
                    time.sleep(0.18)
                requested = store.status(identifier, 'pausing', ('running',))
                marker.with_suffix('.continue').touch()
            time.sleep(0.075)
    finally:
        if owned:
            owned.close()
        if process.poll() is None:
            terminate_owned_tree(process.pid)
        process.wait(timeout=10)
    if marker and not requested:
        raise RuntimeError('La fase observada no alcanzó el punto de pausa.')
    assert all(not item.is_running() for item in observed)
    after = monitor.sample()
    return {'ram_before_mib': before['ram_free'], 'ram_after_mib': after['ram_free'],
            'vram_before_mib': before['vram_free'], 'vram_after_mib': after['vram_free'],
            'owns_ended_inference': bool(observed), 'seconds': round(time.monotonic() - stamp, 2)}


def evaluate(stage, backend):
    with tempfile.TemporaryDirectory(prefix='mika-controls-') as temp:
        directory = Path(temp)
        store = Store(directory / 'data')
        source = create_fixtures(directory / 'input')['single_pdf']
        identifier, _ = store.add(source, inspect_source(source), {'backend': backend, 'threads': 2,
                                   'context_tokens': 1280, 'memory_floor_mib': 3450})
        if stage == 'rendering':
            store.remember(identifier, 'We found the key.\nKeep it safe.', 'Encontramos la llave. Guárdala bien.')
        entry = (MARK_INFERENCE if stage == 'inference' else MARK_RENDERING) + OFFLINE_ENTRY
        paused = wait_run(store, identifier, entry, directory / 'checkpoint')
        assert store.project(identifier)['status'] == 'paused'
        confirmed = store.page(identifier, 1)
        assert confirmed['regions'][0]['translation']
        resumed = wait_run(store, identifier, OFFLINE_ENTRY)
        assert store.project(identifier)['status'] in ('done', 'review')
        assert store.page(identifier, 1)['regions'][0]['translation'] == confirmed['regions'][0]['translation']
        return {'stage': stage, 'backend': backend, 'phase_when_paused': confirmed['phase'], 'pause': paused,
                'phase_after_resume': store.page(identifier, 1)['phase'], 'resume': resumed}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('stage', choices=('inference', 'rendering'))
    parser.add_argument('--backend', choices=('cpu', 'vulkan', 'marian'))
    args = parser.parse_args()
    print(json.dumps(evaluate(args.stage, args.backend or ('cpu' if args.stage == 'inference' else 'marian')), indent=2))
