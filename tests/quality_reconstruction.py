"""Compare the production LaMa adapter on three annotated synthetic backgrounds."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
from threading import Event, Thread
from time import perf_counter

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import psutil

from app.imaging import _migan_fill, _open_migan
from app.reconstruction import (LAMA_PATH, LAMA_REVISION, LamaReconstructor, repair_pattern_agreement,
                                repair_quality, structured_repair_context)
from app.resources import MIB, lower_priority


def samples():
    y, x = np.indices((200, 320))
    periodic = np.uint8(223 - 88 * (((x + y) // 3) % 5 == 0))
    gradient = np.uint8(125 + x * .22 + y * .17)
    for name in ('trama', 'lineas', 'degradado'):
        if name == 'trama':
            ground = Image.fromarray(np.stack((periodic, periodic, periodic), axis=-1))
        elif name == 'lineas':
            ground = Image.new('RGB', (320, 200), '#c8c8c8')
            pen = ImageDraw.Draw(ground)
            for offset in (-15, 0, 18):
                pen.line((0, 150 + offset, 320, 52 + offset), fill='#484848', width=3)
                pen.arc((10, 10 + offset, 300, 172 + offset), 10, 150, fill='#666666', width=2)
        else:
            ground = Image.fromarray(np.stack((gradient, gradient - 8, gradient - 24), axis=-1))
        with ground, Image.new('L', ground.size) as glyph, ground.copy() as original:
            ImageDraw.Draw(glyph).text((160, 100), 'CLACK', font=ImageFont.load_default(size=52),
                                       fill=255, anchor='mm')
            original.paste((23, 20, 24), mask=glyph)
            truth, source = np.array(ground), np.array(original)
        ink = np.any(source != truth, axis=-1)
        mask = cv2.dilate(np.uint8(ink) * 255, np.ones((3, 3), dtype=np.uint8))
        yield name, (truth, source, ink, mask)


def wide_sample():
    width, height = 850, 236
    y, x = np.indices((height, width))
    paper = np.uint8(218 - 59 * ((x + 2*y) % 21 < 6))
    base = np.repeat(paper[..., None], 3, axis=-1)
    with Image.fromarray(base) as truth, Image.new('L', truth.size) as glyph, truth.copy() as source:
        brush = ImageDraw.Draw(truth)
        brush.line((0, 157, 849, 103), fill=(61,63,67), width=3)
        source.paste(truth)
        ImageDraw.Draw(glyph).text((425, 120), 'THE STATION OPENS AT SUNRISE',
                                  font=ImageFont.load_default(size=46), anchor='mm', fill=255)
        source.paste((18, 22, 27), mask=glyph)
        clean, original = np.array(truth), np.array(source)
        alpha = np.asarray(glyph) != 0
    mask = cv2.dilate(np.uint8(alpha)*255, np.ones((3,3),dtype=np.uint8))
    assert np.ptp(np.nonzero(mask)[1]) > 512
    return clean, original, alpha, mask


def measure(backend, lama_path, fixtures):
    begin = perf_counter()
    process = psutil.Process()
    peak = process.memory_info().rss // MIB
    minimum = psutil.virtual_memory().available // MIB
    if minimum < 4700:
        raise RuntimeError(f'La prueba requiere 4700 MiB libres y hay {minimum} MiB.')
    stop = Event()

    def observe():
        nonlocal peak, minimum
        while not stop.wait(.08):
            peak = max(peak, process.memory_info().rss // MIB)
            minimum = min(minimum, psutil.virtual_memory().available // MIB)

    guard = Thread(target=observe, daemon=True)
    guard.start()
    model = None
    records = {}
    try:
        if backend == 'mi-gan':
            model = _open_migan()
        elif backend == 'lama':
            model = LamaReconstructor(lama_path)
        for name, (truth, source, ink, mask) in fixtures.items():
            started = perf_counter()
            if backend == 'telea':
                output = cv2.inpaint(source, mask, 3, cv2.INPAINT_TELEA)
            elif backend == 'mi-gan':
                output = _migan_fill(model, source, mask)
            else:
                output = model.repair(source, mask)
            if not np.array_equal(source[mask == 0], output[mask == 0]):
                raise RuntimeError(f'{backend} cambió píxeles protegidos en {name}.')
            error = np.abs(output.astype(np.int16) - truth)
            records[name] = asdict(repair_quality(source, output, mask)) | {
                'pattern_agreement': repair_pattern_agreement(source, output, mask),
                'mae_ink': round(float(error[ink].mean()), 3),
                'mae_under_mask': round(float(error[mask > 0].mean()), 3),
                'elapsed_s': round(perf_counter() - started, 3),
                'outside_mask': 0,
            }
    finally:
        stop.set()
        guard.join()
        if isinstance(model, LamaReconstructor):
            model.close()
        del model
    return {'regions': records, 'peak_rss_mib': peak, 'minimum_available_mib': minimum,
            'elapsed_s': round(perf_counter() - begin, 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lama', type=Path, default=LAMA_PATH)
    parser.add_argument('--wide', action='store_true', help='Medir LaMa con mosaicos sobre un recorte ancho.')
    args = parser.parse_args()
    lower_priority()
    cv2.setNumThreads(1)
    fixtures = {"trama_ancha":wide_sample()} if args.wide else dict(samples())
    report = {
        'lama_revision': LAMA_REVISION,
        'structured_context': {name: structured_repair_context(source, mask)
                               for name, (_, source, _, mask) in fixtures.items()},
        'initial_mae_ink': {name: round(float(np.abs(source.astype(np.int16) - truth)[ink].mean()), 3)
                            for name, (truth, source, ink, _) in fixtures.items()},
    }
    for backend in (('lama',) if args.wide else ('telea', 'mi-gan', 'lama')):
        report[backend] = measure(backend, args.lama, fixtures)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
