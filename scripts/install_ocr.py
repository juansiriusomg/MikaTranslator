"""Install pinned OCR language recognizers and local language identification data."""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / 'models' / 'ocr'
UV = ROOT / '.runtime' / 'uv' / 'uv.exe'
ONNX_BASE = 'https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5/rec/'
OPENCC_BASE = 'https://raw.githubusercontent.com/BYVoid/OpenCC/ver.1.1.9/data/dictionary/'
LANGID_WHEEL = 'py3langid-0.4.0-py3-none-any.whl'
LANGID_URL = f'https://files.pythonhosted.org/packages/69/2d/0eeff2727c970b1d553be70d15ba2d84e3830696c09a79d954c5ae3d5212/{LANGID_WHEEL}'
LANGID_SHA256 = 'c25bd038147951ba3a89efe9ec12cc7d2116cb6f311ff8af84ade398a8bc0616'
ASSETS = {
    'korean_PP-OCRv5_rec_mobile.onnx': (ONNX_BASE, 'cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b'),
    'cyrillic_PP-OCRv5_rec_mobile.onnx': (ONNX_BASE, '90f761b4bfcce0c8c561c0cb5c887b0971d3ec01c32164bdf7374a35b0982711'),
    'STCharacters.txt': (OPENCC_BASE, 'ed1d268e0ad028511dcf5b0089faed0a980ad332449ec11d481ceefde6879f41'),
    'TSCharacters.txt': (OPENCC_BASE, '6b5a0a799bea2bb22c001f635eaa3fc2904310f0c08addbff275477a80ecf09a'),
}


def checksum(path: Path) -> str:
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def install_asset(path: Path, url: str, expected: str, *, max_bytes: int = 32 * 1024**2) -> None:
    if path.is_file() and checksum(path) == expected:
        return
    print(f'Descargando el recurso local {path.name}...', flush=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.part', delete=False) as output:
        partial = Path(output.name)
    try:
        with urlopen(url, timeout=35) as source, partial.open('wb') as output:
            for block in iter(lambda: source.read(128 * 1024), b''):
                output.write(block)
                if output.tell() > max_bytes:
                    raise RuntimeError(f'{path.name} excede el tamaño esperado.')
        if checksum(partial) != expected:
            raise RuntimeError(f'La suma SHA-256 de {path.name} no coincide.')
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)


def install_language_identifier(repair: bool) -> None:
    try:
        if not repair and version('py3langid') == '0.4.0':
            return
    except PackageNotFoundError:
        pass
    cache = ROOT / '.runtime' / 'ocr-sources'
    cache.mkdir(parents=True, exist_ok=True)
    wheel = cache / LANGID_WHEEL
    install_asset(wheel, LANGID_URL, LANGID_SHA256)
    command = [str(UV), 'pip', 'install', '--no-deps', '--offline', '--python', sys.executable]
    if repair:
        command.append('--reinstall')
    subprocess.run([*command, str(wheel)], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repair', action='store_true')
    args = parser.parse_args()
    if not MODELS.resolve().is_relative_to(ROOT):
        raise RuntimeError('La carpeta de modelos OCR está fuera del proyecto.')
    MODELS.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(MODELS).free < 96 * 1024**2:
        raise RuntimeError('Se necesitan 96 MiB libres para instalar opciones de OCR.')
    failures = []
    try:
        install_language_identifier(args.repair)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        failures.append(f'identificador de idiomas ({type(error).__name__})')
    for name, (source, expected) in ASSETS.items():
        try:
            install_asset(MODELS / name, source + name, expected)
        except (OSError, RuntimeError) as error:
            failures.append(f'{name} ({type(error).__name__})')
    if failures:
        raise RuntimeError('No se pudieron preparar algunos recursos de OCR: ' + ', '.join(failures))
    print('Reconocedores de coreano y cirilico e identificacion de idiomas listos.')


if __name__ == '__main__':
    main()
