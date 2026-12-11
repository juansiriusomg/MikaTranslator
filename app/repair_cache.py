"""Reuse local masked repairs from the same backend and pipeline."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

import numpy as np


_CACHE_NAME = re.compile(r'[0-9a-f]{64}\.rgb')
_MODEL_VERSION = b'mika:migan_pipeline_v2:masked-rgb-v1:'


@dataclass(frozen=True)
class RepairIdentity:
    backend: str
    model_version: str
    weights_sha256: str
    parameters: tuple[tuple[str, str | int | float | bool], ...]
    mask_version: str
    pipeline_version: str

    def __post_init__(self):
        # Cache entries must be independent of the ordering of named settings.
        object.__setattr__(self, 'parameters', tuple(sorted(self.parameters)))

    def digest_prefix(self) -> bytes:
        return json.dumps(asdict(self), ensure_ascii=True, sort_keys=True,
                          separators=(',', ':'), allow_nan=False).encode('ascii')


MIGAN_IDENTITY = RepairIdentity(
    backend='mi-gan',
    model_version='migan_pipeline_v2',
    weights_sha256='6f1f3530a1a2324b19752018ce756088b07973cda8d7d890034ace5c8a48c40b',
    parameters=(('input', 'native-rgb-uint8'), ('mask', 'invert-uint8')),
    mask_version='glyph-mask-v1',
    pipeline_version='masked-rgb-v1',
)


class RepairCache:
    """Content-addressed local cache of repaired pixels, excluding untouched artwork."""

    def __init__(self, directory: Path, *, max_bytes: int = 64 * 1024 ** 2):
        self.directory = Path(directory)
        self.max_bytes = max(0, max_bytes)

    def apply(self, image: np.ndarray, mask: np.ndarray,
              processor: Callable[[np.ndarray, np.ndarray], np.ndarray], *,
              identity: RepairIdentity = MIGAN_IDENTITY) -> np.ndarray:
        if (image.dtype != np.uint8 or mask.dtype != np.uint8 or image.ndim != 3
                or image.shape[-1] != 3 or image.shape[:2] != mask.shape):
            raise ValueError('Imagen o máscara de reparación inválida.')
        covered = mask != 0
        count = np.count_nonzero(covered)
        if not count:
            return image.copy()
        # Existing MI-GAN pixels remain usable under the exact original semantics.
        prefix = (_MODEL_VERSION if identity == MIGAN_IDENTITY
                  else b'mika:repair-v2:' + identity.digest_prefix() + b':')
        hasher = hashlib.sha256(prefix + str(image.shape).encode('ascii'))
        hasher.update(memoryview(np.ascontiguousarray(image)))
        hasher.update(memoryview(np.ascontiguousarray(mask)))
        path = self.directory / (hasher.hexdigest() + '.rgb')
        cached = self._load(path, count * 3)
        if cached is not None:
            return self._combine(image, covered, np.frombuffer(cached, dtype=np.uint8).reshape((-1, 3)))

        repaired = processor(image, mask)
        if repaired.dtype != image.dtype or repaired.shape != image.shape:
            raise ValueError('El reparador devolvió una imagen incompatible.')
        pixels = repaired[covered]
        self._save(path, pixels.tobytes())
        return self._combine(image, covered, pixels)

    @staticmethod
    def _combine(image: np.ndarray, covered: np.ndarray, pixels: np.ndarray) -> np.ndarray:
        output = image.copy()
        output[covered] = pixels
        return output

    @staticmethod
    def _load(path: Path, expected: int) -> bytes | None:
        try:
            if path.is_symlink():
                return None
            with path.open('rb') as handle:
                data = handle.read(expected + 1)
        except OSError:
            return None
        return data if len(data) == expected else None

    def _save(self, path: Path, data: bytes) -> None:
        if len(data) > self.max_bytes:
            return
        temporary = None
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.directory, suffix='.tmp', delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(data)
            os.replace(temporary, path)
            self._prune(current=path)
        except OSError:
            # A cache write is optional. Rendering can proceed with the repair in memory.
            pass
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

    def _prune(self, current: Path) -> None:
        files, total = [], 0
        for path in self.directory.iterdir():
            if _CACHE_NAME.fullmatch(path.name) is None or path.is_symlink() or not path.is_file():
                continue
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            total += stat.st_size
            if path != current:
                files.append((stat.st_mtime_ns, path, stat.st_size))
        for _, path, size in sorted(files):
            if total <= self.max_bytes:
                break
            path.unlink(missing_ok=True)
            total -= size
