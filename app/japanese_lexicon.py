"""Build and query an optional local index of JMnedict candidate readings."""
from __future__ import annotations

import argparse
from contextlib import closing
from functools import lru_cache
import gzip
import os
from pathlib import Path
import sqlite3
import tempfile
from xml.etree.ElementTree import iterparse

DEFAULT_INDEX = Path(__file__).resolve().parents[1] / ".runtime" / "linguistics" / "jmnedict.sqlite"
ATTRIBUTION = "JMnedict/ENAMDICT, Electronic Dictionary Research and Development Group, CC BY-SA 4.0"
LICENSE = "https://www.edrdg.org/edrdg/licence.html"
MAX_CANDIDATES = 24
CATEGORIES = {
    "given name or forename, gender not specified": (0, "given"),
    "female given name or forename": (0, "given"),
    "male given name or forename": (0, "given"),
    "family or surname": (1, "family"),
    "full name of a particular person": (1, "person"),
    "character": (1, "character"),
    "unclassified name": (2, "unclassified"),
}


def _person_category(entry) -> tuple[int, str] | None:
    kinds = {item.text.strip() for item in entry.findall("trans/name_type") if item.text and item.text.strip()}
    if not kinds:
        return 3, "unspecified"
    return min((CATEGORIES[kind] for kind in kinds if kind in CATEGORIES), default=None)


def build_index(source: Path, destination: Path) -> tuple[int, int]:
    """Import a user-provided JMnedict XML or gzip without network access."""
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if source == destination:
        raise ValueError("El índice necesita una ruta distinta del archivo fuente.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix=".jmnedict-", suffix=".sqlite", dir=destination.parent,
                                     delete=False) as scratch:
        temporary = Path(scratch.name)
    try:
        with closing(sqlite3.connect(temporary)) as db:
            db.executescript("""
                CREATE TABLE readings (
                    written TEXT NOT NULL, kana TEXT NOT NULL, priority INTEGER NOT NULL, category TEXT NOT NULL,
                    PRIMARY KEY (written,kana)
                ) WITHOUT ROWID;
                CREATE TABLE source (attribution TEXT NOT NULL, license TEXT NOT NULL);
            """)
            db.execute("INSERT INTO source VALUES (?, ?)", (ATTRIBUTION, LICENSE))
            opener = gzip.open if source.suffix.casefold() == ".gz" else open
            with opener(source, "rb") as stream:
                parser = iterparse(stream, events=("start", "end"))
                _, root = next(parser)
                if root.tag != "JMnedict":
                    raise ValueError("El archivo no contiene un documento JMnedict.")
                for event, element in parser:
                    if event != "end" or element.tag != "entry":
                        continue
                    category = _person_category(element)
                    if category is not None:
                        written = {part.text.strip() for part in element.findall("k_ele/keb") if part.text and part.text.strip()}
                        pairs = []
                        for reading in element.findall("r_ele"):
                            kana = reading.findtext("reb", "").strip()
                            if not kana:
                                continue
                            restrictions = {item.text.strip() for item in reading.findall("re_restr") if item.text}
                            variants = (written & restrictions if restrictions else written) or (() if written else (kana,))
                            pairs.extend((form, kana, *category) for form in variants)
                        db.executemany(
                            """INSERT INTO readings VALUES (?, ?, ?, ?)
                               ON CONFLICT(written,kana) DO UPDATE SET
                               priority=excluded.priority, category=excluded.category
                               WHERE (excluded.priority,excluded.category) < (readings.priority,readings.category)""",
                            pairs,
                        )
                    element.clear()
                    root.remove(element)
            count = db.execute("SELECT count(DISTINCT written), count(*) FROM readings").fetchone()
            if not count[0]:
                raise ValueError("JMnedict no contiene entradas que se puedan indexar.")
            db.commit()
        temporary.replace(destination)
        return count
    finally:
        temporary.unlink(missing_ok=True)


@lru_cache(maxsize=256)
def _look_up(path: Path, modified: int, names: tuple[str, ...]) -> dict[str, tuple[str, ...]]:
    result: dict[str, list[str]] = {}
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            inputs = ",".join("?" for _ in names)
            columns = {column[1] for column in db.execute("PRAGMA table_info(readings)")}
            # Earlier indexes remain readable until rebuilt from the original XML.
            ordering = "written, priority, kana" if "priority" in columns else "written, kana"
            for written, kana in db.execute(f"SELECT written, kana FROM readings WHERE written IN ({inputs}) ORDER BY {ordering}", names):
                candidates = result.setdefault(written, [])
                if len(candidates) < MAX_CANDIDATES:
                    candidates.append(kana)
    except sqlite3.Error:
        return {}
    return {written: tuple(candidates) for written, candidates in result.items()}


def lookup_names(names) -> dict[str, tuple[str, ...]]:
    candidates = tuple(sorted({candidate for candidate in names if candidate and len(candidate) <= 40}))[:120]
    if not candidates:
        return {}
    path = Path(os.environ.get("MIKA_JMNEDICT", DEFAULT_INDEX)).expanduser().resolve()
    try:
        modified = path.stat().st_mtime_ns
    except OSError:
        return {}
    return _look_up(path, modified, candidates)


def main() -> None:
    parser = argparse.ArgumentParser(description="Indexa un archivo XML de JMnedict en este equipo.")
    parser.add_argument("source", type=Path, help="XML o gzip obtenido de EDRDG")
    parser.add_argument("--output", type=Path, default=DEFAULT_INDEX, help="Ruta local para el índice SQLite")
    args = parser.parse_args()
    try:
        written, readings = build_index(args.source, args.output)
    except (OSError, sqlite3.Error, SyntaxError, ValueError) as error:
        parser.exit(1, f"No se pudo indexar JMnedict ({error}).\n")
    print(f"{written} grafías y {readings} lecturas candidatas indexadas.")
    print(f"{ATTRIBUTION} · {LICENSE}")


if __name__ == "__main__":
    main()
