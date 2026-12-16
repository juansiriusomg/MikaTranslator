"""Bilingual review of all dialogue, including clean-looking drafts."""
from collections import Counter
import re
from .language_checks import comparable, japanese_review_flags, matching_terms, missing_negation, term_present

from .narrative import source_with_readings
from .scene_checks import corroborate_topics, disputed_person, localized_difference, reconsider_people
from .scene_director import TEXT, digest, split_translation
from .scene_model import enum, record

CATEGORY = enum('meaning', 'intent', 'negation', 'recipient', 'speaker', 'reference', 'name', 'omission',
                'invention', 'tone', 'register', 'literal', 'continuity', 'ocr', 'effect', 'faithful', 'unknown')
ACTION = enum('correct', 'alternative', 'keep', 'context', 'ocr', 'uncertain')
JUDGMENT = record(source_quote=TEXT, meaning_es=TEXT, issue=CATEGORY, action=ACTION)
COMPARE = (
    'You are a rigorous bilingual comic editor. The source is authoritative. Each ID is one utterance. '
    'FIRST copy the exact relevant words from source as source_quote. Translate the complete source independently '
    'into natural Latin American Spanish in meaning_es. THEN compare draft with meaning_es and the source. '
    'Check object, negation, subject, addressee, pronouns, character, facts, tone, colloquial intent, omissions '
    'and invented content across turns. Preserve sarcasm. Names and glossary are binding. '
    'Resolve dropped subjects and objects from adjacent turns. Preserve third-person referents. If a name '
    'is the topic of a question, check whether the reply is about this person, not about the two speakers. '
    'When possible use the evidenced name instead of guessing a gender or adding a second-person object. '
    'Check Spanish agreement, clitics, and subjunctive forms for negative commands. '
    'If faithful, even with different wording, choose faithful and keep. If semantically wrong, choose the specific '
    'issue and correct. If an existing alternative is better choose alternative. For unclear scans request ocr. '
    'Ask for context if the reference is unclear. Do not complete interrupted speech or combine different speakers.'
)
VERIFY = (
    'Independently compare both Spanish translations with source and context. Select A or B only if it is clearly '
    'more faithful to the actual source meaning AND natural Spanish. Equal variants = tie. Neither faithful = neither. '
    'Check names, who did what to whom, negation, omitted or added facts, and speaker boundaries. '
    'Prefer grammatically correct Spanish. Never add a subject or object that is not supported by the conversation. '
    'Quote the decisive substring from source literally, never from a translation.'
)
BALLOT = record(quote=TEXT, better=enum('A', 'B', 'tie', 'neither'))
REFERENT_VOTE = (
    'Evaluate Spanish dialogue against the Japanese conversation. First follow the topic of the '
    'location question through its answer and any follow-up. Use the Japanese to test the suggested '
    'topic. It may be wrong. Distinguish the two interlocutors from a person they are looking for. '
    'Unless there is evidence of a topic switch, an omitted subject in the answer is normally the '
    'person asked about, and a subsequent invitation to go find someone normally concerns that person. '
    'Check whether Spanish te, second-person verbs or first-person subjects have support in Japanese. '
    'Reject invented addressees, actions and changes of tense. For each check_turn, copy its original '
    'Japanese as quote and choose the script preserving the roles and meaning. Use tie if equally '
    'faithful, neither if both are wrong.')


def conversation_vote(model, data, comparisons, nearby):
    """Show both readings in order, with the same A/B assignment throughout a referent chain."""
    script = {version:{key:comparisons.get(key,{}).get(version, item['draft'])
                       for key,item in data.items()} for version in ('A','B')}
    source = {key:item['source'] for key,item in data.items()}
    topics = {key:{k:topic[k] for k in ('name','evidence') if k in topic}
              for key,item in data.items() if key in comparisons
              and (topic := item.get('tentative_context',{}).get('topic'))}
    return model.ask('compare', REFERENT_VOTE,
                     {'Japanese':source,'tentative_topics':topics,**script,
                      'check_turns':list(comparisons),'nearby':nearby[:2]},
                     record(**{i:BALLOT for i in comparisons}),limit=110*len(comparisons)+80)


CJK = re.compile(r'[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]')
META = re.compile(r'(<\|.*?\|>|\x60{3}|\[/?(?:Source|Context|Translation|Texto|Original|INST)|'
                  r'^(?:traducción|translation|as an ai|significado|explicación|nota)\s*:)', re.I)


def anchors(region, glossary):
    return set(matching_terms(glossary, region['original']).values()) | {
        ref['display'] for ref in region.get('name_evidence') or ()
        if ref.get('kind') != 'unresolved' and ref.get('display')}


def residual_readings(region, context, glossary, characters=()):
    """Resolve only isolated Japanese tokens with a unique match in the source and checked evidence."""
    from .japanese import references
    draft = region.get('translation','')
    if (region.get('language')!='ja' or not CJK.search(draft) or region.get('manual_translation')
            or region.get('continuity') or region.get('skip') or region.get('editorial_preserve')):
        return []
    source = source_with_readings(region)
    tokens = list(re.finditer(r'(?<!\w)[一-龯々ァ-ヶー]+(?!\w)',draft))
    if not tokens:
        return []
    refs = references(source,context,glossary,characters)
    recovered = []
    for match in reversed(tokens):
        token = match[0]
        choices = [ref for ref in refs if ref.alias==token and ref.kind in (
            'character','glossary','source_reading','context_reading')]
        if (len(choices)!=1 or source.count(token)!=1 or draft.count(token)!=1
                or CJK.search(choices[0].display) or choices[0].address
                or re.search(r'\b(?:señor(?:a|ita)?|srta?\.|sra\.)\s*$',draft[:match.start()],re.I)):
            continue
        ref = choices[0]
        if not ref.display or term_present(ref.display, draft):
            continue
        draft = draft[:match.start()] + ref.display + draft[match.end():]
        recovered.append({'alias':token,'kind':ref.kind,'source':ref.written,
                          'display':ref.display,'evidence':ref.evidence})
    if recovered and not CJK.search(draft):
        aliases = {item['alias'] for item in recovered}
        region['name_evidence'] = [e for e in region.get('name_evidence',[]) if e.get('alias') not in aliases] + recovered
        region['translation'] = draft
        region['name_recovery'] = recovered
        return recovered
    return []


def grounded(quote, source):
    return bool(quote.strip() and quote.strip() in source and any(ch.isalnum() for ch in quote)
                and (len(quote.strip()) >= 2 or len(re.sub(r'\W', '', source)) <= 2))


def safe_candidate(region, text, glossary, checks, *, concise=False):
    source, before = region['original'], region.get('translation', '')
    if (not text or not text.strip() or region.get('skip') or region.get('manual_translation')
            or region.get('editorial_preserve') or region.get('sfx_hold') or CJK.search(text)
            or META.search(text) or len(text) > max(68, len(source)*6) or not re.search('[a-záéíóúüñ]', text, re.I)
            or any(ref.get('kind') == 'unresolved' for ref in region.get('name_evidence', ()))):
        return False
    if concise and (len(text) >= len(before) or len(text) < .48 * len(before)):
        return False
    if any(not term_present(term, text) for term in anchors(region, glossary)):
        return False
    if Counter(re.findall(r'\d+', source)) != Counter(re.findall(r'\d+', text)):
        return False
    if any(ch in before and ch not in text for ch in '♥♡★☆♪'):
        return False
    if 'さん' in source and re.search(r'\bseñor(?:ita|a)?\b', text, re.I) and not re.search(
            r'\bseñor(?:ita|a)?\b', before, re.I):
        return False
    if missing_negation(source, text) or japanese_review_flags(source, text) or disputed_person(region,text):
        return False
    return not checks(source, text, matching_terms(glossary, source))


def line_payload(region, glossary):
    scene = region.get('scene_line') or {}
    info = {'source': source_with_readings(region), 'draft': region.get('translation', '')}
    for input_name, output in (('alternative', 'alternative'), ('ocr_candidate', 'ocr_alternative'),
                               ('raw_ocr', 'initial_ocr')):
        if region.get(input_name) and region[input_name] not in (info['source'], info['draft']):
            info[output] = region[input_name][:300]
    if required := sorted(anchors(region, glossary)):
        info['protected'] = required
    if scene.get('evidence'):
        info['tentative_context'] = {k: scene[k] for k in ('speaker', 'listener', 'intent', 'emotion', 'follows','topic')
                                     if scene.get(k) and scene[k] != 'unknown'}
    if region.get('continuity'):
        info['sentence'] = region['continuity']['source']
    return info


def review_batch(model, regions, glossary, checks, *, context=(), concise=False, recheck=True):
    """Evaluate one complete sentence per turn, including joined pairs with distinct output IDs."""
    units, pairs = [], {}
    for region in regions:
        link = region.get('continuity')
        if not link or not link.get('source') or not link.get('translation'):
            units.append(region)
            continue
        token = digest(link)
        if token not in pairs:
            pairs[token] = []
            unit = {k:v for k,v in region.items() if k not in (
                'original_with_readings','raw_ocr','alternative','ocr_candidate','continuity')}
            unit.update(original=link['source'], translation=link['translation'])
            if link.get('protected'):
                unit['name_evidence'] = link['protected']
            units.append(unit)
        pairs[token].append(region)
    reports = _review_units(model, units, glossary, checks, context=context, concise=concise, recheck=recheck)
    for pair in pairs.values():
        report = reports[pair[0]['id']]
        link = pair[0]['continuity']
        parts = [r['translation'] for r in pair]
        split = None
        if len(pair)==2 and comparable(' '.join(parts))==comparable(link['translation']):
            split = split_translation(report['translation'],*pair) if report['translation']!=link['translation'] else parts
        if report['translation'] != link['translation'] and not split:
            report.update(decision='uncertain', reason='split_boundary', verified=False)
        for item, part in zip(pair, split or parts, strict=True):
            reports[item['id']] = report | {'region_id':item['id'],'translation':part,
                'full_sentence':report['translation'] if split else link['translation']}
    return reports


def _review_units(model, regions, glossary, checks, *, context=(), concise=False, recheck=True):
    index = {str(n): r for n, r in enumerate(corroborate_topics(regions), 1)}
    data = {k: line_payload(r, glossary) for k,r in index.items()}
    nearby = list(context)[:5]
    instructions = COMPARE if not concise else (
        'Give a shorter fluent Latin American Spanish version preserving ALL information, names and numbers. '
        'Quote source literally, put shorter version in meaning_es, set issue=literal and action=correct. '
        'If impossible keep the current draft with issue=faithful.')
    results = model.ask('concise' if concise else 'review', instructions, {'conversation': data, 'context': nearby},
                        record(**{i:JUDGMENT for i in index}), limit=min(1200, 160+len(index)*165))
    references = reconsider_people(model,index,results,nearby) if recheck and not concise else {}
    reports, candidates, comparisons = {}, {}, {}
    for key, r in index.items():
        item, source, draft = results[key], data[key]['source'], data[key]['draft']
        action, category = item['action'], item['issue']
        evidence = item['source_quote'].strip()
        report = {'region_id':r['id'], 'decision':action, 'category':category, 'evidence':evidence,
                  'verified':False, 'translation':draft, 'scene':r.get('scene_line', {}).get('scene'),
                  'context_ids':[other['id'] for other in regions if other['id'] != r['id']], 'model':model.model_path.name}
        reports[r['id']] = report
        if key in references:
            report['reference_check'] = references[key]
        if not grounded(evidence, source):
            report.update(decision='uncertain', reason='evidence')
            continue
        proposal = item['meaning_es'].strip()
        if action == 'alternative':
            if r.get('alternative'):
                proposal = r['alternative']
            else:
                report['decision'] = action = 'correct'
        identical = comparable(proposal) == comparable(draft)
        sound = safe_candidate(r, draft, glossary, checks)
        if disputed_person(r,draft):
            report['category'] = 'reference'
        if identical and sound and action == 'keep' and category == 'faithful':
            report.update(decision='keep', category='faithful', verified=True)
            continue
        if (action == 'keep' and category == 'faithful' and sound
                and not proposal):
            report['verified'] = True
            continue
        if action in ('ocr', 'context', 'uncertain'):
            continue
        if (not proposal or identical
                or not safe_candidate(r, proposal, glossary, checks, concise=concise)):
            if action == 'keep' and category == 'faithful' and sound:
                report.update(verified=True, reason='protected')
            else:
                report.update(decision='uncertain', reason='protected')
            continue
        chain = references.get(key,{})
        seed = [chain['topic_quote'],chain['name']] if chain.get('expanded') else [source,draft]
        prefer_a = int(digest(seed)[:4], 16) % 2 == 0
        options = [proposal, draft] if prefer_a else [draft, proposal]
        comparisons[key] = {'source': source, 'A': options[0], 'B': options[1]}
        if topic := r.get('scene_line',{}).get('topic'):
            comparisons[key]['possible_referent'] = topic
        candidates[key] = (proposal, 'A' if prefer_a else 'B', sound)
    if comparisons:
        policy = (VERIFY.replace('Equal variants = tie.', 'Among equally faithful variants select the shorter one.')
                  if concise else VERIFY + ' Never change phrasing just for variety. Preserve irony.')
        if any('possible_referent' in pair for pair in comparisons.values()):
            policy += (' Check the earlier location question. Prefer the option consistent with its topic. '
                       'Reject a switch to addressing the listener unless supported by the Japanese.')
        chains = {key for key in comparisons if references.get(key,{}).get('expanded')}
        confirmation = {}
        if chains:
            vote = conversation_vote(model, data, comparisons, nearby)
            # Changing the referent of an omitted argument is especially risky. A
            # position preference must not become a new fact about the characters.
            if any(vote[k]['better'] == candidates[k][1] and grounded(vote[k]['quote'], data[k]['source'])
                   for k in chains):
                swapped = {k:{'A':v['B'], 'B':v['A']} for k,v in comparisons.items()}
                confirmation = conversation_vote(model, data, swapped, nearby)
        else:
            vote = model.ask('compare', policy,
                             {'options':comparisons, 'context':[item['source'] for item in data.values()] + nearby[:2]},
                             record(**{i:BALLOT for i in comparisons}), limit=110*len(comparisons)+80)
        for key, (proposal, target, sound) in candidates.items():
            report, choice = reports[index[key]['id']], vote[key]
            report['comparison'] = choice
            report['candidate'] = proposal
            if key in chains and confirmation:
                reverse = confirmation[key]
                report['reverse_comparison'] = reverse
                if (choice['better'] == target and
                        (reverse['better'] != ('B' if target=='A' else 'A')
                         or not grounded(reverse['quote'], data[key]['source']))):
                    report.update(decision='uncertain', reason='order_disagreement')
                    continue
            if (choice['better'] == target and grounded(choice['quote'], data[key]['source'])
                    and (concise or not sound or report['category'] != 'faithful'
                         or localized_difference(data[key]['draft'],proposal)
                         or report['decision'] in ('correct','alternative'))):
                report.update(translation=proposal, verified=True, decision='alternative' if report['decision']=='alternative'
                              else 'correct', category='meaning' if report['category']=='faithful' else report['category'])
            elif sound and choice['better'] in ('A','B','tie') and grounded(choice['quote'], data[key]['source']):
                reason = 'broad_rewrite' if choice['better'] == target else 'previous_preferred'
                report.update(decision='keep', reason=reason, verified=True)
            else:
                report.update(decision='uncertain', reason='no_consensus')
    return reports
