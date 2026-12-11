"""Prompt formats published by the translation model authors."""
from __future__ import annotations

import re
from typing import Sequence

TAG = "<|plamo:tag|>"
MESSAGE = "<|plamo:msg|>"
ATTRIBUTE = "<|plamo:key|>lang<|plamo:val|>"
INDEX = "<|plamo:index|>"
ITEM = "<|plamo:item|>"
PLAMO_STOP = (TAG, "<|plamo:bos|>")
PLAMO_CONTROL = re.compile(r"<\|plamo:[A-Za-z_-]+\|>")


def _plain_pfml3(value: str) -> str:
    return PLAMO_CONTROL.sub(lambda match: "＜" + match[0][1:], value)


def pfml3_code(code: str) -> str:
    clean = code.strip().lower().replace("_", "-")
    if clean in ("zh-cn", "zh-hans", "simplified chinese", "zh"):
        return "zh-hans"
    if clean in ("zh-tw", "zh-tr", "zh-hant", "traditional chinese"):
        return "zh-hant"
    common_names = {"japanese": "ja", "spanish": "es", "english": "en", "korean": "ko",
                    "french": "fr", "italian": "it", "german": "de", "portuguese": "pt", "russian": "ru"}
    if clean in common_names:
        return common_names[clean]
    primary = clean.partition("-")[0]
    return primary if re.fullmatch(r"[a-z]{2,3}", primary) and primary != "und" else ""


def pfml3_prompt(text: str, source: str, target: str, background: Sequence[str],
                 terminology: Sequence[tuple[str, str]], history: Sequence[tuple[str, str]] = ()) -> str:
    """Assemble the author's native completion format without allowing data to become delimiters."""
    source_tag = f"{ATTRIBUTE}{source}" if source else ""
    target_tag = f"{ATTRIBUTE}{target}"
    fields = [f"{TAG}dataset{MESSAGE}translation"]
    if background:
        fields.append(f"{TAG}context{MESSAGE}{_plain_pfml3(chr(10).join(background))}")
    for original, translated in history:
        fields.append(f"{TAG}input{source_tag}{MESSAGE}{_plain_pfml3(original)}")
        fields.append(f"{TAG}output{target_tag}{MESSAGE}{_plain_pfml3(translated)}")
    if terminology:
        glossary = "".join(f"{INDEX}{_plain_pfml3(term)}{ITEM}{_plain_pfml3(value)}" for term, value in terminology)
        fields.append(f"{TAG}glossary{glossary}")
    fields.append(f"{TAG}input{source_tag}{MESSAGE}{_plain_pfml3(text)}")
    fields.append(f"{TAG}output{target_tag}{MESSAGE}")
    return "".join(fields)


def hy_mt_official(text: str, target: str, background: str, terminology: Sequence[tuple[str, str]]) -> str:
    if terminology:
        glossary = "\n".join(f"{term} translates to {value}" for term, value in terminology)
        instruction = (f"Reference the following translations:\n{glossary}\nTranslate the following text into {target}. "
                       "Note that you must ONLY output the translated result without any additional explanation:")
        if background:
            return f"[Background Information]\n{background}\n{instruction}\n[Source Text]\n{text}"
        return f"{instruction}\n{text}"
    if background:
        return (
            f"[Background Information]\n{background}\nPlease translate the following text into {target}, "
            f"taking the provided background information into consideration.\n[Source Text]\n{text}"
        )
    return f"Translate the following text into {target}. Note that you should only output the translated result without any additional explanation:\n{text}"
