"""Measure real letter masks on registered, original synthetic illustrations.

Run on the same checkout twice with --engine-root pointing at a clean reference,
then --against pointing at its output directory. No neural restoration is needed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def examples():
    for shape, label, speech, style in [
        ('oval', 'Diálogo', '¿Qué encontraste en el camino?', 'dialogue'),
        ('narrow', 'Vertical', 'Prepararemos el mapa al amanecer.', 'dialogue'),
        ('upper', 'Mayúsculas', '¡EXTRAORDINARIO DESCUBRIMIENTO!', 'shout'),
        ('twin', 'Lóbulos', 'Apenas crucé el río…|…empezó la tormenta.', 'dialogue'),
        ('star', 'Estrella', '¡ESPERA!', 'shout'),
        ('teeth', 'Dentado', '¡Aléjate de la orilla!', 'exclamation'),
        ('night', 'Invertido', '¿Me oyes? No hagas ruido.', 'whisper'),
        ('tint', 'Color', 'Ya casi hemos llegado.', 'dialogue'),
        ('caption', 'Narración', 'Esa noche el último tren salió a las once.', 'narration'),
        ('open', 'Abierto', '¿Y si volvemos mañana?', 'dialogue'),
        ('edge', 'Recortado', 'Aún queda tiempo.', 'dialogue'),
        ('symbol', 'Símbolo', 'Siempre estaré contigo.', 'dialogue'),
        ('skew', 'Asimétrico', 'Esperé durante horas, pero nadie vino a buscarme.', 'dialogue'),
        ('long', 'Párrafo', 'Si queremos volver a encontrarnos, tendremos que recordar dónde nos despedimos.', 'dialogue'),
    ]:
        size = (416, 464)
        page = Image.new('RGB', size, '#b9c8d2')
        mask = Image.new('L', size)
        centers = [(208, 227)]
        color = '#17181d' if shape == 'night' else '#ffd386' if shape == 'tint' else '#ffffff'
        for surface, fill, line in ((page, color, '#17181d'), (mask, 255, 0)):
            draw = ImageDraw.Draw(surface)
            if shape == 'twin':
                centers = [(130, 145), (272, 310)]
                draw.line(centers, fill=line, width=68)
                draw.line(centers, fill=fill, width=58)
                for x, y in centers:
                    draw.ellipse((x-111, y-120, x+111, y+120), fill=fill, outline=line, width=5)
                draw.line(centers, fill=fill, width=42)
            elif shape == 'caption':
                draw.rectangle((24, 144, 392, 310), fill=fill, outline=line, width=6)
            elif shape == 'skew':
                draw.polygon([(37, 35), (366, 60), (391, 159), (233, 188), (232, 296),
                              (345, 374), (137, 424), (29, 319)], fill=fill, outline=line, width=5)
                centers = [(125, 226)]
            elif shape in ('star', 'teeth'):
                count = 26 if shape == 'star' else 72
                r = 130 if shape == 'star' else 158
                points = [(208 + round((198 if i % 2 else r) * math.cos(2 * math.pi * i / count)),
                           227 + round((212 if i % 2 else r) * math.sin(2 * math.pi * i / count)))
                          for i in range(count)]
                draw.polygon(points, fill=fill, outline=line, width=4)
            else:
                radius = 54 if shape in ('narrow', 'upper') else 146
                cx = 95 if shape == 'edge' else 208
                centers = [(cx, 220)]
                draw.ellipse((cx-radius, 31, cx+radius, 417), fill=fill, outline=line, width=5)
                if shape == 'open':
                    draw.rectangle((334, 188, 385, 215), fill=fill)
                if shape == 'symbol':
                    draw.polygon([(186, 143), (201, 127), (215, 137), (228, 124), (243, 142), (217, 179)],
                                 fill='#ff1144' if surface is page else 0)
        allowed = cv2.erode(np.asarray(mask), np.ones((5, 5), np.uint8)) != 0
        blank = page.copy()
        regions = []
        for i, ((x,y), phrase) in enumerate(zip(centers, speech.split('|'), strict=True)):
            box = [x-30, y-35, x+30, y+35]
            draw = ImageDraw.Draw(page)
            draw.text((x,y), 'ABC', fill='white' if shape == 'night' else 'black',
                      font=ImageFont.load_default(22), anchor='mm')
            kind = 'narration' if shape == 'caption' else 'dialogue'
            regions.append({'id':f'r{i}', 'box':box, 'glyph_boxes':[box], 'kind':kind,
                            'polygons':[[box[:2], [box[2]-1,box[1]],[box[2]-1,box[3]-1],[box[0],box[3]-1]]],
                            'original':'ABC', 'translation':phrase, 'language':'en', 'confidence':.99,
                            'editorial':{'role':kind, 'style':style, 'priority':'mandatory'}})
        yield shape, label, page, blank, allowed, regions


def assess(engine, page, blank, allowed, regions):
    original_paint = engine._paint_region_lettering
    layers = []
    def capture(canvas, effect, layout, tone, outline):
        # Two backgrounds expose white outlines as well as inverse text on dark paper.
        alpha = np.zeros_like(allowed, dtype=np.uint8)
        for bg in (0, 255):
            proof = Image.new('RGB', canvas.size, (bg,)*3)
            original_paint(proof, effect, layout, tone, outline)
            plane = np.asarray(proof.convert('L'))
            np.maximum(alpha, 255 - plane if bg else plane, out=alpha)
        layers.append((alpha,layout))
        return original_paint(canvas, effect, layout, tone, outline)

    start = perf_counter()
    trace = {}
    with patch.object(engine, '_paint_region_lettering', side_effect=capture):
        output, warnings = engine.render_page(page, regions, target_language='es', trace=trace, automatic_repair=True)
    seconds = perf_counter() - start
    painted = np.zeros_like(allowed)
    overflow = collisions = intact = hyphens = 0
    fonts, balance, legible, contrast = [], [], [], []
    delta = np.abs(np.asarray(output.convert('L'), dtype=np.int16) - np.asarray(blank.convert('L')))
    for entry, (alpha,layout) in zip(trace['render'], layers, strict=True):
        fg = alpha > 0
        region = next(r for r in regions if r['id'] == entry['region_id'])
        lines, font = layout[:2]
        expected = region['translation']
        same = re.sub(r'\s+', '', lines.replace('-\n', '')) == re.sub(r'\s+', '', expected)
        widths = [font.getlength(s) for s in lines.splitlines()]
        balance.append(round(min(widths) / max(1, max(widths)), 3))
        overflow += int(np.count_nonzero(fg & ~allowed))
        collisions += int(np.count_nonzero(fg & painted))
        intact += int(same and fg.any())
        hyphens += lines.count('-\n')
        fonts.append(font.size)
        core = delta[alpha >= 224]
        contrast.append(int(np.median(core)) if core.size else 0)
        legible.append(font.size >= 16 and same and contrast[-1] >= 100 and not (fg & ~allowed).any())
        painted |= fg
    modified = np.any(np.asarray(page) != np.asarray(output), axis=2)
    retained = np.any(np.asarray(page) != np.asarray(blank), axis=2) & ~modified & ~painted
    symbols = np.all(np.asarray(blank) == (255,17,68),axis=2)
    residual = np.max(np.abs(np.asarray(output,dtype=np.int16)-np.asarray(blank)),axis=2)
    uncovered = ~painted & (residual >= 12)
    return output, dict(placed=len(layers), total=len(regions), font_px=fonts, legible=sum(legible),
                        warnings=warnings, seconds=round(seconds,3), collisions=collisions, overflow=overflow,
                        protected_changed=int(np.count_nonzero(modified & ~allowed)),
                        contrast=contrast, symbol_pixels=int(symbols.sum()), symbol_changed=int((symbols & modified).sum()),
                        residual_pixels=int(uncovered.sum()), ink_pixels=int(painted.sum()),
                        intact=intact, hyphens=hyphens, balance=balance, old_ink=int(retained.sum()),
                        strategies=[p.get('layout_strategy') for p in trace['render']])


def summarize(records):
    data = list(records.values())
    counts = {k: sum(row[k] for row in data) for k in ('placed','total','intact','legible','hyphens',
              'collisions','overflow','protected_changed','symbol_pixels','symbol_changed','residual_pixels')
              if all(k in row for row in data)}
    counts['coverage'] = round(counts['placed'] / counts['total'],4)
    for metric in ('font_px','balance','contrast'):
        values = [v for row in data for v in row.get(metric,())]
        if values:
            counts['median_' + metric] = median(values)
            counts['min_' + metric] = min(values)
    return counts


def compare(out, previous, records):
    historic = json.loads((previous/'metrics.json').read_text(encoding='utf-8'))
    rows = list(records)
    if records.keys() != historic.keys() or any(records[key]['sha256'] != historic[key]['sha256'] for key in rows):
        raise ValueError('Las páginas, textos y máscaras de referencia deben ser idénticos.')
    summary = dict(previous=summarize(historic), current=summarize(records))
    (out/'comparison.json').write_text(json.dumps(summary,indent=2), encoding='utf-8')
    print(json.dumps(summary,indent=2))
    for i in range(0,len(rows),5):
        subset = rows[i:i+5]
        sheet = Image.new('RGB',(3*320, 46+len(subset)*384),'#132231')
        draw = ImageDraw.Draw(sheet)
        font = ImageFont.truetype(Path(__file__).resolve().parents[1]/'assets/fonts/ComicNeue-Bold.ttf',19)
        for c, heading in enumerate(('Original', 'Referencia', 'Editorial')):
            draw.text((160+c*320,23),heading,fill='white',font=font,anchor='mm')
        for row, case in enumerate(subset):
            current, old = records[case], historic[case]
            y = row*384 + 46
            for c, file in enumerate((out/f'{case}-original.png',previous/f'{case}.png',out/f'{case}.png')):
                with Image.open(file) as img:
                    img.thumbnail((310,344), Image.Resampling.LANCZOS)
                    sheet.paste(img,(c*320+5,y))
                if c == 0:
                    note = current['name']
                else:
                    item = (old,current)[c-1]
                    note = (', '.join(map(str,item['font_px']))+' px' if item['font_px'] else 'Sin colocar')
                    if item['overflow']:
                        note += ' / desborde'
                draw.text((160+c*320,y+360),note,fill='#8bf1d0' if c==2 else 'white',font=font,anchor='mm')
        sheet.save(out/f'comparacion-{i//5+1}.png')


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('output',type=Path)
    cli.add_argument('--against',type=Path)
    cli.add_argument('--engine-root',type=Path)
    args = cli.parse_args()
    if args.engine_root:
        sys.path.insert(0,str(args.engine_root.resolve()))
    from app import imaging
    if args.engine_root and not Path(imaging.__file__).resolve().is_relative_to(args.engine_root.resolve()):
        raise RuntimeError('El motor de referencia no está disponible en el directorio indicado.')
    args.output.mkdir(parents=True,exist_ok=False)
    records = {}
    for case,label,page,blank,allowed,regions in examples():
        fingerprint = page.tobytes()+allowed.tobytes()+json.dumps(regions,sort_keys=True).encode()
        output,item=assess(imaging,page,blank,allowed,regions)
        page.save(args.output/f'{case}-original.png')
        output.save(args.output/f'{case}.png')
        records[case]=item | dict(name=label,sha256=hashlib.sha256(fingerprint).hexdigest())
        print(case,item['placed'],item['font_px'],item['seconds'],item['overflow'],item['protected_changed'],item['old_ink'])
    (args.output/'metrics.json').write_text(json.dumps(records,indent=2,ensure_ascii=False),encoding='utf-8')
    if args.against:
        compare(args.output,args.against,records)


if __name__=='__main__':
    main()
