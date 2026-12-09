"""Confirmed cast information scoped to a single imported work."""
from __future__ import annotations

import unicodedata


GENDERS = {'': 'Sin confirmar', 'f': 'Femenino', 'm': 'Masculino', 'n': 'Neutro'}
TITLES = ('', 'señorita', 'señora', 'señor')


def cast_records(rows):
    records = []
    aliases_seen = set()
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
        records.append({'name': name, 'aliases': aliases, 'gender': gender, 'address': address})
    return records


def cast_context(records, original, nearby):
    scene = '\n'.join([original, *(line.partition('→')[0] for line in nearby)])
    facts = []
    for record in records:
        if any(alias in scene for alias in record['aliases']):
            forms = ', '.join(record['aliases'])
            gender = GENDERS[record['gender']].lower()
            message = f"Ficha confirmada de personaje: {record['name']} ({forms}), género {gender}."
            if record.get('address'):
                message += f" Tratamiento confirmado: {record['address']}."
            facts.append(message)
    return facts[:4]
