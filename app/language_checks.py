"""Shared evidence checks for drafts, editorial changes and final pages."""
import re
import unicodedata


def comparable(text):
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())


def term_present(term, text):
    """Latin names are words. Japanese expressions may be followed by particles."""
    term = comparable(term)
    if not term:
        return False
    if re.search(r'[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]', term):
        return term in comparable(text)
    left = r'(?<!\w)' if term[0].isalnum() else ''
    right = r'(?!\w)' if term[-1].isalnum() else ''
    return bool(re.search(left + re.escape(term) + right, comparable(text)))


def matching_terms(glossary, original):
    return {key: val for key, val in glossary.items() if val and term_present(key, original)}


_NEGATION = re.compile(r"\b(?:not|cannot|never|[a-z]+n't)\b", re.I)
_IDIOM = re.compile(r"\b(?:can't wait|don't (?:worry|mention|mind)|never mind|not only)\b", re.I)
_NEGATIVE_ES = re.compile(r'\b(?:no|nunca|jamás|ningun[ao]?|ningún|ni|tampoco|prohibid[ao]|evita|sin|'
                          r'nadie|nada|imposible)\b', re.I)
_PROHIBITION = re.compile(r'(?:開けるな|触るな|行くな|来るな|言うな|見るな|するな|ないで(?:ね|よ)?)[。！？…!?」』\s]*$')


def missing_negation(original, translated):
    if _NEGATIVE_ES.search(translated):
        return False
    plain = _IDIOM.sub('', original.replace('’', "'"))
    return bool(_NEGATION.search(plain) or _PROHIBITION.search(original)
                or re.search(r'(?:ない|ません)[。！？…!?」』\s]*$', original))


def japanese_review_flags(original, translated):
    flags = []
    if _PROHIBITION.search(original) and not _NEGATIVE_ES.search(translated):
        flags.append('Comprueba si el resultado conservó una prohibición del japonés.')
    if '今すぐ' in original and not re.search(r'\b(?:ya|ahora|inmediatamente|enseguida|de inmediato)\b', translated, re.I):
        flags.append('Comprueba si se conservó la urgencia de la instrucción.')
    return flags
