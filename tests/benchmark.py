"""Run local models end to end on synthetic pages and record measured resources."""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

import psutil

from app.exporting import export
from app.imaging import inspect_source
from app.resources import MIB, Monitor, OwnedJob, terminate_owned_tree, worker_python
from app.store import Store
from tests.fixtures import create_fixtures


OFFLINE_ENTRY = '''
import ipaddress
import runpy
import sys

def enforce(event, args):
    if event == 'socket.connect' and isinstance(args[1], tuple):
        if not ipaddress.ip_address(args[1][0]).is_loopback:
            raise PermissionError('La prueba rechaza conexiones externas')
    if event == 'socket.getaddrinfo' and args[0] not in ('127.0.0.1', '::1', None):
        raise PermissionError('La prueba rechaza consultas DNS externas')

sys.addaudithook(enforce)
runpy.run_module('app.worker', run_name='__main__', alter_sys=True)
'''


def check_connections(root):
    try:
        processes = [root, *root.children(recursive=True)]
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False
    seen = False
    for process in processes:
        try:
            connections = process.net_connections(kind='inet')
            seen = True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        for connection in connections:
            if connection.raddr and not ipaddress.ip_address(connection.raddr.ip.split('%')[0]).is_loopback:
                raise RuntimeError('Se detectó una conexión externa en el proceso de prueba.')
    return seen


def evaluate(backend, floor):
    with tempfile.TemporaryDirectory(prefix='mika-benchmark-') as temporary:
        root = Path(temporary)
        source = create_fixtures(root / 'input')['multi_pdf']
        original = source.read_bytes()
        store = Store(root / 'data')
        options = {'backend': backend, 'light_memory_floor_mib': floor, 'memory_floor_mib': floor,
                   'mode': 'quality', 'context_tokens': 1536, 'threads': 2}
        identifier, _ = store.add(source, inspect_source(source), options)
        store.status(identifier, 'queued')
        monitor = Monitor()
        before = monitor.sample()
        if before['ram_free'] < floor:
            raise RuntimeError(f"RAM disponible {before['ram_free']} MiB, reserva de prueba {floor} MiB")
        flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == 'nt' else 0
        program, overrides = worker_python()
        process = subprocess.Popen([program, '-c', OFFLINE_ENTRY, identifier],
                                   env=os.environ | overrides | {'MIKA_DATA_DIR': str(store.directory)}, creationflags=flags)
        owned = OwnedJob(process.pid) if os.name == 'nt' else None
        root_process = psutil.Process(process.pid)
        samples = []
        connection_samples = 0
        started = time.monotonic()
        pressure = 0
        try:
            while process.poll() is None:
                sample = monitor.sample()
                samples.append(sample)
                if len(samples) % 4 == 1:
                    connection_samples += check_connections(root_process)
                if sample['ram_free'] < 1800:
                    pressure += 1
                else:
                    pressure = 0
                if pressure >= 3 or time.monotonic() - started > 100:
                    terminate_owned_tree(process.pid)
                    raise RuntimeError('Prueba interrumpida para recuperar recursos.')
                time.sleep(0.2)
        finally:
            if owned:
                owned.close()
            if process.poll() is None:
                process.kill()
            process.wait()
        elapsed = time.monotonic() - started
        after = monitor.sample()
        state = store.project(identifier)
        if state['status'] not in ('done', 'review'):
            detected = [region.get('language') for meta in store.pages(identifier)
                        for region in store.page(identifier, meta['number'])['regions']]
            raise RuntimeError(f"{state['status']}: {state['message']} Idiomas detectados: {detected}")
        output = root / 'translated.pdf'
        assert export(store, identifier, output, 'pdf') == 2
        assert len(inspect_source(output)) == 2 and source.read_bytes() == original
        pages = [store.page(identifier, number) for number in (1, 2)]
        regions = [region for page in pages for region in page['regions']]
        assert len(regions) >= 3 and all(region.get('translation') for region in regions)
        assert all(region.get('translation_engine') for region in regions)
        vrams = [sample['vram_free'] for sample in samples if sample['vram_free'] is not None]
        return {'status': state['status'], 'pages': len(pages), 'elapsed_s': round(elapsed, 2),
                'ram_before_mib': before['ram_free'], 'ram_baseline_rss_mib': before['ram_app'],
                'ram_min_mib': min(sample['ram_free'] for sample in samples), 'ram_after_mib': after['ram_free'],
                'rss_peak_mib': max(sample['ram_app'] for sample in samples),
                'vram_before_mib': before['vram_free'], 'vram_low_mib': min(vrams) if vrams else None,
                'vram_after_mib': after['vram_free'], 'available_mib': psutil.virtual_memory().available // MIB,
                'connection_samples': connection_samples,
                'page_seconds': [round(page['elapsed'], 2) for page in pages],
                'outputs': [{'source': region['original'], 'translation': region['translation'],
                             'engine': region['translation_engine']} for region in regions]}


def main():
    options = argparse.ArgumentParser()
    options.add_argument('--backend', choices=('auto', 'marian', 'cpu', 'vulkan'), default='marian')
    options.add_argument('--reserve-mib', type=int, default=2200)
    args = options.parse_args()
    print(json.dumps(evaluate(args.backend, args.reserve_mib), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
