"""Source-grounded editorial decisions. Render overrides never modify the stored text."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import math
from pathlib import Path
import re
import unicodedata

from .sfx import interpret_sfx, normalize_effect, recognize_effect

EDITORIAL_PROFILES = {'natural': 'Edición natural', 'exhaustive': 'Traducción exhaustiva'}
CATEGORIES = {
    'dialogue': 'Diálogo', 'thought': 'Pensamiento', 'narration': 'Narración', 'title': 'Título',
    'sign': 'Cartel', 'note': 'Anotación', 'vocal': 'Expresión vocal', 'sfx': 'Efecto sonoro',
    'motion': 'Movimiento', 'sensation': 'Sensación', 'emphasis': 'Énfasis', 'decorative': 'Texto decorativo',
    'symbol': 'Símbolo', 'credit': 'Crédito', 'signature': 'Firma', 'non_text': 'Elemento no textual',
    'uncertain': 'Región incierta',
}
PRIORITIES = {'required': 'Obligatorio', 'relevant': 'Relevante', 'secondary': 'Secundario',
              'decorative': 'Decorativo o no textual'}
_FONTS = Path(__file__).resolve().parents[1] / 'assets' / 'fonts'
_FILES = {'comic': 'ComicNeue-Bold.ttf', 'comic_italic': 'ComicNeue-BoldItalic.ttf',
          'kalam': 'Kalam-Regular.ttf', 'bangers': 'Bangers-Regular.ttf', 'noto': 'NotoSans-Variable.ttf'}


@dataclass(frozen=True)
class Style:
    family: str
    effect: str = ''
    bold: bool = False
    italic: bool = False


STYLES = {
    'dialogue': Style('comic'),
    'thought': Style('comic_italic', italic=True),
    'narration': Style('noto'),
    'whisper': Style('kalam', 'whisper'),
    'shout': Style('bangers', 'shout'),
    'tremble': Style('kalam', 'tremble', italic=True, bold=True),
    'surprise': Style('comic_italic', 'surprise', bold=True, italic=True),
    'breath': Style('kalam', 'breath', italic=True),
    'fatigue': Style('noto', 'fatigue', italic=True),
    'exclamation': Style('comic', 'exclamation', bold=True),
    'handwritten': Style('kalam', 'handwritten'),
    'impact': Style('bangers', 'impact'),
    'vibration': Style('comic', 'vibration', bold=True),
    'motion': Style('comic_italic', 'motion', italic=True),
    'ambient': Style('kalam', 'ambient'),
    'title': Style('bangers', 'title'),
    'expressive': Style('comic_italic', 'irregular', italic=True),
}
_EFFECTS = {'sfx', 'motion', 'sensation', 'vocal', 'emphasis'}
_REQUIRED = {'dialogue', 'thought', 'narration', 'title', 'sign'}
_SOURCE_KIND = _REQUIRED | {'vocal', 'note', 'motion', 'sensation', 'emphasis', 'credit', 'signature',
                            'decorative', 'symbol', 'non_text'}
_TITLE = re.compile(r'^(?:chapter|volume|episode|part)\s+(?:\d+|[ivxlcdm]+)\b|^第[一二三四五六七八九十百〇\d]+[巻章話部]', re.I)
_CREDIT = re.compile(r'^(?:art(?:work)?|story|illustrations?|written|drawn|translated|lettered)\s+by\b'
                     r'|^(?:原作|作画|イラスト|著者|翻訳|編集者)\s*[：:\s]|^©\s*\d{4}\b', re.I)
_SIGNATURE = re.compile(r'^@[a-z\d_][a-z\d_.-]{1,36}$', re.I)
_NOTE = re.compile(r'^(?:note|editor.s note|translator.s note|footnote|memo)\s*[:–—]|^(?:注釈|注記|訳注|※)\s*', re.I)
_SIGN = re.compile(r'^(?:no entry|no parking|danger|exit|entrance|keep out|closed|open|warning|caution|'
                   r'立入禁止|立ち入り禁止|危険|注意|出口|入口|営業中|準備中|非常口)(?:[!！]*$|[：:])', re.I)
_DECORATIVE = re.compile(r'^(?:\[decorative(?: text)?\]|(?:装飾文字|飾り文字)\s*[:：])\s*(.+)$', re.I)
_EMPHASIS = re.compile(r'^(?:\[emphasis\]|強調\s*[:：])\s*(.+)$', re.I)
_EMPHATIC_END = re.compile(r'(?:[!！]{2,}|[?？][!！]|[!！][?？]|[‼⁉⁈])$')
_EXPLICIT = {
    'thought': re.compile(r'^(?:\[(?:thinking|thought)\]|\((?:thinking|thought)\)|心の声[:：])', re.I),
    'narration': re.compile(r'^(?:\[(?:narrator|narration)\]|narrator:|ナレーション[:：])', re.I),
    'whisper': re.compile(r'^(?:\[(?:whispers?|whispering)\]|\((?:whispers?|whispering)\)|小声[:：])', re.I),
    'fatigue': re.compile(r'^(?:\[(?:winded|exhausted|tired)\]|\((?:winded|exhausted|tired)\)|疲れた[.…])', re.I),
    'tremble': re.compile(r'^(?:\[(?:trembling|shaking)\]|\((?:trembling|shaking)\)|震え声[:：])', re.I),
}
_VOCAL = re.compile(r'[\[(\s*]*(?:sighs?|gasps?|pant(?:ing|s)?|huff|puff|whimper|whew|sob|cough)[\])\s*!?.…]*', re.I)
_IMPACT = re.compile(r'(?:bang|boom|crash|thud|slam|bam|smash|pow|wham|crack|clank)[!！….\s]*', re.I)
_AMBIENT = re.compile(r'(?:drip|rustle|chirp|tick|tap|hiss|buzz)(?:[!….,\s-]+(?:drip|rustle|chirp|tick|tap|hiss|buzz))*[!.…]*', re.I)
_WORDS = re.compile(r"[A-Za-z][A-Za-z'’-]+")
_JAPANESE_CLAUSE = re.compile(r'[はがをでにと][ぁ-んァ-ヶ一-龯]{2,}|(?:です|だった|ました|ない|だよ|だね|でしょう)[。！？!?…]*$')


def _directive(region):
    """Validate the small allowlist. A model cannot supply files, pixels, arbitrary geometry or a skip."""
    proposal = region.get('visual_directive')
    if not isinstance(proposal, dict) or region.get('manual') or region.get('manual_translation'):
        return {}
    evidence = proposal.get('evidence')
    if (not isinstance(evidence, str) or not any(c.isalnum() for c in evidence) or len(evidence) > 320
            or evidence not in (region.get('original') or '')):
        return {}
    allowed = {'category': _REQUIRED | _EFFECTS | {'note'}, 'style': STYLES, 'family': _FILES,
               'intensity': ('low', 'normal', 'high'), 'contrast': ('auto', 'high')}
    ranges = {'weight': (300, 900), 'rotation': (-45, 45), 'curve': (-30, 30)}
    for key, value in proposal.items():
        if key in allowed:
            if not isinstance(value, str) or value not in allowed[key]:
                return {}
        elif key in ranges:
            low, high = ranges[key]
            if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
                return {}
        elif key in ('italic', 'outline'):
            if not isinstance(value, bool):
                return {}
        elif key != 'evidence':
            return {}
    return proposal


def _effect_category(reading):
    if reading in ('voz', 'respiración', 'suspiro'):
        return 'vocal'
    if reading in ('emoción', 'sensación', 'tensión'):
        return 'sensation'
    if reading == 'movimiento':
        return 'motion'
    return 'sfx'


def mark_repeated_strokes(image, regions):
    """Look for a regularly spaced run of matching oblique strokes in illustrated backgrounds."""
    from collections import defaultdict
    import cv2
    import numpy as np

    groups = defaultdict(list)
    for region in regions:
        if (region.get('kind')!='unknown' or region.get('manual') or region.get('manual_translation')
                or region.get('detected_style') or region.get('ocr_candidate') or region.get('vertical')
                or not region.get('box') or len(region.get('glyph_boxes',()))!=1
                or (region.get('confidence') or 0) >= .91
                or not re.fullmatch(r'[一ー—–|lI1/\\-]?',region.get('original','').strip())):
            continue
        l,t,r,b = region['box']
        if min(r-l,b-t)<12 or max(r-l,b-t)>.18*max(image.size):
            continue
        groups[region.get('panel_id')].append(region)
    found = []
    for candidates in groups.values():
        if len(candidates)<5:
            continue
        items = sorted(candidates,key=lambda r:r['box'][0])
        for start in range(len(items)-4):
            rows = items[start:start+5]
            boxes = np.asarray([r['box'] for r in rows])
            sizes = boxes[:,2:]-boxes[:,:2]
            step = np.diff((boxes[:,2:]+boxes[:,:2])*.5,axis=0)
            if (np.any(sizes.max(axis=0)>1.20*sizes.min(axis=0)) or np.any(step[:,0]<sizes[:-1,0])
                    or np.abs(step-np.median(step,axis=0)).max()>max(4,.08*np.median(step[:,0]))
                    or np.median([(r.get('confidence') or 0) for r in rows])>.79):
                continue
            tiles = []
            for row in rows:
                with image.crop(row['box']) as crop:
                    tile = np.asarray(crop.convert('L').resize((32,32)),dtype=np.float32)
                if tile.std()<12:
                    break
                tiles.append((tile-tile.mean())/tile.std())
            if len(tiles)!=5:
                continue
            template = np.median(tiles,axis=0)
            if min(float((tile*template).mean()) for tile in tiles)<.72:
                continue
            # Require a long, diagonal, straight edge. Repeated letters, bars, ordinary
            # numerals and punctuation alone are insufficient evidence of a drawing.
            edges = cv2.Canny(np.clip(127+template*38,0,255).astype('uint8'),45,110)
            lines = cv2.HoughLinesP(edges,1,np.pi/180,15,minLineLength=21,maxLineGap=2)
            if lines is None or not any(min(abs(x2-x1),abs(y2-y1))>=10 for x1,y1,x2,y2 in lines.reshape(-1,4)):
                continue
            for row in rows:
                if not row.get('graphic_pattern'):
                    row['graphic_pattern'] = {'source':row['original'],'box':list(row['box']),
                        'group':[r['id'] for r in rows],'type':'parallel_strokes'}
                    found.append(row['id'])
    return found


def repeated_graphic(region):
    pattern = region.get('graphic_pattern') or {}
    return (pattern.get('type') == 'parallel_strokes' and region.get('kind') == 'unknown'
            and not region.get('manual') and not region.get('manual_translation')
            and pattern.get('source') == region.get('original') and pattern.get('box') == region.get('box'))


def _classify(region, original, source_context, directive):
    kind = region.get('kind')
    if repeated_graphic(region):
        return 'non_text', 'Patrón de trazos oblicuos repetidos y equidistantes en el dibujo.', ''
    if not original:
        if kind == 'non_text' and region.get('manual'):
            return 'non_text', 'Elemento gráfico confirmado manualmente.', ''
        return 'uncertain', 'Sin una lectura suficiente del original.', ''
    if not any(ch.isalnum() for ch in original):
        if all(unicodedata.category(ch)[0] in 'PSMZ' or ch.isspace() for ch in original):
            return 'symbol', 'Signos aislados sin texto léxico.', ''
        return 'uncertain', 'Caracteres de función incierta.', ''
    if region.get('manual') and kind in _SOURCE_KIND | {'sfx'}:
        return kind, 'Categoría manual de la región.', ''
    if _CREDIT.search(original):
        return 'credit', 'Fórmula explícita de atribución.', ''
    if _SIGNATURE.fullmatch(original) and kind != 'dialogue':
        return 'signature', 'Identificador de autor o cuenta aislado.', ''
    if _TITLE.search(original) and kind != 'dialogue':
        return 'title', 'Numeración de capítulo, episodio o volumen.', ''
    if _NOTE.search(original):
        return 'note', 'Anotación marcada en el original.', ''
    if kind != 'dialogue' and _SIGN.search(original):
        return 'sign', 'Texto con función de aviso o señal.', ''
    for cue, expression in _EXPLICIT.items():
        if expression.search(original):
            return (cue if cue in ('thought', 'narration') else 'dialogue'), 'Indicación textual explícita de voz.', cue
    if _VOCAL.fullmatch(original):
        return 'vocal', 'Vocalización aislada.', 'breath'
    if kind not in _REQUIRED and _IMPACT.fullmatch(original):
        return 'sfx', 'Expresión sonora autónoma de impacto.', 'impact'
    if kind not in _REQUIRED and _AMBIENT.fullmatch(original):
        return 'sfx', 'Sonido ambiental autónomo.', 'ambient'
    if kind in ('sfx', 'art_text', 'unknown', None) and recognize_effect(original):
        reading = interpret_sfx(original, source_context)
        return _effect_category(reading.category), reading.evidence or 'Efecto de lectura ambigua.', reading.style
    if kind in _SOURCE_KIND and (kind not in ('non_text', 'symbol') or region.get('manual')):
        return kind, 'Tipo reconocido por el detector o confirmado en edición.', ''
    suggested = directive.get('category')
    if suggested in _REQUIRED:
        return suggested, 'Recomendación vinculada a una cita de esta región.', ''
    if kind in ('art_text', 'unknown', None):
        # A label may refer to a sign or a line of prose. Retain the stronger
        # reading instead of using typography as permission to skip the text.
        ornament = _DECORATIVE.match(original)
        emphasis = _EMPHASIS.match(original)
        if ornament or emphasis:
            body = (ornament or emphasis)[1]
            if _SIGN.search(body):
                return 'sign', 'Aviso identificado en el texto rotulado.', ''
            if _TITLE.search(body):
                return 'title', 'Título identificado en el texto rotulado.', ''
            if len(_WORDS.findall(body)) >= 4 or _JAPANESE_CLAUSE.search(body):
                return 'narration', 'Cláusula narrativa dentro de una indicación tipográfica.', ''
            if any(ch.isalnum() for ch in body):
                if emphasis:
                    return 'emphasis', 'Indicación explícita de énfasis en el original.', ''
                if not re.search(r'[!?！？‼⁉⁈…]', body):
                    return 'decorative', 'Indicación explícita de texto decorativo en el original.', ''
    if len(_WORDS.findall(original)) >= 4 or _JAPANESE_CLAUSE.search(original):
        return 'narration', 'Cláusula léxica con información narrativa fuera de un globo confirmado.', ''
    if suggested in _EFFECTS | {'note'} and (suggested == 'note' or region.get('detected_style')):
        return suggested, 'Indicios visuales y recomendación con una cita de esta región.', ''
    if (kind == 'art_text' and (region.get('confidence') or 0) >= .90
            and len((region.get('detected_style') or {}).get('fragments') or ()) >= 2
            and _EMPHATIC_END.search(original)):
        return 'emphasis', 'Puntuación enfática y trazos artísticos separados detectados en la imagen.', ''
    if kind == 'sfx' and region.get('detected_style'):
        return 'sfx', 'Grupo de glifos artísticos con indicios de efecto.', ''
    return 'uncertain', 'El significado no se deduce de la ubicación del texto.', ''


def _style(category, original, suggestion, effect, region):
    if region.get('sfx_style') in STYLES:
        return region['sfx_style']
    if suggestion in STYLES:
        return suggestion
    if effect in STYLES:
        return effect
    if category in ('title', 'narration', 'thought', 'motion'):
        return category
    if category in ('note', 'signature'):
        return 'handwritten'
    if category in ('sign', 'credit'):
        return 'narration'
    if category == 'vocal':
        return 'breath'
    if category == 'sensation':
        return 'vibration' if effect == 'vibration' else 'expressive'
    if category == 'emphasis':
        return 'exclamation'
    if category == 'sfx':
        return 'ambient' if effect == 'light' else 'expressive'
    if re.search(r'[?？][!！]|[!！][?？]|[⁉⁈]', original):
        return 'surprise'
    if re.search(r'[!！]{2,}|‼', original):
        return 'shout'
    if original.endswith(('!', '！')):
        return 'exclamation'
    return 'dialogue'


def apply_editorial(regions, options, image_size=None, glossary=None):
    """Record the editorial decision after detection, without deleting OCR or user edits."""
    profile = options.get('editorial_profile')
    profile = profile if profile in EDITORIAL_PROFILES else 'natural'
    originals = [(r.get('original') or '').strip() for r in regions]
    # Only earlier, comparable background effects count. A spoken word or a skipped
    # region cannot justify suppressing a later effect with the same spelling.
    ambient = Counter()
    overrides = {normalize_effect(key) for key in options.get('sfx_overrides') or {}}
    for i, (region, original) in enumerate(zip(regions, originals, strict=True)):
        directive = _directive(region)
        nearby = originals[max(0, i-4):i] + originals[i+1:i+5]
        category, reason, effect = _classify(region, original, nearby, directive)
        style = _style(category, original, directive.get('style'), effect, region)
        priority = 'required' if category in _REQUIRED else 'relevant'
        action = 'translate'
        if category == 'uncertain':
            action = 'verify'
        elif category in ('symbol', 'non_text', 'signature'):
            priority, action = 'decorative', 'preserve'
        elif category in ('credit', 'decorative'):
            priority = 'secondary'
            if profile == 'natural':
                action = 'preserve'
                reason += ' Se conserva la atribución o decoración en edición natural.'
        elif category in _EFFECTS:
            key = normalize_effect(original)
            # Preserve a secondary recurrence only. The first occurrence is still processed.
            if style == 'ambient' and ambient[key] and region.get('background') == 'complex':
                priority = 'secondary'
                if profile == 'natural':
                    action = 'preserve'
                    reason += ' Repetición ambiental sobre ilustración compleja.'
            if options.get('sfx_preference') == 'original' and category in ('sfx', 'motion', 'sensation'):
                action = 'preserve'
                reason += ' Preferencia de conservar efectos.'
        if region.get('skip'):
            action, reason = 'preserve', 'Región conservada por decisión explícita.'
        elif (region.get('manual_translation') or 'request_alternative' in region
              or original in (glossary or {}) or normalize_effect(original) in overrides):
            action, reason = 'translate', 'Traducción, equivalencia o petición explícita de la obra.'
        if action == 'translate' and category in _EFFECTS and style == 'ambient':
            ambient[normalize_effect(original)] += 1
        region['editorial_preserve'] = action == 'preserve'
        region['editorial'] = {'category': category, 'priority': priority, 'action': action, 'reason': reason,
                               'style': style, 'profile': profile}
        if directive:
            region['editorial']['recommendation'] = dict(directive)
        palette = options.get('style_families')
        if isinstance(palette, dict) and isinstance(palette.get(style), str) and palette[style] in _FILES:
            region['editorial']['family'] = palette[style]
    return regions


def prepare_lettering(image, region):
    """Create a disposable render layer, with no translated-copy or model path written to storage."""
    editorial = region.get('editorial')
    if not editorial or region.get('skip') or not region.get('translation'):
        return region
    from .imaging import _font, _font_covers
    from .expressive_symbols import split_symbols

    layer = split_symbols(image, region)
    if layer.get('symbol_exception') or region.get('manual') or region.get('font_path'):
        return layer
    directive = _directive(region)
    name = editorial.get('style')
    effect_guess = region.get('sfx_style') or region.get('sfx_style_guess')
    if effect_guess in STYLES and (region.get('sfx_style') or not directive.get('style')):
        name = effect_guess
    style = STYLES.get(name, STYLES['dialogue'])
    family = editorial.get('family') or directive.get('family', style.family)
    if family not in _FILES:
        family = style.family
    if family == 'comic' and layer.get('italic', directive.get('italic', style.italic)):
        family = 'comic_italic'
    elif family == 'comic_italic' and not layer.get('italic', directive.get('italic', style.italic)):
        family = 'comic'
    path = _FONTS / _FILES[family]
    try:
        if path.is_file() and _font_covers(_font(20, str(path)), layer['translation']):
            layer['editorial_font'] = str(path)
    except OSError:
        pass
    layer['editorial'] = editorial | {'style': name}
    layer.setdefault('italic', directive.get('italic', style.italic))
    strong = directive.get('weight', 700 if style.bold else 400) >= 700
    if directive.get('intensity') in ('low', 'high'):
        strong = directive['intensity'] == 'high'
    layer.setdefault('bold', strong)
    if 'outline' in directive:
        layer.setdefault('outline', directive['outline'])
    elif directive.get('contrast') == 'high':
        layer.setdefault('outline', True)
    if (editorial.get('category') in _REQUIRED and region.get('kind') == 'sfx'
            and not region.get('manual_translation')):
        layer['kind'] = 'art_text'
        return layer
    if region.get('kind') == 'sfx' or (editorial.get('category') in _EFFECTS and region.get('kind') == 'art_text'):
        if not region.get('manual_translation') and editorial.get('category') in _EFFECTS:
            layer['kind'] = 'sfx'
        if not layer.get('sfx_style') and style.effect:
            layer['sfx_style'] = style.effect
        for key in ('rotation', 'curve'):
            if key in directive and layer.get('sfx_' + key) is None:
                layer['sfx_' + key] = directive[key]
    return layer
