"""Compare Koharu HighRes and Studio on the annotated visual fixtures."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
from threading import Event, Thread
from time import perf_counter

import numpy as np
from PIL import Image, ImageDraw
import psutil

from app.imaging import detect_regions
from tests.fixtures import JAPANESE_HORIZONTAL, english_page, japanese_font
from tests.quality_vision import _annotations, _ink_box, _iou
from tests.test_visual_coverage import artistic_page


MODEL_SHA = "b2f8807dfd00adc82233f4456e79a32fdc32d658ddb2a7a0182c523c638e52ea"
MODEL_BYTES = 174648069
MIB = 1024**2
START_HEADROOM = 4096
ABORT_HEADROOM = 1050
INPUT_SIZE = 1920
CLASSES = ("dialogue", "sfx", "bubble", "panel")
THRESHOLDS = np.array([0.25, 0.30, 0.50, 0.40], dtype=np.float32)


def _letterbox(image: Image.Image) -> tuple[np.ndarray, tuple[int, int], float]:
    scale = INPUT_SIZE / max(image.size)
    size = tuple(round(side * scale) for side in image.size)
    means = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    deviations = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    canvas = np.empty((1, 3, INPUT_SIZE, INPUT_SIZE), dtype=np.float32)
    for index, white in enumerate((1 - means) / deviations):
        canvas[0, index].fill(white)
    with image.convert("RGB").resize(size, Image.Resampling.BILINEAR) as resized:
        content = np.asarray(resized, dtype=np.float32) / np.float32(255)
        canvas[0, :, :size[1], :size[0]] = ((content - means) / deviations).transpose(2, 0, 1)
    return canvas, size, scale


def _decode(dets, logits, source_size, scale) -> list[dict]:
    if dets.shape != (1, 300, 4) or logits.shape != (1, 300, 5):
        raise ValueError("Las salidas de cajas y clases del modelo cambiaron.")
    probabilities = 1 / (1 + np.exp(-np.clip(logits[0, :, :4], -50, 50)))
    ranked = np.argsort(-probabilities.ravel(), kind="stable")[:160]
    decoded = []
    for index in ranked:
        query, category = divmod(int(index), len(CLASSES))
        confidence = float(probabilities[query, category])
        if confidence < float(THRESHOLDS[category]):
            continue
        center_x, center_y, width, height = dets[0, query].astype(np.float64) * INPUT_SIZE / scale
        if center_x >= source_size[0] or center_y >= source_size[1] or center_x < 0 or center_y < 0:
            continue
        left = max(0, math.floor(center_x - width / 2))
        top = max(0, math.floor(center_y - height / 2))
        right = min(source_size[0], math.ceil(center_x + width / 2))
        bottom = min(source_size[1], math.ceil(center_y + height / 2))
        if right - left >= 3 and bottom - top >= 3:
            decoded.append({"query": query, "kind": CLASSES[category], "confidence": round(confidence, 4),
                            "box": [left, top, right, bottom]})
    return decoded


def _associate(predictions, references):
    pairs = [(_iou(expected["box"], proposed["box"]), i, j) for i, expected in enumerate(references)
             for j, proposed in enumerate(predictions)]
    matched = {}
    used = set()
    for iou, i, j in sorted(pairs, reverse=True):
        if iou >= .50 and i not in matched and j not in used:
            matched[i] = (iou, predictions[j])
            used.add(j)
    return matched, [proposal for index, proposal in enumerate(predictions) if index not in used]


def _mask_iou(source, logits, target, letterbox_size) -> float:
    with Image.fromarray(logits).resize((INPUT_SIZE, INPUT_SIZE), Image.Resampling.BILINEAR) as large:
        native_area = (0, 0, *letterbox_size)
        with large.crop(native_area).resize(source.size, Image.Resampling.BILINEAR) as projected:
            actual = np.asarray(projected) > 0
    x0, y0, x1, y1 = target["box"]
    with source.crop(target["box"]).convert("L") as chip:
        gray = np.asarray(chip)
        annotated = (gray < 105) | (gray > 224) if target["kind"] == "sfx" else gray < 105
    annotated_pixels = np.count_nonzero(annotated)
    intersection = np.count_nonzero(actual[y0:y1, x0:x1] & annotated)
    union = np.count_nonzero(actual) + annotated_pixels - intersection
    return intersection / union if union else 0.0


def _score(image, predictions, expected, mask_logits=None, letterbox_size=None):
    matched, false_positives = _associate(predictions, expected)
    entries = []
    for i, reference in enumerate(expected):
        iou, proposed = matched.get(i, (0.0, {}))
        entry = {"reference": reference["text"], "reference_box": reference["box"], "expected_kind": reference["kind"],
                 "box_iou": round(iou, 3), "prediction": proposed or None}
        if mask_logits is not None and proposed:
            entry["mask_iou"] = round(_mask_iou(image, mask_logits[0, proposed["query"]], reference, letterbox_size), 3)
        entries.append(entry)
    precision = len(matched) / len(predictions) if predictions else 0.0
    recall = len(matched) / len(expected)
    return {
        "precision_iou_50": round(precision, 3), "recall_iou_50": round(recall, 3),
        "f1_iou_50": round(2 * precision * recall / (precision + recall), 3) if precision + recall else 0.0,
        "mean_matched_box_iou": round(sum(iou for iou, _ in matched.values()) / len(matched), 3) if matched else None,
        "correct_sfx": sum(reference["kind"] == "sfx" and matched.get(i, (0, {}))[1].get("kind") == "sfx"
                           for i, reference in enumerate(expected)),
        "false_positive_count": len(false_positives), "false_positives": false_positives, "entries": entries,
    }


def _run_model(model_path, picture, thread_count, masks):
    import onnxruntime as ort

    if psutil.virtual_memory().available < START_HEADROOM * MIB:
        raise RuntimeError(f"La prueba de Koharu requiere {START_HEADROOM} MiB de RAM disponible.")
    if model_path.stat().st_size != MODEL_BYTES:
        raise ValueError("El tamaño del peso ONNX no coincide con la revisión fijada.")
    with model_path.open("rb") as weight:
        if hashlib.file_digest(weight, "sha256").hexdigest() != MODEL_SHA:
            raise ValueError("El hash del peso ONNX no coincide con la revisión fijada.")
    puzzle, letterbox_size, scale = _letterbox(picture)
    options = ort.SessionOptions()
    options.intra_op_num_threads = thread_count
    options.inter_op_num_threads = 1
    options.enable_cpu_mem_arena = False
    options.enable_mem_pattern = False
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    start = perf_counter()
    session = ort.InferenceSession(str(model_path), sess_options=options, providers=["CPUExecutionProvider"])
    load_seconds = perf_counter() - start
    outputs = ["dets", "labels", "masks"] if masks else ["dets", "labels"]
    run_options = ort.RunOptions()
    done = Event()
    process = psutil.Process()
    readings = {"peak_sampled_process_rss_mib": process.memory_info().rss // MIB,
                "minimum_available_mib": psutil.virtual_memory().available // MIB}

    def monitor():
        while not done.wait(.15):
            available = psutil.virtual_memory().available // MIB
            readings["minimum_available_mib"] = min(readings["minimum_available_mib"], available)
            readings["peak_sampled_process_rss_mib"] = max(readings["peak_sampled_process_rss_mib"],
                                                           process.memory_info().rss // MIB)
            if available < ABORT_HEADROOM:
                run_options.terminate = True
                return

    observer = Thread(target=monitor, daemon=True)
    observer.start()
    start = perf_counter()
    try:
        response = session.run(outputs, {"input": puzzle}, run_options=run_options)
    finally:
        done.set()
        observer.join()
    run_seconds = perf_counter() - start
    return (_decode(response[0], response[1], picture.size, scale), response[2] if masks else None, letterbox_size,
            readings | {"onnx_load_seconds": round(load_seconds, 3), "onnx_run_seconds": round(run_seconds, 3),
                        "intra_op_threads": thread_count})


def _references(picture, japanese):
    references = _annotations(picture, japanese)
    if japanese:
        # The older reference window intersects the balloon outline. Use the same
        # text stamp on a clean mask to score the ink box, independent of detectors.
        with Image.new("L", (1000, 780), 255) as clean:
            ImageDraw.Draw(clean).text((293, 221), JAPANESE_HORIZONTAL, font=japanese_font(57), fill=0, anchor="mm")
            with clean.resize(picture.size, Image.Resampling.LANCZOS) as projected:
                references[0]["box"] = _ink_box(projected, (0, 0, *picture.size))
    return references


def _fixture(case):
    if case == "english_1000":
        return english_page()
    if case == "japanese_2000":
        with artistic_page() as small:
            return small.resize((2000, 1560), Image.Resampling.LANCZOS)
    return artistic_page()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=Path(".data/diagnostico/koharu-highres/model.onnx"))
    parser.add_argument("--case", choices=("japanese_1000", "japanese_2000", "english_1000"), default="japanese_1000")
    parser.add_argument("--threads", type=int, choices=(1, 2), default=2)
    parser.add_argument("--boxes-only", action="store_true")
    parser.add_argument("--studio-only", action="store_true")
    args = parser.parse_args()
    if os.name == "nt":
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    japanese = args.case != "english_1000"
    with _fixture(args.case) as picture:
        annotations = _references(picture, japanese)
        report = {"fixture": args.case, "size": picture.size}
        if not args.studio_only:
            decoded, masks, letterbox, telemetry = _run_model(args.model, picture, args.threads, not args.boxes_only)
            text_candidates = [item for item in decoded if item["kind"] in ("dialogue", "sfx")]
            report["koharu"] = _score(picture, text_candidates, annotations, masks, letterbox)
            report["koharu"]["layout_classes"] = {kind: sum(item["kind"] == kind for item in decoded)
                                                  for kind in ("bubble", "panel")}
            report["koharu"]["telemetry"] = telemetry
            del masks
        for label, hybrid in (("studio_primary", False), ("studio_hybrid", True)):
            trace = {}
            regions = detect_regions(picture, "rtl" if japanese else "ltr", "ja" if japanese else "en", hybrid=hybrid, trace=trace)
            report[label] = _score(picture, [{"kind": item["kind"], "box": item["box"]} for item in regions], annotations)
            report[label]["passes"] = [item["source"] for item in trace["passes"]]
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
