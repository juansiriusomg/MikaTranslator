"""Reproduce the visual OCR comparison with labeled, generated pages."""
from __future__ import annotations

import argparse
import json
from statistics import median
from threading import Event, Thread
from time import perf_counter
import unicodedata

import numpy as np
from PIL import Image
import psutil

from app.imaging import detect_regions
from tests.fixtures import ENGLISH_LINES, JAPANESE_HORIZONTAL, JAPANESE_VERTICAL, english_page
from tests.test_visual_coverage import artistic_page


def _ink_box(image, bounds, *, outlined=False):
    # The windows describe locations supplied by the drawing fixture, independently of OCR.
    x0, y0, _, _ = bounds
    gray = np.asarray(image.crop(bounds).convert("L"))
    ink = (gray < 105) | (gray > 224) if outlined else gray < 105
    y, x = np.where(ink)
    if not len(x):
        raise ValueError("No hay tinta en una ventana anotada de la prueba visual.")
    return [x0 + int(x.min()), y0 + int(y.min()), x0 + int(x.max()) + 1, y0 + int(y.max()) + 1]


def _annotations(image, japanese):
    layout = (
        (JAPANESE_HORIZONTAL, "dialogue", (56, 170, 540, 282)),
        (JAPANESE_VERTICAL, "dialogue", (695, 135, 846, 535)),
        ("ドキドキ", "sfx", (74, 383, 337, 497)),
        ("バタン", "sfx", (75, 526, 287, 628)),
    ) if japanese else (("\n".join(ENGLISH_LINES), "dialogue", (185, 147, 820, 317)),)
    annotations = []
    for text, kind, bounds in layout:
        scaled = tuple(round(value * image.width / 1000) for value in bounds)
        annotations.append({"text": text, "kind": kind, "box": _ink_box(image, scaled, outlined=kind == "sfx")})
    return annotations


def _iou(a, b):
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    intersection = max(width, 0) * max(height, 0)
    area = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1])
    return intersection / (area - intersection) if intersection else 0.0


def _normalized(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


def _edit_distance(expected, found):
    previous = list(range(len(found) + 1))
    for i, a in enumerate(expected, 1):
        current = [i]
        for j, b in enumerate(found, 1):
            current.append(min(previous[j] + 1, current[-1] + 1, previous[j - 1] + int(a != b)))
        previous = current
    return previous[-1]


def _metrics(regions, references):
    pairs = [(_iou(expected["box"], found["box"]), i, j) for i, expected in enumerate(references)
             for j, found in enumerate(regions)]
    joined = {}
    seen = set()
    for iou, i, j in sorted(pairs, reverse=True):
        if iou >= .5 and i not in joined and j not in seen:
            joined[i] = (iou, regions[j])
            seen.add(j)
    errors = 0
    characters = 0
    matched_errors = 0
    matched_characters = 0
    expected_sfx = 0
    exact_sfx = 0
    classified_sfx = 0
    entries = []
    for i, reference in enumerate(references):
        iou, detected = joined.get(i, (0.0, {}))
        expected = _normalized(reference["text"])
        found = _normalized(detected.get("original", ""))
        exact = expected == found
        difference = _edit_distance(expected, found)
        errors += difference
        characters += len(expected)
        if detected:
            matched_errors += difference
            matched_characters += len(expected)
        if reference["kind"] == "sfx":
            expected_sfx += 1
            exact_sfx += int(exact)
            classified_sfx += int(detected.get("kind") == "sfx")
        entries.append({"expected": reference["text"], "ocr": detected.get("original", ""), "iou": round(iou, 3),
                        "detected_kind": detected.get("kind", "")})
    precision = len(joined) / len(regions) if regions else 0.0
    recall = len(joined) / len(references)
    return {"precision_iou_50": round(precision, 3), "recall_iou_50": round(recall, 3),
            "f1_iou_50": round(2 * precision * recall / (precision + recall), 3) if precision + recall else 0.0,
            "mean_matched_iou": round(sum(iou for iou, _ in joined.values()) / len(joined), 3) if joined else 0.0,
            "cer": round(errors / characters, 3), "edit_errors": errors, "reference_characters": characters,
            "cer_matched": round(matched_errors / matched_characters, 3) if matched_characters else None,
            "sfx_exact": exact_sfx, "sfx_classified": classified_sfx, "sfx_reference": expected_sfx, "entries": entries}


def _timed_detection(image, japanese, hybrid, trace):
    process = psutil.Process()
    peak = [process.memory_info().rss]
    finished = Event()

    def sample():
        while not finished.wait(.04):
            peak[0] = max(peak[0], process.memory_info().rss)

    observer = Thread(target=sample, daemon=True)
    observer.start()
    start = perf_counter()
    try:
        regions = detect_regions(image, "rtl" if japanese else "ltr", "ja" if japanese else "en", hybrid=hybrid, trace=trace)
    finally:
        elapsed = perf_counter() - start
        finished.set()
        observer.join()
    peak[0] = max(peak[0], process.memory_info().rss)
    return regions, elapsed, peak[0] / 1024**2


def benchmark(image, japanese, repetitions):
    references = _annotations(image, japanese)
    detect_regions(image, "rtl" if japanese else "ltr", "ja" if japanese else "en")
    modes = {False: [], True: []}
    for rep in range(repetitions):
        for hybrid in ((False, True) if rep % 2 == 0 else (True, False)):
            trace = {}
            regions, elapsed, rss = _timed_detection(image, japanese, hybrid, trace)
            modes[hybrid].append((regions, elapsed, rss, trace))
    results = {}
    for mode, runs in modes.items():
        comparison = [_metrics(regions, references) for regions, _, _, _ in runs]
        if any(item != comparison[0] for item in comparison):
            raise RuntimeError("El OCR cambió su resultado entre repeticiones.")
        results["hybrid" if mode else "primary"] = comparison[0] | {
            "median_seconds": round(median(time for _, time, _, _ in runs), 3),
            "max_sampled_process_rss_mib": round(max(rss for _, _, rss, _ in runs), 1),
            "passes": [item["source"] for item in runs[-1][3]["passes"]],
        }
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=3, choices=range(1, 8))
    args = parser.parse_args()
    with artistic_page() as source, source.resize((2000, 1560), Image.Resampling.LANCZOS) as large, english_page() as english:
        report = {"japanese_1000": benchmark(source, True, args.repetitions),
                  "japanese_2000": benchmark(large, True, args.repetitions),
                  "english_1000": benchmark(english, False, args.repetitions)}
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
