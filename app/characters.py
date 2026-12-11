"""Confirmed cast information scoped to a single imported work."""
from __future__ import annotations

import unicodedata
import uuid


GENDERS = {'': 'Sin confirmar', 'f': 'Femenino', 'm': 'Masculino', 'n': 'Neutro'}
TITLES = ('', 'señorita', 'señora', 'señor')


def cast_records(rows):
    records = []
    aliases_seen = set()
    identities_seen = set()
    for row in rows:
        name = unicodedata.normalize('NFC', row['name'].strip())
        aliases = list(dict.fromkeys(unicodedata.normalize('NFC', value.strip()) for value in row['aliases'] if value.strip()))
        gender, address = row.get('gender', ''), row.get('address', '')
        if not name and not aliases:
            continue
        if not name or not aliases or len(name) > 60 or any(len(alias) > 40 for alias in aliases):
            raise ValueError('Cada personaje requiere un nombre y al menos una grafía original.')
        if gender not in GENDERS or address not in TITLES:
            raise ValueError('Revisa el género y el tratamiento de los personajes.')
        if (gender == 'f' and address == 'señor') or (gender == 'm' and address in ('señora', 'señorita')):
            raise ValueError('El tratamiento indicado contradice el género confirmado.')
        if aliases_seen.intersection(aliases):
            raise ValueError('Una misma grafía original aparece en dos fichas de personajes.')
        aliases_seen.update(aliases)
        normalized_forms = {unicodedata.normalize('NFC', key.strip()): value.strip()
                            for key, value in row.get('forms', {}).items() if value.strip()}
        readings = {unicodedata.normalize('NFC', key.strip()): unicodedata.normalize('NFC', value.strip())
                    for key, value in row.get('readings', {}).items() if value.strip()}
        if any(key not in aliases or len(value) > 60 for key, value in (*normalized_forms.items(), *readings.items())):
            raise ValueError('Cada forma de salida y lectura debe corresponder a una grafía de la ficha.')
        identity = row.get('id') or uuid.uuid4().hex
        if identity in identities_seen:
            raise ValueError('Una identidad aparece dos veces en la lista.')
        identities_seen.add(identity)
        record = {'id': identity, 'name': name, 'aliases': aliases, 'gender': gender, 'address': address}
        if normalized_forms:
            record['forms'] = normalized_forms
        if readings:
            record['readings'] = readings
        records.append(record)
    return records


def alias_profiles(records):
    return {alias: (record.get('forms', {}).get(alias, record['name']), record.get('readings', {}).get(alias),
                    record.get('gender', ''), record.get('address', ''))
            for record in records for alias in record['aliases']}


def cast_context(records, original, nearby, roles=None):
    scene = '\n'.join([original, *(line.partition('→')[0] for line in nearby)])
    facts = []
    identities = {record.get('id'): record for record in records if record.get('id')}
    for key, label in (('speaker_id', 'Habla'), ('recipient_id', 'Destinatario')):
        record = identities.get((roles or {}).get(key))
        if record:
            gender = GENDERS.get(record.get('gender', ''), GENDERS['']).lower()
            facts.append(f'{label} confirmado en este diálogo: {record["name"]}, género {gender}.')
    for record in records:
        if any(alias in scene for alias in record['aliases']):
            labels = record.get('forms', {})
            forms = ', '.join(f"{alias} = {labels[alias]}" if alias in labels else alias for alias in record['aliases'])
            gender = GENDERS.get(record.get('gender', ''), GENDERS['']).lower()
            message = f"Ficha confirmada de personaje: {record['name']} ({forms}), género {gender}."
            if record.get('address'):
                message += f" Tratamiento confirmado: {record['address']}."
            facts.append(message)
    return facts[:4]
