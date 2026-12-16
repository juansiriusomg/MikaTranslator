"""Local, image-grounded second opinion. The model never edits pixels or supplies coordinates."""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .scene_director import FUNCTIONS
from .scene_model import ROOT, TranslationError, enum, record, validate
from .semantic_editor import ACTION, CATEGORY

ISSUES = ('untranslated', 'source_ink', 'illegible', 'overflow', 'imbalance', 'collision', 'missing_symbol',
          'wrong_category', 'font', 'small_text', 'bad_repair', 'wrong_dialogue','truncated','residual_name')
PRESETS = ('dialogue', 'thought', 'narration', 'handwritten', 'shout', 'surprise', 'impact', 'motion',
           'clear', 'contrast', 'straight')
ADVICE = record(issue=enum('ok',*ISSUES), style=enum('keep',*PRESETS))
INSTRUCTION = (
    'Inspect the actual comic spread. Left: original. Middle: Spanish result. Right: numbered original with '
    'cyan removal masks and yellow lettering bounds. Row keys correspond to numbers. Examine the final result, '
    'not the annotation overlay. Flag the most important visible defect for each numbered region, or ok if none. '
    'Compare the Spanish line with the original balloon. Set style=keep unless a visible defect needs a '
    'specific lettering change. Match the indicated category. clear means plain readable type, contrast '
    'adds a strong outline, straight removes tilt or curve from an effect. For ok always use keep. '
    'Do not report tiny type solely because the overview is reduced. Never suggest new dialogue or coordinates.'
)


def proof_image(original, output, indexed, rendered):
    size = (304, 448)
    proof = Image.new('RGB', (size[0]*3, size[1]), '#d9d9d9')
    for n, page in enumerate((original, output, original)):
        with ImageOps.contain(page, size, Image.Resampling.LANCZOS) as view:
            dx, dy = (size[0]-view.width)//2+n*size[0], (size[1]-view.height)//2
            proof.paste(view, (dx,dy))
            scale_x, scale_y = view.width/original.width, view.height/original.height
    def xy(x,y):
        return int(dx+x*scale_x),int(dy+y*scale_y)
    draw = ImageDraw.Draw(proof, 'RGBA')
    font = ImageFont.truetype(str(ROOT/'assets/fonts/ComicNeue-Bold.ttf'), 14)
    for key, r in indexed.items():
        item = rendered.get(r['id'], {})
        for polygon in item.get('mask_polygons', ()):
            if len(polygon) >= 3:
                draw.polygon([xy(x,y) for x,y in polygon], fill=(0,185,220,135))
        if box := item.get('text_box'):
            draw.rectangle([xy(*box[:2]),xy(*box[2:])],outline='orange',width=1)
        x,y = xy(*r['box'][:2])
        x,y = max(size[0]*2+9,min(proof.width-11,x)),max(10,min(proof.height-10,y))
        draw.ellipse((x-9,y-9,x+9,y+9),fill='#12244D')
        draw.text((x,y),key,font=font,anchor='mm',fill='white')
    return proof


def semantic_context(region):
    """Pass only the unresolved question about this draft, never the rejected alternative."""
    review = region.get('semantic_review') or {}
    if (not review or review.get('verified') or review.get('region_id', region['id']) != region['id']
            or review.get('translation', region.get('translation')) != region.get('translation')
            or region.get('translated_from', region.get('original')) != region.get('original')
            or region.get('refresh_translation')):
        return {}
    hints = {'decision': review['decision'] if review.get('decision') in ACTION['enum'] else 'uncertain',
             'issue': review['category'] if review.get('category') in CATEGORY['enum'] else 'unknown'}
    line = region.get('scene_line') or {}
    if (line.get('intent') in FUNCTIONS and line['intent'] != 'unknown'
            and line.get('evidence') and line['evidence'] in region.get('original', '')):
        hints['possible_intent'] = line['intent']
    return hints


def candidates(regions, diagnostics):
    rendered = {e['region_id']:e for e in diagnostics.get('render',())}
    outcomes = {e['region_id']:e for e in diagnostics.get('composition',())}
    scored = []
    for r in regions:
        if (r.get('manual_translation') or r.get('skip') or r.get('editorial_preserve')
                or not r.get('box') or not r.get('original')):
            continue
        key = r['id']
        outcome = outcomes.get(key, {})
        placement = rendered.get(key,{})
        complex_style = (r.get('kind') in ('sfx', 'art_text') or
                         r.get('editorial',{}).get('category') in ('uncertain','motion','emphasis'))
        score = (5 * (outcome.get('reason') in ('layout','mask_missing','collision','mask_excessive','missing_font'))
                 + 3 * bool(r.get('review') or r.get('protected_symbols') or r.get('protected_boxes')
                            or placement.get('symbol_boxes') or semantic_context(r)) + 2 * complex_style
                 + int((placement.get('font_px') or 100) <= 14))
        scored.append((score, r))
    return sorted(scored,key=lambda item:item[0],reverse=True)


def advise(model, original, output, ranked, diagnostics):
    rendered = {e['region_id']:e for e in diagnostics.get('render',())}
    reviewed = {str(n):r for n,(_,r) in enumerate(ranked[:8],1)}
    rows = {k:{'source':r['original'][:120], 'spanish':r.get('translation','')[:180],
               'category':r.get('editorial',{}).get('category',r.get('kind')),
               'style':rendered.get(r['id'],{}).get('style') or r.get('editorial',{}).get('style'),
               'placed':r['id'] in rendered} for k,r in reviewed.items()}
    instructions = INSTRUCTION
    for key, region in reviewed.items():
        if hints := semantic_context(region):
            rows[key]['semantic_check'] = hints
    if any('semantic_check' in row for row in rows.values()):
        instructions += (' A semantic_check is a question, not evidence. Inspect visible actions, objects and '
                         'balloon tails. Flag wrong_dialogue only for a visible contradiction with the source '
                         'or its speaker. Do not guess identities, gender or relationships.')
    schema = record(**{i:ADVICE for i in rows})
    with proof_image(original,output,reviewed,rendered) as proof:
        result = model.ask('visual', instructions, rows, schema, limit=64+len(rows)*36, image=proof)
    if not validate(result, schema):
        raise TranslationError('La dirección visual devolvió una recomendación inválida.')
    return [{'region_id':reviewed[key]['id'], 'code':item['issue'],
             **({'style':item['style']} if item['style'] != 'keep' else {})}
            for key,item in result.items() if item['issue']!='ok']
