"""Independent OCR-only test on annotated crops. Run each engine in its own process."""

from __future__ import annotations

import argparse
import hashlib
from itertools import chain
import json
import os
from pathlib import Path
import time
import unicodedata
from unittest.mock import patch

import numpy as np
from PIL import Image
import psutil

from tests.composition_fixtures import composition_cases, holdout_cases
from tests import fixtures


REVISION = 'b9868433dbda3ed9ba1357d008599ff4ada873d5'
FILES = {
    'onnx/vision_int4.onnx': '1967ecef502e4c1e1e7c512ea0a2e06396b39ded87a8a9cc77bd7db2e981a361',
    'onnx/decoder_prefill_int8.onnx': '187a59cb61d3870f1f97c9eb027eb34ff19d023fba801cda113a13870be0b724',
    'onnx/decoder_step_int8.onnx': '46640b0b3db77f0f0eef660bbe5dc9126a5e0fb49eb2786b2edba7b0371d9769',
    'tokenizer/vocab.json': '681de4eb83154a397af49e2ddae4705041b12a22e16fe00860b829e889e5f47c',
}


def check_memory():
    available = psutil.virtual_memory().available // 2**20
    if available < 4608:
        raise RuntimeError('Prueba diferida por memoria disponible.')
    return available


def samples():
    for case in chain(composition_cases(), holdout_cases()):
        region = case.regions[0]
        left, top, right, bottom = region['box']
        yield case.name, region['kind'], region['original'], case.source.crop((left-2, top-2, right+2, bottom+2))
    page = fixtures.japanese_page()
    yield 'ja_horizontal', 'dialogue', fixtures.JAPANESE_HORIZONTAL, page.crop((65, 165, 523, 275))
    yield 'ja_vertical', 'dialogue', fixtures.JAPANESE_VERTICAL, page.crop((715, 145, 825, 470))
    yield 'en_two_lines', 'dialogue', ' '.join(fixtures.ENGLISH_LINES), fixtures.english_page().crop((183,145,814,323))
    yield 'blank', 'non_text', '', Image.new('RGB', (335, 83), 'white')


def baberu(root):
    """Local ONNX interface described in genshiai-daichi/baberu-ocr's model card."""
    import onnxruntime as ort

    for name, expected in FILES.items():
        with (root / name).open('rb') as source:
            if hashlib.file_digest(source, 'sha256').hexdigest() != expected:
                raise ValueError('Pesos o vocabulario alterados.')
    config = ort.SessionOptions()
    config.intra_op_num_threads = config.inter_op_num_threads = 1
    config.enable_cpu_mem_arena = False
    models = []
    for name in FILES:
        if name.endswith('.onnx'):
            check_memory()
            models.append(ort.InferenceSession(str(root / name), config, providers=['CPUExecutionProvider']))
    visual, prefill, step = models
    charset = ['', '', '', ''] + json.loads((root/'tokenizer/vocab.json').read_text(encoding='utf8'))
    state_names = [v.name for v in step.get_inputs() if v.name.startswith('past_')]

    def read(crop):
        rgb = np.asarray(crop.convert('RGB').resize((224, 224), Image.Resampling.BICUBIC), dtype=np.float32)
        values = (rgb / 255 - np.float32([.485, .456, .406])) / np.float32([.229, .224, .225])
        embeddings, = visual.run(None, {'pixel_values': values.transpose(2, 0, 1)[None]})
        logits, *kv = prefill.run(None, {'input_ids': np.int64([[1]]), 'vision_embeds': embeddings})
        generated, seen = [], {1}
        for i in range(96):
            if not i % 8:
                check_memory()
            scores = logits[0, -1].astype(float)
            ids = list(seen)
            scores[ids] *= np.where(scores[ids] < 0, 1.2, 1/1.2)
            if generated:
                last = generated[-1]
                limit = 12 if charset[last].isalnum() and charset[last] != 'ー' else 16
                if len(generated) >= limit and len(set(generated[-limit:])) == 1:
                    scores[last] = -np.inf
            selected = int(scores.argmax())
            if selected == 2:
                break
            seen.add(selected)
            generated.append(selected)
            args = dict(zip(state_names, kv, strict=True))
            args.update(input_ids=np.int64([[selected]]), position_ids=np.int64([[embeddings.shape[1] + i + 1]]))
            logits, *kv = step.run(None, args)
        return ''.join(charset[index] for index in generated), None

    return read


def primary():
    from app.imaging import _ocr_engine

    with patch.object(os, 'cpu_count', return_value=1):
        engine = _ocr_engine()

    def read(crop):
        values = np.ascontiguousarray(np.asarray(crop.convert('RGB'))[:, :, ::-1])
        result = engine.recognize_txt([values])
        return result.txts[0], round(float(result.scores[0]), 4)

    return read


def comparable(text):
    return ''.join(ch for ch in unicodedata.normalize('NFKC', text).casefold() if ch.isalnum())


def score(rows):
    """Character errors over nonblank crops. A false reading of a blank has its own counter."""
    from tests.quality_vision import _edit_distance

    exact = errors = characters = blanks = sfx = sfx_exact = 0
    for row in rows:
        source, actual = comparable(row['reference']), comparable(row['prediction'])
        exact += source == actual
        if source:
            characters += len(source)
            errors += _edit_distance(source, actual)
        else:
            blanks += bool(actual)
        if row['kind'] == 'sfx':
            sfx += 1
            sfx_exact += source == actual
    return {'exact_normalized': exact, 'total': len(rows), 'errors': errors,
            'characters': characters, 'cer_normalized': round(errors/characters, 5) if characters else None,
            'sfx_exact': sfx_exact, 'sfx_total': sfx, 'false_reads_of_blank': blanks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('engine', choices=['bab', 'pp'])
    parser.add_argument('--model-dir', default='.data/baberu-prueba', type=Path)
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument('--output', type=Path)
    command.add_argument('--rescore', type=Path, help='Recalcular métricas de una medición previa sin abrir pesos.')
    args = parser.parse_args()
    if args.rescore:
        report = json.loads(args.rescore.read_text(encoding='utf8'))
        if report.get('engine') != args.engine:
            parser.error('El informe corresponde a otro motor.')
        print({k: v for k,v in report.items() if k != 'rows'} | score(report['rows']))
        return
    if args.output.exists():
        parser.error('El destino debe ser nuevo.')
    free = check_memory()
    start = time.monotonic()
    read = baberu(args.model_dir) if args.engine == 'bab' else primary()
    loaded = time.monotonic()
    rows = []
    for name, kind, source, crop in samples():
        free = min(free, check_memory())
        before = time.monotonic()
        actual, confidence = read(crop)
        rows.append({'case': name, 'kind': kind, 'reference': source, 'prediction': actual,
                     'confidence': confidence, 'correct': comparable(source) == comparable(actual),
                     'seconds': round(time.monotonic() - before, 4)})
    memory = psutil.Process().memory_info()
    report = {'engine': args.engine, **score(rows),
              'rss_peak_mib': round(getattr(memory, 'peak_wset', memory.rss) / 2**20),
              'ram_min_mib': free, 'load_seconds': round(loaded-start, 2),
              'read_seconds': round(sum(r['seconds'] for r in rows), 3)}
    print(report)
    with args.output.open('x', encoding='utf8') as stream:
        json.dump(report | {'rows': rows}, stream, ensure_ascii=False, indent=2)


if __name__ == '__main__':
    main()
