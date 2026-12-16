"""Repeatable scene and editor check on supplied drafts and counterexamples, without opening a library."""
import argparse
import json
from pathlib import Path
from time import monotonic

from app.resources import lower_priority
from app.scene_checks import explicit_reading, translate_reading
from app.translation import Translator, DEFAULT_JAPANESE_MODEL
from app.scene_director import apply_scene, plan_scene, digest
from app.scene_model import SceneModel, choose_size
from app.semantic_editor import review_batch, conversation_vote, line_payload, grounded, safe_candidate
from app.language_checks import term_present
from app.worker import review_flags
from tests.quality_narrative import Meter

DIALOGUES = {
    'estación': [
        ('渚（なぎさ）はどこ？', '¿Dónde está Nagisa?'),
        ('駅で待ってるよ。', 'Te espero en la estación.'),
        ('えっ？', '¿Eh?'),
        ('じゃ、迎えに行こう。', 'Entonces, vamos a recogerte.')],
    'biblioteca': [
        ('蓮（れん）は今どこ？', '¿Dónde está Ren ahora?'),
        ('図書館で本を読んでるよ。', 'Estás leyendo un libro en la biblioteca.'),
        ('じゃ、会いに行こう。', 'Entonces, vamos a verte.')],
    'interlocutor': [
        ('美香（みか）はどこ？', '¿Dónde está Mika?'),
        ('公園で君を待ってる。', 'Te espera en el parque.')],
    'lugar': [
        ('駅（えき）はどこ？', '¿Dónde está la estación?'),
        ('そこまで案内するよ。', 'Te acompaño hasta allí.')]
}


def measure(output, size='auto'):
    output.mkdir(parents=True, exist_ok=False)
    meter = Meter()
    rows = {name: [dict(id=f'r{j}', original=src, language='ja', kind='dialogue', translation=es)
                  for j, (src, es) in enumerate(data, 1)] for name, data in DIALOGUES.items()}
    def save(name, result):
        (output / (name + '.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')

    start = monotonic()
    with SceneModel({}, '2B', checkpoint=meter.check) as director:
        for i, group in enumerate(rows.values(), 1):
            apply_scene(plan_scene(director, i, group), group)
    save('director', dict(rows=rows, calls=director.calls, seconds=round(monotonic()-start, 2)))
    options = [(row, reading) for group in rows.values() for row in group if (reading := explicit_reading(row, group))]
    if options:
        with Translator({'backend':'auto','model_path':str(DEFAULT_JAPANESE_MODEL),'translation_format':'pfml3',
                         'threads':3,'context_tokens':2048,'gpu_layers':18,'memory_floor_mib':4300,
                         'vram_floor_mib':896}) as translator:
            for row, reading in options:
                meter.check()
                translate_reading(translator, row, reading, {})
        save('proposals',[row.get('reference_option') for row,_ in options])
    meter.check()
    selected = choose_size({'editorial_model':size}, meter.samples[-1]['ram_free'])
    if not selected:
        raise RuntimeError('Sin margen para el editor seleccionado.')
    print('Editor', selected, flush=True)
    with SceneModel({}, selected, checkpoint=meter.check) as editor:
        for name, group in rows.items():
            decisions = review_batch(editor, group, {}, review_flags)
            save(name, decisions)
            print(name, [(r['translation'], r['verified']) for r in decisions.values()], flush=True)
    save('metrics', dict(editor=selected, calls=editor.calls, seconds=round(monotonic()-start, 2), **meter.result()))


def replay_comparison(source, output, size, *, reverse=False):
    """Audit order sensitivity of just the vote with saved alternatives, without reloading other engines."""
    def read(name):
        return json.loads((source/(name+'.json')).read_text(encoding='utf8'))

    output.mkdir(parents=True,exist_ok=False)
    meter = Meter()
    selected = choose_size({'editorial_model':size},meter.samples[-1]['ram_free'])
    if not selected:
        raise RuntimeError('Sin margen para el editor seleccionado.')
    start = monotonic()
    rows = read('director')['rows']
    with SceneModel({},selected,checkpoint=meter.check) as model:
        for name,group in rows.items():
            reports = read(name)
            comparisons,labels = {},{}
            data = {str(i):line_payload(row,{}) for i,row in enumerate(group,1)}
            for i,row in enumerate(group,1):
                report = reports[row['id']]
                chain = report.get('reference_check') or {}
                if not chain.get('expanded'):
                    continue
                assert (row['original'],row['translation']) == DIALOGUES[name][i-1]
                assert report['evidence']==row['original'] and safe_candidate(row,chain['spanish'],{},review_flags)
                assert explicit_reading(row,group)['expanded']==chain['expanded']
                assert term_present(chain['name'],chain['spanish'])
                first = int(digest([chain['topic_quote'],chain['name']])[:4],16)%2==0
                label = 'A' if first != reverse else 'B'
                labels[str(i)] = label
                comparisons[str(i)] = {label:chain['spanish'], ('A' if label=='B' else 'B'):row['translation'],
                                       'source':row['original']}
            if not comparisons:
                continue
            result = conversation_vote(model,data,comparisons,[])
            changed = {i:comparisons[i][target] for i,target in labels.items()
                       if result[i]['better']==target and grounded(result[i]['quote'],data[i]['source'])}
            report = dict(source=name,model=model.model_path.name,options=comparisons,decision=result,
                          accepted=changed,call=model.calls[-1])
            (output/f'{name}-{selected}.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
            print(name, result, changed, flush=True)
    metrics = dict(seconds=round(monotonic()-start,2), reversed=reverse, **meter.result())
    (output/'metrics.json').write_text(json.dumps(metrics,indent=2),encoding='utf8')
    print(metrics)


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('directory', type=Path)
    cli.add_argument('--editor', choices=['auto','2B','4B'], default='auto')
    cli.add_argument('--replay', type=Path, help='Use the saved scene and alternatives to check just the A/B comparison.')
    cli.add_argument('--reverse', action='store_true', help='Reverse the order in a replay.')
    args = cli.parse_args()
    lower_priority()
    if args.replay:
        replay_comparison(args.replay,args.directory,args.editor,reverse=args.reverse)
    elif args.reverse:
        cli.error('--reverse requiere --replay')
    else:
        measure(args.directory, args.editor)
