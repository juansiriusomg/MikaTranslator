"""Line-break opportunities for Spanish comic lettering."""

from functools import lru_cache
import re
from threading import Lock


_WORD = re.compile(r'''(?P<opening>[¿¡«“"(\[]*)(?P<letters>[a-zA-ZáéíóúüñÁÉÍÓÚÜÑ]{7,48})(?P<closing>[!?,.;:…»”"')\]]*)\Z''')
_VOWELS = frozenset('aeiouáéíóúü')
_DICTIONARY_LOCK = Lock()


@lru_cache(maxsize=1)
def _spanish_dictionary():
    try:
        import pyphen
        return pyphen.Pyphen(lang='es', left=2, right=2)
    except (ImportError, KeyError, OSError):
        return None


@lru_cache(maxsize=4096)
def _positions(word):
    # Pyphen also memoizes words internally. Bound that cache across long books.
    with _DICTIONARY_LOCK:
        dictionary = _spanish_dictionary()
        if dictionary is None:
            return ()
        if len(dictionary.hd.cache) >= 4096:
            dictionary.hd.cache.clear()
        return tuple(sorted(len(left) for left, right in dictionary.iterate(word)
                            if left + right == word and not (left.rstrip('h')[-1:] in _VOWELS
                                                             and right.lstrip('h')[:1] in _VOWELS)))


def spanish_breaks(paragraphs, protected_words=(), *, uppercase=False):
    """Split into pieces, end-of-paragraph limits and discretionary hyphen positions."""
    units, ends, hyphens = [], [], set()
    if isinstance(protected_words, str):
        protected_words = [protected_words]
    protected_words = {word.casefold().strip('¡!¿?.,:;…«»()[]“”"')
                       for entry in protected_words for word in str(entry).split()}
    for paragraph in paragraphs:
        start = len(units)
        for token in paragraph.split():
            word = _WORD.fullmatch(token)
            if word is None:
                units.append(' ' + token)
                continue
            letters = word['letters']
            if letters.casefold() in protected_words or not (letters[1:].islower() or (uppercase and letters.isupper())):
                units.append(' ' + token)
                continue
            offset = 0
            prefix = ' ' + word['opening']
            minimum_prefix = 4 if letters[0].isupper() else 3
            for stop in _positions(letters.lower()):
                if stop < minimum_prefix or len(letters) - stop < 3:
                    continue
                units.append(prefix + letters[offset:stop])
                hyphens.add(len(units))
                prefix = ''
                offset = stop
            units.append(prefix + letters[offset:] + word['closing'])
        if start == len(units):
            units.append('')
        ends.extend([len(units)] * (len(units) - start))
        if len(units) > 168:
            return None
    return (units, ends, hyphens) if hyphens else None
