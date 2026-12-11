"""Evaluate the original Comic Text Detector ONNX mask offline on two crops."""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from threading import Event, Thread
from time import perf_counter

import cv2
import numpy as np
from PIL import Image, ImageDraw
import psutil

from app.imaging import load_page
from tests.fixtures import japanese_font


MODEL_BYTES = 94_669_756
MODEL_SHA = "1a86ace74961413cbd650002e7bb4dcec4980ffa21b2f19b86933372071d718f"
MIB = 1024**2
INPUT_SIZE = 1024
THRESHOLDS = (0.30, 0.50, 0.70)


def _synthetic_crop():
    """Stylized text on hatching, with exact source ink and drawing masks."""
    size = (392, 242)
    art = Image.new("RGB", size, "#d4d4d4")
    scene = ImageDraw.Draw(art)
    scene.rectangle((18, 25, 373, 215), fill="#a3a3a3", outline="#303030", width=3)
    for x in range(-230, size[0], 7):
        scene.line((x, 202, x + 237, 46), fill="#6b6b6b" if x % 14 else "#838383", width=1)
    scene.arc((42, 56, 350, 194), start=8, end=172, fill="#292929", width=3)
    label = Image.new("L", size, 0)
    typography = dict(font=japanese_font(63), anchor="mm", stroke_width=3)
    ImageDraw.Draw(label).text((196, 123), "ドキドキ", fill=255, stroke_fill=255, **typography)
    picture = art.copy()
    ImageDraw.Draw(picture).text((196, 123), "ドキドキ", fill="white", stroke_fill="black", **typography)
    expected = np.asarray(label) > 0
    support = cv2.dilate(expected.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    protects = (np.asarray(art.convert("L")) < 153) & ~support
    label.close()
    return picture, art, expected, support, protects


def _real_crop(database, page, region_id):
    if not database.is_file():
        raise ValueError("Falta la base de validación aislada.")
    uri = database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        rows = db.execute(
            """SELECT project.source, project.options, p.ref, p.regions
                 FROM pages p JOIN projects project ON project.id = p.project_id
                WHERE p.number = ? AND p.phase IN ('done','review')""", (page,)).fetchall()
    if len(rows) != 1:
        raise ValueError("La página solicitada falta o es ambigua en la copia.")
    source, options, ref, packed_regions = rows[0]
    region = next((record for record in json.loads(packed_regions) if record["id"] == region_id), None)
    if region is None:
        raise ValueError("La región solicitada falta en la copia.")
    try:
        with load_page(Path(source), ref, native_scan=json.loads(options).get("native_scan", False)) as original:
            left, top, right, bottom = region["box"]
            outer = (max(0, left - 42), max(0, top - 42), min(original.width, right + 42), min(original.height, bottom + 42))
            picture = original.crop(outer).convert("RGB")
    except OSError:
        raise ValueError("No se pudo abrir el original de la copia de validación.") from None
    support = np.zeros((picture.height, picture.width), dtype=np.uint8)
    for polygon in region.get("polygons") or ():
        coords = np.asarray(polygon, dtype=np.int32) - np.asarray(outer[:2], dtype=np.int32)
        cv2.fillPoly(support, [coords], 1)
    if not np.any(support):
        support[top - outer[1]:bottom - outer[1], left - outer[0]:right - outer[0]] = 1
    return picture, support != 0


def _model(path):
    import onnxruntime as ort

    if path.stat().st_size != MODEL_BYTES:
        raise ValueError("El tamaño del peso ONNX no coincide con la publicación.")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != MODEL_SHA:
            raise ValueError("El SHA-256 del peso ONNX no coincide con la versión evaluada.")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    opts.enable_cpu_mem_arena = False
    opts.enable_mem_pattern = False
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    session = ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])
    return session


def _predict_mask(session, picture):
    import onnxruntime as ort

    width, height = picture.size
    scale = INPUT_SIZE / max(width, height)
    scaled = round(width * scale), round(height * scale)
    with picture.resize(scaled, Image.Resampling.BILINEAR) as resized:
        content = np.asarray(resized, dtype=np.float32) / np.float32(255)
    # The published OpenCV-DNN path takes RGB with its padding on the right/bottom.
    batch = np.zeros((1, 3, INPUT_SIZE, INPUT_SIZE), dtype=np.float32)
    batch[0, :, :scaled[1], :scaled[0]] = content.transpose(2, 0, 1)
    input_name = session.get_inputs()[0].name
    run_options = ort.RunOptions()
    done = Event()
    process = psutil.Process()
    limits = {"peak_sampled_rss_mib": process.memory_info().rss // MIB,
              "minimum_available_mib": psutil.virtual_memory().available // MIB}

    def observe():
        while not done.wait(.08):
            free = psutil.virtual_memory().available // MIB
            rss = process.memory_info().rss // MIB
            limits["peak_sampled_rss_mib"] = max(limits["peak_sampled_rss_mib"], rss)
            limits["minimum_available_mib"] = min(limits["minimum_available_mib"], free)
            if rss >= 1024 or free < 1550:
                run_options.terminate = True
                return

    watcher = Thread(target=observe, daemon=True)
    watcher.start()
    started = perf_counter()
    try:
        outputs = session.run(None, {input_name: batch}, run_options=run_options)
    finally:
        done.set()
        watcher.join()
    candidates = [value[0, 0] for value in outputs if value.ndim == 4 and value.shape[:2] == (1, 1)]
    if len(candidates) != 1:
        raise ValueError("No se identificó una salida única de máscara de texto.")
    mask = candidates[0]
    if not np.isfinite(mask).all() or mask.min() < -0.01 or mask.max() > 1.01:
        raise ValueError("La salida de máscara tiene valores inesperados.")
    upscaled = cv2.resize(mask, (INPUT_SIZE, INPUT_SIZE), interpolation=cv2.INTER_LINEAR)
    projected = cv2.resize(upscaled[:scaled[1], :scaled[0]], (width, height), interpolation=cv2.INTER_LINEAR)
    return projected, limits | {"seconds": round(perf_counter() - started, 3)}


def _mask_scores(probabilities, support, expected=None, protects=None):
    records = []
    for threshold in THRESHOLDS:
        selected = probabilities >= threshold
        inside = selected & support
        coverage = int(np.count_nonzero(selected))
        result = {"threshold": threshold, "predicted_pixels": coverage, "within_support": int(np.count_nonzero(inside)),
                  "outside_support": int(np.count_nonzero(selected & ~support))}
        if expected is not None:
            for label, candidate in (("raw", selected), ("clipped", inside)):
                target = np.count_nonzero(candidate & expected)
                union = np.count_nonzero(candidate | expected)
                result[label] = {"iou": round(target / union, 4),
                                 "ink_recall": round(target / np.count_nonzero(expected), 4),
                                 "precision": round(target / max(1, np.count_nonzero(candidate)), 4)}
            result["drawing_pixels_covered"] = int(np.count_nonzero(selected & protects))
        records.append(result)
    return records


def _repair_scores(source, ground_truth, probabilities, support, expected, protects):
    """Use the existing repair model and measure the change against known clean pixels."""
    from app.imaging import _migan_fill, _open_migan

    session = _open_migan()
    original_error = np.abs(source.astype(np.int16) - ground_truth)
    results = []
    for threshold in THRESHOLDS:
        mask = (probabilities >= threshold) & support
        repaired = _migan_fill(session, source, mask.astype(np.uint8) * 255)
        composed = np.where(mask[:, :, None], repaired, source)
        modified = np.any(composed != source, axis=2)
        if np.any(modified & ~support):
            raise ValueError("La reparación excedió el soporte autorizado.")
        output_error = np.abs(composed.astype(np.int16) - ground_truth)
        results.append({"threshold": threshold,
                        "initial_ink_mae": round(float(np.mean(original_error[expected])), 2),
                        "repaired_ink_mae": round(float(np.mean(output_error[expected])), 2),
                        "changed_non_ink_pixels": int(np.count_nonzero(modified & ~expected)),
                        "changed_protected_drawing_pixels": int(np.count_nonzero(modified & protects))})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=Path(".data/diagnostico/comic-text-detector/comictextdetector.pt.onnx"))
    parser.add_argument("--database", type=Path)
    parser.add_argument("--page", type=int, default=5)
    parser.add_argument("--region", default="r0009")
    parser.add_argument("--repair", action="store_true", help="Mide MI-GAN sobre el fondo sintético conocido.")
    args = parser.parse_args()
    if psutil.virtual_memory().available < 3100 * MIB:
        raise SystemExit("La prueba requiere 3100 MiB libres antes de cargar ONNX.")
    if os.name == "nt":
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    cv2.setNumThreads(1)
    start = perf_counter()
    session = _model(args.model)
    results = {"load_seconds": round(perf_counter() - start, 3)}
    picture, background, expected, support, protects = _synthetic_crop()
    with picture, background:
        source_pixels = np.array(picture)
        ground_truth = np.array(background)
        synthetic, timings = _predict_mask(session, picture)
    results["synthetic"] = timings | {"pixels_of_ink": int(np.count_nonzero(expected)),
                                        "masks": _mask_scores(synthetic, support, expected, protects)}
    if args.database:
        picture, support = _real_crop(args.database, args.page, args.region)
        with picture:
            proposed, timings = _predict_mask(session, picture)
            results["private_crop"] = timings | {"page": args.page, "region": args.region, "size": picture.size,
                                                  "masks": _mask_scores(proposed, support)}
    del session
    if args.repair:
        results["synthetic"]["repair"] = _repair_scores(
            source_pixels, ground_truth, synthetic, support, expected, protects
        )
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
