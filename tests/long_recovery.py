"""Exercise an interrupted real batch without reading personal files."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

import psutil

from app.exporting import export
from app.imaging import inspect_source
from app.resources import Monitor, OwnedJob, terminate_owned_tree, worker_python
from app.store import Store
from tests.benchmark import OFFLINE_ENTRY
from tests.fixtures import create_fixtures
from tests.native_controls import wait_run


def run(total):
    with tempfile.TemporaryDirectory(prefix='mika-long-') as temporary:
        directory = Path(temporary)
        source_dir = directory / 'source'
        fixtures = create_fixtures(directory / 'fixtures')
        formats = [fixtures[key].read_bytes() for key in ('english_png', 'japanese_png')]
        for n in range(total):
            chapter = source_dir / f'chapter{n // 6 + 1}'
            chapter.mkdir(parents=True, exist_ok=True)
            (chapter / f'page{n + 1}.png').write_bytes(formats[n % 2])
        store = Store(directory / 'app-data')
        options = {'backend': 'marian', 'mode': 'light'}
        project, _ = store.add(source_dir, inspect_source(source_dir), options)
        store.status(project, 'queued')
        baseline = Monitor().sample()
        if baseline['ram_free'] < 2350:
            raise RuntimeError('Falta margen de RAM para esta prueba de recuperación.')
        program, overrides = worker_python()
        flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == 'nt' else 0
        env = os.environ | overrides | {'MIKA_DATA_DIR': str(store.directory)}
        process = subprocess.Popen([program, '-c', OFFLINE_ENTRY, project], creationflags=flags, env=env)
        owned = None
        started = time.monotonic()
        before = None
        try:
            if os.name == 'nt':
                owned = OwnedJob(process.pid)
            while process.poll() is None and time.monotonic() - started < 25:
                page = store.page(project, 1)
                if page['phase'] in ('done', 'review'):
                    before = page
                    assert store.page(project, total)['phase'] not in ('done', 'review')
                    break
                if psutil.virtual_memory().available < 1800 * 1024**2:
                    raise RuntimeError('Medición detenida para recuperar recursos.')
                time.sleep(0.045)
        finally:
            if process.poll() is None:
                terminate_owned_tree(process.pid)
            if owned:
                owned.close()
            process.wait(timeout=10)
        if before is None:
            raise RuntimeError(f"La primera página no se publicó: {store.project(project)['status']}")
        image_path = Path(before['translated_image'])
        digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
        intermediate = store.project(project)['status']
        assert intermediate == 'running'
        store = Store(directory / 'app-data')
        store.recover()
        assert store.project(project)['status'] == 'paused'
        after = wait_run(store, project, OFFLINE_ENTRY)
        assert store.project(project)['status'] in ('done', 'review')
        assert store.page(project, 1)['translated_image'] == before['translated_image']
        assert hashlib.sha256(image_path.read_bytes()).hexdigest() == digest
        assert all(store.page(project, number)['regions'] for number in range(1, total + 1))
        output = directory / 'exported.pdf'
        assert export(store, project, output, 'pdf') == total
        assert len(inspect_source(output)) == total
        return {'pages': total, 'chapters': (total + 5) // 6, 'status_after_interrupt': intermediate,
                'status_after_reopen': 'paused', 'final': store.project(project)['status'],
                'first_page_bytes_preserved': True, 'elapsed_s': round(time.monotonic() - started, 2), 'resume': after}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--pages', type=int, choices=range(4, 37), default=12, metavar='[4–36]')
    args = parser.parse_args()
    print(json.dumps(run(args.pages), indent=2))
