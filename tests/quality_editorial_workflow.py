"""La última salida. Compare real workers using the same three-page original.

Run with python -m tests.quality_editorial_workflow .data/name [--checkout ROOT].
--prepare-only renders and checks input and annotations without starting any model.
--against .data/reference compares completed runs after checking both input digests.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from tests.fixtures import japanese_font


ROOT = Path(__file__).resolve().parents[1]
SIZE = 1160, 1410
STORY = [
    [
        ('ja', '美咲、鍵を見つけたよ。', 'Misaki, encontré la llave.',
         'Informar del hallazgo y dirigirse a Misaki.', 'oval'),
        ('en', "Don't open the door yet!", '¡Todavía no abras la puerta!',
         'Conservar la prohibición y su carácter temporal.', 'oval'),
    ],
    [
        ('ja', 'お母さんを待とう。', 'Esperemos a mamá.',
         'Proponer que esperen juntos a la madre.', 'irregular'),
        ('en', 'LAST TRAIN', 'ÚLTIMO TREN',
         'Tratar el cartel como texto de la estación y recuperar el degradado.', 'sign'),
        ('en', 'But the train is leaving!', '¡Pero el tren se va!',
         'Expresar urgencia sin dar la salida por terminada.', 'oval'),
    ],
    [
        ('ja', '美咲、お母さんが来たよ！', '¡Misaki, ya llegó mamá!',
         'Mantener el vocativo de la primera página. La madre ha llegado.', 'oval'),
        ('en', 'Now we can go home.', 'Ya podemos volver a casa.',
         'Resolver la espera con una acción compartida.', 'oval'),
    ],
]


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def station(page):
    """Draw a station at dusk. No labels on the decorative artwork."""
    art = Image.new('RGB', SIZE, '#fff8eb')
    d = ImageDraw.Draw(art)
    dark = '#24364c'
    for y0,y1 in [(26,570),(590,812),(832,1384)]:
        d.rectangle((24,y0,1136,y1),fill=('#a7c0ce','#b0b5cc','#b4c5ce')[page-1],outline=dark,width=7)
    d.ellipse((72,98,238,264),fill='#ffd888')
    d.polygon([(31,390),(110,295),(245,354),(423,281),(665,430),(913,351),(1129,410),
               (1129,563),(31,563)], fill='#60798d')
    shift = 46 * (page-1)
    d.rounded_rectangle((48+shift,402,1087,550),radius=25,fill='#f7ecdc',outline=dark,width=6)
    d.rectangle((55+shift,490,1080,508), fill='#c96a45')
    for x in range(80+shift,965,112):
        d.rounded_rectangle((x,426,x+83,474),radius=7,fill=dark)
    d.line((31,551,1129,551),fill=dark,width=6)
    # The key remains visible through the whole story, outside authorized text masks.
    d.ellipse((94,636,221,763),fill='#f4be67',outline=dark,width=6)
    d.ellipse((126,668,187,729),fill=dark)
    d.polygon([(190,681),(360,681),(360,748),(328,748),(328,719),(298,719),
               (298,735),(269,735),(269,713),(190,713)],fill='#f4be67')
    if page != 2:
        for x in (502,785):
            d.rounded_rectangle((x+66,636,x+156,712),radius=14,outline=dark,width=9)
            d.rounded_rectangle((x,666,x+224,772),radius=15,fill='#ce7550',outline=dark,width=6)
            d.line((x+48,667,x+48,768),fill=dark,width=9)
            d.line((x+176,667,x+176,768),fill=dark,width=9)
    d.polygon([(31,1220),(1129,1090),(1129,1377),(31,1377)],fill='#738396')
    for i in range(2):
        d.line((31,1300+i*57,1129,1182+i*57),fill=dark,width=8)
    for x in range(70,1110,120):
        d.line((x,1298-x//9,x+40,1356-x//9),fill='#e0be92',width=12)
    return art


def create_page(number, script):
    picture = station(number)
    allowed = Image.new('L', SIZE)
    reference = []
    for index,(language, source, translation, objective, shape) in enumerate(script):
        extent = (259,69,1091,377) if index == 0 else (82,866,971,1190)
        if shape == 'sign':
            extent = (418,612,1104,790)
            w,h = extent[2]-extent[0],extent[3]-extent[1]
            y,x = np.ogrid[:h,:w]
            gradient = (65 + 160*x//w + 25*y//h).astype(np.uint8)
            picture.paste(Image.fromarray(gradient).convert('RGB'),extent[:2])
        for surface, fill, edge in ((picture,'white','#172235'),(allowed,255,0)):
            d = ImageDraw.Draw(surface)
            if shape == 'irregular':
                points = [(675 + round((436 if i%2 else 381)*math.cos(i*math.pi/15)),
                           223 + round((172 if i%2 else 143)*math.sin(i*math.pi/15))) for i in range(30)]
                d.polygon(points,fill=fill,outline=edge,width=6)
            elif shape == 'sign':
                d.rectangle(extent,fill=fill if surface is allowed else None,outline=edge,width=6)
            else:
                d.ellipse(extent,fill=fill,outline=edge,width=6)
        cx,cy = (extent[0]+extent[2])//2,(extent[1]+extent[3])//2
        font = japanese_font(52) if language == 'ja' else ImageFont.load_default(72 if shape == 'sign' else 55)
        ink = Image.new('L',SIZE)
        ImageDraw.Draw(ink).text((cx,cy),source,font=font,anchor='mm',fill=255,
                                 stroke_width=3 if shape=='sign' else 0)
        left,top,right,bottom = ink.getbbox()
        if np.any((np.asarray(ink)>0) & (np.asarray(allowed)==0)):
            raise ValueError(f'El original invade el dibujo de la página {number}.')
        ImageDraw.Draw(picture).text((cx,cy),source,font=font,anchor='mm',
                                     fill='#fffaf3' if shape=='sign' else 'black',
                                     stroke_fill='#1c1d2b',stroke_width=3 if shape=='sign' else 0)
        reference.append(dict(page=number,id=f'p{number}-{index+1}',language=language,source=source,
                              goal=objective,example_es=translation,shape=shape,
                              kind='sign' if shape=='sign' else 'dialogue',
                              box=[left-5,top-5,right+5,bottom+5],container=list(extent)))
    return picture, allowed, reference


def create_document(folder):
    from app.exporting import write_pdf
    from app.imaging import inspect_source, load_page

    images, reference = [], []
    preview = Image.new('RGB',(3*394,480),'#1a2430')
    for i,script in enumerate(STORY,1):
        picture, allowed, lines = create_page(i,script)
        filename = folder / f'original-{i}.png'
        picture.save(filename)
        allowed.save(folder / f'autorizado-{i}.png')
        images.append((i,filename))
        reference.extend(lines)
        picture.thumbnail((386,470), Image.Resampling.LANCZOS)
        preview.paste(picture,((i-1)*394+4,5))
    preview.save(folder/'original.png')
    source = folder / 'La ultima salida.pdf'
    with source.open('xb') as stream:
        write_pdf(stream,images,99)
    refs = inspect_source(source)
    if len(refs) != len(STORY):
        raise RuntimeError('Cantidad de páginas incorrecta.')
    for ref in refs:
        with load_page(source,ref,native_scan=True) as page:
            if page.size != SIZE:
                raise RuntimeError('El lector del PDF cambió las coordenadas de referencia.')
    write_json(folder/'anotaciones.json',reference)
    return source,refs,reference


def summarize_page(page, annotations, original, folder):
    from tests.quality_workflow import overlap, ocr_errors

    number = page['number']
    diagnostics = page['diagnostics']
    renders = {r['region_id']:r for r in diagnostics.get('render',[])}
    outcomes = {r['region_id']:r for r in diagnostics.get('composition',[])}
    available = {r['id']:r for r in page['regions'] if r.get('box')}
    matches = []
    for ref in annotations:
        if ref['page'] != number:
            continue
        best = max(available.values(),key=lambda r:overlap(ref['box'],r['box']),default=None)
        iou = overlap(ref['box'],best['box']) if best else 0.
        match = available.pop(best['id']) if iou >= .50 else {}
        key = match.get('id')
        render, outcome = renders.get(key,{}), outcomes.get(key,{})
        errors, characters = ocr_errors(ref['source'],match.get('original',''))
        reviewed = match.get('semantic_review') or {}
        matches.append(ref | dict(iou=round(iou,4),detected=bool(match),region_id=key,
            ocr=match.get('original',''),ocr_errors=errors,reference_characters=characters,
            draft=match.get('initial_translation'),translation=match.get('translation',''),
            engine=match.get('translation_engine'),category=match.get('kind'),editorial=match.get('editorial'),
            semantic=reviewed,verified=bool(reviewed.get('verified')),scene=match.get('scene_line'),
            composed=bool(render),render=render,outcome=outcome,
            preserved=outcome.get('status') == 'excluded',recovered=bool(render.get('recovered')),
            ocr_recovery=match.get('ocr_recovery')))
    with Image.open(page['translated_image']) as output, Image.open(folder/f'autorizado-{number}.png') as mask:
        delta = np.any(np.asarray(original.convert('RGB')) != np.asarray(output.convert('RGB')),axis=2)
        external = int((delta & (np.asarray(mask)==0)).sum())
        output.save(folder/f'traducida-{number}.png')
    details = {key:diagnostics.get(key) for key in ('timings_s','translation_inferences','scenes','editorial_calls',
               'editorial_exceptions','semantic','ocr_recovery','visual_direction','supervision','audit')}
    return dict(page=number,phase=page['phase'],warnings=page['warnings'],elapsed_s=round(page['elapsed'],3),
                outside_pixels=external,unexpected_regions=list(available.values()),matches=matches,**details)


def totals(pages):
    rows = [m for p in pages for m in p['matches']]
    result = {'outside_pixels':sum(p['outside_pixels'] for p in pages),
              'pages_pending_review':sum(p['phase']=='review' for p in pages),
              'warnings':sum(len(p['warnings']) for p in pages),
              'extra_regions':sum(len(p['unexpected_regions']) for p in pages)}
    for kind in ('dialogue','sign'):
        subset = [m for m in rows if m['kind']==kind]
        result[kind] = {k:sum(bool(r[k]) for r in subset) for k in
                        ('detected','translation','composed','verified','preserved','recovered')}
        result[kind].update(total=len(subset),cer=round(sum(m['ocr_errors'] for m in subset) /
                            sum(m['reference_characters'] for m in subset),4))
    return result


def compare(folder, reference, report):
    old = json.loads((reference/'informe.json').read_text(encoding='utf-8'))
    if old['input_sha256'] != report['input_sha256'] or old['annotation_sha256'] != report['annotation_sha256']:
        raise ValueError('Se necesitan los mismos originales y objetivos de lectura.')
    for i in range(1,len(STORY)+1):
        grid = Image.new('RGB',(3*580,749),'#172235')
        d = ImageDraw.Draw(grid)
        font = ImageFont.truetype(ROOT/'assets/fonts/ComicNeue-Bold.ttf',24)
        for j,(title,file) in enumerate([('Original',folder/f'original-{i}.png'),
                ('Referencia',reference/f'traducida-{i}.png'),('Editorial',folder/f'traducida-{i}.png')]):
            d.text((580*j+290,22),title,fill='white',font=font,anchor='mm')
            with Image.open(file) as image:
                grid.paste(image.resize((580,705),Image.Resampling.LANCZOS),(580*j,44))
        grid.save(folder/f'comparacion-{i}.png')
    keys = ('checkout_commit','summary','paused','resumed','total_seconds','export_seconds')
    write_json(folder/'comparacion.json',{'reference':{k:old[k] for k in keys},'current':{k:report[k] for k in keys}})


def run(options, folder, checkout):
    from app.imaging import inspect_source, load_page
    from app.resources import lower_priority
    from app.store import DATA, Store
    from tests.quality_workflow import content_digest, export_results, run_worker

    if DATA != folder/'library':
        raise RuntimeError('La biblioteca de prueba debe estar aislada.')
    lower_priority()
    start = perf_counter()
    source,refs,annotations = create_document(folder)
    sha = content_digest(source)
    report = dict(input_sha256=sha,annotation_sha256=content_digest(folder/'anotaciones.json'),
                  pages=len(refs),annotations=len(annotations),backend=options.backend)
    version = subprocess.run(['git','-C',str(checkout),'rev-parse','HEAD'],capture_output=True,text=True)
    report['checkout_commit'] = version.stdout.strip() if version.returncode == 0 else None
    report['app_sha256'] = hashlib.sha256(b''.join(f.read_bytes() for f in sorted((checkout/'app').glob('*.py')))).hexdigest()
    write_json(folder/'entrada.json',report)
    print(f"{report['pages']} páginas, {len(annotations)} objetivos. SHA-256 {sha}",flush=True)
    if options.prepare_only:
        return
    store = Store(DATA)
    settings = dict(mode='quality',backend=options.backend,source='auto',target='es',direction='rtl',native_scan=True)
    identifier,_ = store.add(source,refs,settings)
    report['options'] = store.project(identifier)['options']
    report['paused'] = run_worker(store,identifier,pause_after_first=True)
    first = store.page(identifier,1)
    if store.projects()[0]['completed'] != 1 or first['phase'] not in ('done','review'):
        raise RuntimeError('No se pudo confirmar la pausa después de la primera página.')
    first_hash = content_digest(first['translated_image'])
    report['first_image_sha256'] = first_hash
    write_json(folder/'pausa.json',report)
    # Reopen the database as a new session would. The worker is a new process.
    store = Store(DATA)
    report['resumed'] = run_worker(store,identifier)
    report['first_image_preserved'] = content_digest(store.page(identifier,1)['translated_image']) == first_hash
    report['results'] = []
    for number,ref in enumerate(refs,1):
        with load_page(source,ref,native_scan=True) as original:
            report['results'].append(summarize_page(store.page(identifier,number),annotations,original,folder))
    report['summary'] = totals(report['results'])
    export_start = perf_counter()
    export_results(store,identifier,folder,len(refs))
    exports = {}
    for kind in ('pdf','cbz'):
        target = folder/f'exportado.{kind}'
        exports[kind] = dict(sha256=content_digest(target),pages=len(inspect_source(target)),bytes=target.stat().st_size)
    with ZipFile(folder/'exportado.cbz') as archive:
        exports['cbz']['exact_pages'] = all(hashlib.sha256(archive.read(f'{i:05d}.png')).hexdigest()
            == content_digest(store.page(identifier,i)['translated_image']) for i in range(1,len(refs)+1))
    report.update(exports=exports,export_seconds=round(perf_counter()-export_start,3),
                  total_seconds=round(perf_counter()-start,3),input_identical=content_digest(source)==sha)
    write_json(folder/'informe.json',report)
    if not (report['first_image_preserved'] and report['input_identical'] and exports['cbz']['exact_pages']):
        raise RuntimeError('Falló el control de integridad del original, la reanudación o la exportación.')
    if options.against:
        compare(folder,options.against,report)
    print(json.dumps(report['summary'],indent=2,ensure_ascii=False),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--checkout',type=Path,default=ROOT)
    parser.add_argument('--prepare-only',action='store_true')
    parser.add_argument('--backend',choices=('cpu','vulkan','auto'),default='auto')
    parser.add_argument('--against',type=Path)
    options = parser.parse_args()
    folder = options.directory.resolve()
    base = (ROOT/'.data').resolve()
    if folder == base or not folder.is_relative_to(base) or folder.exists():
        parser.error('El destino debe ser una carpeta nueva dentro de .data de la rama de desarrollo.')
    checkout = options.checkout.resolve()
    if not (checkout/'app/worker.py').is_file():
        parser.error('No se encontró el motor indicado.')
    if options.against:
        options.against = options.against.resolve()
        if not (options.against/'informe.json').is_file():
            parser.error('No existe el informe de referencia.')
    folder.mkdir(parents=True)
    # Import the suite from this checkout and only the app package from the requested root.
    # The child started with python -c resolves app through that same working directory.
    os.environ.update(MIKA_DATA_DIR=str(folder/'library'),PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(checkout))
    sys.dont_write_bytecode = True
    sys.path.insert(0,str(checkout))
    import app
    sys.path.pop(0)
    if Path(app.__file__).resolve().parent.parent != checkout:
        raise RuntimeError('El motor importado no coincide con el de la prueba.')
    os.chdir(checkout)
    run(options,folder,checkout)


if __name__ == '__main__':
    main()
