"""Install the optional, quantized OPUS-MT models from Helsinki's Marian weights."""

import argparse
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".runtime" / "opus-sources"
MODELS = ROOT / "models" / "opus-mt"
UV = ROOT / ".runtime" / "uv" / "uv.exe"
PACKAGES = {
    "ctranslate2": (
        "4.9.2",
        "https://files.pythonhosted.org/packages/03/e9/0d1f9fec50df4a8548663fd106a13a0220f95663d0bc811a4788e50145ed/ctranslate2-4.9.2-cp312-cp312-win_amd64.whl",
        "a934e7de1423696b7e880e946688829eecee9281e511cc183ee1301a9e23b969",
    ),
    "sentencepiece": (
        "0.2.3",
        "https://files.pythonhosted.org/packages/b5/78/47be22c27976afed9f88cb9bcdb225abb37991c1ff442a9234e64e7a3d23/sentencepiece-0.2.3-cp312-cp312-win_amd64.whl",
        "972af959c63cde446210a8935524806820c253afa4b0a97d83c206b857085f44",
    ),
}
ARCHIVES = {
    "ja-es": (
        "https://object.pouta.csc.fi/OPUS-MT-models/ja-es/opus-2020-01-16.zip",
        "e75f9b1b950e5ea1daa9de17fa479df32e9403eddd48b55bdc1391b781838b81",
        "opus.spm32k-spm32k.transformer-align.model1.npz.best-perplexity.npz",
    ),
    "en-es": (
        "https://object.pouta.csc.fi/Tatoeba-MT-models/eng-spa/opus-2021-02-19.zip",
        "f76bd91280deb275a36ccee61c1069e7808badd3e19ac73f0def08f18aaf896d",
        "opus.spm32k-spm32k.transformer.model1.npz.best-perplexity.npz",
    ),
}
VOCAB = "opus.spm32k-spm32k.vocab.yml"
MODEL_FILES = {"model.bin", "config.json", "shared_vocabulary.json", "source.spm", "target.spm", "LICENSE", "NOTICE.md"}


def sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def downloaded(name: str, url: str, digest: str) -> Path:
    destination = CACHE / name
    if destination.is_file() and sha256(destination) == digest:
        return destination
    print(f"Descargando {name} para la traducción ligera ...", flush=True)
    if shutil.disk_usage(CACHE).free < 1024 ** 3:
        raise RuntimeError("La traducción ligera necesita 1 GiB libre para preparar los modelos.")
    with tempfile.NamedTemporaryFile(dir=CACHE, suffix=".part", delete=False) as temporary:
        partial = Path(temporary.name)
    try:
        with urlopen(url, timeout=90) as response, partial.open("wb") as handle:
            shutil.copyfileobj(response, handle, length=1024 ** 2)
        if sha256(partial) != digest:
            raise RuntimeError(f"La suma SHA-256 de {name} no coincide.")
        partial.replace(destination)
    finally:
        partial.unlink(missing_ok=True)
    return destination


def install_packages(repair: bool) -> None:
    wheels = []
    for package, (expected, url, digest) in PACKAGES.items():
        try:
            installed = version(package) == expected
        except PackageNotFoundError:
            installed = False
        if repair or not installed:
            wheels.append(downloaded(url.rsplit("/", 1)[-1], url, digest))
    if wheels:
        command = [str(UV), "pip", "install", "--python", sys.executable, "--no-deps", "--offline"]
        if repair:
            command.append("--reinstall")
        subprocess.run(command + [str(wheel) for wheel in wheels], check=True)


def verified(folder: Path, archive_digest: str) -> bool:
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        return (
            manifest["archive"] == archive_digest
            and manifest["converter"] == PACKAGES["ctranslate2"][0]
            and manifest["files"].keys() == MODEL_FILES
            and all(sha256(folder / name) == digest for name, digest in manifest["files"].items())
        )
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return False


def install_model(pair: str, url: str, digest: str, weights: str) -> None:
    from ctranslate2.converters import MarianConverter

    destination = MODELS / pair
    if not destination.resolve().is_relative_to(MODELS.resolve()):
        raise RuntimeError("La ruta del modelo ligero queda fuera del proyecto.")
    if verified(destination, digest):
        return
    archive = downloaded(f"{pair}.zip", url, digest)
    print(f"Preparando los pesos INT8 de {pair} ...", flush=True)
    with tempfile.TemporaryDirectory(dir=CACHE, prefix=f"{pair}-") as work:
        work = Path(work)
        if not work.resolve().is_relative_to(CACHE.resolve()):
            raise RuntimeError("La carpeta temporal queda fuera del proyecto.")
        with ZipFile(archive) as bundle:
            for name in (weights, VOCAB, "source.spm", "target.spm", "LICENSE", "README.md"):
                with bundle.open(name) as source, (work / name).open("wb") as extracted:
                    shutil.copyfileobj(source, extracted, length=1024 ** 2)
        staged = work / "output"
        MarianConverter(str(work / weights), [str(work / VOCAB)]).convert(str(staged), quantization="int8")
        for name in ("source.spm", "target.spm", "LICENSE"):
            shutil.copyfile(work / name, staged / name)
        shutil.copyfile(work / "README.md", staged / "NOTICE.md")
        manifest = {
            "archive": digest,
            "converter": PACKAGES["ctranslate2"][0],
            "files": {name: sha256(staged / name) for name in sorted(MODEL_FILES)},
        }
        (staged / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        previous = work / "previous"
        if destination.exists():
            destination.rename(previous)
        try:
            staged.rename(destination)
        except OSError:
            if previous.exists():
                previous.rename(destination)
            raise


def main() -> None:
    import psutil

    parser = argparse.ArgumentParser()
    parser.add_argument("--repair", action="store_true")
    args = parser.parse_args()
    if os.name == "nt":
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    os.environ["OMP_NUM_THREADS"] = "2"
    if not CACHE.resolve().is_relative_to(ROOT) or not MODELS.resolve().is_relative_to(ROOT):
        raise RuntimeError("Las carpetas de instalación deben estar dentro del proyecto.")
    CACHE.mkdir(parents=True, exist_ok=True)
    MODELS.mkdir(parents=True, exist_ok=True)
    install_packages(args.repair)
    import ctranslate2
    import sentencepiece

    if "int8" not in ctranslate2.get_supported_compute_types("cpu"):
        raise RuntimeError("CTranslate2 no ofrece INT8 para esta CPU.")
    for pair, archive in ARCHIVES.items():
        install_model(pair, *archive)
        sentencepiece.SentencePieceProcessor(model_file=str(MODELS / pair / "source.spm"))
    print("Modelos ligeros de japones e ingles a espanol instalados.")


if __name__ == "__main__":
    main()
