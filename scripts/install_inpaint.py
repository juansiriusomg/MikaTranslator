"""Install the official, optional MI-GAN CPU reconstruction model."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from install_ocr import install_asset


ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "models" / "inpaint"
SOURCE = "https://huggingface.co/andraniksargsyan/migan/resolve/406830d0fa60666da0071c342ad2fbc8f30c5c64/"


def main() -> None:
    parser = argparse.ArgumentParser(description='Verificar e instalar el modelo local MI-GAN.')
    parser.add_argument('--repair', action='store_true', help='Verificar y reponer los archivos dañados con los mismos hashes.')
    parser.parse_args()
    if not MODEL_DIR.resolve().is_relative_to(ROOT):
        raise RuntimeError("La carpeta de reconstrucción queda fuera del proyecto.")
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(MODEL_DIR).free < 64 * 1024**2:
        raise RuntimeError("Se necesitan 64 MiB libres para instalar el modelo de reconstrucción.")
    install_asset(MODEL_DIR / "migan_pipeline_v2.onnx", SOURCE + "migan_pipeline_v2.onnx",
                  "6f1f3530a1a2324b19752018ce756088b07973cda8d7d890034ace5c8a48c40b")
    install_asset(MODEL_DIR / "LICENSE-MI-GAN.txt", SOURCE + "LICENSE",
                  "13348eaaebc0b07b0faf3a92db04e0858737713a917d064b599c87cac05b571f")
    print("MI-GAN listo para reconstruccion local.")


if __name__ == "__main__":
    main()
