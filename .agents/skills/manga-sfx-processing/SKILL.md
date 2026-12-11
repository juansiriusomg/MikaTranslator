---
name: manga-sfx-processing
description: Develop or audit Mika Translator's artistic text workflow, including detection and fragment grouping, Japanese sound-effect OCR and interpretation, glyph masks, background repair, lettering, and final visual audit.
---

# Texto artístico y efectos en manga

Inspect `app/text_coverage.py`, `app/imaging.py`, `app/sfx.py` and `app/art_lettering.py`. Use the `Detecciones`, `Máscaras y rotulación` and `Auditoría de página` views to trace one omission. Keep coordinates in original-page space across rotations, crops and tiles.

- Record which pass proposed each polygon, its OCR text and the reason for rejection or merger. Estimate detection precision and recall on polygons, CER on fixed recrops, and fragment-link accuracy independently. Include diagonal, vertical, stylized, tiny and fragmentary effects with conventional English and Japanese dialogue controls.
- Separate visual style from semantic class. Use the original scene and lexical alternatives to resolve Japanese mimetics. Preserve the original for conflicting plausible meanings. Treat approved equivalences as work-specific, and check repeated vowels, voiced kana and repeated glyphs when normalizing variants.
- Keep masks scoped to glyphs, and measure pixel changes outside the authorized mask and lettering footprint. Repair on small crops, preserve the compositing and position controls, and reuse a repair result only when the crop, mask and model match.
- Check lettering in situ with final-size reading, rotation, curvature, nearby dialogue and line collisions. Audit the combined page for text omitted by the first pass and text still visible after editing. Keep original, recognized layer, mask and placement inspectable.

Run `python -m unittest tests.test_visual_coverage tests.test_art_sfx` and relevant imaging regressions. Source benchmarks from generated fixtures or authorized material. Compare latency and RAM with the same resolution and warm-up.
