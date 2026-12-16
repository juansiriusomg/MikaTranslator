from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .characters import alias_profiles, cast_records
from .narrative import excerpts, observations, source_with_readings


ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get('MIKA_DATA_DIR', ROOT / '.data')).resolve()
PROFILES = {
    'light': {'threads': 2, 'context_tokens': 768, 'window': 1, 'memory_floor_mib': 4900, 'vram_floor_mib': 1024},
    'balanced': {'threads': 3, 'context_tokens': 1536, 'window': 1, 'memory_floor_mib': 4300, 'vram_floor_mib': 896},
    'quality': {'threads': 3, 'context_tokens': 2048, 'window': 2, 'memory_floor_mib': 4300, 'vram_floor_mib': 896},
    'night': {'threads': 5, 'context_tokens': 2048, 'window': 2, 'memory_floor_mib': 4000, 'vram_floor_mib': 768},
}
DEFAULTS = {'mode': 'quality', 'backend': 'auto', 'model_path': '', 'source': 'auto', 'direction': 'rtl', 'target': 'es',
            'notifications': True, 'translate_sfx': True, 'editorial_enabled': True,
            'editorial_profile': 'natural', 'editorial_model': 'auto', 'scene_batch': 6,
            'editorial_retries': 1, 'visual_budget': 1, 'recovery_budget': 3,
            'post_ocr_budget': 2, 'supervision_retries': 3}
ACTIVE = ('running', 'pausing', 'stopping')
SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
    id TEXT PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL, fingerprint TEXT NOT NULL,
    created REAL NOT NULL, status TEXT NOT NULL, options TEXT NOT NULL, message TEXT NOT NULL DEFAULT '',
    priority INTEGER NOT NULL DEFAULT 0, seconds REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pages(
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, number INTEGER NOT NULL,
    ref TEXT NOT NULL, phase TEXT NOT NULL DEFAULT 'pending', regions TEXT NOT NULL DEFAULT '[]',
    warnings TEXT NOT NULL DEFAULT '[]', translated_image TEXT, revision INTEGER NOT NULL DEFAULT 0,
    elapsed REAL NOT NULL DEFAULT 0, PRIMARY KEY(project_id, number)
);
CREATE TABLE IF NOT EXISTS corrections(
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, page INTEGER NOT NULL,
    change_id INTEGER PRIMARY KEY AUTOINCREMENT, before_json TEXT NOT NULL, after_json TEXT NOT NULL,
    applied INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS glossary(
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, term TEXT NOT NULL,
    translation TEXT NOT NULL, page INTEGER,
    PRIMARY KEY(project_id, term)
);
CREATE TABLE IF NOT EXISTS preferences(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(
    id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL, project_id TEXT, kind TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pages_status ON pages(project_id, phase, number);
PRAGMA user_version=1;
"""
MEMORY_SCHEMA = """
CREATE TABLE IF NOT EXISTS narrative_notes(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, description TEXT NOT NULL, first_page INTEGER, region_id TEXT,
    confirmed INTEGER NOT NULL DEFAULT 1
);
PRAGMA user_version=2;
"""
SEARCH_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS dialogue_search USING fts5(
    project UNINDEXED, page UNINDEXED, region UNINDEXED, source, translation UNINDEXED, tokenize='trigram'
);
INSERT INTO dialogue_search(project,page,region,source,translation)
SELECT project_id, number, json_extract(value,'$.id'), json_extract(value,'$.original'), json_extract(value,'$.translation')
FROM pages, json_each(regions)
WHERE phase IN ('done','review') AND coalesce(json_extract(value,'$.translation'),'')<>''
    AND coalesce(json_extract(value,'$.original'),'')<>'';
PRAGMA user_version=3;
"""
SEARCH_REFS_SCHEMA = """
CREATE TABLE IF NOT EXISTS dialogue_search_refs(
    project TEXT NOT NULL, page INTEGER NOT NULL, region TEXT NOT NULL, docid INTEGER NOT NULL,
    PRIMARY KEY(project,page,region)
);
INSERT OR REPLACE INTO dialogue_search_refs(project,page,region,docid)
    SELECT project,page,region,rowid FROM dialogue_search;
PRAGMA user_version=4;
"""
OBSERVATIONS_SCHEMA = """
CREATE TABLE IF NOT EXISTS page_memory(
    project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    page INTEGER NOT NULL, observations TEXT NOT NULL, excerpts TEXT NOT NULL,
    PRIMARY KEY(project,page)
);
PRAGMA user_version=5;
"""
CHAPTER_SCHEMA = """
ALTER TABLE pages ADD COLUMN chapter TEXT NOT NULL DEFAULT '';
PRAGMA user_version=6;
"""
APPROVAL_SCHEMA = """
ALTER TABLE pages ADD COLUMN approved REAL;
PRAGMA user_version=7;
"""
ARCHIVE_SCHEMA = """
CREATE TABLE IF NOT EXISTS archived_projects(
    id TEXT PRIMARY KEY, title TEXT NOT NULL, source TEXT NOT NULL, fingerprint TEXT NOT NULL,
    archived REAL NOT NULL, snapshot TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS archived_source ON archived_projects(fingerprint, archived DESC);
PRAGMA user_version=8;
"""
DIAGNOSTIC_SCHEMA = """
ALTER TABLE pages ADD COLUMN diagnostics TEXT NOT NULL DEFAULT '{}';
PRAGMA user_version=9;
"""
ARCHIVE_TABLES = ('pages', 'corrections', 'glossary', 'narrative_notes', 'events')


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def source_files(source, refs):
    if source.is_file():
        return [source]
    files = []
    for ref in refs:
        page = (source / ref).resolve(strict=True)
        if not page.is_relative_to(source) or not page.is_file():
            raise ValueError('Una página queda fuera de la carpeta importada.')
        files.append(page)
    return files


def source_fingerprint(source, refs):
    files = source_files(source, refs)
    if source.is_file():
        with source.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    else:
        combined = hashlib.sha256()
        for page in files:
            with page.open('rb') as stream:
                combined.update(hashlib.file_digest(stream, 'sha256').digest())
        digest = combined.hexdigest()
    return hashlib.sha256(encode([digest, refs]).encode()).hexdigest()


def apply_region_changes(before, submitted, current):
    baseline = {region['id']: region for region in before}
    changed = {region['id']: region for region in submitted}
    latest = {region['id']: region for region in current}
    merged = {}
    for original in current:
        identifier = original['id']
        if identifier not in baseline:
            merged[identifier] = original
        elif identifier in changed:
            old, new = baseline[identifier], changed[identifier]
            item = copy.deepcopy(original)
            for key in old.keys() - new.keys():
                item.pop(key, None)
            for key, value in new.items():
                if key not in old or old[key] != value:
                    item[key] = value
            merged[identifier] = item
    for region in submitted:
        if region['id'] not in latest and region['id'] not in baseline:
            merged[region['id']] = region
    order = dict.fromkeys(region['id'] for region in (*submitted, *current))
    return [merged[identifier] for identifier in order if identifier in merged]


class Store:
    def __init__(self, directory=DATA):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.db_path = self.directory / 'studio.db'
        with self.connect() as db:
            if db.execute('PRAGMA journal_mode').fetchone()[0] != 'wal':
                db.execute('PRAGMA journal_mode=WAL')
        with self.connect(write=True) as db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            migrations = (SCHEMA, MEMORY_SCHEMA, SEARCH_SCHEMA, SEARCH_REFS_SCHEMA, OBSERVATIONS_SCHEMA,
                          CHAPTER_SCHEMA, APPROVAL_SCHEMA, ARCHIVE_SCHEMA, DIAGNOSTIC_SCHEMA)
            if version > len(migrations):
                raise RuntimeError('Base de datos de una versión posterior')
            for migration in migrations[version:]:
                for statement in migration.strip().rstrip(';').split(';'):
                    db.execute(statement)
            if 0 < version < 5:
                for row in db.execute("SELECT project_id,number,regions FROM pages WHERE phase IN ('done','review')"):
                    self.index_memory(db, row['project_id'], row['number'], json.loads(row['regions']))

    @contextmanager
    def connect(self, write=False):
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            if write:
                db.execute('BEGIN IMMEDIATE')
            yield db
            if write:
                db.commit()
        finally:
            db.close()

    def settings(self):
        with self.connect() as db:
            return DEFAULTS | {row['key']: json.loads(row['value']) for row in db.execute('SELECT * FROM preferences')}

    def configure(self, changes):
        with self.connect(write=True) as db:
            db.executemany('INSERT INTO preferences VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                           [(key, encode(value)) for key, value in changes.items()])

    def add(self, source, refs, options=None):
        from .imaging import chapter_names

        source = Path(source).resolve(strict=True)
        refs = list(refs)
        if not refs:
            raise ValueError('La obra no contiene páginas en el rango elegido.')
        fingerprint = source_fingerprint(source, refs)
        settings = self.settings() | {'native_scan': True} | (options or {})
        try:
            chapters = chapter_names(source, refs)
        except (OSError, ValueError, RuntimeError):
            chapters = [''] * len(refs)
        with self.connect(write=True) as db:
            prior = db.execute('SELECT id,source,status FROM projects WHERE fingerprint=?', (fingerprint,)).fetchone()
            if prior:
                if prior['status'] not in ACTIVE and not Path(prior['source']).exists():
                    db.execute('UPDATE projects SET source=? WHERE id=?', (str(source), prior['id']))
                db.executemany('UPDATE pages SET chapter=? WHERE project_id=? AND number=? AND chapter=\'\'',
                               [(chapter, prior['id'], index) for index, chapter in enumerate(chapters, 1) if chapter])
                return prior['id'], False
            if not settings.get('characters'):
                archived = db.execute('SELECT snapshot FROM archived_projects WHERE fingerprint=? ORDER BY archived DESC', (fingerprint,))
                for previous in archived:
                    characters = json.loads(json.loads(previous[0])['project']['options']).get('characters')
                    if characters:
                        settings['characters'] = characters
                        break
            identifier = uuid.uuid4().hex
            db.execute('INSERT INTO projects(id,source,title,fingerprint,created,status,options) VALUES(?,?,?,?,?,?,?)',
                       (identifier, str(source), source.stem if source.is_file() else source.name, fingerprint,
                        time.time(), 'ready', encode(settings)))
            db.executemany('INSERT INTO pages(project_id,number,ref,chapter) VALUES(?,?,?,?)',
                           [(identifier, index, ref, chapter) for index, (ref, chapter) in enumerate(zip(refs, chapters, strict=True), 1)])
        return identifier, True

    def projects(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('''SELECT projects.*, COUNT(pages.number) AS total,
                SUM(pages.phase IN ('done','review')) AS completed, SUM(pages.phase='review') AS warnings,
                SUM(pages.phase='error') AS errors FROM projects JOIN pages ON projects.id=pages.project_id
                GROUP BY projects.id ORDER BY projects.priority DESC, projects.created''')]

    def source_paths(self):
        with self.connect() as db:
            return [row[0] for row in db.execute('SELECT source FROM projects UNION SELECT source FROM archived_projects')]

    def archives(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute('SELECT id,title,archived FROM archived_projects ORDER BY archived DESC, title')]

    def archive(self, identifier=None, *, restart=False):
        if restart and not identifier:
            raise ValueError('Selecciona la obra que vas a retraducir.')
        with self.connect(write=True) as db:
            if identifier:
                rows = list(db.execute('SELECT * FROM projects WHERE id=?', (identifier,)))
            else:
                rows = list(db.execute('SELECT * FROM projects'))
            if any(row['status'] in ACTIVE for row in rows):
                raise ValueError('Detén el trabajo activo antes de archivar la obra.')
            rendering = db.execute("SELECT 1 FROM pages WHERE phase='rendering' AND (? IS NULL OR project_id=?) LIMIT 1",
                                   (identifier, identifier)).fetchone()
            if rendering:
                raise ValueError('Espera a que termine la recomposición antes de archivar.')
            created = None
            for row in rows:
                project = dict(row)
                key = project['id']
                snapshot = {'project': project}
                for table in ARCHIVE_TABLES:
                    snapshot[table] = [dict(item) for item in db.execute(f'SELECT * FROM {table} WHERE project_id=?', (key,))]
                stamp = time.time()
                db.execute('INSERT INTO archived_projects VALUES(?,?,?,?,?,?)', (key, project['title'], project['source'],
                           project['fingerprint'], stamp, encode(snapshot)))
                if restart:
                    created = uuid.uuid4().hex
                    db.execute('''INSERT INTO projects(id,source,title,fingerprint,created,status,options,priority)
                                  VALUES(?,?,?,?,?,'ready',?,?)''', (created, project['source'], project['title'],
                               project['fingerprint'], stamp, project['options'], project['priority']))
                    db.execute('''INSERT INTO pages(project_id,number,ref,chapter)
                                  SELECT ?,number,ref,chapter FROM pages WHERE project_id=?''', (created, key))
                db.execute('DELETE FROM dialogue_search WHERE rowid IN (SELECT docid FROM dialogue_search_refs WHERE project=?)', (key,))
                db.execute('DELETE FROM dialogue_search_refs WHERE project=?', (key,))
                db.execute('DELETE FROM events WHERE project_id=?', (key,))
                db.execute('DELETE FROM projects WHERE id=?', (key,))
            return created if restart else len(rows)

    @staticmethod
    def _restore_rows(db, table, rows):
        fields = [row['name'] for row in db.execute(f'PRAGMA table_info({table})')]
        for row in rows:
            keys = [field for field in fields if field in row]
            columns = ','.join(keys)
            placeholders = ','.join('?' for _ in keys)
            db.execute(f'INSERT INTO {table}({columns}) VALUES({placeholders})', tuple(row[key] for key in keys))

    def restore_archive(self, identifier):
        with self.connect(write=True) as db:
            row = db.execute('SELECT fingerprint,snapshot FROM archived_projects WHERE id=?', (identifier,)).fetchone()
            if row is None:
                return False
            if db.execute('SELECT 1 FROM projects WHERE fingerprint=?', (row['fingerprint'],)).fetchone():
                raise ValueError('Hay una versión de esa importación en la biblioteca. Archívala antes de recuperar la anterior.')
            snapshot = json.loads(row['snapshot'])
            project = snapshot['project']
            if project['status'] in (*ACTIVE, 'queued'):
                project['status'] = 'paused'
            self._restore_rows(db, 'projects', [project])
            for table in ARCHIVE_TABLES:
                self._restore_rows(db, table, snapshot[table])
            for page in snapshot['pages']:
                if page['phase'] in ('done', 'review'):
                    self.index_regions(db, identifier, page['number'], json.loads(page['regions']))
            db.execute('DELETE FROM archived_projects WHERE id=?', (identifier,))
            return True

    def delete_archive(self, identifier):
        if not re.fullmatch(r'[0-9a-f]{32}', identifier):
            raise ValueError('Identificador de obra inválido.')
        root = self.directory / 'renders'
        folder = root / identifier
        stage = None
        moved = []
        try:
            with self.connect(write=True) as db:
                if not db.execute('SELECT 1 FROM archived_projects WHERE id=?', (identifier,)).fetchone():
                    return False
                locations = db.execute('SELECT source FROM projects UNION SELECT source FROM archived_projects')
                if any(Path(row[0]).resolve().is_relative_to(folder) for row in locations):
                    raise ValueError('La carpeta interna contiene un archivo registrado como original.')
                if folder.exists():
                    if any(path.resolve() != path for path in (root, folder)) or not folder.is_dir():
                        raise ValueError('La carpeta interna de la obra no es una ruta administrada.')
                    stage = Path(tempfile.mkdtemp(prefix='.mika-delete-', dir=root))
                    for candidate in folder.iterdir():
                        if (re.fullmatch(r'(?:[0-9]{5}-[0-9a-f]{10}\.png|tmp[0-9a-z_]+\.png\.tmp)', candidate.name)
                                and candidate.resolve() == candidate and candidate.is_file()):
                            output = stage / candidate.name
                            candidate.replace(output)
                            moved.append((candidate, output))
                db.execute('DELETE FROM archived_projects WHERE id=?', (identifier,))
        except (OSError, sqlite3.Error, ValueError):
            for candidate, output in reversed(moved):
                output.replace(candidate)
            if stage:
                stage.rmdir()
            raise
        if stage:
            for _, output in moved:
                output.unlink(missing_ok=True)
            stage.rmdir()
            if not any(folder.iterdir()):
                folder.rmdir()
        return True

    def project(self, identifier):
        with self.connect() as db:
            row = db.execute('SELECT * FROM projects WHERE id=?', (identifier,)).fetchone()
            if row is None:
                raise ValueError('Obra desconocida.')
            result = dict(row)
            result['options'] = DEFAULTS | json.loads(result['options'])
            return result

    def options(self, identifier, changes):
        with self.connect(write=True) as db:
            row = db.execute('SELECT options FROM projects WHERE id=?', (identifier,)).fetchone()
            previous = json.loads(row[0])
            db.execute('UPDATE projects SET options=? WHERE id=?', (encode(previous | changes), identifier))
            defaults = {'sfx_preference': 'natural', 'sfx_overrides': {}}
            effects = any(key in changes and changes[key] != previous.get(key, default) for key, default in defaults.items())
            profile = changes.get('editorial_profile', 'natural') != previous.get('editorial_profile', 'natural')
            profile = profile and 'editorial_profile' in changes
            if effects or profile:
                return self._refresh_regions(db, identifier, lambda region:
                    (effects and (region.get('kind') == 'sfx' or bool(region.get('sfx_review'))))
                    or (profile and region.get('editorial', {}).get('priority') == 'secondary'))
            return 0, 0

    def confirm_cast(self, identifier, records):
        from .japanese import plausible_reference

        records = cast_records(records)
        with self.connect(write=True) as db:
            row = db.execute('SELECT options FROM projects WHERE id=?', (identifier,)).fetchone()
            if row is None:
                raise ValueError('Obra desconocida.')
            options = json.loads(row['options'])
            old_records = options.get('characters', [])
            previous = alias_profiles(old_records)
            current = alias_profiles(records)
            changed = {alias for alias in previous.keys() | current.keys() if previous.get(alias) != current.get(alias)}
            old_ids = {record['id']: record for record in old_records if record.get('id')}
            current_ids = {record['id']: record for record in records}
            changed_ids = {key for key in old_ids.keys() | current_ids.keys() if old_ids.get(key) != current_ids.get(key)}
            db.execute('UPDATE projects SET options=? WHERE id=?', (encode(options | {'characters': records}), identifier))
            if not (changed or changed_ids):
                return 0, 0

            def refers_to_changed_character(region):
                if region.get('language') not in ('ja', 'unknown', 'auto', None):
                    return False
                original = region.get('original', '')
                known = {item.get('alias', item.get('source')) for item in region.get('name_evidence', ())}
                roles = {region.get('speaker_id'), region.get('recipient_id')}
                return bool(roles & changed_ids or known & changed or any(plausible_reference(original, alias) for alias in changed))

            return self._refresh_regions(db, identifier, refers_to_changed_character)

    def _refresh_regions(self, db, identifier, predicate, *, before=None):
        pages_changed = regions_changed = 0
        for page in db.execute("""SELECT number,regions,phase FROM pages
                WHERE project_id=? AND regions<>'[]' AND (? IS NULL OR number<?)""",
                               (identifier, before, before)).fetchall():
            regions = json.loads(page['regions'])
            requested = [region for region in regions if not any(region.get(key) for key in
                         ('manual_translation', 'skip', 'refresh_translation'))
                         and (region.get('translated_from') or region.get('editorial_preserve')
                              or page['phase'] == 'translating') and predicate(region)]
            if requested:
                for region in requested:
                    region['refresh_translation'] = True
                db.execute("""UPDATE pages SET regions=?,phase='ocr',revision=revision+1,approved=NULL
                              WHERE project_id=? AND number=?""", (encode(regions), identifier, page['number']))
                self.index_regions(db, identifier, page['number'], regions)
                pages_changed += 1
                regions_changed += len(requested)
        if pages_changed:
            db.execute("UPDATE projects SET status='ready' WHERE id=? AND status IN ('done','review')", (identifier,))
        return pages_changed, regions_changed

    def name_appearances(self, identifier):
        with self.connect() as db:
            rows = db.execute("""SELECT number,item.value AS evidence
                FROM pages JOIN json_each(regions) AS region
                JOIN json_each(region.value, '$.name_evidence') AS item
                WHERE project_id=? ORDER BY number,region.key,item.key""", (identifier,))
            return [json.loads(row['evidence']) | {'page': row['number']} for row in rows]

    def status(self, identifier, status, allowed=None, message='', seconds=0):
        with self.connect(write=True) as db:
            project = db.execute('SELECT status FROM projects WHERE id=?', (identifier,)).fetchone()
            if project is None or (allowed is not None and project[0] not in allowed):
                return False
            db.execute('UPDATE projects SET status=?, message=?, seconds=seconds+? WHERE id=?',
                       (status, message, seconds, identifier))
            if status != project[0]:
                db.execute('INSERT INTO events(created,project_id,kind) VALUES(?,?,?)', (time.time(), identifier, status))
            return True

    def next_job(self):
        with self.connect() as db:
            row = db.execute('SELECT id FROM projects WHERE status=\'queued\' ORDER BY priority DESC, created LIMIT 1').fetchone()
            return row[0] if row else None

    def rank(self, identifier, higher):
        order = 'MAX' if higher else 'MIN'
        offset = 1 if higher else -1
        with self.connect(write=True) as db:
            value = db.execute(f'SELECT {order}(priority) FROM projects').fetchone()[0]
            db.execute('UPDATE projects SET priority=? WHERE id=?', ((value or 0) + offset, identifier))

    def recover(self):
        with self.connect(write=True) as db:
            db.execute("UPDATE projects SET status='paused', message='Sesión interrumpida. Se recuperó el último avance guardado.' WHERE status IN ('running','pausing','stopping')")
            db.execute("UPDATE pages SET phase='pending' WHERE phase='detecting'")
            db.execute("UPDATE pages SET phase='ocr' WHERE phase='translating'")
            db.execute("UPDATE pages SET phase='translated' WHERE phase IN ('rendering','revising')")

    def retry_errors(self, identifier):
        with self.connect(write=True) as db:
            db.execute("UPDATE pages SET phase=CASE WHEN translated_image IS NOT NULL THEN 'translated' WHEN regions<>'[]' THEN 'ocr' ELSE 'pending' END WHERE project_id=? AND phase='error'", (identifier,))

    def pages(self, identifier):
        with self.connect() as db:
            return [dict(row) for row in db.execute('''SELECT number, ref, phase, translated_image, revision, elapsed, chapter
                FROM pages WHERE project_id=? ORDER BY number''', (identifier,))]

    def composition_counts(self, identifier):
        with self.connect() as db:
            row = db.execute("""WITH region_counts AS (
                SELECT COUNT(*) FILTER (WHERE COALESCE(json_extract(region.value, '$.manual'), 0)=0) AS detected,
                    COUNT(*) FILTER (WHERE LENGTH(TRIM(COALESCE(json_extract(region.value, '$.translation'), '')))>0
                        AND COALESCE(json_extract(region.value, '$.skip'), 0)=0
                        AND COALESCE(json_extract(region.value, '$.editorial_preserve'), 0)=0
                        AND COALESCE(json_extract(region.value, '$.preserved_reason'), '')=''
                        AND COALESCE(json_extract(region.value, '$.sfx_hold'), 0)=0
                        AND (json_extract(region.value, '$.manual_translation')=1 OR
                             TRIM(json_extract(region.value, '$.translation')) COLLATE NOCASE <>
                             TRIM(COALESCE(json_extract(region.value, '$.original'), '')))) AS translated
                FROM pages, json_each(pages.regions) AS region WHERE project_id=?1
            ), placements AS (
                SELECT COUNT(*) AS composed, COUNT(*) FILTER (WHERE json_extract(placement.value, '$.recovered')=1) AS recovered
                FROM pages, json_each(pages.diagnostics, '$.render') AS placement
                WHERE project_id=?1 AND phase IN ('done','review') AND translated_image IS NOT NULL
            ) SELECT * FROM region_counts, placements""", (identifier,)).fetchone()
            return dict(row)

    def editorial_progress(self, identifier):
        with self.connect() as db:
            summary = db.execute("""SELECT
                COUNT(*) FILTER (WHERE phase NOT IN ('pending','detecting','error')
                    OR json_type(diagnostics, '$.detection')='object') AS recognized,
                COUNT(*) FILTER (WHERE phase IN ('translated','revising','rendering','done','review')
                    AND EXISTS (SELECT 1 FROM json_each(regions) r WHERE
                        LENGTH(TRIM(json_extract(r.value, '$.translation')))>0
                        AND NOT COALESCE(json_extract(r.value, '$.editorial_preserve'),0)
                        AND NOT COALESCE(json_extract(r.value, '$.skip'),0)
                        AND NOT COALESCE(json_extract(r.value, '$.sfx_hold'),0)
                        AND COALESCE(json_extract(r.value, '$.preserved_reason'), '')=''
                        AND (json_extract(r.value,'$.manual_translation')=1 OR
                             TRIM(json_extract(r.value,'$.translation')) COLLATE NOCASE <>
                             TRIM(COALESCE(json_extract(r.value,'$.original'),''))))) AS translated_pages,
                COUNT(*) FILTER (WHERE phase='rendering') AS composing,
                COUNT(*) FILTER (WHERE phase IN ('done','review')
                    AND json_type(diagnostics,'$.supervision')='object') AS supervised,
                COUNT(*) FILTER (WHERE phase='done') AS validated,
                COUNT(*) FILTER (WHERE phase IN ('review','error')) AS exceptions,
                COALESCE(SUM((SELECT COUNT(*) FROM json_each(regions) r
                    WHERE json_extract(r.value,'$.editorial_preserve')=1
                    OR json_extract(r.value,'$.preserved_reason') IN ('excluded_by_profile','invariant_measurement')
                    OR json_extract(r.value,'$.translation_engine')='Medidas conservadas'
                    OR json_extract(r.value,'$.skip')=1)),0) AS preserved
                FROM pages WHERE project_id=?""", (identifier,)).fetchone()
            return dict(summary)

    def next_page(self, identifier):
        with self.connect() as db:
            row = db.execute("SELECT number FROM pages WHERE project_id=? AND phase NOT IN ('done','review','error') ORDER BY number LIMIT 1",
                             (identifier,)).fetchone()
            return row[0] if row is not None else None

    def nearby_pages(self, identifier, first, last):
        with self.connect() as db:
            return [row['number'] for row in db.execute('SELECT number FROM pages WHERE project_id=? AND number BETWEEN ? AND ? ORDER BY number',
                                                       (identifier, first, last))]

    def page(self, identifier, number):
        with self.connect() as db:
            row = db.execute('SELECT * FROM pages WHERE project_id=? AND number=?', (identifier, number)).fetchone()
            result = dict(row)
            result['regions'] = json.loads(result['regions'])
            result['warnings'] = json.loads(result['warnings'])
            result['diagnostics'] = json.loads(result['diagnostics'])
            return result

    def checkpoint(self, identifier, number, expected_revision, changes):
        fields = {'phase', 'regions', 'warnings', 'translated_image', 'elapsed', 'diagnostics'}
        if not changes or not set(changes) <= fields:
            raise ValueError('Punto de control inválido')
        values = [encode(v) if k in ('regions', 'warnings', 'diagnostics') else v for k, v in changes.items()]
        setters = ','.join(f'{key}=?' for key in changes)
        with self.connect(write=True) as db:
            updated = db.execute(f'UPDATE pages SET {setters} WHERE project_id=? AND number=? AND revision=?',
                                 (*values, identifier, number, expected_revision)).rowcount == 1
            if updated and changes.get('phase') in ('done', 'review'):
                raw = db.execute('SELECT regions FROM pages WHERE project_id=? AND number=?', (identifier, number)).fetchone()[0]
                regions = json.loads(raw)
                self.index_regions(db, identifier, number, regions)
                self._revisit_written_readings(db, identifier, number, regions)
            return updated

    def _revisit_written_readings(self, db, identifier, number, regions):
        hints = {item['value']: item for item in observations(regions) if item['kind'] == 'lectura escrita'}
        if not hints:
            return
        # Only revisit earlier uncertain appearances with an explicit, non-conflicting reading.
        readings = db.execute("""SELECT item.value FROM page_memory JOIN json_each(observations) AS item
            WHERE project=? AND json_extract(item.value, '$.kind')='lectura escrita'""", (identifier,))
        for row in readings:
            previous = json.loads(row[0])
            alias = previous['value']
            if alias in hints and hints[alias]['reading'] != previous['reading']:
                hints.pop(alias)
        if not hints:
            return

        def matches_new_reading(region):
            seen = region.get('reading_revisions', {})
            found = {item['alias']: hints[item['alias']]['reading'] for item in region.get('name_evidence', ())
                     if item.get('kind') == 'unresolved' and item.get('alias') in hints}
            changed = {alias: reading for alias, reading in found.items() if seen.get(alias) != reading}
            if changed:
                region['reading_revisions'] = seen | changed
            return bool(changed)

        self._refresh_regions(db, identifier, matches_new_reading, before=number)

    def reading_context(self, identifier, text):
        with self.connect() as db:
            rows = db.execute("""SELECT DISTINCT json_extract(item.value, '$.evidence') AS evidence
                FROM page_memory JOIN json_each(observations) AS item
                WHERE project=? AND json_extract(item.value, '$.kind')='lectura escrita'
                  AND instr(?, json_extract(item.value, '$.value'))>0 LIMIT 12""", (identifier, text))
            return [row['evidence'] for row in rows]

    def approve_page(self, identifier, number, revision):
        now = time.time()
        with self.connect(write=True) as db:
            result = db.execute("UPDATE pages SET phase='done', approved=? WHERE project_id=? AND number=? AND revision=? AND phase='review' AND translated_image IS NOT NULL",
                                (now, identifier, number, revision))
            if not result.rowcount:
                return False
            db.execute('INSERT INTO events(created,project_id,kind) VALUES(?,?,?)', (now, identifier, 'approved'))
            db.execute("""UPDATE projects SET status='done', message='' WHERE id=? AND status='review' AND
                NOT EXISTS(SELECT 1 FROM pages WHERE project_id=? AND phase<>'done')""", (identifier, identifier))
            return True

    def illustration(self, identifier):
        location = self.directory / 'renders' / identifier
        location.mkdir(parents=True, exist_ok=True)
        return location

    def cleanup_temporaries(self):
        root = self.directory / 'renders'
        if not root.is_dir() or root.is_symlink():
            return 0
        removed = 0
        older_than = time.time() - 5 * 60
        for path in root.glob('*/*.png.tmp'):
            if (not path.parent.is_symlink() and path.parent.resolve().is_relative_to(root)
                    and re.fullmatch(r'tmp[0-9a-z_]+\.png\.tmp', path.name) and not path.is_symlink()):
                try:
                    if path.is_file() and path.stat().st_mtime < older_than:
                        path.unlink()
                        removed += 1
                except OSError:
                    continue
        return removed

    def edit_regions(self, identifier, number, regions, *, phase='translated', clear_auto=False,
                     expected_revision=None, baseline=None):
        with self.connect(write=True) as db:
            old = db.execute('SELECT regions,revision FROM pages WHERE project_id=? AND number=?', (identifier, number)).fetchone()
            if expected_revision is not None and expected_revision != old['revision']:
                return False
            new_regions = (apply_region_changes(baseline, regions, json.loads(old['regions']))
                           if baseline is not None else copy.deepcopy(regions))
            if phase == 'translated' and any(r.get('original') and (r.get('refresh_translation')
                    or not (r.get('translation') or r.get('skip') or r.get('sfx_hold')
                            or r.get('editorial_preserve'))) for r in new_regions):
                phase = 'ocr'
            if clear_auto:
                for region in new_regions:
                    if not region.get('manual_translation'):
                        for key in ('translation', 'initial_translation', 'alternative', 'translated_from',
                                    'translation_engine', 'review', 'reviewer', 'name_evidence', 'model_draft',
                                    'semantic_review', 'scene_line', 'scene_hints', 'join_next', 'continuity','reference_option',
                                    'concise_translation', 'concise_review', 'editorial_preserve', 'editorial','preserved_reason',
                                    'refresh_translation', 'sfx_review', 'sfx_hold', 'sfx_style_guess'):
                            region.pop(key, None)
            new = encode(new_regions)
            db.execute('DELETE FROM corrections WHERE project_id=? AND page=? AND applied=0', (identifier, number))
            db.execute('INSERT INTO corrections(project_id,page,before_json,after_json,created) VALUES(?,?,?,?,?)',
                       (identifier, number, old['regions'], new, time.time()))
            db.execute('UPDATE pages SET regions=?, phase=?, revision=revision+1, approved=NULL WHERE project_id=? AND number=?',
                       (new, phase, identifier, number))
            self.index_regions(db, identifier, number, new_regions)
            return True

    def request_render(self, identifier, number, expected_revision):
        with self.connect(write=True) as db:
            edited = db.execute("""UPDATE pages SET phase='translated', revision=revision+1, approved=NULL
                WHERE project_id=? AND number=? AND revision=? AND translated_image IS NOT NULL
                AND phase IN ('done','review')""", (identifier, number, expected_revision))
            return edited.rowcount == 1

    def undo(self, identifier, number, redo=False):
        with self.connect(write=True) as db:
            direction = 'ASC' if redo else 'DESC'
            row = db.execute(f'SELECT * FROM corrections WHERE project_id=? AND page=? AND applied=? ORDER BY change_id {direction} LIMIT 1',
                             (identifier, number, int(not redo))).fetchone()
            if row is None:
                return False
            regions = row['after_json' if redo else 'before_json']
            phase = 'translated' if all((r.get('translation') or r.get('skip') or r.get('sfx_hold'))
                                        and not r.get('refresh_translation') for r in json.loads(regions)) else 'ocr'
            db.execute('UPDATE pages SET regions=?, phase=?, revision=revision+1, approved=NULL WHERE project_id=? AND number=?',
                       (regions, phase, identifier, number))
            db.execute('UPDATE corrections SET applied=? WHERE change_id=?', (int(redo), row['change_id']))
            self.index_regions(db, identifier, number, json.loads(regions))
            return True

    def glossary(self, identifier):
        with self.connect() as db:
            return {r['term']: r['translation'] for r in db.execute('SELECT term,translation FROM glossary WHERE project_id=? ORDER BY term', (identifier,))}

    def remember(self, identifier, term, translation, number=None):
        with self.connect(write=True) as db:
            if term.strip() and translation.strip():
                db.execute('INSERT INTO glossary VALUES(?,?,?,?) ON CONFLICT(project_id,term) DO UPDATE SET translation=excluded.translation,page=excluded.page',
                           (identifier, term.strip(), translation.strip(), number))
            elif term.strip():
                db.execute('DELETE FROM glossary WHERE project_id=? AND term=?', (identifier, term.strip()))

    def events(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute('SELECT * FROM events ORDER BY id DESC LIMIT 150')]

    def narrative_notes(self, identifier, page=None):
        with self.connect() as db:
            if page is None:
                return [dict(row) for row in db.execute('SELECT * FROM narrative_notes WHERE project_id=? ORDER BY id', (identifier,))]
            return [dict(row) for row in db.execute('''SELECT * FROM narrative_notes WHERE project_id=?
                AND confirmed=1 AND (first_page IS NULL OR first_page<=?) ORDER BY first_page DESC,id DESC LIMIT 24''',
                (identifier, page))]

    def replace_notes(self, identifier, notes):
        with self.connect(write=True) as db:
            db.execute('DELETE FROM narrative_notes WHERE project_id=?', (identifier,))
            db.executemany('''INSERT INTO narrative_notes(project_id,kind,description,first_page,region_id,confirmed)
                VALUES(?,?,?,?,?,?)''', [(identifier, *note) for note in notes])

    def scene_history(self, identifier, before, limit=40):
        """Read only completed scenes still supported by their source regions, including next-page fragments."""
        result, sources = [], {}
        with self.connect() as db:
            rows = db.execute("""SELECT number, json_extract(diagnostics,'$.scenes') AS scenes
                FROM pages WHERE project_id=? AND number<? AND phase IN ('done','review')
                AND json_type(diagnostics, '$.scenes')='array' ORDER BY number DESC LIMIT ?""",
                (identifier, before, limit))
            for row in rows:
                for scene in json.loads(row['scenes']):
                    for line in scene.get('lines', {}).values():
                        page = line['page']
                        if page not in sources:
                            raw = db.execute('SELECT regions FROM pages WHERE project_id=? AND number=?',
                                             (identifier,page)).fetchone()
                            sources[page] = {r['id']:source_with_readings(r) for r in json.loads(raw[0]) if
                                            not r.get('skip') and not r.get('refresh_translation')} if raw else {}
                        key = line['id'].removeprefix(f'p{page}:')
                        if sources[page].get(key) != line['source']:
                            break
                    else:
                        result.append(scene)
        return result

    def prior_dialogues(self, identifier, before, limit=40):
        with self.connect() as db:
            return [(row['number'], json.loads(row['regions'])) for row in db.execute('''SELECT number, regions FROM pages
                WHERE project_id=? AND number<? AND phase IN ('done','review') ORDER BY number DESC LIMIT ?''',
                (identifier, before, limit))]

    @staticmethod
    def index_regions(db, identifier, number, regions):
        db.execute('DELETE FROM dialogue_search WHERE rowid IN (SELECT docid FROM dialogue_search_refs WHERE project=? AND page=?)',
                   (identifier, number))
        db.execute('DELETE FROM dialogue_search_refs WHERE project=? AND page=?', (identifier, number))
        for region in regions:
            if region.get('original') and region.get('translation') and not (region.get('skip') or region.get('refresh_translation')):
                row = db.execute('INSERT INTO dialogue_search(project,page,region,source,translation) VALUES(?,?,?,?,?)',
                                 (identifier, number, region['id'], region['original'], region['translation']))
                db.execute('INSERT INTO dialogue_search_refs(project,page,region,docid) VALUES(?,?,?,?)',
                           (identifier, number, region['id'], row.lastrowid))
        Store.index_memory(db, identifier, number, regions)

    @staticmethod
    def index_memory(db, identifier, number, regions):
        db.execute('''INSERT INTO page_memory VALUES(?,?,?,?) ON CONFLICT(project,page) DO UPDATE SET
            observations=excluded.observations, excerpts=excluded.excerpts''',
            (identifier, number, encode(observations(regions)), encode(excerpts(regions))))

    def page_memory(self, identifier, through):
        with self.connect() as db:
            rows = db.execute('''SELECT page,observations,excerpts FROM page_memory WHERE project=? AND page<=?
                ORDER BY page DESC LIMIT 30''', (identifier, through))
            return [dict(row) | {'observations': json.loads(row['observations']), 'excerpts': json.loads(row['excerpts'])} for row in rows]

    def search_dialogues(self, identifier, before, words):
        tokens = sorted(words, key=lambda word: (-len(word), word))[:16]
        if not tokens:
            return []
        query = ' OR '.join('"' + word.replace('"', '""') + '"' for word in tokens)
        with self.connect() as db:
            return [dict(row) for row in db.execute('''SELECT page,region,source,translation FROM dialogue_search
                WHERE dialogue_search MATCH ? AND project=? AND page<? ORDER BY bm25(dialogue_search), page DESC LIMIT 8''',
                (query, identifier, before))]
