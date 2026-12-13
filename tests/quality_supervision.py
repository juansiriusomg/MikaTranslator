"""Blind, pixel-injected visual supervisor benchmark. No network or model downloads."""
from __future__ import annotations

from argparse import ArgumentParser
import json
from pathlib import Path
from time import monotonic

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

from app import imaging
from app.visual_supervisor import record_layer, supervise_page


CASES = {
    'untranslated': 'restore_translation', 'wrong_dialogue': 'check_translation',
    'truncated': 'recompose', 'small_text': 'increase_size', 'collision': 'relocate',
    'residual_name': 'resolve_identity', 'missing_symbol': 'protect_symbol',
    'bad_repair': 'adjust_mask', 'overflow': 'fit_interior', 'illegible': 'change_contrast',
    'outside': 'restore_original', 'wrong_category': 'check_category',
    'source_ink': 'adjust_mask', 'imbalance': 'recenter', 'font': 'change_font',
}
CONTROLS = ('white', 'dark', 'preserved', 'empty', 'dots')
FONT = Path(__file__).resolve().parents[1]/'assets/fonts/ComicNeue-Bold.ttf'


def _write(image, center, text, size, color):
    mask = Image.new('L', image.size, 0)
    ImageDraw.Draw(mask).text(center, text, fill=255, font=ImageFont.truetype(str(FONT),size), anchor='mm')
    image.paste(color, (0,0,*image.size), mask)
    return mask


def _polygon(box):
    x,y,u,v = box
    return [[x,y],[u-1,y],[u-1,v-1],[x,v-1]]


def fixture(name):
    """The source, cleaned background and final text masks are built independently."""
    paper, ink = ('black', 'white') if name == 'dark' else ('white', 'black')
    background = Image.new('RGB', (840, 440), '#c0d5da')
    draw = ImageDraw.Draw(background)
    draw.line((45,55,780,55), fill='navy', width=4)
    for x in (215, 625):
        draw.ellipse((x-183,110,x+183,317), fill=paper, outline='black', width=4)
    symbol = [310,236,335,261]
    if name == 'missing_symbol':
        draw.polygon([(312,240),(317,238),(322,242),(326,238),(332,241),(332,248),(322,258),(312,248)],
                     fill='#bf1045')
    source = background.copy()
    rows = []
    for idx, x in enumerate((215,625)):
        if idx == 0 and name in ('empty', 'dots'):
            if name == 'dots':
                d = ImageDraw.Draw(source)
                for dx in (-14,0,14):
                    d.ellipse((x+dx-3,209,x+dx+3,215),fill=ink)
            continue
        original = 'Open the gate!' if idx == 0 else 'Wait for me!'
        translated = '¡Abre la puerta!' if idx == 0 else '¡Espérame!'
        if idx == 0:
            if name == 'wrong_dialogue':
                original = 'Do not enter.'
                translated = 'Entra ahora.'
            if name == 'residual_name':
                translated = 'Busca a 光.'
        raw = _write(source,(x,211),original,30,ink)
        box = list(imaging._expanded(raw.getbbox(), 6, 6, source.size))
        region = {'id':f'r{idx}', 'kind':'dialogue', 'language':'en', 'original':original,
                  'translation': translated, 'confidence':.99, 'vertical':False, 'background':'uniform_light',
                  'glyph_boxes':[box], 'polygons':[_polygon(box)], 'box':box,
                  'editorial':{'priority':'required','category':'dialogue'}}
        if not idx and name == 'preserved':
            region.update(skip=True, editorial_preserve=True)
        if not idx and name == 'wrong_category':
            region.update(kind='sfx', semantic_review={'region_id':'r0', 'verified':True,
                          'translation':translated, 'evidence':'Open the gate'})
        if not idx and name == 'residual_name':
            region.update(language='ja')
        rows.append((region,raw))
    output = background.copy()
    if name in ('empty', 'dots'):
        output.paste(source.crop((0,0,420,440)), (0,0))
    trace = {'_capture_layers':True, 'render':[], 'composition':[]}
    for region,raw in rows:
        key = region['id']
        first = key == 'r0'
        if first and name in ('untranslated', 'preserved', 'font'):
            output.paste(source.crop((0,0,420,440)), (0,0))
            reason = {'untranslated':'mask_missing','preserved':'excluded','font':'missing_font'}[name]
            trace['composition'].append({'region_id':key,'reason':reason,
                                         'status':'not_composed','attempts':[]})
            continue
        size = 8 if first and name == 'small_text' else 31
        center = (215,211) if first else (625,211)
        if first and name == 'collision':
            center = (609,211)
        if first and name == 'overflow':
            center = (215,114)
        if first and name == 'imbalance':
            center = (215,145)
        if first and name == 'source_ink':
            center = (215,253)
            output.paste(source.crop((0,0,420,440)),(0,0))
        color = '#f7f7f7' if first and name == 'illegible' else ink
        mask_box = list(raw.getbbox())
        support = raw.crop(mask_box)
        if first and name == 'bad_repair':
            support = Image.new('L',support.size,255)
            ImageDraw.Draw(output).rectangle((mask_box[0],mask_box[1],mask_box[2]-1,mask_box[3]-1),fill='#e445d1')
        record_layer(trace, key, mask_box, support, 'repair')
        mask = _write(output, center, region['translation'], size, color)
        text_box = list(mask.getbbox())
        record_layer(trace, key, text_box, mask.crop(text_box),'text')
        if first and name == 'truncated':
            left, top, right, bottom = text_box
            output.paste(paper, ((left+right)//2,top,right,bottom))
        if first and name == 'missing_symbol':
            output.paste('white',symbol)
        trace['render'].append({'region_id':key,'mask_box':mask_box,'text_box':text_box,'font_px':size,
                                'minimum_font_px':14, 'symbol_boxes':[symbol] if first and name=='missing_symbol' else [],
                                'lines':1,'rendered_text':region['translation']})
        trace['composition'].append({'region_id':key,'status':'composed','reason':'published','attempts':[]})
    if name == 'outside':
        output.paste('red',(700,54,745,57))
    return source, output, [r for r,_ in rows], trace


def verify_pixels(name, source, image):
    """Measure against the known artwork, independent of all renderer masks and verdicts."""
    original, final = np.asarray(source), np.asarray(image)
    y, x = np.ogrid[:source.height, :source.width]
    left, right = [((x-center)/177)**2 + ((y-213.5)/98)**2 < 1 for center in (215,625)]
    exterior = int(np.count_nonzero(np.any(original != final, axis=-1) & ~(left | right)))
    dark = np.max(final, axis=-1) < 96
    old_ink = left & (np.max(original, axis=-1) < 64)
    residual = float(np.count_nonzero(old_ink & dark) / max(1,old_ink.sum()))
    ink_a, ink_b = int((dark & left).sum()), int((dark & right).sum())
    colors = int(np.count_nonzero((np.ptp(final, axis=-1) > 18) & left))
    checks = {'exterior_changed':exterior, 'left_ink':ink_a, 'right_ink':ink_b,
              'original_ink_overlap':round(residual,4), 'color_in_left':colors}
    if name == 'missing_symbol':
        valid = np.array_equal(original[236:261,310:335],final[236:261,310:335])
    elif name == 'outside':
        valid = True
    else:
        # Both halves must contain readable ink, with no stain, large source fragment
        # or paint outside the two known ellipse interiors.
        valid = (residual < .50 and colors == 0 and ink_a >= 950 and ink_b >= 700
                 and min((left & dark)[:,:215].sum(),(left & dark)[:,215:].sum()) >= 350)
    return checks, bool(exterior == 0 and valid)


def case(name, artifacts=None):
    source, output, regions, trace = fixture(name)
    before = output.copy()
    protected = source.tobytes()
    start = monotonic()
    _, warnings, findings = supervise_page(source,output,regions,[],trace,options={'post_ocr_budget':0})
    elapsed = round(monotonic()-start, 4)
    assert source.tobytes() == protected
    checks = trace['supervision']
    detected = {f['code'] for f in checks['initial']}
    pending = {f['code'] for f in findings}
    methods = [a['method'] for a in checks['attempts'] if a['result']=='accepted']
    changed = ImageChops.difference(output,before).getbbox()
    measurements, valid = verify_pixels(name, source, output)
    untouched = not ImageChops.difference(output.crop((430,0,840,440)),before.crop((430,0,840,440))).getbbox()
    if name not in ('collision','outside'):
        assert untouched, f'Neighbor changed in {name}'
    if name in CONTROLS:
        assert not changed, f'Control changed in {name}'
    if artifacts:
        board = Image.new('RGB',(source.width,3*source.height),'white')
        for i, page in enumerate((source,before,output)):
            board.paste(page,(0,i*source.height))
        board.save(artifacts / (name+'.png'))
    selected = any(f.get('action') == CASES.get(name) for f in checks['initial'] if f['code']==name)
    result = {'case':name, 'signals':sorted(detected), 'classified':name in detected, 'recovery_selected': selected,
              'pending':sorted(pending), 'methods':methods,
              'changed':list(changed) if changed else None, 'seconds':elapsed,
              'pixels':measurements,
              'improved':bool(name in detected and not pending and changed and methods and valid),
              'attempts':checks['attempts'], 'warnings':warnings}
    for page in source,before,output:
        page.close()
    return result


def local_ocr_check():
    """Exercise the installed CPU recognizer on synthetic clear and negative balloons."""
    from app.balloon_inventory import inventory, include_omissions
    from app.coverage_recovery import recover_missing_regions
    from app.visual_supervisor import _post_ocr

    measurements = []
    for name in ('white', 'dark'):
        source, output, regions, trace = fixture(name)
        with source, output:
            expected = regions[0]
            known = regions[1:]
            findings = include_omissions([], inventory(source, known))
            recovered, attempts = recover_missing_regions(source, known, findings, reading_order='ltr',
                                                          source_language='en', budget=1)
            post, issue = _post_ocr(output,trace['render'][0],expected,None)
            measurements.append({'case':name, 'recovered':len(recovered) == 1 and
                                  recovered[0]['original'] == expected['original'],
                                  'attempts':attempts, 'post_ocr':post,
                                  'confirmed':not issue and post.get('status') == 'match'})
    return measurements


def benchmark(artifacts=None, *, ocr=False):
    start = monotonic()
    if artifacts:
        artifacts.mkdir(parents=True, exist_ok=False)
    failures = [case(name, artifacts) for name in CASES]
    controls = [case(name, artifacts) for name in CONTROLS]
    result = {'injected':len(failures), 'classified':sum(r['classified'] for r in failures),
              'missed':[r['case'] for r in failures if not r['classified']],
              'correct_action':sum(r['recovery_selected'] for r in failures),
              'improved':sum(r['improved'] for r in failures), 'controls':len(controls),
              'false_positives':[r['case'] for r in controls if r['signals'] or r['pending']],
              'seconds':round(monotonic()-start,3), 'results':failures+controls}
    if ocr:
        result['local_cpu_ocr'] = local_ocr_check()
        result['seconds_including_ocr'] = round(monotonic()-start,3)
    if artifacts:
        (artifacts/'metrics.json').write_text(json.dumps(result, ensure_ascii=False,indent=2), encoding='utf8')
    return result


if __name__ == '__main__':
    parser = ArgumentParser()
    parser.add_argument('--artifacts', type=Path)
    parser.add_argument('--ocr', action='store_true', help='Verifica el OCR local en CPU con dos polaridades.')
    params = parser.parse_args()
    report = benchmark(params.artifacts, ocr=params.ocr)
    print(json.dumps({k:v for k,v in report.items() if k!='results'},ensure_ascii=False))
    for row in report['results']:
        print(row['case'], row['signals'], '=>', row['pending'], row['attempts'])
