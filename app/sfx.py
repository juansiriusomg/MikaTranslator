"""Local Japanese effects lexicon. It proposes readings for regions marked as SFX.

The wording and adaptation examples are curated for Mika. The distinction between
sound and mimetic expressions follows Inose, "Translating Japanese Onomatopoeias
and Mimetic Words in Manga", https://www.jstage.jst.go.jp/article/its/10/0/10_1009/_article/-char/en .
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import re
import unicodedata


SFX_PREFERENCES = {
    'natural': 'Español natural',
    'international': 'Convenciones internacionales',
    'phonetic': 'Transcripción fonética',
    'descriptive': 'Descripción breve',
    'original': 'Conservar el original',
}

SFX_STYLES = {
    '': 'Automático',
    'impact': 'Impacto',
    'motion': 'Movimiento',
    'vibration': 'Vibración',
    'shout': 'Grito',
    'whisper': 'Susurro',
    'breath': 'Respiración',
    'handwritten': 'Manuscrito',
    'light': 'Tenue',
    'irregular': 'Irregular',
}


@dataclass(frozen=True)
class Reading:
    category: str
    natural: str
    international: str
    descriptive: str
    style: str
    cues: tuple[str, ...] = ()


@dataclass(frozen=True)
class Entry:
    forms: tuple[str, ...]
    romanization: str
    readings: tuple[Reading, ...]
    common_reading: Reading | None = None


# Variants are explicit because vowel length, voicing, and repetition change emphasis.
# Cues support an interpretation only when they occur in the nearby source material.
ENTRIES = (
    Entry(('ドキドキ',), 'DOKI DOKI', (
        Reading('sensación', 'TUM TUM', 'THUMP THUMP', 'Latidos rápidos', 'vibration'),
    )),
    Entry(('ドキッ', 'ドキ'), 'DOKI', (
        Reading('sensación', '¡TUM!', 'THUMP', 'Un vuelco del corazón', 'impact'),
    )),
    Entry(('バタン', 'バタンッ'), 'BATAN', (
        Reading('cierre', '¡PAM!', 'SLAM', 'Un portazo', 'impact', ('ドア', '扉', '閉め', '閉ま', '玄関', 'puerta', 'portazo')),
        Reading('caída', '¡PUM!', 'THUD', 'Un golpe al caer', 'impact', ('倒れ', '転ん', '落下', '床に落', 'caída', 'suelo')),
    ), common_reading=Reading('impacto', '¡PAM!', 'BAM', 'Un golpe seco', 'impact')),
    Entry(('パタン', 'パタンッ'), 'PATAN', (
        Reading('cierre', 'CLAP', 'CLAP', 'Un cierre seco', 'motion'),
    )),
    Entry(('ガチャ', 'ガチャッ'), 'GACHA', (
        Reading('mecanismo', 'CLIC', 'CLICK', 'El clic de un mecanismo', 'motion', ('鍵', '錠', 'ロック', 'ボタン', 'cerradura', 'llave', 'pestillo')),
        Reading('cierre', 'CLAC', 'CLACK', 'Un golpe de apertura', 'impact', ('ドア', '扉', '開け', '取っ手', 'puerta', 'manija')),
    ), common_reading=Reading('sonido', 'CLAC', 'CLICK', 'Un chasquido mecánico', 'motion')),
    Entry(('カチッ', 'カチ'), 'KACHI', (
        Reading('mecanismo', 'CLIC', 'CLICK', 'Un clic seco', 'light'),
    )),
    Entry(('カチカチ',), 'KACHI KACHI', (
        Reading('sonido', 'TIC TAC', 'TICK TOCK', 'Un tic tac repetido', 'light', ('時刻', '時計', '針', 'reloj')),
        Reading('sonido', 'CLIC CLIC', 'CLICK CLICK', 'Varios clics seguidos', 'motion', ('マウス', 'ボタン', '押し', 'botón', 'ratón')),
    )),
    Entry(('ゴゴゴ', 'ゴゴゴゴ'), 'GOGOGO', (
        Reading('vibración', 'BRRR', 'RUMBLE', 'Un retumbo que vibra', 'vibration', ('振動', '地面', '地震', '崩れ', 'estruendo', 'tiembla', 'vibra')),
        Reading('tensión', '…', '…', 'Una tensión amenazante', 'irregular', ('殺気', '威圧', '不穏', '視線', 'tensión', 'amenaza', 'mirada')),
    )),
    Entry(('ゴロゴロ',), 'GORO GORO', (
        Reading('sonido', 'RRRUM', 'RUMBLE', 'Un trueno lejano', 'vibration', ('雷', '稲妻', '空', 'trueno', 'relámpago')),
        Reading('movimiento', 'RUEDA, RUEDA', 'ROLL ROLL', 'Algo rueda', 'motion', ('転が', '球', '坂', 'rueda', 'pelota')),
        Reading('movimiento', 'SIN MOVERSE', 'LOUNGING', 'Descansa sin hacer nada', 'light', ('寝転', 'ソファ', 'だらだら', 'sofá', 'holgazanea')),
        Reading('sonido', 'PRRR', 'PURR', 'Un ronroneo', 'vibration', ('猫', '喉を鳴', 'gato', 'ronronea')),
    )),
    Entry(('シーン', 'シーーン', 'シーンッ'), 'SHIIN', (
        Reading('silencio', 'SILENCIO…', 'SILENCE…', 'Silencio absoluto', 'light'),
    )),
    Entry(('ハァ', 'ハー', 'ハァー'), 'HAA', (
        Reading('respiración', 'UFF…', 'PANT…', 'Una respiración agitada', 'breath', ('走っ', '疲れ', '息切れ', '呼吸', 'cansancio', 'corrió', 'jadea')),
        Reading('suspiro', 'AY…', 'SIGH…', 'Un suspiro', 'whisper', ('ため息', '溜息', '呆れ', '安心', 'suspiro', 'alivio', 'fastidio')),
    )),
    Entry(('ハァハァ', 'ハーハー'), 'HAA HAA', (
        Reading('respiración', 'UF, UF', 'PANT PANT', 'Respiración entrecortada', 'breath'),
    )),
    Entry(('フゥ', 'フー', 'フゥー'), 'FUU', (
        Reading('respiración', 'UF…', 'PHEW…', 'Suelta el aire', 'breath'),
    )),
    Entry(('ザアザア', 'ザーザー'), 'ZAA ZAA', (
        Reading('sonido', 'SHHHH', 'SHHHH', 'El ruido de la lluvia', 'vibration', ('雨', '傘', '雨音', '降っ', 'lluvia', 'aguacero')),
        Reading('sonido', 'SHHHH', 'STATIC', 'El siseo de la estática', 'irregular', ('ラジオ', '雑音', '電波', 'estática', 'radio')),
    ), common_reading=Reading('sonido', 'SHHHH', 'SHHHH', 'Un siseo continuo', 'vibration')),
    Entry(('ザワザワ',), 'ZAWA ZAWA', (
        Reading('sonido', 'MURMULLOS', 'MURMUR', 'Un murmullo colectivo', 'whisper', ('群衆', '観客', '話し声', '人々', 'multitud', 'público')),
        Reading('sensación', 'INQUIETUD…', 'UNEASY…', 'Una sensación de inquietud', 'light', ('心', '予感', '不安', 'inquietud', 'presagio')),
    )),
    Entry(('ワクワク',), 'WAKU WAKU', (
        Reading('emoción', '¡QUÉ EMOCIÓN!', 'EXCITED', 'Expectación alegre', 'light'),
    )),
    Entry(('ウキウキ',), 'UKI UKI', (
        Reading('emoción', '¡QUÉ ALEGRÍA!', 'GLEEFUL', 'Se siente feliz', 'light'),
    )),
    Entry(('ソワソワ',), 'SOWA SOWA', (
        Reading('emoción', 'INQUIETUD', 'FIDGET FIDGET', 'Se mueve con inquietud', 'motion'),
    )),
    Entry(('パチパチ',), 'PACHI PACHI', (
        Reading('sonido', '¡PLAS, PLAS!', 'CLAP CLAP', 'Aplausos', 'motion', ('拍手', '手を叩', 'aplausos', 'aplauden')),
        Reading('sonido', 'CRAC, CRAC', 'CRACKLE', 'Un crepitar', 'irregular', ('焚き火', '炎', '火花', 'fuego', 'chispas')),
        Reading('movimiento', 'PARPADEA', 'BLINK BLINK', 'Parpadea varias veces', 'light', ('瞬き', 'まばたき', '目を', 'parpadeo', 'ojos')),
    )),
    Entry(('ピカピカ',), 'PIKA PIKA', (
        Reading('sensación', 'BRILLA', 'SHINE', 'Un brillo intenso', 'light'),
    )),
    Entry(('キラキラ',), 'KIRA KIRA', (
        Reading('sensación', 'DESTELLOS', 'SPARKLE', 'Pequeños destellos', 'light'),
    )),
    Entry(('フラフラ',), 'FURA FURA', (
        Reading('movimiento', 'TAMBALEO', 'WOBBLE', 'Se mueve de forma inestable', 'motion'),
    )),
    Entry(('ヨロヨロ',), 'YORO YORO', (
        Reading('movimiento', 'TAMBALEO', 'STAGGER', 'Da pasos vacilantes', 'motion'),
    )),
    Entry(('クルクル',), 'KURU KURU', (
        Reading('movimiento', 'GIRA, GIRA', 'TWIRL', 'Da vueltas repetidas', 'motion'),
    )),
    Entry(('ガタガタ',), 'GATA GATA', (
        Reading('vibración', 'RRRT', 'RATTLE', 'Un traqueteo', 'vibration', ('窓', '車', '振動', '揺れ', 'ventana', 'vibra', 'traqueteo')),
        Reading('sensación', 'TIEMBLA', 'SHAKE', 'Tiembla sin control', 'vibration', ('震え', '寒さ', '怖い', '歯', 'frío', 'miedo')),
    )),
    Entry(('コツコツ',), 'KOTSU KOTSU', (
        Reading('sonido', 'TOC, TOC', 'TAP TAP', 'Golpecitos repetidos', 'light', ('足音', '靴', '叩', 'golpecitos', 'pasos')),
        Reading('movimiento', 'PASO A PASO', 'STEADILY', 'Avanza con constancia', 'light', ('勉強', '努力', '練習', 'esfuerzo', 'práctica')),
    )),
    Entry(('ポタポタ',), 'POTA POTA', (
        Reading('sonido', 'PLIP, PLOP', 'DRIP DRIP', 'Un goteo', 'light'),
    )),
    Entry(('サラサラ',), 'SARA SARA', (
        Reading('sensación', 'SUAVE', 'SILKY', 'Una textura suave', 'light', ('髪', '手触り', 'なめらか', 'cabello', 'tacto')),
        Reading('movimiento', 'FLUYE', 'FLOW', 'Un flujo ligero', 'motion', ('小川', '水', '流れ', 'arroyo', 'agua')),
    )),
    Entry(('ザラザラ',), 'ZARA ZARA', (
        Reading('sensación', 'ÁSPERO', 'ROUGH', 'Una textura áspera', 'irregular'),
    )),
    Entry(('ズキズキ',), 'ZUKI ZUKI', (
        Reading('sensación', 'PUNZADAS', 'THROB', 'Un dolor pulsante', 'vibration'),
    )),
    Entry(('ピタッ',), 'PITA', (
        Reading('movimiento', '¡ALTO!', 'STOP', 'Se detiene de golpe', 'impact', ('止ま', '停止', '動き', 'detuvo', 'frenó')),
        Reading('sensación', 'PEGADO', 'SNUG', 'Encaja al contacto', 'motion', ('くっつ', '密着', '貼り', 'se pega', 'ajusta')),
    )),
    Entry(('キュッ',), 'KYU', (
        Reading('movimiento', 'APRIETA', 'SQUEEZE', 'Aprieta con firmeza', 'motion', ('握る', '握っ', '締め', 'aprieta', 'agarra')),
        Reading('sonido', 'CHÍ', 'SQUEAK', 'Un chirrido breve', 'light', ('擦れ', '床', '鳴っ', 'chirrido', 'suela')),
    )),
    Entry(('ヒソヒソ',), 'HISO HISO', (
        Reading('voz', 'SUSURROS', 'WHISPER', 'Hablan en voz baja', 'whisper'),
    )),
    Entry(('ゲラゲラ',), 'GERA GERA', (
        Reading('voz', '¡JA, JA!', 'HA HA', 'Se ríe a carcajadas', 'shout'),
    )),
    Entry(('ニヤニヤ',), 'NIYA NIYA', (
        Reading('emoción', 'SONRISITA', 'GRIN', 'Sonríe con picardía', 'light'),
    )),
)

_BY_FORM = {form: entry for entry in ENTRIES for form in entry.forms}
_DECORATION = re.compile(r'[\s!?！？、。,.…・「」『』【】]+')
_SPACE = re.compile(r'\s+')
_LATIN_CUE = re.compile(r'[a-záéíóúüñ]', re.IGNORECASE)


@dataclass(frozen=True)
class EffectResult:
    status: str
    translation: str | None = None
    style: str = ''
    evidence: str = ''
    alternatives: tuple[str, ...] = ()
    warning: str = ''
    category: str = ''


def normalize_effect(text: str) -> str:
    """Normalize kana width, script and combining dakuten without merging sounds."""
    combined = text.replace('\u309b', '\u3099').replace('\u309c', '\u309a')
    normalized = unicodedata.normalize('NFKC', combined)
    normalized = ''.join(
        chr(ord(char) + 0x60) if '\u3041' <= char <= '\u3096' else char
        for char in normalized
    )
    return _DECORATION.sub('', normalized)


def recognize_effect(text: str) -> bool:
    """Conservative exact lookup for OCR already identified as outside a balloon."""
    return normalize_effect(text) in _BY_FORM


def _seen(cue: str, source: str) -> bool:
    if _LATIN_CUE.search(cue):
        return re.search(rf'(?<!\w){re.escape(cue)}(?!\w)', source) is not None
    return cue in source


def interpret_sfx(
    text: str,
    context: Sequence[str] = (),
    *,
    preference: str = 'natural',
    overrides: Mapping[str, str] | None = None,
) -> EffectResult:
    """Adapt a known effect using context, a shared reading or an explicit ambiguity."""
    if preference == 'original':
        return EffectResult('keep', evidence='Preferencia por conservar el efecto original.')
    if preference not in SFX_PREFERENCES:
        preference = 'natural'
    key = normalize_effect(text)
    override = (overrides or {}).get(text) or (overrides or {}).get(key)
    if isinstance(override, str) and override.strip():
        return EffectResult('translated', _SPACE.sub(' ', override.strip()), evidence='Equivalencia confirmada de la obra.')
    entry = _BY_FORM.get(key)
    if entry is None:
        return EffectResult('unknown')
    if preference == 'phonetic':
        romanization = entry.romanization
        if key == 'ゴゴゴゴ':
            romanization += 'GO'
        elif key == 'シーーン':
            romanization = 'SHIIIN'
        return EffectResult('translated', romanization, evidence='Transcripción fonética del efecto.')
    # Prior machine translations are never evidence for the current reading.
    lines = context.splitlines() if isinstance(context, str) else context
    source = '\n'.join(line.partition('→')[0].casefold() for line in lines[:24])
    matches = [
        (reading, tuple(cue for cue in reading.cues if _seen(cue, source)))
        for reading in entry.readings
    ]
    best = [(reading, cues) for reading, cues in matches if cues] if len(matches) > 1 else matches
    alternatives = tuple(dict.fromkeys(f'{reading.natural} · {reading.descriptive}' for reading in entry.readings))
    if len(best) != 1:
        if (reading := entry.common_reading) is not None:
            return EffectResult('fallback', getattr(reading, preference), reading.style,
                                'Las lecturas comparten este efecto. La causa concreta queda sin confirmar.',
                                alternatives, category=reading.category)
        return EffectResult('ambiguous', alternatives=alternatives,
                            warning='Efecto ambiguo. El original se conserva hasta confirmar el sentido.')
    reading, cues = best[0]
    evidence = f'Contexto cercano contiene {", ".join(cues)}.' if cues else 'Lectura habitual del efecto aislado.'
    return EffectResult('translated', getattr(reading, preference), reading.style, evidence, alternatives,
                        category=reading.category)
