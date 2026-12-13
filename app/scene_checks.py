"""Constrain ungrounded speech acts and check for changes of grammatical person."""
import re

from .language_checks import term_present
from .scene_model import enum, record

_QUESTION = re.compile(r'[?？][!！?？…」』”"\s]*$')
_REFUSAL = re.compile(r"\b(?:no|never|not|refuse|sorry|[a-z]+n't)\b|嫌|無理|断[るりっ]|やだ|いや|だめ|ダメ|いいえ|できな|しない|ません",re.I)
_REQUEST = re.compile(r"\b(?:please|could you|would you|will you|let's|do not|don't)\b|"
                      r"(?:ください|下さい|お願い|てくれ|でくれ|てよ|でよ|ないで|ましょう|よう|[おこごそとのぼもろ]う|ろ|なさい|て|で)"
                      r"(?:よ|ね)?[。.!！?？…」』”\s]*$",re.I)
_THREAT = re.compile(r"\b(?:or else|regret|pay for|hurt|ruin|kill|destroy|warned you)\b|"
                     r"覚えてろ|後悔|許さな|ただじゃ|ただでは|殺|痛い目|ぶっ|脅|さもないと",re.I)
_FAREWELL = re.compile(r"\b(?:bye|goodbye|farewell|see you|take care|later|good night)\b|"
                       r"さよ[うー]?なら|またね|じゃあね|じゃあな|バイバイ|おやすみ|失礼します",re.I)
_SECOND_PERSON = re.compile(r"\b(?:tú|te|ti|contigo|usted(?:es)?|"
                            r"(?:a|para|sin|quiero|podemos|quieres|debo|debería|vamos|voy)\s+"
                            r"[a-záéíóúñü]{1,}[aeií]rte)\b",re.I)
_PERSON_CUE = re.compile(r"私|僕|俺|あなた|お前|君|きみ|あんた|そっち|こちら|自分|くれ|ください|ちょうだい")


def calibrate_intent(line):
    """An exact quote alone doesn't establish a refusal, a request or a speaker."""
    if not line.get('evidence'):
        return
    source, proposal = line['source'], line['intent']
    corrected = proposal
    if _QUESTION.search(source) and proposal not in ('question','surprise','sarcasm'):
        corrected = 'question'
    elif proposal == 'refusal' and not _REFUSAL.search(source):
        corrected = 'unknown'
    elif proposal == 'request' and not _REQUEST.search(source):
        corrected = 'unknown'
    elif proposal == 'threat' and not _THREAT.search(source):
        corrected = 'unknown'
    elif proposal == 'farewell' and not _FAREWELL.search(source):
        corrected = 'unknown'
    if corrected != proposal:
        line.update(intent_candidate=proposal, intent=corrected, uncertain=True)


def disputed_person(region, text):
    """An omitted Japanese argument may refer to a third party mentioned in a nearby question."""
    line = region.get('scene_line') or {}
    topic = line.get('topic') or {}
    if (not topic.get('name') or not topic.get('evidence') or not line.get('evidence')
            or region.get('language') != 'ja' or region.get('recipient_id') or line.get('listener')
            or region.get('continuity') or region.get('manual_translation')
            or _PERSON_CUE.search(region['original']) or _QUESTION.search(region['original'])):
        return False
    return bool(_SECOND_PERSON.search(text))


def localized_difference(before, after):
    """Is the new reading a single lexical change within the same surrounding phrase?

    This permits a later bilingual vote to resolve an inconsistent first label.
    The comparison alone never picks a word or authorizes a change.
    """
    left, right = (re.findall(r'\w+', text.casefold()) for text in (before, after))
    if left == right:
        return False
    size = len(left)
    while left and right and left[-1] == right[-1]:
        left.pop()
        right.pop()
    start = 0
    while start < min(len(left),len(right)) and left[start] == right[start]:
        start += 1
    if start == 0 and len(left) == size:
        return False
    def lexical_unit(tokens):
        return len(tokens)==1 or (len(tokens)==2 and tokens[0] in {
            'el','la','los','las','un','una','unos','unas'})
    return lexical_unit(left[start:]) and lexical_unit(right[start:])


def corroborate_topics(regions):
    """A furigana reading can describe a place or an object. It alone cannot establish identity."""
    by_id = {row['id']:row for row in regions}
    result = []
    for row in regions:
        line = row.get('scene_line') or {}
        topic = line.get('topic') or {}
        if not topic.get('reading_only'):
            result.append(row)
            continue
        question = by_id.get(topic.get('region'), {})
        if (topic['evidence'] not in (question.get('original_with_readings') or question.get('original',''))
                or not term_present(topic['name'],question.get('translation',''))):
            line = {k:v for k,v in line.items() if k!='topic'}
            row = row | {'scene_line':line}
        result.append(row)
    return result


def reconsider_people(model, index, answers, context):
    """Seek an independent reading of high-risk ellipses. Do not send the suspect Spanish wording."""
    pending = {}
    for key, row in index.items():
        item = answers[key]
        if (item['action'] not in ('keep','correct') or not disputed_person(row,row.get('translation',''))
                or (item['meaning_es'].strip() and not disputed_person(row,item['meaning_es']))):
            continue
        topic = row['scene_line']['topic']
        pending[key] = {'original':row['original'],'topic_quote':topic['evidence'],'name':topic['name']}
    if not pending:
        return {}
    schema = record(quote={'type':'string'},spanish={'type':'string'},role=enum('subject','object','neither','unknown'))
    prompt = (
        'Produce a competing Spanish reading of each marked Japanese line. First quote the exact target. '
        'Translate it under this hypothesis: the named person is absent, and the speakers discuss that person. '
        'Use the supplied name explicitly in Spanish. Do not use second person or guess gender. '
        'Then classify the named person as subject or object of this line. An answer to a location question '
        'can omit the absent subject. In a group proposal the speakers may be the subject and the absent '
        'person the object. Use neither or unknown if unsupported. Do not invent actions, facts or places.')
    evidence = [r['original'][:180] for r in index.values()]
    votes = model.ask('referents',prompt,{'dialogue':evidence,'targets':pending,'nearby':list(context)[:2]},
                      record(**{k:schema for k in pending}),limit=100*len(pending)+90)
    decisions = {}
    for key, vote in votes.items():
        status = 'candidate'
        if vote['role'] not in ('subject','object'):
            status = 'role_unclear'
        elif not term_present(pending[key]['name'],vote['spanish']):
            status = 'name_missing'
        elif disputed_person(index[key],vote['spanish']):
            status = 'person_conflict'
        elif not vote['quote'].strip() or vote['quote'] not in pending[key]['original']:
            status = 'quote_missing'
        else:
            # Still needs an exact quote, the normal safeguards and a separate A/B vote.
            answers[key] = dict(source_quote=vote['quote'],meaning_es=vote['spanish'],issue='reference',action='correct')
        decisions[key] = vote | {'status':status,'topic_quote':pending[key]['topic_quote']}
    return decisions
