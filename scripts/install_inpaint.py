"""Install local background reconstruction weights and masking resources."""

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
LAMA_SOURCE = "https://huggingface.co/Carve/LaMa-ONNX/resolve/c3c0c9e468934d62e79c329e35d82dd09ff8c444/lama_fp32.onnx"
LAMA_LICENSE = "https://www.apache.org/licenses/LICENSE-2.0.txt"


def main() -> None:
    parser = argparse.ArgumentParser(description='Verificar e instalar modelos locales de reconstrucción.')
    parser.add_argument('--repair', action='store_true', help='Verificar y reponer los archivos dañados con los mismos hashes.')
    parser.add_argument('--comic-text-detector', action='store_true', help='Instalar también el detector opcional de máscaras.')
    parser.add_argument('--lama', action='store_true', help='Instalar LaMa ONNX para la recuperación selectiva.')
    args = parser.parse_args()
    if not MODEL_DIR.resolve().is_relative_to(ROOT):
        raise RuntimeError("La carpeta de reconstrucción queda fuera del proyecto.")
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    ctd_model = MODEL_DIR / "comictextdetector.pt.onnx"
    install_ctd = args.comic_text_detector or (args.repair and ctd_model.is_file())
    lama_model = MODEL_DIR / "lama_fp32.onnx"
    install_lama = args.lama or (args.repair and lama_model.is_file())
    free_mib = 64 + 96 * install_ctd + 200 * install_lama
    if shutil.disk_usage(MODEL_DIR).free < free_mib * 1024**2:
        raise RuntimeError(f"Se necesitan {free_mib} MiB libres para instalar el modelo de reconstrucción.")
    install_asset(MODEL_DIR / "migan_pipeline_v2.onnx", SOURCE + "migan_pipeline_v2.onnx",
                  "6f1f3530a1a2324b19752018ce756088b07973cda8d7d890034ace5c8a48c40b")
    install_asset(MODEL_DIR / "LICENSE-MI-GAN.txt", SOURCE + "LICENSE",
                  "13348eaaebc0b07b0faf3a92db04e0858737713a917d064b599c87cac05b571f")
    print("MI-GAN listo para reconstruccion local.")
    if install_ctd:
        install_asset(ctd_model, CTD_SOURCE,
                      "1a86ace74961413cbd650002e7bb4dcec4980ffa21b2f19b86933372071d718f", max_bytes=94_669_756)
        install_asset(MODEL_DIR / "LICENSE-Comic-Text-Detector.txt", CTD_LICENSE,
                      "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986")
        print("Comic Text Detector verificado para mascaras de reconstruccion.")
    if install_lama:
        install_asset(lama_model, LAMA_SOURCE,
                      "1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6", max_bytes=208_044_816)
        install_asset(MODEL_DIR / "LICENSE-LaMa-Apache-2.0.txt", LAMA_LICENSE,
                      "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30")
        print("LaMa ONNX verificado para reconstruccion local selectiva.")


if __name__ == "__main__":
    main()
