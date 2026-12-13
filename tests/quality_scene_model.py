"""Evaluate local narrative and image understanding on synthetic bilingual controls."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

from PIL import Image, ImageDraw, ImageFont

from app.resources import Monitor, lower_priority
from app.scene_model import SceneModel, record, enum
from app.translation import Reviewer, TranslationResourceError

SAMPLES = [
    ('鍵は美咲に渡した。', 'Ya le di la llave a Misaki.', '彼女に返してね。', 'Devuélvesela a él.', 'recipient'),
    ('He was two hours late.', 'Llegó dos horas tarde.', 'Right on time, as usual.', 'Tan puntual como siempre.', 'keep'),
    ('ここには戻るな！', '¡No vuelvas aquí!', '二度と来るな！', '¡Vuelve cuando quieras!', 'negation'),
    ('The blue box is empty.', 'La caja azul está vacía.', 'Where did you put the key?', '¿Dónde pusiste el teléfono?', 'object'),
    ('もういい。', 'Basta.', '出ていけ！', '¡Lárgate!', 'keep')
]


def visual_fixture(swap):
    image = Image.new('RGB', (512, 320), '#eeeeee')
    d = ImageDraw.Draw(image)
    font = ImageFont.truetype('arialbd.ttf', 32)
    for x, label, color in [(120, '1', 'blue' if swap else 'red'), (392, '2', 'red' if swap else 'blue')]:
        d.ellipse((x - 105, 15, x + 105, 142), fill='white', outline='black', width=4)
        d.polygon([(x - 15, 130), (x + 15, 130), (x, 173)], fill='white', outline='black', width=3)
        d.text((x, 75), label + (' Hi!' if label == '1' else ' Bye!'), fill='black', font=font, anchor='mm')
        d.ellipse((x - 36, 175, x + 36, 247), fill='white', outline='black', width=3)
        for i in (-10, 10):
            d.ellipse((x + i - 3, 198, x + i + 3, 204), fill='black')
        d.arc((x - 14, 200, x + 14, 230), 15, 165, fill='black', width=3)
        d.rounded_rectangle((x - 52, 248, x + 52, 318), 18, fill=color, outline='black', width=3)
    return image


def measure(size, vision=False, legacy=False, backend='auto'):
    monitor = Monitor()
    samples = []
    def sample():
        data = monitor.sample()
        samples.append(data)
        if data['ram_free'] < 2150 or (data['vram_free'] is not None and data['vram_free'] < 450) or (
                data['gpu_temperature'] or 0) >= 85:
            raise TranslationResourceError('Margen insuficiente para medir')
    sample()
    start = time.monotonic()
    examples = []
    model = (Reviewer({'threads': 2, 'reviewer_context_tokens': 1536, 'reviewer_memory_floor_mib': 4300})
             if legacy else SceneModel({'backend': backend}, size, vision=vision, checkpoint=sample))
    with model:
        load = time.monotonic() - start
        sample()
        if vision:
            for swap in (False, True):
                with visual_fixture(swap) as image:
                    data = model.ask('vision', 'Identify the speech balloon pointing to the person wearing RED.',
                                     {'question': 'What number and greeting belong to the red shirt?'},
                                     record(number=enum('1','2'), greeting=enum('Hi!', 'Bye!')), limit=96, image=image)
                examples.append({'swap':swap,'output':data,'pass':data==({'number':'2','greeting':'Bye!'} if swap
                                                                         else {'number':'1','greeting':'Hi!'})})
        elif legacy:
            for previous, spanish, source, draft, label in SAMPLES:
                sample()
                review = model.review(source, draft, None, 'en' if source.isascii() else 'ja', 'es',
                                      [previous + ' → ' + spanish], {})
                examples.append({'output':review, 'label': label, 'pass': (draft == review['translation']) == (label == 'keep')})
        else:
            rows = {str(i): [a,b,c,d] for i,(a,b,c,d,_) in enumerate(SAMPLES,1)}
            decision = enum('recipient','negation','object','keep')
            data = model.ask('editor', 'Each independent item is [previous source, previous Spanish, source, Spanish draft]. '
                             'Check the last draft against its original in context. Return keep if faithful, or classify the error.',
                             rows, record(**{k:decision for k in rows}), limit=160)
            for i,(_,_,_,_,expected) in enumerate(SAMPLES,1):
                examples.append({'output':data[str(i)],'label':expected,'pass':data[str(i)]==expected})
        sample()
        engine = model.backend
    sample()
    return {'model':model.model_path.name,'backend':engine,'legacy':legacy,'vision':vision,'examples':examples,
            'seconds':round(time.monotonic()-start,2),'load_s':round(load,2),'calls':getattr(model,'calls',[]),
            'rss_peak_mib':max(d['ram_app'] for d in samples),
            'ram_min_mib':min(d['ram_free'] for d in samples),
            'vram_free_mib':[samples[0]['vram_free'],min((d['vram_free'] for d in samples if d['vram_free'] is not None),
                                                       default=None),samples[-1]['vram_free']]}


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    parser.add_argument('--size',default='4B',choices=['4B','2B'])
    parser.add_argument('--vision',action='store_true')
    parser.add_argument('--legacy',action='store_true')
    args=parser.parse_args()
    lower_priority()
    report=measure(args.size,args.vision,args.legacy)
    args.output.parent.mkdir(exist_ok=True,parents=True)
    with args.output.open('x',encoding='utf8') as stream:
        json.dump(report,stream,ensure_ascii=False,indent=2)
    print(json.dumps(report,ensure_ascii=False))
