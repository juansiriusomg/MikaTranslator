"""Local evidence for Japanese name mentions, independent of translation inference."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import re
import os
from pathlib import Path
import sys
from threading import RLock
from typing import Mapping, Sequence
import unicodedata

from .japanese_lexicon import lookup_names

KANJI = r"\u3400-\u9fff々"
KATAKANA = r"ァ-ヺー"
HAN = re.compile(rf"[{KANJI}]")
HONORIFICS = r"さん|くん|ちゃん|さま|様|君"
ROLE_TERMS = frozenset(
    "皆 奥 母 父 店員 店長 医者 看護師 先生 教授 校長 学生 社長 部長 主任 運転手 "
    "兄弟 姉妹 先輩 後輩 お客 旦那 子供 職員 司会 警察 弁護士 仏 神".split()
)
# These are candidates to examine when a name dictionary is unavailable, without prescribing readings.
SHORT_NAME_CANDIDATES = frozenset("光葵恵明望響桜翼空蘭優凛蓮愛花月海雪春夏秋冬薫麗泉舞椿")
RUBY = r"[（(](?P<reading>[^\n()（）]{1,28})[）)]"
LATIN_NAME = re.compile(r"[A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ÿ’'-]*(?: [A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ÿ’'-]*)?")
SIMPLE_READING = re.compile(r"[ぁ-ゖァ-ヺー ]{1,28}")
CLAUSE_END = re.compile(r"[。！？!?、，,…\n]")
TIME_ADJUNCT = r"(?:明日|明後日|今日|昨日|今朝|今夜|週末|今すぐ|今|さっき|最近|午後|午前|先に|後で|初めて|放課後(?:に)?|休憩中(?:に)?)"
PLACE_ADJUNCT = (
    r"(?:(?:校門|校舎|正門|裏門|学校|教室|駅|家|部屋|店|玄関|病院|公園|会社|入口)"
    r"(?:の?(?:前|横|隣|そば|脇|向かい|近く|中|外|裏|奥))?|ここ|そこ|あそこ|こっち|そっち)"
)
BARE_LOCATION = re.compile(rf"\s*{PLACE_ADJUNCT}\s*に\s*(?:い(?:る|た|ない|て)|居(?:る|た|ない|て))")
HORTATIVE_FORM = r"\s*(?:行こう|いこう|帰ろう|かえろう|戻ろう|始めよう|出よう)(?:ぜ|ぞ|よ|ね|か)?"
HORTATIVE = re.compile(rf"{HORTATIVE_FORM}\s*$")
HORTATIVE_OPENING = re.compile(r"\s*(?:じゃあ|じゃ|それじゃあ?|さて|よし|さあ|ほら|それなら|では)?\s*")
DESTINATION = re.compile(r"\s*(?:へ|に|まで)\s*(?:行(?:く|き|った|って|こう)|向か|到着|戻る)")
HUMAN_ACTION = (
    r"い(?:る|た|ない|て)(?![たっ])|居(?:る|た|ない|て)|来(?:た|て|る|ない)|"
    r"帰(?:る|った|って|らない)|待(?:つ|った|って|たない)|"
    r"(?:行(?:く|った|って|かない)|い(?:く|った|って|かない))(?![よし])|"
    r"話(?:す|し(?:た|て))|会話|合流|出席|遅刻|到着|引っ越|考え|答え|笑(?:う|った|って)|"
    r"泣(?:く|いた|いて)|食(?:べる|べた|べて)|寝(?:る|た|て)|起き|座(?:る|った|って)|"
    r"黙(?:る|った|って)|彼女|彼氏|一人|ひとり|ああ見えて|お待たせ|"
    r"(?:君|お前|あなた)に(?:構|かま)|やってみ|オタク君"
)
SUBJECT = re.compile(
    rf"\s*(?:は|が|も)?\s*(?:{TIME_ADJUNCT}\s*)?"
    rf"(?:{PLACE_ADJUNCT}(?:まで|から|へ|に|で)\s*)?(?:{TIME_ADJUNCT}\s*)?(?:{HUMAN_ACTION})"
)
RECIPIENT = re.compile(
    r"\s*[にへ]\s*(?:告白|気持ちを伝え|好きだ(?:って|と)|話しか[けか]|声をかけ|"
    r"会[いうえ]|聞[いくか]|話[すし]|謝|お礼|お願い|感謝|返事|名前|連絡|とって|響[くき])|"
    r"\s*から\s*(?:連絡|返事|手紙|電話|聞[いくか]|伝言|プレゼント)"
)
OPPONENT = re.compile(
    r"\s*に(?:は|も)?\s*(?:(?:また|もう|絶対(?:に)?|決して|どうしても|二度も|一度も)\s*)?"
    r"負け(?:た|る|て|な|ま|よ|れ|ろ|ず|ん|ちゃ|$)"
)
PARTNER = re.compile(
    r"\s*(?:と(?:話[しす]|会[いうえ]|釣り合|結婚|出かけ|遊[ぶん]|別れ|口論|お前|君|あなた|僕|私)|"
    r"の(?:こと|事|気持ち|家|部屋|声|隣|誕生日|苗字|名字)|って誰)"
)
PERSON_OBJECT = re.compile(r"\s*を\s*(?:呼[ぶん]|迎え|助け|見送|待(?:つ|って)|探し|誘)")
ANIMATE_ASSESSMENT = re.compile(
    r"\s*[はがも]\s*(?:(?:本当に|とても|一番|ちょっと)\s*)?(?:可哀そう|可哀想|かわいそう|気の毒|不憫)"
)
HESITATION = re.compile(r"\s*(?:(?:えっ|ええ|えー|えと|えっと|あっ|うん)\s*)*(?:あの\s*)?")
DIRECT_ADDRESS = re.compile(r"\s*(?:お待たせ|待たせたね|ごめん|ありがとう|おはよ|こんにちは|おかえり|お帰り|ただいま|どうした|ちょっと聞いて)")
CAUSAL_REFERENCE = re.compile(r"\s*の(?:おかげ|お蔭|せい|所為)で")
PERSONAL_TARGET = re.compile(
    rf"\s*[はを]\s*(?:{TIME_ADJUNCT}\s*)?"
    r"(?:(?:俺|僕|私|彼女|彼|あたし)\s*[がは]\s*)?(?:狙(?:って(?:い|ん)|う)|助けたい|誘いたい|迎えに行)"
)
LITERAL_CAUSE = re.compile(
    r"照明|明る(?:く|い)|照ら|光源|灯り|街灯|電灯|影が|影を|夜道が見|差し込|反射|植物が育|花が咲|暖かく|温かく"
)
VISUAL_OBJECT = re.compile(r"\s*を\s*[見み]て(?:[分わ]か|気[付づ])")
PERSON_EVIDENCE = (
    (OPPONENT, "oponente"), (RECIPIENT, "destinatario"), (PARTNER, "relación personal"),
    (PERSON_OBJECT, "objeto personal"), (SUBJECT, "sujeto animado"),
)
ADJECTIVE = re.compile(
    r"(?:青い|赤い|白い|淡い|強い|弱い|小さな|大きな|きれいな|美しい|冷たい|暖かい|温かい|"
    r"眩しい|まぶしい|明るい|薄い|遠い|近い|黄色い|色の|一輪の|満開の|本当の|真実の|深い|"
    r"夜空の|今月の|来月の|雲間の|窓からの|差す|照らす)\s*$"
)
LITERAL_PREDICATE = re.compile(
    r"\s*(?:[はがもを]\s*)?(?:(?:最近|今日は|だんだん|ちょうど)\s*)?"
    r"(?:(?:庭|公園|道端|ベランダ|窓辺|窓際|夜空|空|山|地平線|壁|床)(?:で|に|から)\s*)?"
    r"(?:見える|見えた|差(?:す|し(?:た|て))|射(?:す|し(?:た|て))|照(?:る|らす)|輝(?:く|いた|いて)|"
    r"光(?:る|った|って)|咲(?:く|いた|いて)|散(?:る|った|って)|枯れ|萎れ|しぼ[むん]|"
    r"昇(?:る|った|って)|沈(?:む|んだ|んで)|(?:空|窓|天井|雲|反射|水面|トンネル)(?:から|に|で)|"
    r"深い|浅い|濃い|薄い|弱い|強い|美しい|きれい|綺麗)"
)
SUFFIX_BOUNDARY = re.compile(r"^\s*(?:$|[。、！？」』，,!?.…]|(?:[がはのをともへにや]|から|まで|だけ|って))")
VISUAL_NOUN_CONTEXT = re.compile(
    r"照明|ランプ|電灯|光源|波長|屈折|反射|トンネル|ライト|日差し|日射|太陽|月明かり|船が近づ|灯台|夜空|街灯"
)

KANA = {
    kana: latin
    for characters, romanization in (
        ("あいうえお", "a i u e o"), ("かきくけこ", "ka ki ku ke ko"), ("さしすせそ", "sa shi su se so"),
        ("たちつてと", "ta chi tsu te to"), ("なにぬねの", "na ni nu ne no"),
        ("はひふへほ", "ha hi fu he ho"), ("まみむめも", "ma mi mu me mo"), ("やゆよ", "ya yu yo"),
        ("らりるれろ", "ra ri ru re ro"), ("わをんゔ", "wa o n vu"),
        ("がぎぐげご", "ga gi gu ge go"), ("ざじずぜぞ", "za ji zu ze zo"),
        ("だぢづでど", "da ji zu de do"), ("ばびぶべぼ", "ba bi bu be bo"), ("ぱぴぷぺぽ", "pa pi pu pe po"),
    )
    for kana, latin in zip(characters, romanization.split(), strict=True)
}
YOON_STEMS = dict(zip("きぎしじぢちにひびぴみり", ("ky", "gy", "sh", "j", "j", "ch", "ny", "hy", "by", "py", "my", "ry"), strict=True))
DIGRAPHS = {first + second: stem + vowel for first, stem in YOON_STEMS.items()
            for second, vowel in zip("ゃゅょ", "auo", strict=True)}
DIGRAPHS.update({"てぃ": "ti", "でぃ": "di", "ふぁ": "fa", "ふぃ": "fi", "ふぇ": "fe", "ふぉ": "fo",
                  "うぃ": "wi", "うぇ": "we", "うぉ": "wo", "しぇ": "she", "ちぇ": "che", "じぇ": "je",
                  "つぁ": "tsa", "つぃ": "tsi", "つぇ": "tse", "つぉ": "tso",
                  "ゔぁ": "va", "ゔぃ": "vi", "ゔぇ": "ve", "ゔぉ": "vo"})


def romanize_kana(kana: str) -> str | None:
    normalized = unicodedata.normalize("NFKC", kana)
    if not SIMPLE_READING.fullmatch(normalized):
        return None
    symbols = "".join(chr(ord(char) - 0x60) if "ァ" <= char <= "ヶ" else char for char in normalized)
    syllables = []
    pending_geminate = False
    position = 0
    while position < len(symbols):
        char = symbols[position]
        if char == "っ":
            if pending_geminate:
                return None
            pending_geminate = True
            position += 1
            continue
        if char == "ー":
            if pending_geminate or not syllables or syllables[-1][-1] not in "aeiou":
                return None
            syllables.append(syllables[-1][-1])
            position += 1
            continue
        if char == " " and not pending_geminate and syllables:
            syllables.append(" ")
            position += 1
            continue
        pair = symbols[position:position + 2]
        value = DIGRAPHS.get(pair)
        position += 2 if value else 1
        value = value or KANA.get(char)
        if value is None:
            return None
        if pending_geminate:
            if value[0] in "aeioun":
                return None
            value = ("t" if value.startswith("ch") else value[0]) + value
            pending_geminate = False
        if syllables and syllables[-1] == "n" and value.startswith(("a", "e", "i", "o", "u", "y")):
            syllables[-1] = "n'"
        syllables.append(value)
    if pending_geminate:
        return None
    return " ".join(part.capitalize() for part in "".join(syllables).split())


def _reading(value: str) -> str | None:
    value = value.strip()
    return romanize_kana(value) or (value if LATIN_NAME.fullmatch(value) else None)


@lru_cache(maxsize=128)
def _mention_pattern(aliases: tuple[str, ...]) -> re.Pattern:
    terms = "|".join(re.escape(alias) for alias in sorted(aliases, key=lambda alias: (-len(alias), alias)))
    return re.compile(rf"(?<![A-Za-z0-9_{KANJI}])(?P<alias>{terms})(?:\s*{RUBY})?(?P<title>{HONORIFICS})?")


def _name_boundaries(text: str, start: int, end: int, alias: str) -> bool:
    before, after = text[start - 1:start] if start else "", text[end:end + 1]
    if re.fullmatch(rf"[{KATAKANA}]", alias[0]) and re.fullmatch(rf"[{KATAKANA}]", before):
        return False
    if re.fullmatch(r"[A-Za-z0-9_]", alias[-1]) and re.fullmatch(r"[A-Za-z0-9_]", after):
        return False
    return not (re.fullmatch(rf"[{KATAKANA}]", alias[-1]) and re.fullmatch(rf"[{KATAKANA}]", after))


def _short_kanji(alias: str) -> bool:
    return len(alias) == 1 and HAN.fullmatch(alias) is not None


def _role(alias: str) -> bool:
    return alias in ROLE_TERMS


def _local_left(text: str, start: int) -> str:
    return CLAUSE_END.split(text[max(0, start - 40):start])[-1]


def _local_right(text: str, end: int) -> str:
    return CLAUSE_END.split(text[end:end + 42], maxsplit=1)[0]


def _literal(alias: str, left: str, right: str) -> bool:
    if not _short_kanji(alias):
        return False
    if ADJECTIVE.search(left) or re.search(r"の\s*$", left) or LITERAL_PREDICATE.match(right):
        return True
    if alias in "春夏秋冬" and re.match(r"\s*(?:[はがも]\s*)?(?:ついに|もう|ようやく)?\s*(?:やって)?[来きく](?:る|た|て)", right):
        return True
    return bool(VISUAL_OBJECT.match(right) and VISUAL_NOUN_CONTEXT.search(left + right))


def _reason(right: str) -> str | None:
    return next((label for pattern, label in PERSON_EVIDENCE if pattern.match(right)), None)


def _vocative(left: str, right: str) -> bool:
    return bool(HESITATION.fullmatch(left) and DIRECT_ADDRESS.match(right))


def _standalone(before: str, after: str) -> bool:
    return not before.strip("「『【…・ 」』】") and not after.strip("「『【…・ 」』】")


def _source_lines(context: Sequence[str] | str | None) -> list[str]:
    lines = context.splitlines() if isinstance(context, str) else context or ()
    return [line.partition("→")[0] for line in lines if not line.startswith("Ficha confirmada de personaje:")]


def _context_anchors(alias: str, lines: Sequence[str]) -> bool:
    for line in lines:
        for match in _mention_pattern((alias,)).finditer(line):
            left, right = _local_left(line, match.start()), _local_right(line, match.end())
            if match["title"] or _vocative(left, right):
                return True
            if not _literal(alias, left, right) and (
                (_reason(right) and not BARE_LOCATION.match(right)) or ANIMATE_ASSESSMENT.match(right)
            ):
                return True
    return False


def _has_destination_reference(alias: str, lines: Sequence[str]) -> bool:
    return any(not match["title"] and DESTINATION.match(line[match.end():])
               for line in lines for match in _mention_pattern((alias,)).finditer(line))


def plausible_reference(text: str, alias: str) -> bool:
    """Include unresolved contexts when invalidating earlier dialogue; skip evident ordinary words."""
    if not alias:
        return False
    for match in _mention_pattern((alias,)).finditer(text):
        if not _name_boundaries(text, match.start(), match.end(), alias):
            continue
        left, right = _local_left(text, match.start()), _local_right(text, match.end())
        if match["title"] or _vocative(left, right) or (
            (not HAN.match(right) or _reason(right) or BARE_LOCATION.match(right) or HORTATIVE.fullmatch(right))
            and not _literal(alias, left, right)
        ):
            return True
    return False


def nearby_character_evidence(text: str, scene: Sequence[str], characters: Sequence[Mapping]) -> list[str]:
    """Find up to two nearby source-only anchors for roster aliases in the current region."""
    aliases = [alias for record in characters for alias in record["aliases"] if plausible_reference(text, alias)]
    hints = []
    for line in _source_lines(scene):
        if not aliases:
            break
        evidence = line.strip()
        if evidence and evidence != text.strip() and any(_context_anchors(alias, (evidence,)) for alias in aliases):
            if evidence not in hints:
                hints.append(evidence[:160])
                if len(hints) == 2:
                    break
    return hints


def _written_reading(alias: str, lines: Sequence[str]) -> tuple[str, str] | None:
    evidenced = {}
    for line in lines:
        for match in _mention_pattern((alias,)).finditer(line):
            if not match["reading"] or not _name_boundaries(line, match.start(), match.end(), alias):
                continue
            right = _local_right(line, match.end())
            if not match["title"] and _literal(alias, _local_left(line, match.start()), right):
                continue
            if value := _reading(match["reading"]):
                evidence = match.group()
                if title := match["title"]:
                    evidence = evidence[:-len(title)]
                evidenced[value] = evidence
    if len(evidenced) == 1:
        return next(iter(evidenced.items()))
    return None


_SUDACHI_LOCK = RLock()


@lru_cache(maxsize=1)
def _sudachi_tokenizer():
    directory = Path(os.environ.get("MIKA_LINGUISTICS_DIR") or Path(__file__).resolve().parents[1] / ".runtime" / "linguistics")
    if directory.is_dir() and str(directory) not in sys.path:
        sys.path.append(str(directory))
    try:
        from sudachipy import dictionary, tokenizer
        return dictionary.Dictionary(dict="small").create(), tokenizer.Tokenizer.SplitMode.C
    except (ImportError, OSError, RuntimeError, ValueError):
        return None


def japanese_morphemes(text: str) -> tuple[dict, ...]:
    analyzer = _sudachi_tokenizer()
    if analyzer is None:
        return ()
    tokenizer, mode = analyzer
    with _SUDACHI_LOCK:
        return tuple(
            {"text": token.surface(), "start": token.begin(), "end": token.end(),
             "base": token.dictionary_form(), "pos": tuple(token.part_of_speech())}
            for token in tokenizer.tokenize(text, mode)
        )


def personal_spellings(text: str) -> set[str]:
    """Sudachi can include the entire parenthesized reading in a name's surface."""
    result = set()
    for token in japanese_morphemes(text):
        if token["pos"][:3] != ("名詞", "固有名詞", "人名"):
            continue
        surface = token["text"]
        # The alias must be the literal spelling before the reading, not a
        # normalized dictionary form. _mention_pattern captures the reading.
        ruby = re.search(rf"\s*{RUBY}$", surface)
        if ruby:
            surface = surface[:ruby.start()]
        if surface:
            result.add(surface)
    return result


@dataclass(frozen=True)
class Reference:
    alias: str
    written: str
    title: str
    start: int
    end: int
    display: str
    kind: str
    evidence: str
    reason: str
    identity_id: str = ""
    gender: str = ""
    address: str = ""
    candidate_readings: tuple[str, ...] = ()


def references(text: str, context: Sequence[str] | str | None, glossary: Mapping[str, str] | None,
               characters: Sequence[Mapping]) -> tuple[Reference, ...]:
    if not re.search(rf"[{KANJI}{KATAKANA}ぁ-ゖ]", text):
        return ()
    records = {alias: record for record in characters for alias in record["aliases"] if alias}
    glossary = glossary or {}
    dictionary = personal_spellings(text)
    candidates = set(SHORT_NAME_CANDIDATES) | dictionary | set(records)
    for match in re.finditer(rf"([{KANJI}]{{1,5}}|[{KATAKANA}]{{2,12}})\s*{RUBY}", text):
        if _reading(match["reading"]):
            candidates.add(match[1])
    sources = _source_lines(context)
    matches = list(_mention_pattern(tuple(sorted(candidates))).finditer(text))
    readings = lookup_names(match["alias"] for match in matches if match["alias"] not in records)
    found = []
    for match in matches:
        alias, title = match["alias"], match["title"] or ""
        if not _name_boundaries(text, match.start(), match.end(), alias) or _role(alias):
            continue
        record = records.get(alias)
        left, right = _local_left(text, match.start()), _local_right(text, match.end())
        inline = _reading(match["reading"]) if match["reading"] else None
        # A non-reading parenthetical belongs to the dialogue and is left to translation.
        if match["reading"] and inline is None:
            continue
        if title:
            reason = "oponente" if OPPONENT.match(right) else "tratamiento escrito"
        elif _vocative(left, right):
            reason = "vocativo"
        elif _literal(alias, left, right):
            continue
        elif BARE_LOCATION.match(right):
            if not record or not _context_anchors(alias, sources) or _has_destination_reference(alias, sources):
                continue
            reason = "sujeto con lugar"
        elif (record and HORTATIVE_OPENING.fullmatch(left) and HORTATIVE.fullmatch(right)
              and _context_anchors(alias, sources) and not _has_destination_reference(alias, sources)):
            reason = "vocativo exhortativo"
        elif reason := _reason(right):
            pass
        elif record and ANIMATE_ASSESSMENT.match(right):
            reason = "valoración de un sujeto animado"
        elif record and VISUAL_NOUN_CONTEXT.search(left + right) is None and (
            PERSONAL_TARGET.match(right)
            or (CAUSAL_REFERENCE.match(right) and not LITERAL_CAUSE.search(right))
        ) and _context_anchors(alias, sources):
            reason = "mención personal en la escena"
        elif inline and (record or alias in dictionary or _standalone(left, right)) and SUFFIX_BOUNDARY.match(right):
            reason = "lectura escrita"
        elif record and _short_kanji(alias) and VISUAL_OBJECT.match(right) and _context_anchors(alias, sources):
            after = text[match.end():match.end() + 64]
            if VISUAL_NOUN_CONTEXT.search(left + after):
                continue
            reason = "mención personal en la escena"
        elif record and not _short_kanji(alias) and not HAN.match(right) and SUFFIX_BOUNDARY.match(right):
            reason = "grafía confirmada"
        elif record and _short_kanji(alias) and _standalone(left, right) and _context_anchors(alias, sources):
            reason = "mención personal en la escena"
        else:
            continue
        # An explicitly contradictory reading breaks the connection to the confirmed identity.
        expected = (record.get("readings") or {}).get(alias) if record else None
        if expected and inline and _reading(expected) != inline:
            record = None
        address = ""
        gender = ""
        identity_id = ""
        written = match.group()
        if record:
            display = (record.get("forms") or {}).get(alias, record["name"])
            gender = record.get("gender", "")
            address = record.get("address", "") if title in ("さん", "さま", "様") else ""
            kind, evidence = "character", f"{written} → {' '.join(filter(None, (address, display)))}"
            identity_id = record.get("id", "")
        elif (title and not inline and alias in dictionary and alias not in SHORT_NAME_CANDIDATES
              and not glossary.get(alias) and not _written_reading(alias,sources)):
            # Let the model romanize an unconfirmed full name; a dictionary entry alone is not a preferred name.
            continue
        elif inline:
            display, kind, evidence = inline, "source_reading", written[:-len(title)] if title else written
        elif term := glossary.get(alias, "").strip():
            display, kind, evidence = term, "glossary", f"{alias} → {term}"
        elif reading := _written_reading(alias, sources):
            (display, evidence), kind = reading, "context_reading"
        else:
            display, kind, evidence = alias, "unresolved", alias
        found.append(Reference(alias, written, title, match.start(), match.end(), display, kind,
                               evidence, reason, identity_id, gender, address, readings.get(alias, ())))
    return tuple(found)


def scoped_glossary(text: str, terms: Mapping[str, str], context: Sequence[str] | str | None,
                    characters: Sequence[Mapping]) -> Mapping[str, str]:
    name_aliases = {alias for cast in characters for alias in cast["aliases"] if _short_kanji(alias)}
    name_like = {term for term, value in terms.items()
                 if term in name_aliases or (term in SHORT_NAME_CANDIDATES and LATIN_NAME.fullmatch(value.strip()))}
    if not name_like.intersection(terms):
        return terms
    personal = {mention.alias for mention in references(text, context, terms, characters)}
    return {term: value for term, value in terms.items() if term not in name_like or term in personal}
