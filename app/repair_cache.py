"""Reuse safe masked MI-GAN results when only the lettering changed."""

from __future__ import annotations

from collections.abc import Callable
import hashlib
import os
from pathlib import Path
import re
import tempfile

import numpy as np


_CACHE_NAME = re.compile(r'[0-9a-f]{64}\.rgb')
_MODEL_VERSION = b'mika:migan_pipeline_v2:masked-rgb-v1:'


class RepairCache:
    """Content-addressed local cache of repaired pixels, excluding untouched artwork."""

    def __init__(self, directory: Path, *, max_bytes: int = 64 * 1024 ** 2):
        self.directory = Path(directory)
        self.max_bytes = max(0, max_bytes)

    def apply(self, image: np.ndarray, mask: np.ndarray,
              processor: Callable[[np.ndarray, np.ndarray], np.ndarray]) -> np.ndarray:
        if (image.dtype != np.uint8 or mask.dtype != np.uint8 or image.ndim != 3
                or image.shape[-1] != 3 or image.shape[:2] != mask.shape):
            raise ValueError('Imagen o máscara de reparación inválida.')
        covered = mask != 0
        count = np.count_nonzero(covered)
        if not count:
            return image.copy()
        hasher = hashlib.sha256(_MODEL_VERSION + str(image.shape).encode('ascii'))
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
