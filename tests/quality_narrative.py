"""Matched, resumable A/B/C/D/E benchmark. Only test fixtures, no production library reads."""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
from time import monotonic

from app.narrative import contextual_translation
from app.scene_checks import explicit_reading, translate_reading
from app.scene_director import apply_scene, can_join, digest, plan_scene, split_translation
from app.scene_model import SceneModel
from app.semantic_editor import review_batch, safe_candidate
from app.translation import Translator, DEFAULT_JAPANESE_MODEL, TranslationResourceError
from app.resources import Monitor, lower_priority
from app.worker import review_flags
from tests.quality_scene_model import SAMPLES

# Standalone indicators are evaluated on Spanish text, never by another language model.
SCENES = [
    ('encargo', [
        ('これが倉庫の鍵だ。', 'llave', 'contraseña'),
        ('美咲に渡してくれ。', r'misaki', 'misaque'),
        ('彼女に？', r'\bella\b', r'\bél\b'),
        ('うん、なくさないでね。', 'no.*(pierd|perd|extrav)', 'olvida.*todo')]),
    ('interrupción', [
        ('明日は…', 'mañana', 'ayer'),
        ('…絶対にあの箱を開けないで。', r'(no|nunca|jamás).*abr.*caja', 'abre la caja'),
        ('どうして？', 'por qué|cómo|qué pasa', 'gracias'),
        ('まだ届いてないから。', 'no.*(lleg|recib)', 'ya llegó')]),
    ('conflicto', [
        ('もう二時間も待ったぞ。', 'dos horas|2 horas', 'minutos'),
        ('さすが、時間に正確だね。', 'puntual|a tiempo|hora', 'sincer'),
        ('ごめん、電車が遅れた。', r'tren', 'avión'),
        ('言い訳はもういい。', r'excusa|justific|pretexto', 'interrupción'),
        ('出て行け！', 'vete|lárga|fuera|sal |sal!|vete|váyase|márchate|retírate', 'interrupción')]),
    ('nombres', [
        ('渚（なぎさ）はどこ？', 'nagisa', 'playa|orilla'),
        ('駅で待ってるよ。', 'estación', 'escuela'),
        ('えっ？', 'eh|qué|cómo|ah|en serio', 'hogar|coche'),
        ('じゃ、迎えに行こう。', 'vamos|vayamos|iré|bus(c|qu)|recog|recoj', 'ayer')])
]


class Meter:
    def __init__(self):
        self.monitor = Monitor()
        self.samples = []
        self.check()

    def check(self):
        stats = self.monitor.sample()
        self.samples.append(stats)
        if (stats['ram_free'] < 2150 or (stats['gpu_temperature'] or 0) >= 85
                or (stats['vram_free'] is not None and stats['vram_free'] < 450)):
            raise TranslationResourceError('Presión durante el banco')

    def result(self):
        self.check()
        return {'rss_peak_mib':max(x['ram_app'] for x in self.samples),
                'min_ram':min(x['ram_free'] for x in self.samples),
                'min_vram':min((x['vram_free'] for x in self.samples if x['vram_free'] is not None), default=None)}


def measure(path, director='2B', editor='4B', *, director_only=False, editorial_only=False):
    path.mkdir(parents=True, exist_ok=True)
    ordered = [[dict(id=f'r{i+1}', original=t, language='ja', kind='dialogue') for i,(t,*_) in enumerate(lines)]
               for _,lines in SCENES]
    def run(stage, size, routine):
        file = path/f'{stage}.json'
        module = Path(__file__).resolve()
        files = [module, *(module.parents[1]/'app'/name for name in
                  ('semantic_editor.py','scene_director.py','translation.py','scene_model.py','narrative.py',
                   'language_checks.py','japanese.py','worker.py','scene_checks.py'))]
        fingerprint = digest([SCENES, SAMPLES, director, editor, [f.read_text(encoding='utf8') for f in files]])
        if file.exists():
            previous = json.loads(file.read_text(encoding='utf8'))
            assert previous['inputs'] == fingerprint
            return previous['data']
        meter = Meter()
        start = monotonic()
        engine = SceneModel({}, size, checkpoint=meter.check) if size else Translator(
            {'backend':'auto','model_path':str(DEFAULT_JAPANESE_MODEL),'translation_format':'pfml3',
             'threads':3,'context_tokens':2048,'gpu_layers':18,'memory_floor_mib':4300,'vram_floor_mib':896})
        print('inicio',stage,flush=True)
        with engine:
            meter.check()
            data = routine(engine, meter)
            meter.check()
            result = {'inputs':fingerprint,'stage':stage,'data':data,'model':engine.model_path.name,
                      'backend':engine.backend, 'calls':getattr(engine,'calls',[])}
        result.update(meter.result(), seconds=round(monotonic()-start,2))
        with file.open('x',encoding='utf8') as stream:
            json.dump(result,stream,ensure_ascii=False,indent=2)
        print(stage,result['seconds'],result['rss_peak_mib'],flush=True)
        return data

    def translate(engine, meter, mode, plans=None):
        outputs = deepcopy(ordered)
        for page, group in enumerate(outputs,1):
            if plans:
                apply_scene(plans[page-1], group)
            for index, row in enumerate(group):
                if row.get('translation'):
                    continue
                meter.check()
                nearby = [r['original'] + (' → '+contextual_translation(r) if contextual_translation(r) else '')
                          for r in group[max(0,index-4):index+5] if r is not row] if mode != 'A' else []
                if plans:
                    nearby = [r['original'] for r in group[max(0,index-4):index+5] if r is not row]
                context = row.get('scene_hints',[]) + nearby
                if plans and index+1 < len(group) and can_join(row, group[index+1]):
                    following = group[index+1]
                    source = row['original'].rstrip('…') + following['original'].lstrip('…')
                    target = engine.translate(source,'ja','es',context,{})
                    split = split_translation(target,row,following)
                    if (split and not engine.last_warnings
                            and safe_candidate({'original':source}, target, {}, review_flags)):
                        for item,translated in zip([row,following],split):
                            item.update(translation=translated,continuity={'source':source,'translation':target,
                                        'protected':engine.last_name_evidence or []})
                        continue
                row['translation'] = engine.translate(row['original'],'ja','es',context,{})
                row['name_evidence'] = engine.last_name_evidence
                if plans and (reading := explicit_reading(row, group)):
                    meter.check()
                    translate_reading(engine, row, reading, {})
        return outputs

    def revise(engine, meter, groups):
        output = deepcopy(groups)
        for group in output:
            reports = review_batch(engine, group, {}, review_flags)
            for row in group:
                result = reports[row['id']]
                row.update(semantic_review=result,translation=result['translation'])
            meter.check()
        return output

    def inject(engine, meter):
        controls = [dict(id=f'r{i}',original=src,translation=draft) for i,(_,_,src,draft,_) in enumerate(SAMPLES)]
        result = review_batch(engine, controls, {}, review_flags, context=[row[0] for row in SAMPLES])
        return list(result.values())

    results = {}
    if director_only:
        run('director',director,lambda e,m:[plan_scene(e, n, group) for n,group in enumerate(ordered,1)])
        return
    if not editorial_only:
        results['A'] = run('A',None,lambda e,m:translate(e,m,'A'))
        results['B'] = run('B',None,lambda e,m:translate(e,m,'B'))
    plans = run('director',director,lambda e,m:[plan_scene(e, n, group) for n,group in enumerate(ordered,1)])
    results['C'] = run('C',None,lambda e,m:translate(e,m,'C',plans))
    if not editorial_only:
        results['D'] = run('D',editor,lambda e,m:revise(e,m,results['B']))
    results['E'] = run('E',editor,lambda e,m:revise(e,m,results['C']))
    controls = run('controles',editor,inject) if not editorial_only else None
    scores = {}
    for label,pages in results.items():
        tests = []
        for rows, (name, items) in zip(pages,SCENES,strict=True):
            for region, (_,needed,forbidden) in zip(rows,items,strict=True):
                quote = region['translation']
                passed = bool(re.search(needed,quote,re.I) and not re.search(forbidden,quote,re.I))
                tests.append({'scene':name,'id':region['id'],'pass':passed,'text':quote})
        scores[label] = {'count':sum(t['pass'] for t in tests),'total':len(tests),'tests':tests}
    if controls is not None:
        scores['bilingual'] = [row['translation'] for row in controls]
    (path/'summary.json').write_text(json.dumps(scores,ensure_ascii=False,indent=2),encoding='utf8')
    print({k:v['count'] for k,v in scores.items() if k!='bilingual'})
    score_discourse(path,results.keys())


def score_discourse(path,stages='ABCDE'):
    """Separate checks for dependencies between turns. Never pass these rules to inference."""
    def test(name, text, expected, rejected='(?!)'):
        return {'criterion':name,'text':text,'pass':bool(re.search(expected,text,re.I)
                                                        and not re.search(rejected,text,re.I))}

    scores = {}
    for stage in stages:
        rows = json.loads((path / f'{stage}.json').read_text(encoding='utf8'))['data']
        key, interruption, dispute, arrival = [[row['translation'] for row in group] for group in rows]
        checks = [
            test('Objeto femenino y destinataria explícita',key[1],
                 r'(?:sela|la llave|dale la|le la|a Misaki la).*|la.*(?:pases|des|entregues).*Misaki',
                 r'(?i)dale[l]|dallo|dalo|selo\b'),
            test('Concordancia con la llave',key[3],r'\bla\b.*(?:pierd|perd|extrav)|(?:perder|extraviar)la\b'),
            test('Prohibición entre dos globos',' '.join(interruption[:2]),r'mañana.*(?:no|nunca|jamás).*abr(?:as|an|a)\b.*caja'),
            test('Respuesta a la pregunta causal',interruption[3],r'(?:porque|es que|aún|todavía).*no.*(?:lleg|recib)'),
            test('Puntualidad irónica tras la espera',dispute[1],r'puntual|a tiempo|a la hora',r'preciso con el tiempo'),
            test('Expulsión, no etiqueta',dispute[-1],r'qui[tí]|quít|vete|lárga|fuera|sal\b|váyase|márchate|retírate'),
            test('Nombre según lectura escrita',arrival[0],r'nagisa',r'playa|orilla'),
            test('La persona ausente espera',arrival[1],r'(?:espera\b|esperando|está\b).*estación|estación.*espera\b',
                 r'\bespero\b|\bte\b'),
            test('Se propone ir por esa persona',arrival[-1],r'nagisa|(?:busca|recoge|recibi)r(?:lo|la)|por (?:él|ella)',
                 r'(?:buscar|recoger|recibir)te'),
        ]
        scores[stage] = {'matches':sum(t['pass'] for t in checks),'count':len(checks),'checks':checks}
    (path/'sentido.json').write_text(json.dumps(scores,ensure_ascii=False,indent=2),encoding='utf8')
    print('Indicadores discursivos', {label:r['matches'] for label,r in scores.items()})


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('directory',type=Path)
    cli.add_argument('--editor',choices=['2B','4B'],default='4B')
    cli.add_argument('--director',choices=['2B','4B'],default='2B')
    cli.add_argument('--score-only',action='store_true')
    cli.add_argument('--director-only',action='store_true')
    cli.add_argument('--editorial-only',action='store_true',help='Repeat just director, C and E.')
    args = cli.parse_args()
    lower_priority()
    if args.score_only:
        score_discourse(args.directory,'CE' if args.editorial_only else 'ABCDE')
    else:
        measure(args.directory,args.director,args.editor,director_only=args.director_only,editorial_only=args.editorial_only)
