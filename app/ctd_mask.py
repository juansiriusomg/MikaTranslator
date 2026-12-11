"""Optional Comic Text Detector mask proposals bounded to known text geometry."""

from __future__ import annotations

import hashlib
from pathlib import Path
from threading import Event, Thread
from time import monotonic

import cv2
import numpy as np
from PIL import Image
import psutil


DEFAULT_MODEL = Path(__file__).resolve().parents[1] / 'models' / 'inpaint' / 'comictextdetector.pt.onnx'
MODEL_BYTES = 94_669_756
MODEL_SHA = '1a86ace74961413cbd650002e7bb4dcec4980ffa21b2f19b86933372071d718f'
INPUT_SIZE = 1024
_MIB = 1024 ** 2
_MAX_CROP_SIDE = 768
_MAX_CROP_AREA = 384_000


def bounded_mask(probabilities: np.ndarray, allowed: np.ndarray) -> np.ndarray | None:
    """Accept OCR-aligned confident ink and return only pixels inside its support."""
    if (not isinstance(probabilities, np.ndarray) or not isinstance(allowed, np.ndarray)
            or probabilities.ndim != 2 or probabilities.shape != allowed.shape
            or probabilities.dtype.kind != 'f' or allowed.dtype not in (np.bool_, np.uint8)):
        return None
    if (not probabilities.size or not np.isfinite(probabilities).all()
            or probabilities.min() < -.01 or probabilities.max() > 1.01):
        return None

    support = allowed != 0
    support_size = int(np.count_nonzero(support))
    selected = probabilities >= .50
    core = probabilities >= .70
    total = int(np.count_nonzero(selected))
    core_size = int(np.count_nonzero(core))
    if support_size < 24 or total < 16 or core_size < max(5, total * .12):
        return None
    outside = int(np.count_nonzero(selected & ~support))
    if (outside > max(4, total * .15)
            or np.count_nonzero(core & ~support) > max(3, core_size * .15)):
        return None

    interior = (selected & support).astype(np.uint8)
    _, labels, components, _ = cv2.connectedComponentsWithStats(interior, connectivity=8)
    strong_counts = np.bincount(labels[core & support], minlength=len(components))
    area = components[:, cv2.CC_STAT_AREA]
    accepted = (area >= 5) & (strong_counts >= np.maximum(2, area * .12))
    accepted[0] = False
    mask = accepted[labels]
    covered = int(np.count_nonzero(mask))
    if (not max(16, support_size * .012) <= covered <= support_size * .42
            or outside > max(4, (covered + outside) * .15)):
        return None
    return mask.astype(np.uint8) * 255


def _valid_weight(path: Path) -> bool:
    try:
        if path.stat().st_size != MODEL_BYTES:
            return False
        with path.open('rb') as stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest() == MODEL_SHA
    except OSError:
        return False


def _load_session(path: Path):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.enable_cpu_mem_arena = False
    options.enable_mem_pattern = False
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    return ort.InferenceSession(str(path), sess_options=options, providers=['CPUExecutionProvider'])


def _prepare_rgb(array: np.ndarray):
    height, width = array.shape[:2]
    scale = INPUT_SIZE / max(width, height)
    resized_width, resized_height = round(width * scale), round(height * scale)
    with Image.fromarray(array) as picture, picture.resize((resized_width, resized_height), Image.Resampling.BILINEAR) as resized:
        content = np.asarray(resized, dtype=np.float32) / np.float32(255)
    # Official OpenCV-DNN preprocessing places image data in the top-left of the RGB tensor.
    batch = np.zeros((1, 3, INPUT_SIZE, INPUT_SIZE), dtype=np.float32)
    batch[0, :, :resized_height, :resized_width] = content.transpose(2, 0, 1)
    return batch, (resized_width, resized_height)


def _restore_probabilities(outputs, resized: tuple[int, int], shape: tuple[int, int]) -> np.ndarray | None:
    candidates = [output[0, 0] for output in outputs if isinstance(output, np.ndarray)
                  and output.ndim == 4 and output.shape[:2] == (1, 1)]
    if len(candidates) != 1:
        return None
    mask = candidates[0]
    if (mask.dtype.kind != 'f' or not mask.size or max(mask.shape) > INPUT_SIZE or not np.isfinite(mask).all()
            or mask.min() < -.01 or mask.max() > 1.01):
        return None
    width, height = resized
    upscaled = cv2.resize(mask.astype(np.float32, copy=False), (INPUT_SIZE, INPUT_SIZE), interpolation=cv2.INTER_LINEAR)
    return cv2.resize(upscaled[:height, :width], (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)


def _infer(session, batch, timeout_seconds: float):
    import onnxruntime as ort

    run_options = ort.RunOptions()
    done = Event()
    deadline = monotonic() + timeout_seconds

    def observe():
        while not done.wait(.1):
            if monotonic() >= deadline or psutil.virtual_memory().available < 1600 * _MIB:
                run_options.terminate = True
                return

    watcher = Thread(target=observe, name='CTD resources', daemon=True)
    watcher.start()
    try:
        result = session.run(None, {session.get_inputs()[0].name: batch}, run_options=run_options)
        return None if run_options.terminate else result
    finally:
        done.set()
        watcher.join()


class CTDMask:
    """Use with one work unit and close to free its optional CPU model."""

    def __init__(self, path: Path = DEFAULT_MODEL, *, minimum_available_mib: int = 2600,
                 timeout_seconds: float = 15):
        self.path = Path(path)
        self.minimum_available_mib = minimum_available_mib
        self.timeout_seconds = timeout_seconds
        self._session = None
        self._invalid_weight = False

    def suggest(self, array: np.ndarray, allowed: np.ndarray) -> np.ndarray | None:
        if (not isinstance(array, np.ndarray) or not isinstance(allowed, np.ndarray)
                or array.ndim != 3 or array.dtype != np.uint8 or array.shape[2] != 3
                or allowed.ndim != 2 or allowed.dtype not in (np.bool_, np.uint8)
                or array.shape[:2] != allowed.shape):
            return None
        height, width = allowed.shape
        if min(width, height) < 8 or max(width, height) > _MAX_CROP_SIDE or width * height > _MAX_CROP_AREA:
            return None
        if np.count_nonzero(allowed) < 24 or psutil.virtual_memory().available < self.minimum_available_mib * _MIB:
            return None
        try:
            if self._session is None:
                if self._invalid_weight:
                    return None
                if not _valid_weight(self.path):
                    self._invalid_weight = True
                    return None
                self._session = _load_session(self.path)
            batch, resized = _prepare_rgb(array)
            outputs = _infer(self._session, batch, self.timeout_seconds)
            if outputs is None:
                self.close()
                return None
            probabilities = _restore_probabilities(outputs, resized, allowed.shape)
            return bounded_mask(probabilities, allowed) if probabilities is not None else None
        except Exception:
            # Failure in the optional model leaves the existing artwork available for review.
            self.close()
            return None

    def close(self) -> None:
        self._session = None

    def __enter__(self) -> CTDMask:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
