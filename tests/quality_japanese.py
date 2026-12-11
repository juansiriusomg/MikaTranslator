"""Compare native translators on fixed Japanese dialogues with human-accepted cues."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import time

import psutil


CAST = [
    {'id': 'kuroda', 'name': 'Kuroda Hikaru', 'aliases': ['黒田', '光'], 'forms': {'黒田': 'Kuroda', '光': 'Hikaru'},
     'readings': {'光': 'ひかる'}, 'gender': 'f', 'address': 'señorita'},
    {'id': 'ai', 'name': 'Ai', 'aliases': ['愛'], 'gender': '', 'address': ''},
    {'id': 'hana', 'name': 'Hana', 'aliases': ['花'], 'gender': '', 'address': ''},
    {'id': 'tsuki', 'name': 'Tsuki', 'aliases': ['月'], 'gender': '', 'address': ''},
]
CASES = (
    ('identidad_confesion', '今すぐ光に告白して来いよ', (), (r'\bHikaru\b', r'declar|sentimientos|conf(i[eé]s|es)'), ('la luz',)),
    ('literal_luz', '廊下の光が最近弱い。', (), (r'\bluz\b', r'pasillo|corredor'), ('Hikaru',)),
    ('identidad_ai', '愛は明日来る。', ('愛さんが帰った。',), (r'\bAi\b', r'mañana'), ('el amor',)),
    ('literal_amor', '愛はお金で買えない。', (), (r'\bamor\b', r'\bno\b'), (r'\bAi\b',)),
    ('identidad_hana', '花は駅で待っている。', ('花ちゃんの電車は遅れてる。',), (r'\bHana\b', r'estación|parada'), ('la flor',)),
    ('literal_flor', '花が庭で咲いた。', (), (r'flor', r'jardín'), ('Hana',)),
    ('identidad_tsuki', '月は学校へ行った。', ('月さんはもう出発したよ。',), (r'\bTsuki\b', r'escuela|colegio'), ('la luna',)),
    ('literal_luna', '月が空に昇った。', (), (r'\bluna\b', r'cielo|salió|subió'), ('Tsuki',)),
    ('lectura_escrita', '光（ひかる）はどう思う？', (), (r'\bHikaru\b', r'piensa|parece|opina'), ('la luz',)),
    ('tratamiento_neutro', '山田さんが来た。', (), (r'Yamada|山田', r'lleg|vin'), (r'señor(?:a|ita)?\b',)),
    ('quien_viene', '黒田さんに明日早く来てほしい。', (), (r'que la señorita Kuroda (?:veng|lleg|vinier|vinies)', r'mañana'), ('con la señorita',)),
    ('negacion', 'その箱は絶対に開けるな。', (), (r'\bno\b|jamás|nunca', r'abr', r'caja'), ()),
    ('referente', '大事にしてね。', ('鍵を渡すね。 → Te paso la llave.',),
     (r'(?:cuida|guarda|conserva).{0,10}la|(?:cuíd|guárd|consérv)[a-z]*la',), ('cuídate',)),
    ('registro', 'まさか、本気で言ってるの？', (), (r'en serio|de verdad',), ()),
)


def measure(args):
    if args.checkout:
        sys.path.insert(0, str(args.checkout.resolve()))
    from app.resources import Monitor, lower_priority
    from app.translation import Translator, TranslationError

    def mib(value):
        return round(value / 2**20)

    options = {'backend': args.backend, 'threads': 2, 'memory_floor_mib': args.ram_floor_mib, 'context_tokens': 1536,
               'gpu_layers': args.gpu_layers, 'vram_floor_mib': 1152}
    if args.model:
        options['model_path'] = str(args.model.resolve())
    manga_v3 = args.format == 'hy-mt2-manga-v3'
    if args.format:
        options['translation_format'] = 'hy-mt3-official' if manga_v3 else args.format
    if manga_v3:
        class MangaV3Benchmark(Translator):
            def _request(self, endpoint, payload=None, timeout=10):
                if endpoint == '/v1/chat/completions' and payload is not None:
                    payload = payload | {'temperature': .15, 'min_p': 0.0}
                return super()._request(endpoint, payload, timeout)

        Translator = MangaV3Benchmark
    if args.raw_names:
        options['linguistic_analysis'] = False
    lower_priority()
    parent = psutil.Process()
    monitor = Monitor()
    at_start = time.monotonic()
    available = mib(psutil.virtual_memory().available)
    scores = []
    with Translator(options) as translator:
        for name, original, context, expected, rejected in CASES[:args.limit]:
            resource = monitor.sample()
            if mib(psutil.virtual_memory().available) < 1950:
                raise RuntimeError('La muestra se detuvo por memoria del sistema.')
            if translator.backend == 'vulkan' and resource['vram_free'] is not None and resource['vram_free'] < 768:
                raise RuntimeError('La muestra se detuvo para reservar memoria de video.')
            now = time.monotonic()
            try:
                output = translator.translate(original, 'ja', 'es', context, {}, characters=CAST)
            except TranslationError as error:
                output, outcome = '', str(error)
            else:
                outcome = 'válido'
            seen = [bool(re.search(cue, output, re.I)) for cue in expected]
            wrong = [cue for cue in rejected if re.search(cue, output, re.I)]
            rss = 0
            for child in parent.children(recursive=True):
                try:
                    rss += child.memory_info().rss
                except psutil.NoSuchProcess:
                    continue
            scores.append({'case': name, 'jp': original, 'es': output, 'outcome': outcome,
                           'raw': getattr(translator, 'last_raw_translation', ''), 'cues_ok': all(seen) and not wrong,
                           'missed': [cue for cue, found in zip(expected, seen, strict=True) if not found],
                           'rejected': wrong, 'seconds': round(time.monotonic() - now, 2), 'rss_mib': mib(rss),
                           'free_mib': mib(psutil.virtual_memory().available), 'vram_free_mib': resource['vram_free']})
            print(name, output, 'OK' if scores[-1]['cues_ok'] else 'REVISAR', flush=True)
    return {'format': args.format or 'auto', 'raw_names': args.raw_names, 'baseline': bool(args.checkout),
            'model': args.model.name if args.model else 'Hy-MT3 1.8B', 'seconds': round(time.monotonic() - at_start, 2),
            'initial_free_mib': available, 'passing_cues': sum(row['cues_ok'] for row in scores), 'rows': scores}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path)
    parser.add_argument('--model', type=Path)
    parser.add_argument('--format', choices=('mika', 'hy-mt3-official', 'pfml3', 'hy-mt2-manga-v3'))
    parser.add_argument('--raw-names', action='store_true')
    parser.add_argument('--backend', choices=('cpu', 'vulkan'), default='cpu')
    parser.add_argument('--gpu-layers', type=int)
    parser.add_argument('--ram-floor-mib', type=int, default=4100)
    parser.add_argument('--limit', type=int, default=len(CASES), choices=range(1, len(CASES) + 1))
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.format == 'hy-mt2-manga-v3' and args.model is None:
        parser.error('El formato de manga v3 requiere indicar el GGUF evaluado en --model.')
    report = measure(args)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f"{report['passing_cues']}/{len(report['rows'])} casos con indicadores correctos, {report['seconds']} s")


if __name__ == '__main__':
    main()
