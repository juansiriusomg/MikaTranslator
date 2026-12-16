"""Checkpointed editorial stages. Each stage exclusively owns the local inference server."""
from __future__ import annotations

from contextlib import contextmanager
import re
from time import monotonic

from . import imaging
from .editorial_style import apply_editorial
from .narrative import source_with_readings
from .scene_director import apply_scene, batches, can_join, digest, fragment, plan_scene, relevant_evidence, split_translation
from .scene_model import SceneModel, TranslationError, TranslationResourceError, choose_size
from .semantic_editor import review_batch, safe_candidate, residual_readings
from .language_checks import matching_terms


def enabled(options):
    return (options.get('mode') in ('quality', 'night') and options.get('target') == 'es'
            and options.get('backend') != 'marian' and options.get('editorial_enabled', True))


def stage_start(work, message):
    work.store.status(work.identifier, 'running', ('running',), message)


def release_ocr():
    clear = getattr(imaging._ocr_engine, 'cache_clear', None)
    if clear:
        clear()


@contextmanager
def session(work, options, diagnostics, title, *, vision=False, page=None):
    work.close_model()
    release_ocr()
    work.check()
    available = work.monitor.sample()['ram_free']
    if (not vision and title == 'Análisis narrativo' and options.get('editorial_model','auto') == 'auto'):
        size = choose_size(options | {'editorial_model':'2B'}, available) or choose_size(options, available)
    else:
        size = choose_size(options, available, vision=vision)
    if not size:
        raise TranslationResourceError(f'{title} sin modelo compatible disponible con {available} MiB libres.')
    model = SceneModel(options, size, vision=vision, checkpoint=work.check)
    started = monotonic()
    stage_start(work, f'Qwen3.5 {size} · {title}')
    work.editorial_engine = model
    interrupted = False
    try:
        with model:
            stage_start(work, f'Qwen3.5 {size} · {model.backend.upper()} · {title}')
            yield model
    except BaseException:
        interrupted = True
        raise
    finally:
        work.editorial_engine = None
        diagnostics.setdefault('editorial_calls', []).extend(model.calls)
        timings = diagnostics.setdefault('timings_s', {})
        timings[title] = round(timings.get(title, 0) + monotonic() - started, 3)
        if interrupted and page is not None:
            # Update the saved checkpoint, never serialize transient image layers or incomplete decisions.
            stored = work.store.page(work.identifier, page['number'])['diagnostics']
            stored.update(timings_s=timings,editorial_calls=diagnostics['editorial_calls'])
            work.store.checkpoint(work.identifier, page['number'], page['revision'], {'diagnostics':stored})


def originals(context, page_number, group):
    keys = {r['id'] for r in group}
    prior, later = [], []
    inside = False
    for number, key, text, _ in context:
        if number == page_number and key in keys:
            inside = True
            continue
        if number < page_number or (number == page_number and not inside):
            prior.append(text[:150])
        else:
            later.append(text[:150])
    return prior[-3:] + later[:3]


def failure(diagnostics, stage, error):
    note = f'{stage} · {error}'
    notes = diagnostics.setdefault('editorial_exceptions', [])
    if note not in notes:
        notes.append(note)


def _retry_stage(diagnostics, *stages):
    previous = diagnostics.get('editorial_exceptions', ())
    if previous:
        diagnostics['editorial_exceptions'] = [note for note in previous if note.partition(' · ')[0] not in stages]


def _eligible(region):
    return (not region.get('skip') and not region.get('editorial_preserve')
            and not region.get('sfx_hold') and not region.get('manual_translation')
            and region.get('translation_engine') not in ('Medidas conservadas', 'Glosario de la obra')
            and any(c.isalpha() for c in region.get('original', '')))


def _save(work, page, diagnostics, **kwargs):
    work.save(page, regions=page['regions'], diagnostics=diagnostics, **kwargs)


def direct(work, page, options):
    if page['phase'] not in ('ocr','translating'):
        return
    from .worker import _invariant_measurements, excluded, weak_art_ocr, _weak_english_mark, _page_language
    regions = page['regions']
    glossary = work.store.glossary(work.identifier)
    apply_editorial(regions, options, glossary=glossary)
    if not enabled(options):
        work.save(page, regions=regions)
        return
    diag = dict(page.get('diagnostics') or {})
    _retry_stage(diag, 'Director narrativo', 'Escena')
    number = page['number']
    context = work.context(page, options, glossary)
    page_language = _page_language(regions, options)
    todo = [r for r in regions if _eligible(r) and r['original'] not in glossary and not excluded(r, options)
            and not _invariant_measurements(r['original'], r.get('language'))
            and not weak_art_ocr(r, options, glossary) and not _weak_english_mark(r, page_language)
            and r.get('editorial', {}).get('category') not in ('symbol','non_text')]
    if not todo:
        diag['scenes'] = []
        _save(work, page, diag)
        return
    old = diag.get('scenes', [])
    indexed = {s['input_hash']:s for s in old if 'input_hash' in s}
    plans = []
    prior = work.store.scene_history(work.identifier, number)
    notes = [item['description'][:180] for item in work.store.narrative_notes(work.identifier, number)]
    # Look ahead one line for a possible cross-page sentence. The next page is never written here.
    following = None
    if todo[-1] is regions[-1] and work.store.nearby_pages(work.identifier, number+1, number+1):
        nxt = work.store.page(work.identifier, number+1)
        if nxt['regions'] and nxt.get('chapter') == page.get('chapter'):
            candidate = nxt['regions'][0]
            if (fragment(todo[-1], candidate) and not candidate.get('translation') and _eligible(candidate)
                    and not excluded(candidate,options) and candidate['original'] not in glossary):
                following = dict(candidate, id=f"p{number+1}:{candidate['id']}")
                todo.append(following)
    size = min(8, max(2, int(options.get('scene_batch', 6))))
    if work.monitor.sample()['ram_free'] < 5500:
        size = min(size, 4)
    for group in batches(todo, size):
        near = originals(context, number, group)
        quotes = relevant_evidence(prior, [r['original'] for r in group])
        fingerprint = digest([[(r['id'],source_with_readings(r),r.get('panel_id')) for r in group],
                              [(r.get('speaker_id'),r.get('recipient_id')) for r in group],
                              near, quotes, notes, options.get('characters'), options.get('editorial_model')])
        plans.append((group,near,quotes,fingerprint))
    diag['scenes'] = [indexed[h] for *_,h in plans if h in indexed]
    if len(diag['scenes']) < len(plans):
        try:
            with session(work, options, diag, 'Análisis narrativo',page=page) as model:
                for group, near, quotes, fingerprint in plans:
                    if fingerprint in indexed:
                        continue
                    try:
                        scene = plan_scene(model, number, group, nearby=near, characters=options.get('characters') or (),
                                           notes=notes, facts=quotes)
                        if following and following in group:
                            scene['pages'].append(number+1)
                            scene['lines'][following['id']]['page'] = number+1
                        scene.update(input_hash=fingerprint, model=model.model_path.name)
                        diag['scenes'].append(scene)
                        indexed[fingerprint] = scene
                        _save(work, page, diag)
                    except TranslationError as error:
                        failure(diag, 'Escena', error)
        except TranslationError as error:
            failure(diag, 'Director narrativo', error)
    for region in todo:
        for key in ('scene_line','scene_hints','visual_directive','join_next'):
            region.pop(key, None)
    for group, _, _, token in plans:
        if token in indexed:
            apply_scene(indexed[token], group)
    apply_editorial(regions, options, glossary=glossary)
    adjacent = [*regions, *([following] if following else [])]
    for left,right in zip(adjacent,adjacent[1:]):
        if left.get('join_next') or left.get('translation') or right.get('translation'):
            continue
        if (can_join(left, right) and not excluded(left, options) and not excluded(right, options)
                and not any(r['original'] in glossary for r in (left,right))):
            left['join_next'] = {'id': right['id'], 'source': right['original'], 'language': right['language']}
    if number > 1:
        previous = work.store.page(work.identifier, number-1)
        carry = previous['diagnostics'].get('outgoing_sentence')
        first = regions[0]
        if (carry and previous['phase'] in ('done','review') and _eligible(first) and not excluded(first,options)
                and previous.get('chapter') == page.get('chapter')
                and carry['id']==first['id'] and first['original']==carry['source'] and not first.get('translation')
                and not first.get('refresh_translation') and first['original'] not in glossary
                and previous['regions'] and carry['anchor']==previous['regions'][-1].get('translation')
                and fragment(previous['regions'][-1],first)
                and (not carry.get('target_hash') or carry['target_hash']==_turn_key(first))
                and previous['regions'][-1].get('continuity') == carry['continuity']):
            first.update(translation=carry['translation'], translated_from=first['original'],
                         initial_translation=carry['translation'], translation_engine=carry['engine'],
                         continuity=carry['continuity'], review=[])
    _save(work, page, diag)


def _turn_key(region):
    return digest([region['id'], source_with_readings(region), region.get('speaker_id'),
                   region.get('recipient_id'),region.get('language'),region.get('kind')])


def joint_translation(work, page, region, model, options, neighbors, glossary, character_options):
    from .worker import review_flags
    link = region.get('join_next')
    if not link or model.backend == 'marian' or region.get('manual_translation'):
        return False
    cross = link['id'].startswith(f"p{page['number']+1}:")
    if cross:
        following = work.store.page(work.identifier,page['number']+1)
        if (not following['regions'] or following.get('chapter')!=page.get('chapter')
                or following['regions'][0]['id']!=link['id'].split(':',1)[1]):
            return False
        right = following['regions'][0].copy()
    else:
        right = next((r for r in page['regions'] if r['id']==link['id']), None)
    if (not right or right.get('translation') or not fragment(region,right)
            or right['original'] != link['source'] or right['original'] in glossary):
        return False
    separator = '' if region['language']=='ja' else ' '
    source = source_with_readings(region).rstrip('…⋯.―—- \n') + separator + source_with_readings(right).lstrip('…⋯.―—- \n')
    terms = matching_terms(glossary, source)
    joined = model.translate(source, region['language'], options['target'], neighbors, terms, **character_options)
    if (model.last_warnings or review_flags(source, joined, terms)
            or not safe_candidate({'original': source}, joined, terms, review_flags)):
        return False
    parts = split_translation(joined, region, right)
    if not parts:
        return False
    info = {'source':source, 'span':[region['id'],link['id']], 'page':page['number'], 'translation':joined,
            'protected':getattr(model,'last_name_evidence',[]) or []}
    for item,part in zip((region,right),parts,strict=True):
        item.update(translation=part, initial_translation=part, translated_from=item['original'],
                    translation_engine=model.model_path.name, continuity=info, review=[])
        item.pop('refresh_translation',None)
    if cross:
        page['diagnostics']['outgoing_sentence'] = {'id':right['id'], 'source':right['original'], 'anchor':parts[0],
            'translation':parts[1], 'continuity':info, 'engine':model.model_path.name, 'target_hash':_turn_key(right)}
    _save(work, page, page['diagnostics'])
    return True


def _review_key(r, glossary):
    return digest([r['original'],r.get('translation'),r.get('alternative'),r.get('scene_line'),glossary,
                   r.get('name_evidence'),r.get('ocr_candidate'),r.get('continuity'),r.get('reference_option'),_turn_key(r)])


def _apply_reviews(group, records, glossary):
    """Validate each new part and commit a joined sentence as an indivisible change."""
    from .worker import review_flags, japanese_review_flags

    by_id = {r['id']:r for r in group}
    changes, rejected = {}, set()
    for r in group:
        item = records[r['id']]
        if not item['verified'] or item['translation'] == r['translation']:
            continue
        local = matching_terms(glossary, r['original'])
        flags = review_flags(r['original'],item['translation'],local)
        if r.get('language')=='ja':
            flags.extend(japanese_review_flags(r['original'],item['translation']))
        span = r.get('continuity',{}).get('span') or [r['id']]
        if set(flags)-set(r.get('review',())) or not all(key in by_id and records[key]['verified'] for key in span):
            rejected.update(span)
        else:
            changes[r['id']] = flags
    for r in group:
        item = records[r['id']]
        if r['id'] in rejected:
            item.update(verified=False,translation=r['translation'],decision='uncertain',reason='roles')
            item.pop('full_sentence',None)
        else:
            if r['id'] in changes:
                item['previous'] = r['translation']
                r.update(translation=item['translation'],review=changes[r['id']])
            if item.get('full_sentence') and r.get('continuity'):
                r['continuity'] = r['continuity'] | {'translation':item['full_sentence']}
        item['input_hash'] = _review_key(r,glossary)
        r['semantic_review'] = item


def _run_review(work, page, options, engine, reports, context, glossary, diagnostics):
    from .worker import review_flags
    number = page['number']
    size = min(7,max(2,int(options.get('scene_batch',6))))
    groups = list(batches(reports, size, max_chars=850))
    while groups:
        group = groups.pop(0)
        near = originals(context, number, group)
        try:
            records = review_batch(engine, group, glossary, review_flags, context=near,
                                   recheck=options.get('editorial_retries',1)>0)
            more = [r for r in group if records[r['id']]['decision']=='context']
            if more and options.get('editorial_retries',1)>0:
                quotes = relevant_evidence(work.store.scene_history(work.identifier,number),
                                           [r['original'] for r in more])
                if quotes:
                    records.update(review_batch(engine,more,glossary,review_flags,context=quotes+near,recheck=False))
        except TranslationError as error:
            if len(group)>1 and engine.pid:
                half = len(group)//2
                groups[:0] = [group[:half],group[half:]]
                continue
            failure(diagnostics,'Revisión bilingüe',error)
            continue
        _apply_reviews(group, records, glossary)
        _save(work,page,diagnostics)


def _retry_ocr(work, page, options, diagnostics):
    from .coverage_recovery import _regions_in_view, _iou
    remaining = min(12, max(0, options.get('recovery_budget',3)))
    requested = [r for r in page['regions'] if r.get('semantic_review',{}).get('decision')=='ocr'
                 and not r.get('manual') and _eligible(r) and not r.get('ocr_second_pass') and r.get('box')]
    if not requested or not remaining:
        return False
    changed = False
    stage_start(work,'OCR localizado · segunda lectura')
    with work.load(page['ref']) as image:
        for r in requested[:remaining]:
            work.check()
            r['ocr_second_pass'] = True
            views = []
            for alternate in (False,True):
                found = _regions_in_view(image,r['box'],options['direction'],r.get('language','auto'),alternate)
                readings = [t['original'] for t in found if _iou(t['box'],r['box'])>=.64 and
                            (t.get('confidence') or 0) >= .90 and t.get('original')]
                if len(readings)==1:
                    views.extend(readings)
            if len(views)==2 and views[0]==views[1] and views[0]!=r['original'] and not r.get('continuity'):
                r['ocr_candidate'] = views[0]
                if (r.get('confidence') or 0) < .80 and not r.get('name_evidence'):
                    r.setdefault('raw_ocr',r['original'])
                    r.update(original=views[0], refresh_translation=True,
                             ocr_recovery={'code':'semantic_reread','corroborating_views':2})
                    changed = True
    release_ocr()
    if changed:
        _save(work,page,diagnostics,phase='ocr')
    return changed


def review(work, page, options):
    from .worker import excluded
    if page['phase'] not in ('translated','revising'):
        return
    diagnostics = dict(page.get('diagnostics') or {})
    if not enabled(options):
        if page['phase']=='revising':
            work.save(page,phase='translated')
        return
    glossary = work.store.glossary(work.identifier)
    eligible = [r for r in page['regions'] if r.get('translation') and _eligible(r) and not excluded(r,options)]
    pending = [r for r in eligible if r.get('semantic_review',{}).get('input_hash') != _review_key(r,glossary)]
    if pending:
        _retry_stage(diagnostics, 'Revisión bilingüe','Relectura')
        diagnostics.pop('semantic',None)
        for r in pending:
            r.pop('semantic_review', None)
        _save(work,page,diagnostics,phase='revising')
        work.close_model()
        context = work.context(page,options,glossary)
        from .worker import review_flags, japanese_review_flags
        for r in pending:
            if r.get('language')!='ja':
                continue
            evidence = work.store.reading_context(work.identifier,r['original']) + originals(context,page['number'],[r])
            if recovered := residual_readings(r,evidence,glossary,options.get('characters') or ()):
                local = matching_terms(glossary, r['original'])
                flags = [flag for flag in r.get('review',()) if flag!='Se conservan caracteres del idioma original.'
                         and not any(flag.startswith('Confirma la lectura de «'+item['alias']+'»') for item in recovered)]
                r['review'] = list(dict.fromkeys(flags + review_flags(r['original'],r['translation'],local)
                    + japanese_review_flags(r['original'],r['translation'])))
        try:
            with session(work, options, diagnostics, 'Revisión bilingüe',page=page) as engine:
                _run_review(work,page,options,engine,pending,context,glossary,diagnostics)
        except TranslationError as error:
            failure(diagnostics,'Revisión bilingüe',error)
        try:
            if options.get('editorial_retries',1)>0 and _retry_ocr(work,page,options,diagnostics):
                return
        except (OSError,ValueError,RuntimeError) as exc:
            failure(diagnostics,'Relectura',type(exc).__name__)
    diagnostics['semantic'] = {'eligible':len(eligible),
        'evaluated':sum(bool(r.get('semantic_review')) for r in eligible),
        'verified':sum(bool(r.get('semantic_review',{}).get('verified')) for r in eligible),
        'changed':sum('previous' in r.get('semantic_review',{}) for r in eligible)}
    _save(work,page,diagnostics,phase='translated')


def _checkpoint_visual(work, page, diagnostics):
    """Persist completed model decisions without publishing any unaudited pixels or layers."""
    stored = work.store.page(work.identifier, page['number'])['diagnostics']
    for key in ('visual_revision', 'visual_attempts', 'visual_direction', 'concise_input',
                'editorial_exceptions', 'editorial_calls', 'timings_s'):
        if key in diagnostics:
            stored[key] = diagnostics[key]
        else:
            stored.pop(key, None)
    # A concise proposal is carried in the region. The published translation
    # changes only if supervise_page independently accepts its layout.
    _save(work, page, stored)


def visual_pass(work, options, diagnostics, original, output, layers, *, page=None):
    from .visual_direction import candidates, advise, semantic_context
    from .worker import review_flags
    ranked = candidates(layers, diagnostics)
    difficult = [e['region_id'] for e in diagnostics.get('composition', ()) if e.get('request_concise')]
    concise = [r for r in layers if r['id'] in difficult and r.get('translation') and _eligible(r)
               and not r.get('continuity') and not r.get('concise_translation')]
    # An explicit recompose or edit increments the page revision. A pause, an
    # automatic OCR recovery or a checkpoint must not replenish its budget.
    if page is not None and diagnostics.get('visual_revision') != page.get('revision'):
        diagnostics['visual_revision'] = page.get('revision')
        diagnostics['visual_attempts'] = []
    attempts = diagnostics.setdefault('visual_attempts', [])
    limit = options.get('visual_budget',1)
    requested = bool(ranked and ranked[0][0] >= 2 and limit > 0)
    fingerprint = digest([options.get('editorial_model', 'auto'),
                          [[r['id'],r.get('original'),r.get('translation'),r.get('box'),r.get('font_size'),
                            r.get('kind'),r.get('offset_x'),r.get('offset_y'),r.get('editorial',{}).get('category'),
                            semantic_context(r)]
                           for _,r in ranked],
                          diagnostics.get('composition',[]), diagnostics.get('render',[])])
    previous = diagnostics.get('visual_direction',{})
    if not ranked or ranked[0][0] < 2:
        _retry_stage(diagnostics, 'Dirección visual')
    if not difficult:
        _retry_stage(diagnostics, 'Ajuste de extensión')
    cached = requested and previous.get('image') and previous.get('input_hash') == fingerprint
    suggestions = []
    if cached:
        _retry_stage(diagnostics, 'Dirección visual')
        suggestions = previous.get('suggestions',[])
    else:
        diagnostics.pop('visual_direction', None)
    vision = requested and not cached and len(attempts) < limit and fingerprint not in attempts
    if vision and not choose_size(options,work.monitor.sample()['ram_free'],vision=True):
        failure(diagnostics,'Dirección visual','Visión sin modelo, proyector o memoria suficientes. Se usó la auditoría local.')
        vision = False
    shorten = bool(concise and options.get('editorial_retries',1) and options.get('supervision_retries',3)
                   and diagnostics.get('concise_input') != fingerprint)
    if not vision and not shorten:
        return suggestions
    stage = 'Dirección visual' if vision else 'Ajuste de extensión'
    try:
        with session(work,options,diagnostics,'Supervisión visual' if vision else 'Ajuste de extensión',
                     vision=vision,page=page) as model:
            if vision:
                try:
                    suggestions = advise(model, original, output, ranked, diagnostics)
                except TranslationError as error:
                    failure(diagnostics,'Dirección visual',error)
                else:
                    _retry_stage(diagnostics, 'Dirección visual')
                    diagnostics['visual_direction'] = {'model':model.model_path.name, 'suggestions':suggestions,
                                                       'input_hash':fingerprint, 'image':True}
                # A rejected reply spent one attempt. A pause while waiting for
                # a reply did not finish that attempt and can safely resume it.
                attempts.append(fingerprint)
            if shorten:
                stage = 'Ajuste de extensión'
                glossary = work.store.glossary(work.identifier)
                for group in batches(concise[:options.get('supervision_retries',3)],4):
                    reports = review_batch(model,group,glossary,review_flags,concise=True)
                    for r in group:
                        report = reports[r['id']]
                        if report['verified'] and report['decision']=='correct':
                            r['concise_translation'] = report['translation']
                            r['concise_review'] = report
                _retry_stage(diagnostics, stage)
                diagnostics['concise_input'] = fingerprint
    except TranslationError as error:
        failure(diagnostics,stage,error)
    finally:
        if page is not None and page.get('phase') == 'rendering':
            _checkpoint_visual(work, page, diagnostics)
    return suggestions
