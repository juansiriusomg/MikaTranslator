"""Measure the region funnel or rerun a fixed visual composition benchmark."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing, nullcontext
import json
from pathlib import Path
import re
import sqlite3


_PAGE_TERMINAL = frozenset(("done", "review", "error"))
_EXCLUSION_OPTIONS = {
    "sfx": "translate_sfx",
    "sign": "translate_signs",
    "note": "translate_notes",
    "decorative": "translate_decorative",
}
_LEGACY_RENDER_CAUSES = (
    ("resource_deferred", ("espera por la ram disponible", "poca ram disponible")),
    ("invalid_box", ("fuera de la página",)),
    ("missing_font", ("fuente local", "fuente seleccionada")),
    ("collision", ("superpone con otra región",)),
    ("layout", ("no cabe con un tamaño legible",)),
    ("legacy_cleanup_uncertain", ("limpieza requiere revisión",)),
)
_LEGACY_SIGNALS = (
    ("ocr_low_confidence", ("ocr con confianza baja", "ocr breve con baja confianza")),
    ("ocr_partial", ("texto ilegible o sin reconocer",)),
    ("ocr_weak_uncorroborated", ("ocr breve con baja confianza",)),
    ("art_classification_notice", ("texto sobre una ilustración",)),
    ("unknown_classification_notice", ("tipo de texto sin confirmar",)),
    ("translation_possible_source_residue", ("se conservan caracteres del idioma original",)),
    ("translation_check_numbers", ("comprueba los números del original",)),
    ("translation_same_as_source", ("el resultado coincide con el original",)),
    ("neural_repair_notice", ("se reconstruyó el fondo",)),
)
_DIAGNOSTIC_CODE = re.compile(r"[a-z][a-z0-9_]{0,59}\Z")


def _codes(evidence, rules):
    return {code for code, fragments in rules if any(fragment in evidence for fragment in fragments)}


def _code(value, default):
    return value if isinstance(value, str) and _DIAGNOSTIC_CODE.fullmatch(value) else default


def _attempt_details(attempt, depth=0):
    clean = {key: value for key, value in attempt.items()
             if ((key in ("stage", "method", "reason", "backend") and _code(value, None))
                 or (key == "fragment" and isinstance(value, int)))}
    if depth < 2:
        for key in ("candidates", "reconstruction"):
            if key in attempt:
                clean[key] = [_attempt_details(item, depth + 1) for item in attempt[key] if isinstance(item, dict)]
    return clean


def _attempt_reasons(attempt):
    if "reason" in attempt:
        yield attempt["reason"]
    for key in ("candidates", "reconstruction"):
        for item in attempt.get(key, ()):
            yield from _attempt_reasons(item)


def _region_result(region, *, warnings, phase, options, rendered, has_render_trace, composition):
    warning_text = "\n".join(warnings).casefold()
    signals = _codes(warning_text, _LEGACY_SIGNALS)
    if region.get("review") and region.get("translation"):
        signals.add("translation_review")
    recognized = bool((region.get("original") or "").strip())
    active_translation = bool((region.get("translation") or "").strip()) and not region.get("skip")
    if rendered or composition.get("status") == "composed":
        status, reason = "composed", "published"
    elif region.get("sfx_hold"):
        status, reason = "not_composed", "sfx_uncertain"
    elif "ocr_weak_uncorroborated" in signals:
        status, reason = "not_composed", "ocr_weak_uncorroborated"
    elif region.get("skip") or not options.get(_EXCLUSION_OPTIONS.get(region.get("kind")), True):
        status, reason = "excluded", "excluded"
    elif composition:
        status = _code(composition.get("status"), "not_composed")
        reason = _code(composition.get("reason"), "reason_unrecorded")
    elif phase not in _PAGE_TERMINAL:
        status, reason = "pending", "page_pending"
    elif not recognized and not active_translation:
        status, reason = "not_composed", "missing_source"
    elif not active_translation:
        status, reason = "not_composed", "missing_translation"
    else:
        causes = _codes(warning_text, _LEGACY_RENDER_CAUSES)
        reason = next((code for code, _ in _LEGACY_RENDER_CAUSES if code in causes), "reason_unrecorded")
        if reason == "resource_deferred":
            status = "pending"
        elif reason == "reason_unrecorded" and not has_render_trace:
            status, reason = "unknown", "legacy_render_unverified"
        else:
            status = "not_composed"
    attempts = [_attempt_details(attempt) for attempt in composition.get("attempts", ()) if isinstance(attempt, dict)]
    return {"kind": _code(region.get("kind"), "unknown"), "recognized": recognized,
            "active_translation": active_translation, "status": status, "reason": reason,
            "signals": sorted(signals), "attempts": attempts}


def measure_pages(pages):
    """Count observed outcomes separately from uncertainty and inferred omissions."""
    stages, reasons, signals, active_unplaced, detections, audits, attempts = (Counter() for _ in range(7))
    phases = Counter()
    by_kind = defaultdict(Counter)
    region_results, candidate_locations = [], []
    for row in pages:
        number, phase, regions, warnings, diagnostics, options = row
        phases[phase] += 1
        warnings_by_region = defaultdict(list)
        unique_warnings = set(warnings)
        stages["duplicate_warning_occurrences"] += len(warnings) - len(unique_warnings)
        for warning in unique_warnings:
            label, separator, message = warning.partition(": ")
            if separator:
                warnings_by_region[label].append(message)
        for detection in diagnostics.get("detection", {}).get("detections", ()):
            detections[_code(detection.get("status"), "unknown")] += 1
        for finding in diagnostics.get("audit", ()):
            code = _code(finding.get("code"), "unknown")
            audits[code] += 1
            if code in ("unread_art", "unread_balloon") and finding.get("box"):
                candidate_locations.append({"page": number, "code": code, "box": finding["box"]})
        rendered = {str(entry["region_id"]) for entry in diagnostics.get("render", ())}
        composition = {str(entry["region_id"]): entry for entry in diagnostics.get("composition", ())}
        for index, region in enumerate(regions, 1):
            label = str(region.get("id") or index)
            outcome = _region_result(region, warnings=warnings_by_region[label], phase=phase, options=options,
                                     rendered=label in rendered, has_render_trace="render" in diagnostics,
                                     composition=composition.get(label, {}))
            region_results.append({"page": number, "region_id": label} | outcome)
            kind = by_kind[outcome["kind"]]
            kind["regions"] += 1
            if outcome["recognized"]:
                kind["recognized"] += 1
            if outcome["active_translation"]:
                kind["active_translation"] += 1
                if outcome["status"] == "composed":
                    stages["active_translation_composed"] += 1
                elif outcome["status"] == "unknown":
                    stages["active_composition_unverified"] += 1
                else:
                    active_unplaced[outcome["reason"]] += 1
            if outcome["status"] == "composed":
                kind["composed"] += 1
            reasons[outcome["reason"]] += 1
            signals.update(outcome["signals"])
            attempts.update(reason for item in outcome["attempts"] for reason in _attempt_reasons(item))
    for key in ("regions", "recognized", "active_translation", "composed"):
        stages[key] = sum(kind[key] for kind in by_kind.values())
    proportion = (stages["active_translation_composed"] / stages["active_translation"]
                  if stages["active_translation"] and not stages["active_composition_unverified"] else None)
    return {
        "pages": phases, "stages": stages, "active_composition_proportion": proportion,
        "by_kind": dict(by_kind), "terminal_reasons": reasons,
        "active_unplaced_reasons": active_unplaced, "detector_events": detections,
        "region_signals": signals, "candidate_audit_findings": audits, "attempt_reasons": attempts,
        "independent_annotations": False, "region_results": region_results,
        "candidate_audit_locations": candidate_locations,
    }


def audit_database(path, project_id=None):
    """Read only Studio SQLite metadata, including from schema versions without diagnostics."""
    database = Path(path).resolve(strict=True)
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        projects = connection.execute("SELECT id FROM projects ORDER BY id").fetchall()
        if project_id is None and len(projects) != 1:
            raise ValueError("Indica --project con una de las obras disponibles: " + ", ".join(row[0] for row in projects))
        identifier = project_id if project_id is not None else projects[0][0]
        options = connection.execute("SELECT options FROM projects WHERE id = ?", (identifier,)).fetchone()
        if options is None:
            raise ValueError("La obra solicitada no está en la base de datos.")
        columns = {row[1] for row in connection.execute("PRAGMA table_info(pages)")}
        diagnostics = "diagnostics" if "diagnostics" in columns else "'{}'"
        pages = connection.execute(
            f"SELECT number, phase, regions, warnings, {diagnostics} FROM pages WHERE project_id = ? ORDER BY number",
            (identifier,),
        )
        project_options = json.loads(options[0])
        return measure_pages((number, phase, json.loads(regions), json.loads(warnings),
                              json.loads(trace or "{}"), project_options)
                             for number, phase, regions, warnings, trace in pages)


def _synthetic(args):
    import inspect
    from statistics import median
    import sys
    from time import perf_counter
    from unittest.mock import patch

    import numpy as np
    from PIL import Image

    from tests.composition_fixtures import composition_cases, holdout_cases

    if args.engine_root:
        implementation = args.engine_root.resolve(strict=True)
        if not (implementation / "app" / "imaging.py").is_file():
            raise ValueError("--engine-root debe apuntar a una copia de Mika Translator.")
        sys.path.insert(0, str(implementation))
        sys.dont_write_bytecode = True
    from app import imaging

    render_page = imaging.render_page
    painter = getattr(imaging, "_paint_region_lettering", None)
    accepts = inspect.signature(render_page).parameters
    cases = {}
    if args.examples:
        args.examples.mkdir(parents=True, exist_ok=True)
    selected = set(args.case)
    fixtures = holdout_cases() if args.suite == "holdout" else composition_cases()
    for case in fixtures:
        if selected and case.name not in selected:
            case.clean.close()
            case.source.close()
            continue
        trace = {}
        keywords = {"target_language": "es"}
        if "trace" in accepts:
            keywords["trace"] = trace
        if args.automatic_repair:
            if "automatic_repair" not in accepts:
                raise ValueError("Esta revisión no acepta reconstrucción automática en el motor.")
            keywords["automatic_repair"] = True
        timings = []
        before_lettering = []

        def record_background(page, *values, **arguments):
            if not before_lettering:
                before_lettering.append(np.asarray(page).copy())
            return painter(page, *values, **arguments)

        with case.source, case.clean:
            for repetition in range(args.repetitions):
                retain_background = painter is not None and repetition == args.repetitions - 1
                observer = patch.object(imaging, "_paint_region_lettering", record_background) if retain_background else nullcontext()
                started = perf_counter()
                with observer:
                    output, warnings = render_page(case.source, case.regions, **keywords)
                timings.append(perf_counter() - started)
                if repetition < args.repetitions - 1:
                    output.close()
            with output:
                output_pixels = np.asarray(output)
                changed = np.any(output_pixels != np.asarray(case.source), axis=2)
                entries = trace.get("render", ())
                composed = len(entries) if "trace" in accepts else int(changed.any())
                outcome = [{key: entry[key] for key in ("region_id", "reason", "attempts")}
                           for entry in trace.get("composition", ())]
                metrics = {
                    "fixture_sha256": case.digest, "expected_regions": len(case.regions),
                    "composed_regions": composed, "median_seconds": round(median(timings), 4),
                    "changed_outside_authorized_area": int(np.count_nonzero(changed & ~case.authorized)),
                    "changed_protected_line_pixels": int(np.count_nonzero(changed & case.protected)),
                    "terminal_outcomes": outcome, "warning_count": len(warnings),
                }
                background_pixels = None
                if "trace" in accepts:
                    outside_render = changed.copy()
                    for entry in entries:
                        for name in ("mask_box", "text_box"):
                            if not entry.get(name):
                                continue
                            left, top, right, bottom = entry[name]
                            outside_render[top:bottom, left:right] = False
                    metrics["changed_outside_published_boxes"] = int(np.count_nonzero(outside_render))
                if painter is not None:
                    background_pixels = before_lettering[0] if before_lettering else output_pixels
                elif "background_only" in accepts and not args.automatic_repair:
                    with closing(render_page(case.source, case.regions, target_language="es", background_only=True)[0]) as background:
                        background_pixels = np.asarray(background)
                if background_pixels is not None:
                    source = np.asarray(case.source).astype(np.int16)
                    truth = np.asarray(case.clean).astype(np.int16)
                    background_pixels = background_pixels.astype(np.int16)
                    metrics["initial_ink_mae"] = round(float(np.mean(np.abs(source - truth)[case.ink])), 2)
                    metrics["cleaned_ink_mae"] = round(float(np.mean(np.abs(background_pixels - truth)[case.ink])), 2)
                    changed_by_cleanup = np.any(background_pixels != source, axis=2)
                    metrics["cleaned_pixels_outside_ink_support"] = int(np.count_nonzero(
                        changed_by_cleanup & ~case.ink_support))
                    metrics["cleaned_protected_line_pixels"] = int(np.count_nonzero(
                        changed_by_cleanup & case.protected))
                if args.examples:
                    with ((args.examples / f"{case.name}.png").open("xb") as artifact,
                          Image.new("RGB", (case.source.width * 2, case.source.height)) as example):
                        example.paste(case.source, (0, 0))
                        example.paste(output, (case.source.width, 0))
                        example.save(artifact, format="PNG")
                cases[case.name] = metrics
    unknown = selected - cases.keys()
    if unknown:
        raise ValueError("Casos no reconocidos: " + ", ".join(sorted(unknown)))
    return {"suite": args.suite, "cases": cases, "expected_regions": sum(item["expected_regions"] for item in cases.values()),
            "composed_regions": sum(item["composed_regions"] for item in cases.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    audit = commands.add_parser("audit", help="Analizar metadatos SQLite sin abrir documentos ni imágenes.")
    audit.add_argument("database", type=Path)
    audit.add_argument("--project")
    audit.add_argument("--output", type=Path, help="Guardar el informe con cada causa por región.")
    audit.add_argument("--details", action="store_true", help="Incluir cada región también en la consola.")
    synthetic = commands.add_parser("synthetic", help="Comparar composición sobre dibujos generados y anotados.")
    synthetic.add_argument("--engine-root", type=Path)
    synthetic.add_argument("--repetitions", type=int, default=3, choices=range(1, 8))
    synthetic.add_argument("--examples", type=Path)
    synthetic.add_argument("--suite", choices=("primary", "holdout"), default="primary")
    synthetic.add_argument("--case", action="append", default=[], help="Evaluar únicamente este caso. Se puede repetir.")
    synthetic.add_argument("--automatic-repair", action="store_true")
    synthetic.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        if args.output and args.output.exists():
            raise FileExistsError("El informe de destino ya existe. Elige otro archivo.")
        report = audit_database(args.database, args.project) if args.command == "audit" else _synthetic(args)
        if args.output:
            with args.output.open("x", encoding="utf-8") as artifact:
                json.dump(report, artifact, ensure_ascii=False, indent=2)
                artifact.write("\n")
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))
    if args.command == "audit" and not args.details:
        report.pop("region_results")
        report.pop("candidate_audit_locations")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
