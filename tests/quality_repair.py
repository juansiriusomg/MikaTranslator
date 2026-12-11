"""Compare local MI-GAN and Carve LaMa on the same synthetic CTD glyph masks."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter, sleep

import cv2
import numpy as np
import psutil

from tests import quality_ctd


LAMA_REVISION = "c3c0c9e468934d62e79c329e35d82dd09ff8c444"
LAMA_BYTES = 208_044_816
LAMA_SHA = "1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6"
DIAGNOSTICS = Path(".data/diagnostico")
MIB = 1024**2
MIN_START_MIB = 4700
MIN_RUNNING_MIB = 1800
RSS_LIMITS = {"ctd": 1300, "migan": 1100, "lama": 2700}


def _open_lama(path):
    import onnxruntime as ort

    if path.stat().st_size != LAMA_BYTES:
        raise ValueError("El tamaño de LaMa FP32 no coincide con la revisión evaluada.")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != LAMA_SHA:
            raise ValueError("El SHA-256 de LaMa FP32 no coincide con la revisión evaluada.")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    opts.enable_cpu_mem_arena = False
    opts.enable_mem_pattern = False
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    session = ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])
    inputs = {item.name: (item.shape, item.type) for item in session.get_inputs()}
    if inputs != {"image": (["batch", 3, 512, 512], "tensor(float)"), "mask": (["batch", 1, 512, 512], "tensor(float)")}:
        raise ValueError("Los tensores de entrada de LaMa no coinciden con la revisión evaluada.")
    return session


def _lama_fill(session, pixels, mask):
    source = np.ascontiguousarray(pixels.transpose(2, 0, 1)[None], dtype=np.float32) / np.float32(255)
    removal = np.ascontiguousarray(mask[None, None], dtype=np.float32)
    output, = session.run(None, {"image": source, "mask": removal})
    if output.shape != source.shape or not np.isfinite(output).all():
        raise ValueError("LaMa devolvió una imagen no válida.")
    return np.clip(output[0].transpose(1, 2, 0), 0, 255).astype(np.uint8)


def _ctd(model, samples):
    started = perf_counter()
    session = quality_ctd._model(model)
    load_seconds = perf_counter() - started
    picture, background, expected, support, protects = quality_ctd._synthetic_crop()
    with picture, background:
        probabilities, timings = quality_ctd._predict_mask(session, picture)
        np.savez(samples, source=np.asarray(picture), background=np.asarray(background), expected=expected,
                 support=support, protects=protects, probabilities=probabilities)
    return {"load_seconds": round(load_seconds, 3), **timings,
            "masks": quality_ctd._mask_scores(probabilities, support, expected, protects)}


def _repair(stage, model, samples):
    from app.imaging import _migan_fill, _open_migan

    with np.load(samples) as data:
        source, background, expected, support, protects, probabilities = (
            data[name] for name in ("source", "background", "expected", "support", "protects", "probabilities")
        )
    height, width = source.shape[:2]
    # Both models see the same 512 px context, with the original crop at 1:1 scale.
    top, left = (512 - height) // 2, (512 - width) // 2
    pad = ((top, 512 - top - height), (left, 512 - left - width))
    padded = np.pad(source, (*pad, (0, 0)), mode="reflect")
    extent = (slice(top, top + height), slice(left, left + width))
    initial_error = np.abs(source.astype(np.int16) - background)
    drawing = np.min(background, axis=2) < 153
    started = perf_counter()
    session = _open_migan() if stage == "migan" else _open_lama(model)
    load_seconds = perf_counter() - started
    records = []
    for threshold in quality_ctd.THRESHOLDS:
        mask = (probabilities >= threshold) & support
        padded_mask = np.pad(mask, pad)
        started = perf_counter()
        if stage == "migan":
            repaired = _migan_fill(session, padded, padded_mask.astype(np.uint8) * 255)
        else:
            repaired = _lama_fill(session, padded, padded_mask)
        seconds = perf_counter() - started
        composed = np.where(mask[:, :, None], repaired[extent], source)
        changed = np.any(composed != source, axis=2)
        output_error = np.abs(composed.astype(np.int16) - background)
        outside_mask = int(np.count_nonzero(changed & ~mask))
        protected_changes = int(np.count_nonzero(changed & protects))
        if outside_mask or protected_changes:
            raise ValueError("La composición cambió píxeles protegidos.")
        records.append({
            "threshold": threshold,
            "seconds": round(seconds, 3),
            "mask_pixels": int(np.count_nonzero(mask)),
            "initial_ink_mae": round(float(np.mean(initial_error[expected])), 2),
            "repaired_ink_mae": round(float(np.mean(output_error[expected])), 2),
            "masked_area_mae": round(float(np.mean(output_error[mask])), 2),
            "changed_outside_mask": outside_mask,
            "changed_protected_drawing": protected_changes,
            "changed_drawing_without_source_ink": int(np.count_nonzero(changed & drawing & ~expected)),
        })
    return {"load_seconds": round(load_seconds, 3), "repairs": records}


def _memory(process):
    try:
        family = [process, *process.children(recursive=True)]
    except psutil.NoSuchProcess:
        return 0
    total = 0
    for member in family:
        try:
            total += member.memory_info().rss
        except psutil.NoSuchProcess:
            pass
    return total // MIB


def _run_stage(stage, model, samples):
    start_free = psutil.virtual_memory().available // MIB
    if start_free < MIN_START_MIB:
        raise RuntimeError(f"{stage}: hay {start_free} MiB libres y se requieren {MIN_START_MIB} MiB.")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    command = [sys.executable, "-X", "utf8", "-m", "tests.quality_repair", "--stage", stage,
               "--model", str(model), "--samples", str(samples)]
    started = perf_counter()
    peak = 0
    minimum = start_free
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as output:
        with subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT, creationflags=flags) as child:
            process = psutil.Process(child.pid)
            while child.poll() is None:
                peak = max(peak, _memory(process))
                minimum = min(minimum, psutil.virtual_memory().available // MIB)
                if peak >= RSS_LIMITS[stage] or minimum < MIN_RUNNING_MIB or perf_counter() - started > 120:
                    # The virtualenv launcher can have a separate CPython child on Windows.
                    try:
                        descendants = process.children(recursive=True)
                    except psutil.NoSuchProcess:
                        descendants = []
                    for member in reversed(descendants):
                        try:
                            member.kill()
                        except psutil.NoSuchProcess:
                            pass
                    if child.poll() is None:
                        child.kill()
                    raise RuntimeError(f"{stage}: prueba interrumpida, pico {peak} MiB, RAM libre mínima {minimum} MiB.")
                sleep(.08)
        output.seek(0)
        lines = output.read().splitlines()
    if child.returncode or not lines:
        raise RuntimeError(f"{stage}: el proceso terminó con código {child.returncode}\n" + "\n".join(lines[-10:]))
    return json.loads(lines[-1]) | {
        "initial_available_mib": start_free, "minimum_available_mib": minimum, "peak_sampled_rss_mib": peak,
        "elapsed_seconds": round(perf_counter() - started, 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ctd", type=Path, default=DIAGNOSTICS / "comic-text-detector/comictextdetector.pt.onnx")
    parser.add_argument("--lama", type=Path, default=DIAGNOSTICS / "lama/lama_fp32.onnx")
    parser.add_argument("--stage", choices=tuple(RSS_LIMITS), help=argparse.SUPPRESS)
    parser.add_argument("--model", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--samples", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if os.name == "nt":
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    cv2.setNumThreads(1)
    try:
        if args.stage:
            if args.model is None or args.samples is None:
                parser.error("La fase interna requiere modelo y muestras.")
            result = (_ctd(args.model, args.samples) if args.stage == "ctd"
                      else _repair(args.stage, args.model, args.samples))
            print(json.dumps(result))
            return
        with tempfile.TemporaryDirectory(prefix="mika-repair-") as temp:
            samples = Path(temp) / "sample.npz"
            report = {"lama_revision": LAMA_REVISION, "lama_sha256": LAMA_SHA, "sample": "ctd_artificial_hatching"}
            for stage, model in (("ctd", args.ctd), ("migan", args.lama), ("lama", args.lama)):
                report[stage] = _run_stage(stage, model, samples)
                print(f"{stage}: {report[stage]['elapsed_seconds']:.3f} s", file=sys.stderr, flush=True)
            print(json.dumps(report, ensure_ascii=False, indent=2))
    except (OSError, ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
