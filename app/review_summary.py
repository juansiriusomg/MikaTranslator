"""Group exceptions saved when a work finishes, without changing page states."""
from __future__ import annotations

from collections import defaultdict
import json
import unicodedata


_CAUSES = (
    ("processing", "Errores de procesamiento", ("fallo la", "fuente de la obra")),
    ("resources", "Recursos y almacenamiento", ("ram libre", "ram disponible", "vram", "espacio", "memoria")),
    ("omission", "Posible texto omitido", ("sin ocr", "posible globo", "posible texto artistico", "resto de texto")),
    ("residual", "Texto original residual", ("tinta residual", "tinta japonesa residual", "tinta latina residual",
                                           "texto residual", "tinta del original", "restos del texto original")),
    ("recognition", "Reconocimiento e idioma", ("ocr", "ilegible", "idioma sin determinar")),
    ("effects", "Sentido de los efectos", ("efecto ambiguo", "onomatopeya ambigua")),
    ("collision", "Superposición", ("superpone", "colision")),
    ("lettering", "Tamaño y tipografía", ("fuente", "tipografia", "tamano", "no cabe", "fuera de la pagina")),
    ("repair", "Limpieza y reconstrucción", ("limpieza", "reconstru", "mascara", "fondo")),
    ("translation", "Traducción y coherencia",
     ("traduccion", "dialogo", "significado", "genero", "glosario", "numero", "oracion", "resultado",
      "nombre", "personaje", "negacion", "etiqueta", "caracteres del idioma original")),
    ("other", "Otros avisos", ()),
)
_NOTICES = ("tipo de texto sin confirmar.", "texto sobre una ilustracion.", "reconstruccion localizada comprobada")


def _normalized_warning(warning):
    prefix, separator, message = warning.partition(": ")
    content = message if separator and prefix and not any(character.isspace() for character in prefix) else warning
    return "".join(character for character in unicodedata.normalize("NFD", content.casefold())
                   if unicodedata.category(character) != "Mn")


def _cause(warning, phase):
    if phase == "error":
        return "processing"
    for code, _, patterns in _CAUSES:
        if any(part in warning for part in patterns):
            return code
    return "other"


def group_review_warnings(pages):
    """Return cause groups with distinct pages and their exact actionable messages."""
    groups = defaultdict(lambda: defaultdict(list))
    for page in pages:
        if page["phase"] not in ("review", "error"):
            continue
        warnings = dict.fromkeys(message for message in page["warnings"] if message.strip())
        found = False
        for warning in warnings:
            message = _normalized_warning(warning)
            if message.startswith(_NOTICES):
                continue
            groups[_cause(message, page["phase"])][page["number"]].append(warning)
            found = True
        if not found:
            cause = "processing" if page["phase"] == "error" else "other"
            groups[cause][page["number"]].append("La página tiene un estado pendiente de revisión.")
    return [
        {"cause": code, "label": label, "pages": sorted(groups[code].items())}
        for code, label, _ in _CAUSES
        if code in groups
    ]


def read_review_summary(store, identifier):
    with store.connect() as connection:
        rows = connection.execute(
            "SELECT number, phase, warnings FROM pages WHERE project_id=? AND phase IN ('review','error')",
            (identifier,),
        )
        return group_review_warnings(
            {"number": number, "phase": phase, "warnings": json.loads(warnings)}
            for number, phase, warnings in rows
        )
