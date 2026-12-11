---
name: japanese-manga-translation
description: Develop or audit Mika Translator's local Japanese-to-Spanish translation, including OCR-to-language handoff, names and furigana, narrative context, model prompts, and selective bilingual review.
---

# Traducción japonesa de manga

Use `app/japanese.py` for analysis of the original, `app/model_prompts.py` for model formats and `app/narrative.py` for context. Locate the first incorrect stage before changing a prompt or model. Inspect OCR, the evidence recorded for each name, the engine draft and the published result. Run `python -m tests.quality_japanese --help` for comparable local measurements.

- Keep the character ID separate from the occurrence's surface form. Match names against particles, the local predicate, readings written in the source and confirmed aliases from the same work. An index of JMnedict supplies possible readings. A dictionary hit alone supplies neither a confirmed identity nor gender. Treat a conflict as evidence for review.
- Retain kana written as a reading and attach its source in the evidence. Compare both a name and a common-noun use of the same kanji. Include negative controls with other surnames, kana names and conflicting readings. Keep a title neutral when the evidence only establishes courtesy.
- Context may contain adjacent original dialogue, source-linked facts and manual translations. Use marked or uncertain model output only as a diagnostic. Reuse unaffected OCR and translations when a confirmed character changes. Preserve manual corrections and test the stale-translation boundary.
- Use the native prompt format. Hy‑MT3 and PLaMo PFML3 have different context and glossary formats. Compare them with fixed input and context under the same CPU/RAM budget. Select for fidelity, names, roles, negation, register and absence of invented information. Record timing and memory separately from quality.

For protected names, check survival and placement in the output. A second reviewer needs a source quote or a confirmed narrative fact that supports the proposed correction. Keep bilingual tests for Japanese while running the English regression controls in `tests.test_translation` and `tests.test_studio`.
