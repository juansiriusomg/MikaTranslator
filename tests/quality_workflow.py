"""Authorized multipage PDF validation from import to pause, resume and export."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
import unicodedata
from itertools import chain
from zipfile import ZipFile

import psutil

from app.exporting import export, write_pdf
from app.imaging import inspect_source, load_page
from app.resources import Monitor, OwnedJob, lower_priority, terminate_owned_tree, worker_python
from app.store import DATA, Store
from tests.benchmark import OFFLINE_ENTRY, check_connections
from tests.composition_fixtures import composition_cases, holdout_cases


def create_document(directory, suite):
    images = []
    reference = []
    if suite == 'main':
        examples = composition_cases()
    elif suite == 'holdout':
        examples = holdout_cases()
    else:
        examples = chain(composition_cases(), holdout_cases())
    for number, case in enumerate(examples, 1):
        picture = directory / f'{number:02d}-{case.name}.png'
        with case.source, case.clean:
            case.source.save(picture)
        images.append((number, picture))
        (region,) = case.regions
        reference.append({'case':case.name, 'box':region['box'], 'source':region['original'],
                          'kind':region['kind'], 'language':region['language']})
    source = directory / 'entrada.pdf'
    with source.open('xb') as stream:
        write_pdf(stream, images, 99)
    return source, reference


def run_worker(store, identifier, *, pause_after_first=False):
    monitor = Monitor()
    before = monitor.sample()
    if before['ram_free'] < 4800:
        raise RuntimeError(f"RAM inicial insuficiente: {before['ram_free']} MiB.")
    program, overrides = worker_python()
    flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == 'nt' else 0
    env = os.environ | overrides | {'MIKA_DATA_DIR': str(store.directory)}
    assert store.status(identifier, 'queued', ('ready', 'paused'))
    process = subprocess.Popen([program, '-c', OFFLINE_ENTRY, identifier], creationflags=flags, env=env)
    owned = None
    requested = False
    minimum_ram, minimum_vram = before['ram_free'], before['vram_free']
    rss_peak, connection_samples, consecutive_pressure = 0, 0, 0
    started = time.monotonic()
    last_count, tick = None, 0
    try:
        if os.name == 'nt':
            owned = OwnedJob(process.pid)
        root = psutil.Process(process.pid)
        while process.poll() is None:
            metrics = monitor.sample()
            rss_peak = max(rss_peak, metrics['ram_app'])
            minimum_ram = min(minimum_ram, metrics['ram_free'])
            if metrics['vram_free'] is not None:
                minimum_vram = min(minimum_vram, metrics['vram_free']) if minimum_vram is not None else metrics['vram_free']
            if tick % 8 == 0:
                connection_samples += check_connections(root)
            tick += 1
            current = store.projects()[0]
            if current['completed'] != last_count:
                last_count = current['completed']
                print(f"{last_count}/{current['total']} páginas publicadas · {current['message']}", flush=True)
            if pause_after_first and not requested:
                first = store.page(identifier, 1)
                if first['phase'] in ('done', 'review') and Path(first['translated_image']).is_file():
                    requested = store.status(identifier, 'pausing', ('running',))
            consecutive_pressure = consecutive_pressure + 1 if metrics['ram_free'] < 1800 else 0
            if consecutive_pressure >= 4 or time.monotonic() - started >= 720:
                raise RuntimeError('Prueba detenida para proteger los recursos del equipo.')
            time.sleep(.2)
    finally:
        if process.poll() is None:
            terminate_owned_tree(process.pid)
        if owned:
            owned.close()
        process.wait(timeout=15)
    job = store.project(identifier)
    expected = ('paused',) if pause_after_first else ('done','review')
    if job['status'] not in expected or (pause_after_first and not requested):
        raise RuntimeError(f"{job['status']}: {job['message']}")
    after = monitor.sample()
    return {'seconds':round(time.monotonic()-started, 2), 'ram_before_mib':before['ram_free'],
            'ram_min_mib':minimum_ram, 'rss_peak_mib':rss_peak, 'ram_after_mib':after['ram_free'],
            'vram_before_mib':before['vram_free'], 'vram_min_mib':minimum_vram, 'vram_after_mib':after['vram_free'],
            'local_connection_samples':connection_samples, 'status':job['status']}


def overlap(first, second):
    left, top = max(first[0], second[0]), max(first[1], second[1])
    right, bottom = min(first[2], second[2]), min(first[3], second[3])
    intersect = max(0, right-left) * max(0, bottom-top)
    area = (first[2]-first[0]) * (first[3]-first[1]) + (second[2]-second[0]) * (second[3]-second[1])
    return intersect / (area-intersect) if area > intersect else 0.0


def content_digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def ocr_errors(source, actual):
    def comparable(text):
        return ''.join(char for char in unicodedata.normalize('NFKC', text).casefold() if char.isalnum())

    expected, result = comparable(source), comparable(actual)
    prior = list(range(len(result)+1))
    for index, left in enumerate(expected,1):
        current = [index]
        for match, right in enumerate(result,1):
            current.append(min(current[-1]+1, prior[match]+1, prior[match-1]+(left!=right)))
        prior = current
    return prior[-1], len(expected)


def validate(directory, backend, suite):
    source, reference = create_document(directory, suite)
    source_hash = content_digest(source)
    store = Store(directory / 'library')
    options = {'mode':'quality', 'backend':backend, 'source':'auto', 'target':'es', 'native_scan':True}
    identifier, _ = store.add(source, inspect_source(source), options)
    paused = run_worker(store, identifier, pause_after_first=True)
    completed_first = store.page(identifier,1)
    first_hash = content_digest(completed_first['translated_image'])
    assert store.projects()[0]['completed'] < len(reference)
    resumed = run_worker(store, identifier)
    assert content_digest(store.page(identifier,1)['translated_image']) == first_hash
    assert content_digest(source) == source_hash
    stats = []
    for number, ref in enumerate(reference,1):
        page = store.page(identifier,number)
        regions = page['regions']
        placed = {item['region_id'] for item in page['diagnostics'].get('render',[])}
        matched = max(regions, key=lambda r:overlap(ref['box'],r['box']), default=None)
        iou = overlap(ref['box'],matched['box']) if matched is not None else 0.0
        if iou < .50:
            matched = {}
        errors, characters = ocr_errors(ref['source'], matched.get('original',''))
        stats.append(ref | {'page':number,'phase':page['phase'],'seconds':round(page['elapsed'],2),'regions':len(regions),
                            'detected':bool(matched), 'matched_iou':round(iou,3), 'matched_ocr':matched.get('original',''),
                            'ocr_errors':errors,'reference_characters':characters,
                            'timings_s':page['diagnostics'].get('timings_s',{}),
                            'translation_inferences':page['diagnostics'].get('translation_inferences',0),
                            'translation':matched.get('translation',''), 'engine':matched.get('translation_engine',''),
                            'composed':bool(matched.get('id') in placed), 'warnings':page['warnings']})
    export_results(store, identifier, directory, len(reference))
    return {'pages':len(reference),'published_first_before_pause':True,'first_image_preserved':True,
            'input_identical':True,'paused':paused,'resumed':resumed,'results':stats,'exports':['pdf','cbz'],
            'region_recall_iou_50':sum(r['detected'] for r in stats),
            'ocr_cer':sum(r['ocr_errors'] for r in stats)/sum(r['reference_characters'] for r in stats),
            'matched_regions_composed':sum(r['composed'] for r in stats)}


def export_results(store, identifier, directory, pages):
    for kind in ('pdf','cbz'):
        output = directory / f'exportado.{kind}'
        assert export(store, identifier, output, kind) == pages
        assert len(inspect_source(output)) == pages
        if kind=='cbz':
            with ZipFile(output) as archive:
                assert archive.testzip() is None


def validate_licensed(directory, backend, manifest):
    spec = json.loads(manifest.read_text(encoding='utf-8'))
    source = (manifest.parent / spec['source_pdf']).resolve()
    refs = spec['refs']
    if (not source.is_relative_to(DATA) or not refs or not all(ref in inspect_source(source) for ref in refs)):
        raise ValueError('El PDF autorizado y sus páginas deben estar disponibles en la copia local.')
    original_hash = content_digest(source)
    store = Store(directory / 'library')
    options = {'mode':'quality','backend':backend,'source':spec['source'],'target':spec['target'],
               'direction':spec['direction'],'native_scan':True}
    identifier, _ = store.add(source, refs, options)
    performance = run_worker(store, identifier)
    assert content_digest(source) == original_hash
    export_results(store, identifier, directory, len(refs))
    evidence = []
    sizes = []
    for ref in refs:
        with load_page(source, ref, native_scan=options['native_scan']) as image:
            sizes.append(image.size)
    for expected in spec['regions']:
        number = expected['page']
        page = store.page(identifier,number)
        width, height = sizes[number-1]
        box = [round(value * (width if i%2==0 else height)) for i,value in enumerate(expected['box'])]
        closest = max(page['regions'], key=lambda row: overlap(box,row['box']), default=None)
        match = overlap(box,closest['box']) if closest is not None else 0.0
        rendered = {entry['region_id'] for entry in page['diagnostics'].get('render',[])}
        evidence.append(expected | {'iou':round(match,3),'ocr':closest.get('original','') if closest else '',
                                   'translation':closest.get('translation','') if closest else '',
                                   'placed':bool(closest and match>=.5 and closest['id'] in rendered)})
    counts = {phase: sum(page['phase']==phase for page in store.pages(identifier)) for phase in ('done','review','error')}
    return {'pages':len(refs),'source_sha256':original_hash,'input_identical':True,'exports':['pdf','cbz'],
            'performance':performance,'phases':counts,'annotated_regions':evidence}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--backend', choices=('auto','cpu','vulkan'), default='auto')
    parser.add_argument('--suite', choices=('main','holdout','all'), default='main')
    parser.add_argument('--manifest',type=Path,help='Selección anotada de un PDF autorizado, dentro de los datos locales.')
    args = parser.parse_args()
    dest = args.directory.resolve()
    if dest == DATA or not dest.is_relative_to(DATA) or dest.exists():
        parser.error('La ruta debe ser una carpeta nueva dentro de los datos locales de desarrollo.')
    lower_priority()
    dest.mkdir(parents=True)
    if args.manifest:
        manifest = args.manifest.resolve()
        if not manifest.is_relative_to(DATA):
            parser.error('El manifiesto debe estar en los datos locales de desarrollo.')
        report = validate_licensed(dest,args.backend,manifest)
        placed = sum(region['placed'] for region in report['annotated_regions'])
        print(f"{placed}/{len(report['annotated_regions'])} regiones de referencia compuestas",flush=True)
    else:
        report = validate(dest,args.backend,args.suite)
        print(f"{report['matched_regions_composed']}/{report['pages']} regiones anotadas compuestas",flush=True)
    (dest/'informe.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
