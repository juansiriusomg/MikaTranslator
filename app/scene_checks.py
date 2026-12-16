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
_SECOND_PERSON = re.compile(r"\b(?:tú|te|ti|contigo|usted(?:es)?|estás|eres|vas|vienes|"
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


def explicit_reading(row, rows):
    """Make a contrastive source for the translator. Never change OCR, facts or named entities."""
    if not disputed_person(row, row.get('translation', '')):
        return
    topic = row['scene_line']['topic']
    person = topic['name']
    question = next((r for r in rows if r['id']==topic.get('region')), {})
    if (not re.fullmatch(r"[A-Za-zÀ-ž][A-Za-zÀ-ž' -]{0,40}", person)
            or topic['evidence'] not in (question.get('original_with_readings') or question.get('original',''))
            or not term_present(person, question.get('translation',''))
            or question.get('skip') or question.get('editorial_preserve')
            or any(item.get('kind')=='unresolved' for item in question.get('name_evidence',()))):
        return
    from .japanese import japanese_morphemes
    source = row['original']
    parts = japanese_morphemes(source)
    if (not parts or len(parts)>26 or re.search(r'[はが]|[。！？].+', source)
            or any(t['pos'][:3]==('名詞','固有名詞','人名') for t in parts)):
        return
    # The answer to "where?" frequently elides the subject of a locative or progressive clause.
    if (any(t['pos'][1]=='格助詞' and t['text'] in ('で','に') for t in parts)
            and re.search(r'(?:[てで]い?る|にい(?:る|ます)|[てで]います)(?:よ|ね|よね)?[。！!…]*$', source)):
        start, particle, role = 0, 'は', 'subject'
    else:
        # Volitional movement with a purpose verb. The group's destination can be
        # a person. Choose a particle only for verbs with known argument structure.
        motion = next((t for t in parts if t['pos'][0] in ('動詞','名詞') and
                       re.fullmatch(r'に(?:行|い)(?:こう|きましょう)(?:よ|ね)?[。！!…]*',source[t['end']:])), None)
        if not motion:
            return
        prefix = source[:motion['start']]
        if (not re.fullmatch(r'(?:それ)?(?:じゃあ?|では)[、, \u3000]*',prefix)
                and any(t['pos'][0] not in ('接続詞','補助記号','感動詞','副詞','空白')
                        for t in parts if t['start']<motion['start'])):
            return
        # Some purpose stems are tokenized as standalone verbal nouns.
        if motion['base'] in ('会う','逢う','謝る','会い','逢い','謝り'):
            particle = 'に'
        elif motion['base'] in ('迎える','探す','捜す','呼ぶ','助ける','訪ねる','見舞う','誘う','送る',
                               '迎え','探し','捜し','見舞い'):
            particle = 'を'
        else:
            return
        start, role = motion['start'], 'object'
    return {'original':source, 'topic_quote':topic['evidence'], 'role':role, 'name':person,
            'question':question.get('original_with_readings') or question['original'],
            'expanded':source[:start]+person+particle+source[start:]}


def translate_reading(model, row, reading, glossary):
    """This hypothesis is usable only as an A/B option against the unchanged Japanese source."""
    draft = model.translate(reading['expanded'],'ja','es',[reading['question']],glossary)
    if (not model.last_warnings and term_present(reading['name'],draft) and not disputed_person(row,draft)):
        row['reference_option'] = reading | {'spanish':draft, 'model':model.model_path.name}


def reconsider_people(model, index, answers, context):
    """Seek an independent reading of high-risk ellipses. Do not send the suspect Spanish wording."""
    pending, decisions = {}, {}
    for key, row in index.items():
        item = answers[key]
        option = row.get('reference_option')
        if option and item['action']!='ocr' and (current := explicit_reading(row,index.values())):
            if (all(option.get(k)==value for k,value in current.items())
                    and term_present(current['name'],option.get('spanish',''))):
                answers[key] = dict(source_quote=row['original'],meaning_es=option['spanish'],
                                    issue='reference',action='correct')
                decisions[key] = option | {'status':'candidate', 'quote':row['original']}
                continue
        if (item['action'] not in ('keep','correct') or not disputed_person(row,row.get('translation',''))
                or (item['meaning_es'].strip() and not disputed_person(row,item['meaning_es']))):
            continue
        topic = row['scene_line']['topic']
        pending[key] = {'original':row['original'],'topic_quote':topic['evidence'],'name':topic['name']}
    if not pending:
        return decisions
    # The model may decline a line. Only the matching source or abstention is
    # allowed as an anchor. A generated Spanish gloss is never source evidence.
    schema = record(**{key:record(quote=enum(item['original'], ''),
                                  role=enum('subject','object','neither','unknown'),
                                  spanish={'type':'string'}) for key,item in pending.items()})
    prompt = (
        'Traduce del japonés al español. En cada turno marcado examina la hipótesis de que los dos '
        'interlocutores hablan de una persona ausente. Copia el original japonés y decide si esa persona '
        'es sujeto (subject), complemento (object) o ninguno (neither). Si falta evidencia indica unknown. '
        'Si es sujeto, empieza la traducción con su nombre y conjuga en tercera persona. Si es complemento, '
        'escribe su nombre después del verbo. Usa literalmente el nombre del campo name. Conserva los demás '
        'detalles del original. No inventes género, acciones ni lugares.')
    evidence = [r['original'][:180] for r in index.values()]
    votes = model.ask('referents',prompt,{'dialogue':evidence,'targets':pending,'nearby':list(context)[:2]},
                      schema,limit=100*len(pending)+90)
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
