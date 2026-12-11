"""Bounded local LaMa reconstruction and checks for candidate pixels."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
from math import log
from pathlib import Path
from threading import Event, Thread
from time import monotonic

import cv2
import numpy as np
import psutil

from .repair_cache import RepairIdentity


LAMA_PATH = Path(__file__).resolve().parents[1] / 'models' / 'inpaint' / 'lama_fp32.onnx'
LAMA_BYTES = 208_044_816
LAMA_REVISION = 'c3c0c9e468934d62e79c329e35d82dd09ff8c444'
LAMA_SHA256 = '1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6'
_TILE = 512
_OVERLAP = 96
_CONTEXT = 32
_MAX_TILES = 4
_MIB = 1024**2
LAMA_IDENTITY = RepairIdentity(
    backend='lama-onnx',
    model_version=f'carve-fp32-{LAMA_REVISION}',
    weights_sha256=LAMA_SHA256,
    parameters=(('tile', _TILE), ('overlap', _OVERLAP), ('context', _CONTEXT),
                ('image', 'rgb-float255'), ('mask', 'remove-float01'), ('blend', 'linear')),
    mask_version='glyph-mask-v1',
    pipeline_version='native-mask-blend-v1',
)


class LamaUnavailable(RuntimeError):
    """The installed backend or this crop cannot produce a usable candidate."""


class LamaDeferred(RuntimeError):
    """Temporary resource pressure prevented completing a candidate."""


@dataclass(frozen=True)
class RepairQuality:
    accepted: bool
    score: float
    reason: str
    seam: float
    texture_ratio: float


def _valid_crop(image, mask):
    return (isinstance(image, np.ndarray) and isinstance(mask, np.ndarray)
            and image.dtype == np.uint8 and mask.dtype == np.uint8
            and image.ndim == 3 and image.shape[2] == 3 and mask.shape == image.shape[:2]
            and image.size > 0)



def _structure_ring(covered: np.ndarray) -> np.ndarray:
    binary = covered.astype(np.uint8)
    outer = cv2.dilate(binary, np.ones((13, 13), dtype=np.uint8))
    margin = cv2.dilate(binary, np.ones((5, 5), dtype=np.uint8))
    return outer.astype(bool) & ~margin.astype(bool)


def structured_repair_context(image: np.ndarray, mask: np.ndarray) -> bool:
    """Check for coherent strong edges in original pixels outside the glyph neighborhood."""
    if not _valid_crop(image, mask):
        return False
    covered = mask != 0
    if np.count_nonzero(covered) < 32:
        return False
    ring = _structure_ring(covered)
    ring_size = np.count_nonzero(ring)
    if ring_size < 64:
        return False
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    edges = (cv2.Canny(gray, 28, 75) != 0) & ring
    _, _, components, _ = cv2.connectedComponentsWithStats(edges.astype(np.uint8), connectivity=8)
    sizes = components[1:, cv2.CC_STAT_AREA]
    runs = sizes[sizes >= 8]
    return bool(runs.sum() >= max(22, .008 * ring_size)
                and (len(runs) >= 2 or runs.max(initial=0) >= 20))


def _gradient_tensor(image: np.ndarray, domain: np.ndarray) -> tuple[np.ndarray, float]:
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    horizontal = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)[domain]
    vertical = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)[domain]
    xx = float(np.mean(horizontal * horizontal))
    yy = float(np.mean(vertical * vertical))
    xy = float(np.mean(horizontal * vertical))
    energy = xx + yy
    return np.array((xx - yy, 2 * xy), dtype=np.float32) / max(1., energy), energy


def repair_pattern_agreement(original: np.ndarray, candidate: np.ndarray, mask: np.ndarray) -> float | None:
    """Compare a reliable exterior edge direction with the rebuilt mask interior."""
    if not _valid_crop(original, mask) or not _valid_crop(candidate, mask):
        return None
    covered = mask != 0
    ring = _structure_ring(covered)
    core = cv2.erode(covered.astype(np.uint8), np.ones((3, 3), dtype=np.uint8)).astype(bool)
    if np.count_nonzero(ring) < 64 or np.count_nonzero(core) < 24:
        return None
    reference, energy = _gradient_tensor(original, ring)
    certainty = float(reference @ reference)
    if certainty < .25 or energy < 100:
        return None
    rebuilt, exposed_energy = _gradient_tensor(candidate, core)
    if exposed_energy < .08 * energy:
        return 0.0
    return min(1., max(0., float(reference @ rebuilt) / certainty))


def repair_quality(original: np.ndarray, candidate: np.ndarray, mask: np.ndarray) -> RepairQuality:
    """Measure mask safety, boundary continuity, and local texture preservation.

    The lower score is preferable for candidates produced using the same mask.
    Passing these checks does not establish that the entire glyph was detected.
    """
    reject = RepairQuality(False, float('inf'), 'invalid', 0.0, 0.0)
    if not _valid_crop(original, mask) or not _valid_crop(candidate, mask):
        return reject
    covered = mask != 0
    if not covered.any() or covered.all():
        return reject
    if not np.array_equal(original[~covered], candidate[~covered]):
        return RepairQuality(False, float('inf'), 'outside_mask', 0.0, 0.0)
    changed = np.any(original[covered] != candidate[covered], axis=1)
    if np.count_nonzero(changed) < max(1, .12 * changed.size):
        return RepairQuality(False, float('inf'), 'unchanged', 0.0, 0.0)

    ring = cv2.dilate(covered.astype(np.uint8), np.ones((7, 7), dtype=np.uint8)).astype(bool) & ~covered
    rgb = candidate.astype(np.int16)
    crossing, outside, inside = [], [], []
    span_pairs = ((np.s_[:-1, :], np.s_[1:, :]), (np.s_[:, :-1], np.s_[:, 1:]))
    for first, second in span_pairs:
        step = np.abs(rgb[first] - rgb[second]).max(axis=-1)
        crossing.append(step[covered[first] != covered[second]])
        outside.append(step[ring[first] & ring[second]])
        inside.append(step[covered[first] & covered[second]])
    crossing, outside, inside = map(np.concatenate, (crossing, outside, inside))
    if crossing.size < 4 or not outside.size:
        return reject
    seam = float(crossing.mean())
    local_mean = float(outside.mean())
    seam_limit = max(18., 1.65 * local_mean + 10., float(np.quantile(outside, .75)) + 8.)
    internal_mean = float(inside.mean()) if inside.size else local_mean
    texture_ratio = internal_mean / max(1., local_mean)
    texture_known = local_mean >= 8. and inside.size >= 16
    texture_risk = abs(log(max(.05, texture_ratio))) if texture_known else 0.0
    score = seam / seam_limit + .25 * texture_risk
    if seam > seam_limit:
        return RepairQuality(False, score, 'boundary', seam, texture_ratio)
    if ((texture_known and not .16 <= texture_ratio <= 3.5)
            or (inside.size >= 16 and local_mean < 3. and internal_mean > max(7., local_mean * 3. + 5.))):
        return RepairQuality(False, score, 'texture', seam, texture_ratio)
    return RepairQuality(True, score, 'ok', seam, texture_ratio)


def _tile_starts(length: int, positions: np.ndarray) -> list[int]:
    if length <= _TILE:
        return [0]
    first = max(0, int(positions[0]) - _CONTEXT)
    last = min(length, int(positions[-1]) + _CONTEXT + 1)
    if last - first <= _TILE:
        return [max(0, min(length - _TILE, (first + last - _TILE) // 2))]
    start = min(first, length - _TILE)
    finish = min(last - _TILE, length - _TILE)
    starts = list(range(start, finish + 1, _TILE - _OVERLAP))
    if starts[-1] != finish:
        starts.append(finish)
    return starts


def _edge_weights(begin: int, end: int, length: int) -> np.ndarray:
    weights = np.ones(end - begin, dtype=np.float32)
    feather = min(_OVERLAP // 2, (end - begin) // 2)
    if feather:
        ramp = (np.arange(feather, dtype=np.float32) + 1) / (feather + 1)
        if begin > 0:
            weights[:feather] = ramp
        if end < length:
            weights[-feather:] = ramp[::-1]
    return weights


def _padded_input(pixels, covered):
    height, width = covered.shape
    top, left = (_TILE - height) // 2, (_TILE - width) // 2
    pad = ((top, _TILE - height - top), (left, _TILE - width - left))
    raster = np.pad(pixels, (*pad, (0, 0)), mode='reflect')
    remove = np.pad(covered, pad, mode='constant')
    inputs = {
        'image': np.ascontiguousarray(raster.transpose(2, 0, 1)[None], dtype=np.float32) / np.float32(255),
        'mask': np.ascontiguousarray(remove[None, None], dtype=np.float32),
    }
    return inputs, (slice(top, top + height), slice(left, left + width))


def _open_session(path: Path):
    import onnxruntime as ort

    settings = ort.SessionOptions()
    settings.intra_op_num_threads = 2
    settings.inter_op_num_threads = 1
    settings.enable_cpu_mem_arena = False
    settings.enable_mem_pattern = False
    settings.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    session = ort.InferenceSession(str(path), sess_options=settings, providers=['CPUExecutionProvider'])
    inputs = {entry.name: (entry.shape, entry.type) for entry in session.get_inputs()}
    expected = {'image': (['batch', 3, _TILE, _TILE], 'tensor(float)'),
                'mask': (['batch', 1, _TILE, _TILE], 'tensor(float)')}
    if inputs != expected or len(session.get_outputs()) != 1:
        raise LamaUnavailable('La firma de tensores de LaMa no coincide con la revisión verificada.')
    return session


def _run_tile(session, inputs, *, checkpoint, timeout_seconds, running_mib):
    import onnxruntime as ort

    stop = Event()
    run_options = ort.RunOptions()
    deadline = monotonic() + timeout_seconds
    interruptions = []

    def observe():
        while not stop.wait(.25):
            try:
                if checkpoint is not None:
                    checkpoint()
                if psutil.virtual_memory().available < running_mib * _MIB:
                    raise LamaDeferred('La reconstrucción LaMa espera margen de RAM.')
                if monotonic() >= deadline:
                    raise LamaUnavailable('La reconstrucción LaMa superó el tiempo por mosaico.')
            except Exception as error:
                interruptions.append(error)
                run_options.terminate = True
                return

    guard = Thread(target=observe, name='Mika LaMa resources', daemon=True)
    guard.start()
    failure = None
    outputs = ()
    try:
        outputs = session.run(None, inputs, run_options=run_options)
    except Exception as error:
        failure = error
    finally:
        stop.set()
        guard.join()
    if interruptions:
        raise interruptions[0]
    if failure is not None:
        raise LamaUnavailable('La inferencia local de LaMa falló.') from failure
    if len(outputs) != 1 or outputs[0].shape != (1, 3, _TILE, _TILE):
        raise LamaUnavailable('LaMa devolvió dimensiones incompatibles.')
    output = outputs[0]
    if output.dtype != np.float32 or not np.isfinite(output).all():
        raise LamaUnavailable('LaMa devolvió píxeles inválidos.')
    return np.rint(np.clip(output[0].transpose(1, 2, 0), 0, 255)).astype(np.uint8)


class LamaReconstructor:
    """Lazily load LaMa on CPU and reconstruct only the supplied mask."""

    cache_identity = LAMA_IDENTITY

    def __init__(self, path: Path = LAMA_PATH, *, minimum_available_mib: int = 3500,
                 running_mib: int = 1800, timeout_seconds: float = 30):
        self.path = Path(path)
        self.minimum_available_mib = minimum_available_mib
        self.running_mib = running_mib
        self.timeout_seconds = timeout_seconds
        self._session = None
        self._verified_stamp = None

    def _model(self):
        floor = self.minimum_available_mib if self._session is None else self.running_mib
        if psutil.virtual_memory().available < floor * _MIB:
            raise LamaDeferred('La reconstrucción LaMa espera margen de RAM.')
        if self._session is None:
            try:
                stat = self.path.stat()
                stamp = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
                if stamp != self._verified_stamp:
                    if stat.st_size != LAMA_BYTES:
                        raise LamaUnavailable('Los pesos locales de LaMa faltan o requieren reparación.')
                    with self.path.open('rb') as stream:
                        if hashlib.file_digest(stream, 'sha256').hexdigest() != LAMA_SHA256:
                            raise LamaUnavailable('La firma SHA-256 de LaMa no coincide.')
                    self._verified_stamp = stamp
                self._session = _open_session(self.path)
            except LamaUnavailable:
                raise
            except Exception as error:
                raise LamaUnavailable('No se pudo abrir el modelo local de LaMa.') from error
        return self._session

    def repair(self, image: np.ndarray, mask: np.ndarray, *,
               checkpoint: Callable[[], object] | None = None) -> np.ndarray:
        if not _valid_crop(image, mask) or image.shape[0] * image.shape[1] > 1_600_000 or min(mask.shape) < 2:
            raise LamaUnavailable('El recorte excede el límite de reconstrucción LaMa.')
        output = image.copy()
        covered = mask != 0
        if not covered.any():
            return output
        if np.count_nonzero(covered) > .5 * covered.size:
            raise LamaUnavailable('La máscara LaMa abarca demasiado del recorte.')
        height, width = mask.shape
        xs = _tile_starts(width, np.flatnonzero(covered.any(axis=0)))
        ys = _tile_starts(height, np.flatnonzero(covered.any(axis=1)))
        tiles = []
        for top in ys:
            for left in xs:
                bottom, right = min(height, top + _TILE), min(width, left + _TILE)
                if covered[top:bottom, left:right].any():
                    tiles.append((top, bottom, left, right))
        if len(tiles) > _MAX_TILES:
            raise LamaUnavailable('El recorte requiere demasiados mosaicos LaMa.')

        weights = np.zeros(covered.shape, dtype=np.float32)
        mixed = np.zeros(image.shape, dtype=np.float32)
        try:
            for top, bottom, left, right in tiles:
                if checkpoint is not None:
                    checkpoint()
                tile = np.s_[top:bottom, left:right]
                active = covered[tile]
                inputs, crop = _padded_input(image[tile], active)
                prediction = _run_tile(self._model(), inputs, checkpoint=checkpoint,
                                       timeout_seconds=self.timeout_seconds, running_mib=self.running_mib)[crop]
                prior_weight = weights[tile]
                accumulated = mixed[tile]
                overlap = active & (prior_weight > 0)
                if np.count_nonzero(overlap) >= 8:
                    prior = accumulated[overlap] / prior_weight[overlap, None]
                    differences = np.max(np.abs(prediction[overlap] - prior), axis=1)
                    if float(np.quantile(differences, .80)) > 32:
                        raise LamaUnavailable('Los mosaicos LaMa discrepan en la zona compartida.')
                local_weight = _edge_weights(top, bottom, height)[:, None] * _edge_weights(left, right, width)
                accumulated[active] += prediction[active] * local_weight[active, None]
                prior_weight[active] += local_weight[active]
            if checkpoint is not None:
                checkpoint()
        except Exception:
            self.close()
            raise
        if np.any(weights[covered] <= 0):
            raise LamaUnavailable('Un mosaico LaMa dejó parte de la máscara sin reparar.')
        output[covered] = np.rint(mixed[covered] / weights[covered, None]).astype(np.uint8)
        return output

    def close(self) -> None:
        self._session = None

    def __enter__(self) -> LamaReconstructor:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
