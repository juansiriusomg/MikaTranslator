from __future__ import annotations

import re


KINDS = ('personaje', 'apodo', 'pronombre', 'relación', 'voz', 'escena', 'evento', 'duda')
COMMON = {'this', 'that', 'with', 'from', 'have', 'will', 'just', 'they', 'them', 'your', 'there', 'were', 'about',
          'でしょう', 'でした', 'けれど', 'それは', 'ください'}
NAME_ENGLISH = re.compile(r"(?i:\b(?:my name is|i am called|they call me)\s+)([A-Z][\w’'-]*(?: +[A-Z][\w’'-]*){0,2})")
NAME_JAPANESE = re.compile(r'名前は[\s「]*([\u3040-\u30ff\u3400-\u9fff]{1,12}?)(?=です|だよ|といいます|[」。、！])')
PRONOUNS = re.compile(r'\bmy pronouns are\s+(she/her|he/him|they/them|she/they|he/they)\b', re.IGNORECASE)


def cues(text):
    text = text.casefold()
    words = set(re.findall(r'[^\W\d_]{4,}', text, flags=re.ASCII))
    for run in re.findall(r'[\u3040-\u30ff\u3400-\u9fff]{3,}', text):
        words.update(run[i:i+3] for i in range(len(run) - 2))
    return words - COMMON


def observations(regions):
    result = []
    for region in regions:
        original = region.get('original', '').strip()
        if not original or region.get('skip') or region.get('editorial_preserve'):
            continue
        name = NAME_ENGLISH.search(original) or NAME_JAPANESE.search(original)
        pronouns = PRONOUNS.search(original)
        for kind, match in (('nombre declarado', name), ('pronombres declarados', pronouns)):
            if match:
                result.append({'region': region['id'], 'kind': kind, 'value': match.group(1), 'evidence': match.group(0)})
        for entity in region.get('name_evidence', ()):
            if (entity.get('kind') == 'source_reading' and entity.get('alias')
                    and entity.get('evidence') and entity['evidence'] in source_with_readings(region)):
                result.append({'region': region['id'], 'kind': 'lectura escrita', 'value': entity['alias'],
                               'reading': entity['display'], 'evidence': entity['evidence']})
    return result


def excerpts(regions):
    quotes = [contextual_translation(r) or r.get('original') for r in regions
              if not r.get('skip') and not r.get('editorial_preserve')]
    quotes = [quote[:160] for quote in quotes if quote]
    if len(quotes) <= 3:
        return quotes
    return [quotes[0], quotes[len(quotes) // 2], quotes[-1]]


def contextual_translation(region):
    if region.get('skip') or region.get('editorial_preserve'):
        return ''
    if region.get('manual_translation'):
        return region.get('translation', '')
    review = region.get('semantic_review', {})
    if region.get('editorial') and (not review.get('verified')
            or review.get('translation') != region.get('translation')
            or region.get('translated_from') != region.get('original')):
        return ''
    engine = region.get('translation_engine') or ''
    if region.get('review') or region.get('refresh_translation') or region.get('name_evidence') or engine.startswith('OPUS-MT'):
        return ''
    return region.get('translation', '')


def source_with_readings(region):
    original = region.get('original', '')
    if original != region.get('raw_ocr', original):
        return original
    return region.get('original_with_readings') or original


def memory_snippets(text, past, notes):
    relevant = cues(text)
    matches = []
    found = set()
    for number, regions in past:
        for region in regions:
            if region.get('skip') or region.get('editorial_preserve'):
                continue
            source, target = region.get('original'), contextual_translation(region)
            if not source or source == text or (number, source) in found:
                continue
            found.add((number, source))
            overlap = len(relevant & cues(source))
            if overlap:
                matches.append((overlap, number, source, target))
    matches.sort(key=lambda item: (item[0], item[1]), reverse=True)
    context = [f'P. {page}: {original[:125]} → {translation[:125]}' if translation else f'P. {page}: {original[:125]}'
               for _, page, original, translation in matches[:3]]
    ranked = sorted(notes, key=lambda item: bool(relevant & cues(item['description'])), reverse=True)
    return [f"{note['kind']}: {note['description'][:145]}" for note in ranked[:3]] + context
