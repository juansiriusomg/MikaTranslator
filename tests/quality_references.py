"""Repeatable scene and editor check on supplied drafts and counterexamples, without opening a library."""
import argparse
import json
from pathlib import Path
from time import monotonic

from app.resources import lower_priority
from app.scene_checks import explicit_reading, translate_reading
from app.translation import Translator, DEFAULT_JAPANESE_MODEL
from app.scene_director import apply_scene, plan_scene
from app.scene_model import SceneModel, choose_size
from app.semantic_editor import review_batch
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


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('directory', type=Path)
    cli.add_argument('--editor', choices=['auto','2B','4B'], default='auto')
    args = cli.parse_args()
    lower_priority()
    measure(args.directory, args.editor)
