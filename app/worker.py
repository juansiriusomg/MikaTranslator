from __future__ import annotations

import argparse
import re
import time
import uuid
from pathlib import Path
import shutil

from . import imaging, editorial_pipeline as editorial
from .characters import cast_context
from .editorial_style import repeated_graphic
from .language_checks import japanese_review_flags, matching_terms, term_present
from .narrative import contextual_translation, cues, memory_snippets, source_with_readings
from .repair_cache import RepairCache
from .review_summary import ISSUES
from .resources import Monitor, lower_priority
from .scene_checks import explicit_reading, translate_reading
from .store import PROFILES, Store, source_files, source_fingerprint
from .translation import (DEFAULT_JAPANESE_MODEL, TranslationError, TranslationResourceError,
                          Translator, contextual_english_glossary, strip_response_labels)


class Interrupted(Exception):
    pass


class ResourcePause(Interrupted):
    pass


class PageChanged(Interrupted):
    pass


class SourceChanged(Exception):
    pass


def excluded(region, options):
    key = {'sfx': 'translate_sfx', 'sign': 'translate_signs', 'note': 'translate_notes',
           'decorative': 'translate_decorative'}.get(region.get('kind'))
    return key is not None and not options.get(key, True)



_WEAK_ART_OCR_WARNING = ('OCR breve con baja confianza sobre una ilustración. Se conservó el recorte original. '
                         'Corrige el OCR o usa Retraducir en esa región.')


def weak_art_ocr(region, options, glossary):
    """Avoid treating a tiny unsupported Latin reading as Japanese outside a balloon."""
    if (options.get('source') != 'ja' or region.get('language') != 'ja'
            or region.get('kind') != 'art_text' or region.get('background') != 'complex'
            or region.get('panel_id') is not None or region.get('detected_style')
            or region.get('manual') or region.get('manual_translation') or 'request_alternative' in region
            or len(region.get('glyph_boxes') or ()) != 1):
        return False
    confidence = region.get('confidence')
    original = (region.get('original') or '').strip()
    if (not isinstance(confidence, (int, float)) or not 0 <= confidence < .55 or not re.fullmatch(r'[ -~]{1,4}', original)
            or not any(character.isalnum() for character in original)):
        return False
    raw = region.get('raw_ocr', region.get('original'))
    if (raw != region.get('original') or original in glossary or original in (options.get('sfx_overrides') or {})):
        return False
    folded = original.casefold()
    if any(value.casefold() == folded for record in (options.get('characters') or ())
           for value in (record.get('name') or '', *record.get('aliases', ()))):
        return False
    alternate = (region.get('ocr_candidate') or '').strip()
    return alternate.casefold() != folded


def _retained_weak_ocr(region):
    return not region.get('translation') and _WEAK_ART_OCR_WARNING in (region.get('review') or ())


_MEASUREMENT = re.compile(
    r'[+−-]?\d+(?:[.,]\d+)?(?:\s*(?:%|°[cf]?|µg|mg|g|kg|mm|cm|km|m|ml|l|ms|s|min|h|hz|bpm))?',
    re.IGNORECASE,
)


_NUMERIC_LAYOUT = re.compile(r'[\d\s.,:+−*×÷=/%()\[\]–-]+')
_EQUATION_ROW = re.compile(r'[A-Za-z]{1,8}\s*=\s*[+−-]?\d[\d.,&+\s*/−-]*')


def _invariant_measurements(text, source_language='auto'):
    if not any(character.isdecimal() for character in text):
        return False
    if _NUMERIC_LAYOUT.fullmatch(text):
        return True
    values = text.strip().splitlines()
    formula_count = sum(bool(_EQUATION_ROW.fullmatch(value.strip())) for value in values)
    if formula_count >= 2:
        # A short OCR fragment between numeric cells may belong to a different column.
        # Keep mixed cells fixed, but let complete sentences through for translation.
        return all(_EQUATION_ROW.fullmatch(value.strip()) or re.fullmatch(r'[A-Za-z]*\d+\w*', value.strip())
                   or re.fullmatch(r'[A-Za-z]{1,8}\s*=\s*\d+[A-Za-z]+', value.strip()) for value in values)
    if any(re.fullmatch(r'[Oo○]{3,}', value.strip()) for value in values):
        return all(_NUMERIC_LAYOUT.fullmatch(value) or re.fullmatch(r'[Oo0○]{3,}', value.strip()) for value in values)
    measurements = [bool(_MEASUREMENT.fullmatch(value.strip(' ()[]='))) for value in values]
    if not any(measurements):
        return False
    isolated_marks = source_language == 'en' or sum(measurements) >= 2
    return all(numeric or re.fullmatch(r'[A-Z]', value.strip(), re.ASCII)
               or (isolated_marks and len(value.strip()) == 1)
               for numeric, value in zip(measurements, values, strict=True))


def _measurement_language(region, page_language):
    confidence = region.get('confidence')
    if page_language == 'en' and isinstance(confidence, (float, int)) and confidence < .7:
        return 'en'
    return region.get('language') or page_language


def _page_language(regions, options):
    source = options.get('source', 'auto')
    if source != 'auto':
        return source
    confirmed = [r.get('language') for r in regions if len(r.get('original', '').split()) >= 3
                 and (r.get('confidence') or 0) >= .80]
    if len(confirmed) >= 3 and confirmed.count('en') >= .75 * len(confirmed):
        return 'en'
    return source


def _separate_fractional_tail(regions, detection):
    """Keep a detached decimal line in its original position and ink."""
    separated = []
    groups = {group['region_id']: group for group in detection.get('groups', [])}
    for region in regions:
        raw = region.get('original', '')
        lines = raw.splitlines()
        boxes = region.get('glyph_boxes', [])
        polygons = region.get('polygons', [])
        if not (region.get('language') == 'en' and not region.get('vertical') and not region.get('manual')
                and len(lines) == len(boxes) == len(polygons) >= 2
                and polygons[-2] and polygons[-1]
                and re.search(r'\d[.,]\d', lines[-1]) and _MEASUREMENT.fullmatch(lines[-1].strip())
                and any(re.search(r'[A-Za-z]{2,}', line) for line in lines[:-1])):
            separated.append(region)
            continue
        body_box, amount_box = boxes[-2:]
        if body_box[1] >= amount_box[1] or body_box[3] >= amount_box[3]:
            separated.append(region)
            continue
        edge = (body_box[3] + amount_box[1]) // 2 if amount_box[1] < body_box[3] else amount_box[1]
        body_boxes = [*boxes[:-2], [*body_box[:3], min(body_box[3], edge)]]
        amount_box = [amount_box[0], edge, *amount_box[2:]]
        body_polygons = [*polygons[:-2], [[x, min(y, edge)] for x, y in polygons[-2]]]
        amount_polygon = [[x, max(y, edge)] for x, y in polygons[-1]]
        paragraph = '\n'.join(lines[:-1])
        body_bounds = [min(box[0] for box in body_boxes), min(box[1] for box in body_boxes),
                       max(box[2] for box in body_boxes), max(box[3] for box in body_boxes)]
        metadata = {key: value for key, value in region.items() if key not in
                    ('ocr_candidate', 'ocr_candidate_engine', 'ocr_first_pass', 'ocr_secondary_status')}
        readings = region.get('raw_ocr', raw).splitlines()
        if len(readings) != len(lines):
            readings = lines
        separated.append(metadata | {'original': paragraph, 'raw_ocr': '\n'.join(readings[:-1]), 'box': body_bounds,
                                     'glyph_boxes': body_boxes, 'polygons': body_polygons})
        amount = lines[-1].strip()
        amount_id = f"{region['id']}-amount"
        separated.append(metadata | {'id': amount_id, 'original': amount, 'raw_ocr': readings[-1],
                                     'box': amount_box, 'glyph_boxes': [amount_box], 'polygons': [amount_polygon]})
        group = groups.get(region['id'])
        if group and len(group.get('detection_ids', [])) == len(lines):
            ids = group['detection_ids']
            group.update(box=body_bounds, detection_ids=ids[:-1])
            detection['groups'].append(group | {'region_id': amount_id, 'box': amount_box, 'detection_ids': ids[-1:]})
    return separated


def _weak_english_mark(region, page_language):
    original = region.get('original', '').strip()
    confidence = region.get('confidence')
    return (page_language == 'en' and isinstance(confidence, (float, int)) and confidence < .60
            and bool(re.fullmatch(r'[B-HJ-Zb-hj-z]', original))
            and region.get('raw_ocr', original) == original
            and (region.get('ocr_candidate') or '').strip().casefold() != original.casefold()
            and not region.get('manual') and not region.get('manual_translation')
            and 'request_alternative' not in region)


def _same_visibility(original, translation):
    before = ' '.join(original.casefold().split()).strip(' .!?…')
    after = ' '.join(translation.casefold().split()).strip(' .!?…')
    return bool(before) and (before == after or len(before) == 1 and after == f'[{before}]')


_LATAM_REGISTER = 'Comprueba el tratamiento plural en español latinoamericano.'
_PENINSULAR_PLURAL = re.compile(r'\b(?:vosotr[oa]s|vuestr[oa]s?)\b', re.IGNORECASE)


def review_flags(original, translated, glossary=None):
    if not translated.strip():
        return ['Traducción vacía.']
    problems = []
    if (_PENINSULAR_PLURAL.search(translated) and not _PENINSULAR_PLURAL.search(original)
            and not any(_PENINSULAR_PLURAL.search(term) for term in (glossary or {}).values())):
        problems.append(_LATAM_REGISTER)
    source_numbers = set(re.findall(r'\d+', original))
    if source_numbers - set(re.findall(r'\d+', translated)):
        problems.append('Comprueba los números del original.')
    if len(translated) > max(85, 7 * len(original)):
        problems.append('Traducción inusualmente extensa.')
    sentence_endings = r'[。！？]+|[.!?]+(?=[\s\"”»]|$)'
    total_original = len(re.findall(sentence_endings, original))
    total_translated = len(re.findall(sentence_endings, translated))
    if total_original >= 2 and total_translated < total_original and len(translated) < len(original) * 0.8:
        problems.append('Posible omisión de una frase. Compara el diálogo completo.')
    if re.search(r'[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]', translated):
        problems.append('Se conservan caracteres del idioma original.')
    if translated.casefold().strip(' .!?…') == original.casefold().strip(' .!?…') and len(original.split()) >= 3:
        problems.append('El resultado coincide con el original.')
    masculine = bool(re.search(r'\bhe\b|\bhim\b|彼(?!女)', original, re.IGNORECASE))
    feminine = bool(re.search(r'\bshe\b|\bher\b|彼女', original, re.IGNORECASE))
    explicit_m = bool(re.search(r'\bél\b', translated, re.IGNORECASE))
    explicit_f = bool(re.search(r'\bella\b', translated, re.IGNORECASE))
    if (masculine and not feminine and explicit_f and not explicit_m) or (feminine and not masculine and explicit_m and not explicit_f):
        problems.append('Posible cambio de género en un pronombre explícito.')
    if any(term and not term_present(term, translated) for term in (glossary or {}).values()):
        problems.append('Comprueba un término del glosario que no aparece en el resultado.')
    return problems


def model_review(original, translated, glossary, model, target):
    checks = review_flags(original, translated, glossary) if target == 'es' else []
    warnings = getattr(model, 'last_warnings', ()) if model is not None else ()
    evidence = getattr(model, 'last_name_evidence', ()) if model is not None else ()
    return list(dict.fromkeys([*checks, *warnings])), list(evidence)


def _with_duration(diagnostics, stage, started):
    timings = dict(diagnostics.get('timings_s', {}))
    timings[stage] = round(time.monotonic() - started, 3)
    return diagnostics | {'timings_s': timings}


class Work:
    def __init__(self, store, identifier):
        self.store = store
        self.identifier = identifier
        self.job = store.project(identifier)
        self.path = Path(self.job['source'])
        self.translator = None
        self.editorial_engine = None
        self.translation_config = None
        self.translation_source = None
        self.monitor = Monitor()
        self.repair_cache = RepairCache(self.store.directory / 'reparaciones')
        self.pressure = 0
        self.pressure_reason = ''
        self.last_sample = 0
        self.source_stats = {}
        self.model_load_seconds = 0.0

    @staticmethod
    def stat_key(path):
        stat = path.stat()
        return stat.st_size, stat.st_mtime_ns

    def validate_source(self):
        refs = [page['ref'] for page in self.store.pages(self.identifier)]
        try:
            paths = source_files(self.path, refs)
            snapshot = {path: self.stat_key(path) for path in paths}
            if source_fingerprint(self.path, refs) != self.job['fingerprint']:
                raise SourceChanged()
            if any(self.stat_key(path) != stats for path, stats in snapshot.items()):
                raise SourceChanged()
            self.source_stats = snapshot
        except (OSError, ValueError):
            raise SourceChanged() from None

    def load(self, ref):
        try:
            path = source_files(self.path, [ref])[0]
            if self.source_stats.get(path) != self.stat_key(path):
                raise SourceChanged()
        except (OSError, ValueError):
            raise SourceChanged() from None
        return imaging.load_page(self.path, ref, native_scan=self.job['options'].get('native_scan', False))

    def check(self):
        job = self.store.project(self.identifier)
        if job['status'] != 'running':
            raise Interrupted()
        options = job['options']
        now = time.monotonic()
        if now - self.last_sample >= 2:
            metrics = self.monitor.sample()
            ram = metrics['ram_free']
            temp = metrics['gpu_temperature'] or 0
            vram = metrics['vram_free']
            gpu_active = any(engine is not None and engine.backend == 'vulkan'
                             for engine in (self.translator, self.editorial_engine))
            # The launch reserve includes the model's allocation. Running protection uses
            # the same critical RAM and recovery margins as the desktop monitor.
            limits = []
            if ram < 1800:
                limits.append(f'{ram} MiB de RAM libre')
            if temp >= 87:
                limits.append(f'GPU a {temp} °C')
            if gpu_active and vram is not None and vram < 300:
                limits.append(f'{vram} MiB de VRAM libre')
            if limits:
                self.pressure += 1
                self.pressure_reason = ', '.join(limits)
            elif ram >= 2150 and temp <= 82 and (not gpu_active or vram is None or vram >= 450):
                self.pressure = 0
                self.pressure_reason = ''
            self.last_sample = now
            if self.pressure >= 2:
                raise ResourcePause(f'Pausa automática para liberar recursos. Última lectura de presión · {self.pressure_reason}.')
        return options

    def close_model(self):
        translator, self.translator = self.translator, None
        self.translation_config = None
        self.translation_source = None
        if translator is not None:
            translator.__exit__(None, None, None)

    def model(self, options, source, target):
        from .translation import LightTranslator

        mode, backend = options['mode'], options['backend']
        base = PROFILES[mode]
        keys = ('threads', 'context_tokens', 'memory_floor_mib', 'vram_floor_mib')
        requested = {key: options.get(key) or base[key] for key in keys}
        unresolved = source in ('', 'auto', 'unknown', 'und')
        route_source = self.translation_source if unresolved and self.translator is not None else source
        use_japanese_route = route_source == 'ja' and target == 'es'
        japanese_model = options.get('ja_model_path') if use_japanese_route else None
        general_model = options.get('model_path')
        preferred = (use_japanese_route and mode in ('quality', 'night') and backend != 'marian'
                     and not (japanese_model or general_model) and DEFAULT_JAPANESE_MODEL.is_file())
        if preferred:
            japanese_model = str(DEFAULT_JAPANESE_MODEL)
        layers = options.get('gpu_layers')
        if preferred and layers is None:
            layers = 18
        requested.update(mode=mode, backend=backend, model_path=japanese_model or general_model or '',
                         translation_format=options.get('ja_translation_format') if use_japanese_route else None,
                         gpu_layers=layers,
                         light_memory_floor_mib=max(2100, options.get('light_memory_floor_mib') or 2200))

        loaded = self.translator
        if loaded is not None and loaded.pid is not None and requested == self.translation_config:
            if loaded.backend != 'marian' or LightTranslator.supports(source, target):
                self.translation_source = route_source
                return loaded

        if backend == 'marian' and not LightTranslator.supports(source, target):
            raise TranslationResourceError('El motor ligero instalado requiere un origen japonés o inglés y destino español.')

        # Only a real load consults the launch reserve. Never pick a new plan using a RAM
        # reading that already includes the resident model or an estimate of its cost.
        self.close_model()
        available = self.monitor.sample()['ram_free']
        config = requested.copy()
        use_light = backend == 'marian' or (
            backend == 'auto' and mode != 'quality' and not requested['model_path']
            and (mode == 'light' or available < requested['memory_floor_mib'])
            and LightTranslator.supports(source, target)
        )
        if use_light:
            config['backend'] = 'marian'
        elif backend == 'auto':
            if available < 5500:
                config['backend'] = 'cpu'
            if mode != 'quality' and available < requested['memory_floor_mib'] + 650:
                if not options.get('context_tokens'):
                    config['context_tokens'] = min(1024, config['context_tokens'])
                if not options.get('threads'):
                    config['threads'] = min(3, config['threads'])

        floor = config['light_memory_floor_mib'] if use_light else config['memory_floor_mib']
        if available < floor:
            raise ResourcePause(f'Hay {available} MiB de RAM libre. Cargar el modelo requiere {floor} MiB. Reanuda cuando haya margen.')
        translator = LightTranslator(config) if use_light else Translator(config)
        started = time.monotonic()
        translator.__enter__()
        self.model_load_seconds += time.monotonic() - started
        self.translator, self.translation_config = translator, requested
        self.translation_source = route_source
        engine = ('OPUS-MT · modo ligero, sin contexto narrativo' if use_light
                  else f'{translator.model_path.name} · {translator.backend.upper()}')
        self.store.status(self.identifier, 'running', ('running',), engine)
        return translator

    def save(self, page, **changes):
        if not self.store.checkpoint(self.identifier, page['number'], page['revision'], changes):
            raise PageChanged()
        page.update(changes)

    def recognize(self, page, options, image=None):
        if page['phase'] not in ('pending', 'detecting'):
            return
        self.close_model()
        started = time.monotonic()
        self.store.status(self.identifier, 'running', ('running',), 'Detección y OCR local')
        self.save(page, phase='detecting')
        detection = {}
        try:
            original = image if image is not None else self.load(page['ref'])
            hybrid = options['mode'] in ('balanced', 'quality', 'night')
            regions = imaging.detect_regions(original, options['direction'], options['source'],
                                             secondary_ocr=options.get('secondary_ocr', False),
                                             hybrid=hybrid, trace=detection, checkpoint=self.check if hybrid else None)
            if hybrid:
                from .editorial_style import mark_repeated_strokes
                regions = _separate_fractional_tail(regions, detection)
                detection['repeated_graphics'] = mark_repeated_strokes(original,regions)
                if self.path.suffix.lower() == '.pdf':
                    detection['pdf_spacing'] = imaging.refine_pdf_spacing(self.path, page['ref'], original.size, regions)
        except (Interrupted, SourceChanged):
            raise
        except Exception as exc:
            self.save(page, phase='error', warnings=[f'Falló la lectura u OCR de la página ({type(exc).__name__}).'])
            return
        diagnostics = _with_duration(page.get('diagnostics', {}) | {'detection': detection}, 'ocr', started)
        self.save(page, phase='ocr', regions=regions, diagnostics=diagnostics)

    def context(self, page, options, glossary=None):
        if glossary is None:
            glossary = self.store.glossary(self.identifier)
        radius = options.get('window') or PROFILES[options['mode']]['window']
        numbers = self.store.nearby_pages(self.identifier, page['number'] - radius, page['number'] + radius)
        nearby = []
        for number in numbers:
            candidate = page if number == page['number'] else self.store.page(self.identifier, number)
            self.recognize(candidate, self.check())
            for region in candidate['regions']:
                if repeated_graphic(region) and region.get('original') not in glossary:
                    continue
                if region.get('original') and not weak_art_ocr(region, options, glossary):
                    nearby.append((candidate['number'], region['id'], source_with_readings(region), contextual_translation(region)))
        return nearby

    def translate(self, page, options):
        if page['phase'] not in ('ocr', 'translating'):
            return
        started, load_baseline = time.monotonic(), self.model_load_seconds
        inferences = 0
        self.save(page, phase='translating')
        if not page['regions']:
            self.save(page, phase='translated', warnings=['OCR sin texto. Revisa si se omitió alguna región.'])
            return
        glossary = self.store.glossary(self.identifier)
        context = self.context(page, options, glossary)
        editorial.release_ocr()
        page_language = _page_language(page['regions'], options)
        nearby_english = [text for number, _, text, _ in context if number == page['number']]
        notes = self.store.narrative_notes(self.identifier, page['number'])
        automatic_notes = []
        for entry in self.store.page_memory(self.identifier, page['number'] - 1):
            automatic_notes.extend({'kind': cue['kind'], 'description': f"P. {entry['page']}: {cue['evidence']}"}
                                   for cue in entry['observations'])
        notes.extend(automatic_notes[:12])
        before = max(1, page['number'] - (options.get('window') or PROFILES[options['mode']]['window']))
        past = []
        omitted = set()
        for number, records in self.store.prior_dialogues(self.identifier, before):
            filtered = []
            for record in records:
                if weak_art_ocr(record, options, glossary):
                    omitted.add((number, record['id']))
                else:
                    filtered.append(record)
            past.append((number, filtered))
        for region in page['regions']:
            options = self.check()
            original = region.get('original', '').strip()
            source = region.get('language') or options['source']
            if region.get('manual_translation') or region.get('skip') or not original:
                continue
            if region.get('editorial_preserve') and not _invariant_measurements(original, source):
                region.pop('refresh_translation', None)
                continue
            if excluded(region, options):
                continue
            if (weak_art_ocr(region, options, glossary)
                    or (_weak_english_mark(region, page_language) and original not in glossary)):
                if not _retained_weak_ocr(region):
                    for key in ('initial_translation', 'translation', 'translated_from', 'translation_engine',
                                'alternative', 'reviewer', 'name_evidence', 'model_draft', 'refresh_translation'):
                        region.pop(key, None)
                    region['review'] = [_WEAK_ART_OCR_WARNING]
                    self.save(page, regions=page['regions'])
                continue
            if (_invariant_measurements(original, _measurement_language(region, page_language)) and original not in glossary
                    and 'request_alternative' not in region):
                if region.get('translation_engine') != 'Medidas conservadas' or region.get('translation') != original:
                    region.update(translation=original, translated_from=original, translation_engine='Medidas conservadas',
                                  initial_translation=original, review=[])
                    region.pop('refresh_translation', None)
                    self.save(page, regions=page['regions'])
                continue
            if region.get('translated_from') == original and not region.get('refresh_translation') and (
                    region.get('translation') or region.get('sfx_hold')):
                continue
            if not any(character.isalnum() for character in original):
                region.update(translation=original, translated_from=original, skip=True)
                self.save(page, regions=page['regions'])
                continue
            confidence = region.get('confidence')
            if (source == 'unknown' and len(original) <= 3 and confidence is not None and confidence < 0.6):
                region['review'] = ['OCR breve con baja confianza. Corrige el texto o confirma el idioma para traducirlo.']
                self.save(page, regions=page['regions'])
                continue
            if source == options['target']:
                region.update(translation=original, translated_from=original, skip=True)
                self.save(page, regions=page['regions'])
                continue
            current = (page['number'], region['id'])
            current_index = next((n for n, segment in enumerate(context) if segment[:2] == current), len(context))
            if current_index == len(context):
                context.append((*current, source_with_readings(region), contextual_translation(region)))
            start = max(0, current_index - 4)
            end = min(len(context), current_index + 5)
            neighbors = []
            for number, rid, text, translated in context[start:end]:
                if (number, rid) != current:
                    neighbors.append(f'{text[:160]} → {translated[:160]}' if translated else text[:160])
            if source == 'ja' and options['target'] == 'es':
                neighbors = self.store.reading_context(self.identifier, original) + neighbors
            if options['mode'] in ('quality', 'night'):
                before = page['number'] - (options.get('window') or PROFILES[options['mode']]['window'])
                far = [(row['page'], [{'original': row['source']}])
                       for row in self.store.search_dialogues(self.identifier, before, cues(original))
                       if (row['page'], row['region']) not in omitted]
                neighbors = memory_snippets(original, far + past, notes) + neighbors
            if editorial.enabled(options):
                neighbors = region.get('scene_hints', []) + neighbors
            if options['target'] == 'es' and source in ('ja', 'unknown', 'auto') and region.get('kind') in ('sfx', 'art_text'):
                if self.translate_sfx(region, original, source, neighbors, options):
                    self.save(page, regions=page['regions'])
                    continue
            if options['backend'] == 'marian' and (source not in ('ja', 'en') or options['target'] != 'es'):
                region['review'] = ['El idioma de esta región requiere un motor GGUF.']
                self.save(page, regions=page['regions'])
                continue
            characters = options.get('characters') or ()
            model_source = source_with_readings(region).strip() if source == 'ja' else original
            if source == 'ja' and options['target'] == 'es' and characters:
                from .japanese import nearby_character_evidence
                same_page = [text for number, rid, text, _ in context if number == page['number'] and rid != region['id']]
                evidence = nearby_character_evidence(model_source, same_page, characters)
                if not evidence:
                    adjacent = [text for number, _, text, _ in context if abs(number - page['number']) == 1]
                    evidence = nearby_character_evidence(model_source, adjacent, characters)
                neighbors = evidence + neighbors
            cast = cast_context(characters, original, neighbors, roles=region) if characters else []
            if cast:
                neighbors = cast + neighbors
            character_options = {'characters': characters} if characters else {}
            matching = matching_terms(glossary, original)
            if source == 'en' and options['target'] == 'es':
                own_terms = {term.casefold() for term in matching}
                contextual = contextual_english_glossary(original, nearby_english)
                matching.update({term: value for term, value in contextual.items()
                                 if not any(own in term.casefold() for own in own_terms)})
            if source == 'ja' and options['target'] == 'es':
                from .translation import japanese_glossary_terms
                matching = japanese_glossary_terms(model_source, matching, neighbors, characters)
            try:
                model = None
                if original in matching:
                    output = matching[original]
                    region['translation_engine'] = 'Glosario de la obra' if original in glossary else 'Glosario contextual'
                else:
                    model = self.model(options, source, options['target'])
                    if region.get('join_next') and editorial.enabled(options):
                        inferences += 1
                        if editorial.joint_translation(self, page, region, model, options, neighbors, glossary,
                                                       character_options):
                            continue
                    inferences += 1
                    output = model.translate(model_source, source, options['target'], neighbors, matching, **character_options)
                    if model.backend == 'marian':
                        region['translation_engine'] = 'OPUS-MT (ligero)'
                    else:
                        region['translation_engine'] = model.model_path.name
                problems, evidence = model_review(original, output, matching, model, options['target'])
                if source == 'ja' and options['target'] == 'es':
                    problems.extend(japanese_review_flags(original, output))
                region.update(initial_translation=output, translation=output, translated_from=original,
                              model_draft=getattr(model, 'last_raw_translation', '') if model else '',
                              review=problems, name_evidence=evidence)
                for key in ('refresh_translation', 'sfx_hold', 'sfx_review', 'reviewer', 'semantic_review',
                            'continuity', 'concise_translation', 'concise_review', 'alternative','alternative_flags',
                            'reference_option'):
                    region.pop(key, None)
                context[current_index] = (*current, model_source, contextual_translation(region))
                retry = region.pop('request_alternative', False)
                if (model and model.backend != 'marian' and editorial.enabled(options)
                        and options.get('editorial_retries',1) and not retry
                        and (reading := explicit_reading(region, page['regions']))):
                    try:
                        self.check()
                        inferences += 1
                        translate_reading(model,region,reading,matching)
                    except TranslationResourceError:
                        raise
                    except TranslationError:
                        region['review'].append('No se pudo contrastar la referencia con otra lectura.')
                if retry and original not in matching and model.backend == 'marian':
                    region['review'].append('Las alternativas contextuales requieren un modelo GGUF cargado.')
                if ((retry or (problems and not evidence and options['mode'] == 'quality'
                               and not region.get('reference_option'))) and original not in matching
                        and model.backend != 'marian'):
                    try:
                        inferences += 1
                        retry_context = cast
                        if _LATAM_REGISTER in problems:
                            retry_context = [*cast, 'Latin American dialogue. Address a group as ustedes with '
                                             'third-person plural verbs. Keep the original meaning.']
                        alternate = model.translate(model_source, source, options['target'], retry_context, matching,
                                                    **character_options)
                        region['alternative'] = alternate
                        alternative_flags, alternative_evidence = model_review(original, alternate, matching, model, options['target'])
                        if source == 'ja' and options['target'] == 'es':
                            alternative_flags.extend(japanese_review_flags(original, alternate))
                        region['alternative_flags'] = alternative_flags
                    except TranslationError:
                        region['review'].append('La traducción alternativa no respondió.')
            except TranslationResourceError:
                raise
            except TranslationError as exc:
                if self.translator is None or not self.translator.pid:
                    raise
                region['review'] = [f'Traducción pendiente ({type(exc).__name__}).']
            self.save(page, regions=page['regions'])
        diagnostics = _with_duration(page.get('diagnostics', {}), 'translation', started)
        diagnostics['translation_inferences'] = inferences
        diagnostics['timings_s']['translator_load'] = round(self.model_load_seconds - load_baseline, 3)
        self.save(page, phase='translated', diagnostics=diagnostics)

    @staticmethod
    def translate_sfx(region, original, source, neighbors, options):
        from .sfx import interpret_sfx, normalize_effect, recognize_effect

        if source != 'ja' and not re.search(r'[\u3040-\u30ff]', original):
            return False
        overrides = {normalize_effect(key): value for key, value in (options.get('sfx_overrides') or {}).items()}
        has_override = normalize_effect(original) in overrides
        if region.get('kind') != 'sfx' and not (has_override or recognize_effect(original)):
            return False
        if not options.get('translate_sfx', True):
            region['kind'] = 'sfx'
            return True
        result = interpret_sfx(original, [line.partition('→')[0] for line in neighbors],
                               preference=options.get('sfx_preference', 'natural'),
                               overrides=overrides)
        if result.status == 'unknown':
            return False
        region.update(initial_translation=result.translation or '', translation=result.translation or '',
                      translated_from=original, translation_engine='Diccionario de efectos', kind='sfx',
                      sfx_style_guess=result.style, sfx_hold=result.status in ('ambiguous', 'keep'),
                      sfx_review={'status': result.status, 'evidence': result.evidence, 'alternatives': result.alternatives,
                                  'category': result.category},
                      review=[result.warning] if result.warning else [], name_evidence=[])
        for key in ('refresh_translation', 'reviewer', 'model_draft', 'request_alternative', 'alternative'):
            region.pop(key, None)
        return True

    def review(self, page, options):
        editorial.review(self, page, options)

    def prepare_repair(self, backend, minimum):
        self.close_model()
        available = self.monitor.sample()['ram_free']
        if available < minimum:
            raise imaging.ReconstructionDeferred(
                f'{backend} pendiente por RAM disponible ({available} MiB). Se necesitan {minimum} MiB.'
            )
        self.store.status(self.identifier, 'running', ('running',), f'{backend} · reconstrucción en CPU')

    def render(self, page, image=None):
        if page['phase'] not in ('translated', 'rendering'):
            return
        started = time.monotonic()
        self.save(page, phase='rendering')
        location = self.store.illustration(self.identifier) / f"{page['number']:05d}-{uuid.uuid4().hex[:10]}.png"
        diagnostics = dict(page.get('diagnostics', {}))
        try:
            original = image if image is not None else self.load(page['ref'])
            needed = original.width * original.height * 4 + 64 * 1024**2
            if shutil.disk_usage(location.parent).free < needed:
                self.save(page, phase='error', warnings=['Falta espacio para guardar la página. Libera almacenamiento y reintenta.'])
                return
            job = self.store.project(self.identifier)
            options = job['options']
            supervised = options['mode'] in ('quality', 'night')
            if supervised:
                self.close_model()
                editorial.release_ocr()
                if job['status'] == 'running':
                    editorial.stage_start(self, 'Composición y reconstrucción local')
                diagnostics['_capture_layers'] = True
            page_language = _page_language(page['regions'], options)
            from .semantic_editor import CJK
            from unicodedata import normalize
            approved_terms = None
            layers = []
            for region in page['regions']:
                reason = ''
                region.pop('preserved_reason',None)
                if region.get('editorial_preserve') and not region.get('manual_translation'):
                    reason = 'editorial_preserve'
                elif _retained_weak_ocr(region):
                    reason = 'uncorroborated_ocr'
                elif region.get('sfx_hold'):
                    reason = 'uncertain_effect'
                elif excluded(region, options):
                    reason = 'excluded_by_profile'
                if not reason and not region.get('manual_translation') and region.get('translation'):
                    original_text = region.get('original') or ''
                    clean = region['translation']
                    if region.get('translation_engine') != 'Glosario de la obra':
                        clean = strip_response_labels(clean, original_text)
                    residual = False
                    if (options['target'] == 'es' and not region.get('skip')
                            and region.get('translation_engine') not in ('Glosario de la obra', 'Diccionario de efectos')
                            and CJK.search(normalize('NFKC', clean))):
                        # Leave intentional spellings alone, but never print a mixed draft over the source.
                        if approved_terms is None:
                            approved_terms = self.store.glossary(self.identifier)
                        allowed = matching_terms(approved_terms, original_text)
                        unchecked = clean
                        for term, value in sorted(allowed.items(), key=lambda pair: -len(pair[1])):
                            unchecked = unchecked.replace(value, '', max(1, original_text.casefold().count(term.casefold())))
                        residual = any(ch.isalpha() for ch in CJK.findall(normalize('NFKC', unchecked)))
                    if not clean:
                        reason = 'model_scaffold'
                    elif residual:
                        reason = 'residual_name'
                    elif (_invariant_measurements(original_text, _measurement_language(region, page_language))
                          and region.get('translation_engine') != 'Glosario de la obra'):
                        reason = 'invariant_measurement'
                    elif _same_visibility(original_text, clean):
                        reason = 'translation_identity'
                    elif clean != region['translation']:
                        region['translation'] = clean
                        if region.get('semantic_review',{}).get('translation') != clean:
                            region.pop('semantic_review',None)
                            region.setdefault('review',[]).append('La traducción se limpió después de la revisión.')
                if reason in ('invariant_measurement','excluded_by_profile','translation_identity',
                              'model_scaffold','uncorroborated_ocr','residual_name'):
                    region['preserved_reason'] = reason
                layers.append(region | {'skip': True, 'composition_exclusion': reason} if reason else region)
            output, warnings = imaging.render_page(
                original, layers, target_language=options['target'], trace=diagnostics, repair_cache=self.repair_cache,
                automatic_repair=options['mode'] in ('quality', 'night'),
                prepare_repair=self.prepare_repair, checkpoint=self.check if job['status'] == 'running' else None,
            )
            diagnostics = _with_duration(diagnostics, 'composition', started)
            if options['mode'] in ('balanced', 'quality', 'night'):
                audit_started = time.monotonic()
                if supervised:
                    from .visual_supervisor import supervise_page
                    running = job['status'] == 'running'
                    suggestions = []
                    if running and editorial.enabled(options):
                        suggestions = editorial.visual_pass(self,options,diagnostics,original,output,layers,page=page)
                    if running:
                        editorial.stage_start(self, 'Supervisión de página · geometría y OCR')
                    output, warnings, audit = supervise_page(original, output, layers, warnings, diagnostics,
                        target_language=options['target'],options=options,suggestions=suggestions,
                        checkpoint=self.check if running else None)
                    supervision = diagnostics.get('supervision',{})
                    glossary = self.store.glossary(self.identifier)
                    for item in page['regions']:
                        if item['id'] in supervision.get('concise_applied',()) and item.get('concise_translation'):
                            prior = item['translation']
                            item['translation'] = item['concise_translation']
                            item['semantic_review'] = item['concise_review'] | {
                                'previous': prior, 'input_hash': editorial._review_key(item, glossary)}
                        if item['id'] in supervision.get('reclassified',{}) and not item.get('manual'):
                            item['kind'] = supervision['reclassified'][item['id']]
                    editorial.release_ocr()
                else:
                    audit = imaging.audit_page(original, output, layers, trace=diagnostics)
                diagnostics = _with_duration(diagnostics | {'audit': audit}, 'audit', audit_started)
                warnings.extend(f"{item['region_id']}: {item['message']}" if item.get('region_id') else item['message']
                                for item in audit)
                if (options['mode'] in ('quality', 'night') and job['status'] == 'running'
                        and 'ocr_recovery' not in diagnostics
                        and any(item.get('code') in ('unread_balloon', 'unread_art') for item in audit)):
                    from .coverage_recovery import merge_recovered_regions, recover_missing_regions

                    recovery_started = time.monotonic()
                    additional, attempts = recover_missing_regions(
                        original, page['regions'], audit, reading_order=options['direction'],
                        source_language=options['source'], checkpoint=self.check, budget=options.get('recovery_budget',3),
                    )
                    diagnostics = _with_duration(diagnostics | {'ocr_recovery': attempts}, 'ocr_recovery', recovery_started)
                    if additional:
                        recovered = merge_recovered_regions(page['regions'], additional, original.size, options['direction'])
                        output.close()
                        self.save(page, phase='ocr', regions=recovered, diagnostics=diagnostics)
                        return
            save_started = time.monotonic()
            imaging.save_png(output, location)
            diagnostics = _with_duration(diagnostics, 'publication', save_started)
        except imaging.ReconstructionDeferred as error:
            diagnostics.pop('_capture_layers',None)
            diagnostics.pop('_layers',None)
            self.save(page, phase='translated', diagnostics=_with_duration(diagnostics, 'composition_wait', started),
                      warnings=[str(error)])
            raise ResourcePause(str(error)) from error
        except (SourceChanged, Interrupted):
            raise
        except Exception as exc:
            self.save(page, phase='error', warnings=[f'Falló la edición gráfica ({type(exc).__name__}).'])
            return
        warnings = list(warnings)
        warnings.extend(diagnostics.get('editorial_exceptions',()))
        if not page['regions']:
            warnings.append('OCR sin texto. Revisa si se omitió alguna región.')
        for region in layers:
            if region.get('editorial_preserve') and region.get('original'):
                continue
            decision = region.get('semantic_review', {})
            if decision and not decision.get('verified') and not region.get('manual_translation'):
                issue = ISSUES.get(decision.get('category'), ISSUES['unknown'])
                warnings.append(f"{region['id']}: Validación semántica pendiente · {issue}.")
            reason = region.get('composition_exclusion')
            if reason == 'model_scaffold':
                warnings.append(f"{region['id']}: el modelo devolvió una etiqueta en lugar del diálogo.")
            if reason == 'residual_name':
                warnings.append(f"{region['id']}: se conservó el recorte porque el borrador español aún contiene "
                                "caracteres del idioma original. Comprueba la lectura o el glosario.")
            if (reason == 'translation_identity' and region.get('translation_engine') != 'Glosario de la obra'
                    and not region.get('name_evidence') and not region.get('review')
                    and not (decision.get('verified') and decision.get('translation') == region.get('translation'))):
                warnings.append(f"{region['id']}: el resultado coincide con el original. Comprueba la traducción.")
            if region.get('skip') and not (region.get('sfx_hold') or _retained_weak_ocr(region)
                                           or reason in ('translation_identity','residual_name')):
                continue
            warnings.extend(f"{region['id']}: {warning}" for warning in region.get('review', ()))
            if not region.get('translation') and not region.get('skip'):
                warnings.append(f"{region['id']}: traducción pendiente.")
        try:
            notices = ('Tipo de texto sin confirmar.', 'Texto sobre una ilustración.', 'reconstrucción localizada comprobada')
            warnings = list(dict.fromkeys(warnings))
            blocking = any(not warning.partition(': ')[2].startswith(notices) for warning in warnings)
            self.save(page, phase='review' if blocking else 'done', translated_image=str(location),
                      warnings=warnings, diagnostics=diagnostics, regions=page['regions'])
        except PageChanged:
            location.unlink(missing_ok=True)
            raise

    def run(self):
        if not self.store.status(self.identifier, 'running', ('queued',)):
            return
        started = time.monotonic()
        status = 'done'
        message = ''
        try:
            self.validate_source()
            while True:
                options = self.check()
                pending = self.store.next_page(self.identifier)
                if pending is None:
                    pages = self.store.pages(self.identifier)
                    if any(p['phase'] == 'error' for p in pages):
                        status, message = 'error', 'Hay páginas con error. Puedes reintentarlas.'
                    elif any(p['phase'] == 'review' for p in pages):
                        status = 'review'
                    break
                page = self.store.page(self.identifier, pending)
                stamp = time.monotonic()
                try:
                    self.recognize(page, options)
                    self.check()
                    editorial.direct(self,page,options)
                    self.check()
                    self.translate(page, options)
                    self.check()
                    self.review(page, options)
                    self.check()
                    self.render(page)
                    self.save(page, elapsed=page['elapsed'] + time.monotonic() - stamp)
                except PageChanged:
                    continue
        except (ResourcePause, TranslationResourceError) as exc:
            status, message = 'paused', str(exc)
        except Interrupted:
            status = 'paused'
        except SourceChanged:
            status, message = 'error', 'El original falta o cambió. Restaura el mismo archivo para conservar la alineación.'
        except TranslationError as exc:
            status, message = 'error', str(exc)
        except Exception as exc:
            status, message = 'error', f'El procesamiento se interrumpió ({type(exc).__name__}).'
        finally:
            self.close_model()
            editorial.release_ocr()
            current = self.store.project(self.identifier)['status']
            if current == 'stopping':
                status, message = 'stopped', ''
            elif current == 'pausing':
                status, message = 'paused', self.store.project(self.identifier)['message'] if not message else message
            self.store.status(self.identifier, status, ('running', 'pausing', 'stopping'), message,
                              seconds=time.monotonic() - started)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('project')
    args = parser.parse_args()
    lower_priority()
    Work(Store(), args.project).run()


if __name__ == '__main__':
    main()
