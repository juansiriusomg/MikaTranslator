"""Compare wrapped Spanish dialogue on identical synthetic balloon interiors."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont

from app.balloon_wrap import _spanish_dictionary
from app.imaging import _ink_fits, _typeset_balloon
from tests.test_balloon_wrap import balloon_space


CASES = (
    ('Globo muy estrecho', 88, 240, 'Prepararemos el mapa al amanecer.'),
    ('Diálogo largo', 145, 270, 'Compañera, actualmente necesitamos recuperar la documentación.'),
    ('Control sin guiones', 174, 240, 'Abre la puerta.'),
)


def evaluate(space, text, use_hyphens):
    def run():
        return _typeset_balloon(text, space, {'kind': 'dialogue'}, (1000, 1500), 'es')

    durations = []
    for _ in range(3):
        start = perf_counter()
        if use_hyphens:
            candidate = run()
        else:
            with patch('app.balloon_wrap.spanish_breaks', return_value=None):
                candidate = run()
        durations.append(1000 * (perf_counter() - start))
    if candidate is not None:
        text_matches = candidate[0].replace('-\n', '').replace('\n', ' ') == text
        if not (_ink_fits(space, candidate) and text_matches):
            raise AssertionError('La tinta sale del interior o cambió el texto.')
    return candidate, round(median(durations), 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('.data/benchmarks/rotulacion'))
    output = parser.parse_args().output
    if _spanish_dictionary() is None:
        parser.error('Instala las dependencias fijadas del proyecto para iniciar Pyphen.')

    canvas = Image.new('RGB', (1110, 372), '#f0f1f5')
    draw = ImageDraw.Draw(canvas)
    labels = Path(__file__).resolve().parents[1] / "assets" / "fonts" / "ComicNeue-Bold.ttf"
    heading = ImageFont.truetype(labels, size=21)
    label_font = ImageFont.truetype(labels, size=15)
    records = []
    for index, (name, width, height, text) in enumerate(CASES):
        x = 370 * index
        draw.text((x + 185, 24), name, font=heading, fill='#222632', anchor='mm')
        space = balloon_space(width, height)
        result = {'case': name, 'text': text, 'size': [width, height]}
        for column, (label, use_hyphens) in enumerate((('Antes', False), ('Después', True))):
            layout, duration = evaluate(space, text, use_hyphens)
            center = x + 92 + 185 * column
            # Extra space in the two wide cases keeps their independent balloon bounds visible.
            left = center - width // 2
            top = 344 - height
            draw.ellipse((left, top, left + width, top + height), fill='white', outline='#353946', width=2)
            font_size = layout[1].size if layout else None
            draw.text((center, 46), f'{label} · {font_size} px' if font_size else f'{label} · sin ajuste',
                      font=label_font, fill='#222632', anchor='mm')
            if layout:
                wrapped, font, spacing, stroke, (lx, ly), _, _ = layout
                origin_x, origin_y = space[0][:2]
                draw.multiline_text((left + lx - origin_x, top + ly - origin_y), wrapped, font=font, spacing=spacing,
                                    stroke_width=stroke, fill='#151720', align='center')
            result[label.lower()] = {'font_px': font_size, 'time_ms': duration,
                                      'lines': layout[0].splitlines() if layout else []}
        records.append(result)
    output.mkdir(parents=True, exist_ok=True)
    canvas.save(output / 'comparacion.png')
    report = json.dumps(records, ensure_ascii=False, indent=2)
    (output / 'mediciones.json').write_text(report + '\n', encoding='utf-8')
    print(report)


if __name__ == '__main__':
    main()
