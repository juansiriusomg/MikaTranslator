"""Compare a pinned Manga OCR ONNX export on the visual benchmark crops."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from time import perf_counter

import numpy as np
import onnxruntime as ort
from PIL import Image
import psutil

from app.imaging import detect_regions
from tests.quality_vision import _annotations, _edit_distance, _normalized
from tests.test_visual_coverage import artistic_page


FILES = {
    "encoder_model_quantized.onnx": "ddd1af56963093795705fa38da6ce7e6567d1658e7c7359db7e13fcd37dbf279",
    "decoder_model_quantized.onnx": "2e7177d2b0a59f1c612b694ed70c13971bee765cc2b2bc7bc9376e4753652f27",
    "vocab.txt": "344fbb6b8bf18c57839e924e2c9365434697e0227fac00b88bb4899b78aa594d",
}


def _prepare(directory):
    for name, expected in FILES.items():
        with (directory / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError(f"El hash del artefacto de evaluación {name} no coincide.")
    settings = ort.SessionOptions()
    settings.intra_op_num_threads = 1
    settings.inter_op_num_threads = 1
    settings.enable_cpu_mem_arena = False
    settings.enable_mem_pattern = False
    encoder, decoder = (ort.InferenceSession(str(directory / f"{stage}_model_quantized.onnx"),
                                             sess_options=settings, providers=["CPUExecutionProvider"])
                        for stage in ("encoder", "decoder"))
    vocab = (directory / "vocab.txt").read_text(encoding="utf-8").splitlines()
    if vocab[:5] != ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]"]:
        raise ValueError("Los tokens especiales del vocabulario no corresponden a esta exportación.")
    return encoder, decoder, vocab


def _manga(crop, encoder, decoder, vocab):
    raster = crop.convert("L").convert("RGB").resize((224, 224), Image.Resampling.BILINEAR)
    values = np.ascontiguousarray(np.asarray(raster, dtype=np.float32).transpose(2, 0, 1)[None] / np.float32(127.5) - 1)
    encoded = encoder.run(["last_hidden_state"], {"pixel_values": values})[0]
    tokens = [2]
    ended = False
    for _ in range(32):
        data = {"input_ids": np.asarray([tokens], dtype=np.int64), "encoder_hidden_states": encoded}
        logits = decoder.run(["logits"], data)[0]
        current = int(np.argmax(logits[0, -1]))
        if current == 3:
            ended = True
            break
        tokens.append(current)
    text = "".join(vocab[id].removeprefix("##") for id in tokens[1:] if id not in (0, 2, 4))
    return text, ended


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, default=Path(".data/diagnostico/manga-ocr-int8"), nargs="?")
    args = parser.parse_args()
    process = psutil.Process()
    if os.name == "nt":
        process.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    if psutil.virtual_memory().available < 2000 * 1024**2:
        raise SystemExit("La prueba requiere al menos 2000 MiB de RAM disponible.")
    start = perf_counter()
    encoder, decoder, vocab = _prepare(args.directory)
    startup = perf_counter() - start
    results = []
    errors = {"rapidocr": 0, "manga_ocr": 0}
    count = 0
    with artistic_page() as source:
        for reference in _annotations(source, True):
            left, top, right, bottom = reference["box"]
            with source.crop((left - 6, top - 6, right + 6, bottom + 6)) as crop:
                start = perf_counter()
                regions = detect_regions(crop, "rtl", "ja")
                classic = "".join(region["original"] for region in regions)
                rapid_time = perf_counter() - start
                start = perf_counter()
                manga, complete = _manga(crop, encoder, decoder, vocab)
                manga_time = perf_counter() - start
            expected = _normalized(reference["text"])
            count += len(expected)
            errors["rapidocr"] += _edit_distance(expected, _normalized(classic))
            errors["manga_ocr"] += _edit_distance(expected, _normalized(manga))
            results.append({"reference": reference["text"], "rapidocr": classic, "manga_ocr": manga,
                            "rapidocr_seconds": round(rapid_time, 3), "manga_ocr_seconds": round(manga_time, 3),
                            "complete": complete})
    with Image.new("L", (180, 72), 200) as blank:
        false_read, _ = _manga(blank, encoder, decoder, vocab)
    print(json.dumps({"startup_seconds": round(startup, 3), "reference_characters": count,
                      "cer": {engine: round(error / count, 3) for engine, error in errors.items()},
                      "rss_end_mib": round(process.memory_info().rss / 1024**2, 1), "blank_ocr": false_read,
                      "results": results}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
