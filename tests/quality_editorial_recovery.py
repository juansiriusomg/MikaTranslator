"""Stress the production compositor and supervisor on a finished, read-only station benchmark."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
from time import monotonic

from PIL import Image, ImageChops
import psutil

from app import imaging
from app.resources import lower_priority
from app.visual_supervisor import supervise_page
from tests.quality_editorial_workflow import write_json
from tests.quality_workflow import content_digest


def replay(folder, dest, cycles):
    lower_priority()
    report = json.loads((folder/'informe.json').read_text(encoding='utf8'))
    pdf = folder/'La ultima salida.pdf'
    if cycles < 1 or report['input_sha256'] != content_digest(pdf) or report['pages'] != 3:
        raise ValueError('Se necesita el informe de las tres páginas de La última salida.')
    db = (folder/'library/studio.db').resolve()
    con = sqlite3.connect(db.as_uri()+'?mode=ro', uri=True)
    try:
        rows = dict(con.execute("SELECT number, regions FROM pages WHERE phase IN ('review','done')"))
    finally:
        con.close()
    if len(rows) != 3:
        raise ValueError('Se necesita una ejecución ya terminada.')
    dest.mkdir(parents=True, exist_ok=False)
    process = psutil.Process()
    results = []
    start = monotonic()
    for cycle in range(cycles):
        for n in range(1,4):
            if psutil.virtual_memory().available < 2700*1024**2:
                raise RuntimeError('Poco margen de RAM libre.')
            regions = json.loads(rows[n])
            layers = [r | {'skip':True,'composition_exclusion':'editorial_preserve'}
                      if r.get('editorial_preserve') else r for r in regions]
            trace = {'_capture_layers':True}
            # Match the embedded PDF scan. The authoring PNG precedes PDF compression.
            with imaging.load_page(pdf,str(n-1),native_scan=True) as original, Image.open(folder/f'traducida-{n}.png') as reference:
                output, warnings = imaging.render_page(original,layers,target_language='es',trace=trace,
                                                      automatic_repair=True)
                clean = output.copy()
                reproducible = not ImageChops.difference(clean,reference).getbbox()
                if n == 1:
                    box = trace['render'][0]['text_box']
                    l,t,r,b = box
                    # Remove the rightmost third of the actual lettering. Leave layer metadata untouched.
                    output.paste('white',((l+2*r)//3,t,r,b))
                elif n == 2:
                    output.paste('magenta',(1,1,13,13))
                changed = bool(ImageChops.difference(clean,output).getbbox())
                if not cycle:
                    output.save(dest/f'antes-{n}.png')
                _,_,pending = supervise_page(original,output,layers,warnings,trace,options={'post_ocr_budget':0})
                proof = trace['supervision']
                delta = ImageChops.difference(clean,output).getbbox()
                if not cycle:
                    output.save(dest/f'despues-{n}.png')
                signals = [f['code'] for f in proof['initial']]
                valid = (changed == (n != 3) and not pending and not delta and reproducible
                         and (n != 1 or 'truncated' in signals)
                         and (n != 2 or proof['restored_pixels'] == 144))
                results.append(dict(cycle=cycle+1,page=n,reference_identical=reproducible,
                                    changed=changed,signals=signals,attempts=proof['attempts'],
                                    restored_pixels=proof['restored_pixels'],difference=delta,
                                    pending=[f['code'] for f in pending],valid=valid,
                                    rss_mib=round(process.memory_info().rss / 1024**2,1)))
                output.close()
                clean.close()
        if not cycle or (cycle+1)%4 == 0:
            print(f'{len(results)} páginas · {sum(r["valid"] for r in results)} idénticas y comprobadas',flush=True)
        if not all(r['valid'] for r in results[-3:]):
            break
    summary = dict(seconds=round(monotonic()-start,2),passes=len(results),verified=sum(r['valid'] for r in results),
                   rss_peak_mib=max(r['rss_mib'] for r in results),rss_last_mib=results[-1]['rss_mib'],
                   input_identical=content_digest(pdf)==report['input_sha256'],results=results)
    write_json(dest/'recovery.json',summary)
    if summary['verified'] != 3*cycles or not summary['input_identical']:
        raise AssertionError('Fallo al cotejar la recuperación con los píxeles publicados.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--cycles',type=int,default=1)
    args = parser.parse_args()
    replay(args.source,args.output,args.cycles)
