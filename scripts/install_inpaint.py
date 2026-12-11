"""Install the local MI-GAN reconstruction model and the optional CTD mask provider."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from install_ocr import install_asset


ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "models" / "inpaint"
SOURCE = "https://huggingface.co/andraniksargsyan/migan/resolve/406830d0fa60666da0071c342ad2fbc8f30c5c64/"
CTD_SOURCE = "https://github.com/zyddnys/manga-image-translator/releases/download/beta-0.2.1/comictextdetector.pt.onnx"
CTD_LICENSE = "https://raw.githubusercontent.com/zyddnys/manga-image-translator/162c05a0e6bd9c6170157b64b216f5a0f28196a2/LICENSE"


def main() -> None:
    parser = argparse.ArgumentParser(description='Verificar e instalar el modelo local MI-GAN.')
    parser.add_argument('--repair', action='store_true', help='Verificar y reponer los archivos dañados con los mismos hashes.')
    parser.add_argument('--comic-text-detector', action='store_true', help='Instalar también el detector opcional de máscaras.')
    args = parser.parse_args()
    if not MODEL_DIR.resolve().is_relative_to(ROOT):
        raise RuntimeError("La carpeta de reconstrucción queda fuera del proyecto.")
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    ctd_model = MODEL_DIR / "comictextdetector.pt.onnx"
    install_ctd = args.comic_text_detector or (args.repair and ctd_model.is_file())
    free_mib = 160 if install_ctd else 64
    if shutil.disk_usage(MODEL_DIR).free < free_mib * 1024**2:
        raise RuntimeError(f"Se necesitan {free_mib} MiB libres para instalar el modelo de reconstrucción.")
    install_asset(MODEL_DIR / "migan_pipeline_v2.onnx", SOURCE + "migan_pipeline_v2.onnx",
                  "6f1f3530a1a2324b19752018ce756088b07973cda8d7d890034ace5c8a48c40b")
    install_asset(MODEL_DIR / "LICENSE-MI-GAN.txt", SOURCE + "LICENSE",
                  "13348eaaebc0b07b0faf3a92db04e0858737713a917d064b599c87cac05b571f")
    print("MI-GAN listo para reconstruccion local.")
    if install_ctd:
        install_asset(ctd_model, CTD_SOURCE,
                      "1a86ace74961413cbd650002e7bb4dcec4980ffa21b2f19b86933372071d718f")
        install_asset(MODEL_DIR / "LICENSE-Comic-Text-Detector.txt", CTD_LICENSE,
                      "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986")
        print("Comic Text Detector verificado para mascaras de reconstruccion.")


if __name__ == "__main__":
    main()
