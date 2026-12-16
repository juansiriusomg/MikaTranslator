"""Scene plans use original dialogue. Never promote a model's summary to a confirmed fact."""
from __future__ import annotations

import hashlib
import json
import re

from .narrative import cues, observations, source_with_readings
from .scene_checks import calibrate_intent
from .scene_model import enum, record

TEXT = {'type': 'string'}
FUNCTIONS = ('statement', 'question', 'answer', 'request', 'refusal', 'threat', 'farewell',
             'surprise', 'sarcasm', 'narration', 'sound', 'unknown')
EMOTIONS = ('neutral', 'anger', 'relief', 'fear', 'sadness', 'joy', 'confusion', 'unknown')
ACT = record(speaker=TEXT, listener=TEXT, intent=enum(*FUNCTIONS), emotion=enum(*EMOTIONS),
             cue=TEXT, follows=enum('independent', 'continuation', 'reply', 'new_scene'))
INSTRUCTIONS = (
    'Direct a comic translation. Read the ORIGINAL lines in order. Work out the event, relationship and '
    'references in context. For event, relationship and reference COPY exact source substrings in the original '
    'language only. Leave empty if the relationship or event is not explicitly stated. For each numbered '
    'line copy a short EXACT source substring as cue. Speaker and listener must be names literally present in '
    'the source or confirmed cast, else empty. A vocative names the listener. Mentioning someone does NOT '
    'make that person the speaker or the listener. Leave both blank unless explicitly identified. '
    'Look for a syntactically incomplete line and its continuation, especially paired ellipses. '
    'continuation means a sentence fragment by the SAME speaker completing the previous fragment, '
    'reply means a different turn. Never merge a reply. Use unknown where ambiguous. '
    'For intent use statement for a normal observation, question for asking, answer for a response, '
    'request for asking someone to act, refusal only for explicitly declining, threat only for threatened harm, '
    'farewell, surprise, sarcasm, narration or sound if clear, otherwise unknown. Use neutral emotion unless '
    'there is evidence of anger, relief, fear, sadness, joy or confusion. A name alone is not a relationship.'
)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def batches(regions, maximum=6, max_chars=1000):
    """Avoid cutting after a syntactically incomplete line if the pair fits in a batch."""
    group, chars = [], 0
    for region in regions:
        cost = len(region.get('original', '')) + len(region.get('translation', ''))
        if group and (len(group) >= maximum or chars + cost > max_chars):
            carry = group.pop() if len(group) > 1 and fragment(group[-1], region) else None
            yield group
            group = [carry] if carry else []
            chars = sum(len(r.get('original', '')) + len(r.get('translation', '')) for r in group)
        group.append(region)
        chars += cost
    if group:
        yield group


def fragment(left, right):
    """A join requires syntactic evidence even after the model votes for continuity."""
    if any(r.get('skip') or r.get('manual_translation') or r.get('editorial_preserve')
           or r.get('kind') in ('sfx', 'decorative', 'sign', 'title') for r in (left, right)):
        return False
    if left.get('language') != right.get('language'):
        return False
    for field in ('speaker_id', 'speaker', 'character_id'):
        if left.get(field) and right.get(field) and left[field] != right[field]:
            return False
    a = left.get('original', '').strip()
    b = right.get('original', '').strip()
    if not a or not b or re.search(r'[。!?？！][」”"]?$', a) or re.match(r'^[「『“]', b):
        return False
    clipped = a.rstrip('…⋯.―—- \n')
    if not clipped or not b.lstrip('…⋯.―—- \n'):
        return False
    if re.search(r'^(?:yes|no|stop|what|why|wait|okay|oh)\b|^(?:はい|でも|いや|いいえ|えっ|違う)', b, re.I):
        return False
    return bool(re.search(r'(?:\b(?:if|although|unless|because|before|when|until|without|could|can|to|the|a|my|your|our|is|was|must|that|would|not|and|never|will|should|want|need)|[,、]|[をがはへとにのもで]|から|けど|まで|なら|ので|たいのに|って)$',
                          clipped, re.I) or (a != clipped and b.startswith(('…', '...', '―', '—'))))


def named_people(characters):
    return [item for person in characters for item in [person.get('name'), *(person.get('aliases') or [])] if item]


def topic_reference(source, characters):
    """A named topic of a location question may be absent. It does not identify either speaker."""
    from .japanese import personal_spellings, romanize_kana
    match = re.search(r'(?P<name>[一-龯々]{1,6}|[ァ-ヶー]{2,12})(?:[（(](?P<kana>[ぁ-ゖァ-ヶー]{1,20})[）)])?'
                      r'(?:さん|ちゃん|くん)?(?:は|って)(?:今|いま)?(?:どこ|何処)', source)
    if not match:
        return None
    alias = match['name']
    written = romanize_kana(match['kana']) if match['kana'] else None
    record = next((person for person in characters if alias in person.get('aliases',())),{})
    expected = (record.get('readings') or {}).get(alias)
    if expected and written and (romanize_kana(expected) or expected).casefold() != written.casefold():
        return None
    preferred = record.get('forms',{}).get(alias) or record.get('name')
    name = preferred or written
    if not name:
        return None
    personal = bool(preferred or alias in personal_spellings(source))
    return {'name':name,'evidence':match[0],'role':'possible third person being discussed',
            'reading_only':not personal}


def plan_scene(model, number, regions, *, nearby=(), characters=(), notes=(), facts=()):
    sources = {str(i): source_with_readings(r) for i, r in enumerate(regions, 1)}
    cast = named_people(characters)
    payload = {'lines': sources, 'cast': cast[:20], 'nearby_originals': list(nearby)[:6],
               'confirmed_notes': list(notes)[:4], 'previous_source_evidence': list(facts)[:5]}
    schema = record(event=TEXT, relationship=TEXT, reference=TEXT, lines=record(**{i: ACT for i in sources}))
    answer = model.ask('scene', INSTRUCTIONS, payload, schema, limit=180 + len(regions)*100)
    source_text = '\n'.join([*sources.values(), *nearby])
    key = f"p{number}-{regions[0]['id']}-{digest(payload)[:10]}"
    scene = {'id': key, 'pages': [number], 'panels': list(dict.fromkeys(r['panel_id'] for r in regions if r.get('panel_id'))),
             'characters': [], 'facts': observations([{'original': s, 'id': r['id']}
                                                     for r, s in zip(regions, sources.values(), strict=True)]),
             'inferences': {k: answer[k][:160] for k in ('event', 'relationship', 'reference')
                            if len(answer[k].strip()) >= 2 and answer[k] in source_text},
             'lines': {}, 'source_digest': digest(sources), 'context': payload['previous_source_evidence']}
    identities = {person.get('id'):person['name'] for person in characters if person.get('id') and person.get('name')}
    topic = None
    for i, r in enumerate(regions, 1):
        item = answer['lines'][str(i)]
        cue = item['cue'].strip()
        valid = bool(cue and cue in sources[str(i)] and any(ch.isalnum() for ch in cue))
        line = {'id': r['id'], 'page': number, 'panel': r.get('panel_id'), 'uncertain': not valid,
                'evidence': cue if valid else '', 'source': sources[str(i)], 'scene': key,
                'intent': item['intent'] if valid else 'unknown', 'emotion': item['emotion'] if valid else 'unknown',
                'follows': item['follows'] if valid else 'independent'}
        for role in ('speaker', 'listener'):
            name = item[role].strip()
            fixed = identities.get(r.get('speaker_id' if role=='speaker' else 'recipient_id'))
            # A name mentioned in the conversation can denote an absent third party.
            if role == 'speaker':
                anchored = any(f['kind']=='nombre declarado' and f['region']==r['id'] and f['value']==name
                               for f in scene['facts'])
            else:
                anchored = bool(name and name in sources[str(i)] and re.search(
                    r'(?:^|[,、!！]\s*)' + re.escape(name) + r'(?:さん|くん|ちゃん)?\s*[,、!！]', sources[str(i)]))
            line[role] = fixed or (name if valid and anchored and len(name)<=48 else '')
            if line[role] and line[role] not in scene['characters']:
                scene['characters'].append(line[role])
        calibrate_intent(line)
        line['uncertain'] |= not line['speaker'] or line['intent'] == 'unknown'
        if line['follows']=='new_scene' or line['listener'] or re.search(
                r'私|僕|俺|あなた|お前|君[はが]|[一-龯々ぁ-ゖァ-ヶー]+(?:は|が)',line['source']):
            topic = None
        current = topic_reference(line['source'],characters)
        if current:
            topic = current | {'region':r['id'],'position':i}
            if not topic['reading_only'] and topic['name'] not in scene['characters']:
                scene['characters'].append(topic['name'])
        elif topic and valid and i-topic['position']<=3 and not re.search(r'[はが]',line['source']):
            line['topic'] = topic
        scene['lines'][r['id']] = line
    relation = scene['inferences'].get('relationship')
    if relation and (relation in scene['characters'] or relation in cast):
        scene['inferences'].pop('relationship')
    if not any(row['evidence'] for row in scene['lines'].values()):
        scene['inferences'].clear()
    return scene


def relevant_evidence(scenes, originals):
    """Retrieve quotes from original dialogue, never unverified generated translations."""
    query = cues('\n'.join(originals))
    ranked = []
    for scene in scenes:
        for row in scene.get('lines', {}).values():
            source = row['source']
            overlap = len(cues(source) & query)
            if overlap and row['evidence'] and row['evidence'] in source:
                ranked.append((overlap, row['page'], source[:150]))
    return list(dict.fromkeys(v for _, _, v in sorted(ranked, reverse=True)))[:5]


def apply_scene(scene, regions):
    for region in regions:
        line = scene['lines'].get(region['id'])
        if not line or line['source'] != source_with_readings(region):
            continue
        region['scene_line'] = line
        if not line['evidence']:
            continue
        hints = [item for item in (scene['inferences'].get('event'),scene['inferences'].get('reference'))
                 if item and item not in line['source']]
        if line['intent'] not in ('statement', 'unknown'):
            hints.append(line['intent'])
        if line['speaker'] and line['listener']:
            hints.append(line['speaker'] + ' to ' + line['listener'])
        if (topic := line.get('topic')) and not topic.get('reading_only'):
            hints.insert(0,topic['evidence'] + ' / ' + topic['name'] + ' is the possible third-person referent.')
        region['scene_hints'] = ['Possible context: ' + hint for hint in hints if hint][:3]
        style = {'surprise': 'surprise', 'narration': 'narration'}.get(line['intent'])
        if style and line['evidence'] in region['original']:
            region['visual_directive'] = {'style': style, 'evidence': line['evidence']}


def can_join(left, right):
    if not fragment(left, right):
        return False
    first, second = left.get('scene_line', {}), right.get('scene_line', {})
    if first.get('speaker') and second.get('speaker') and first['speaker'] != second['speaker']:
        return False
    if not first.get('evidence') or not second.get('evidence'):
        return False
    paired = (re.search(r'(?:…|\.{3}|―|—)\s*$', left['original'])
              and re.match(r'^\s*(?:…|\.{3}|―|—)', right['original']))
    if second.get('follows') in ('reply','new_scene'):
        return False
    if paired and first.get('intent') in ('statement','request','narration','threat') and (
            first.get('intent') == second.get('intent') or second.get('follows') == 'continuation'):
        return True
    return second.get('follows') == 'continuation' or (
        first.get('speaker') and first.get('speaker') == second.get('speaker') and second.get('follows') != 'new_scene')


def split_translation(text, left, right):
    """Select a word boundary. Nothing may be added, removed, reordered or duplicated."""
    words = text.split()
    if len(words) < 2:
        return None
    def weight(r):
        return max(1, len(r['original'].strip(' …⋯.-―—')))
    ratio = weight(left) / (weight(left) + weight(right))
    candidates = []
    for i in range(1, len(words)):
        a, b = ' '.join(words[:i]), ' '.join(words[i:])
        if a.casefold() == b.casefold() or not all(any(c.isalnum() for c in part) for part in (a, b)):
            continue
        penalty = abs(len(a) / max(len(text), 1) - ratio)
        if a.endswith((',', ':', '…')):
            penalty -= .18
        if words[i-1].lower() in ('el', 'la', 'las', 'los', 'una', 'un', 'de', 'con', 'mi', 'no', 'en', 'a'):
            penalty += .15
        if re.match(r'^[.,!?;:]', b):
            continue
        candidates.append((penalty, a, b))
    return min(candidates)[1:] if candidates else None
