"""Check actual ONNX masks against the same reference interiors as typography."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import time

import cv2
import numpy as np

from app.balloon_geometry import geometry_proposals, eligible_proposal, shared_interiors
from app.imaging import _text_enclosures, _matching_enclosure, _page_spaces
from tests.quality_balloon_layout import examples


def neural_proposals(session, gray):
    h,w = gray.shape
    factor=min(768/w,1024/h)
    a,b=max(1,round(w*factor)),max(1,round(h*factor))
    x,y=(768-a)//2,(1024-b)//2
    view=np.full((1024,768),255,dtype=np.uint8)
    view[y:y+b,x:x+a]=cv2.resize(gray,(a,b),interpolation=cv2.INTER_AREA if factor<1 else cv2.INTER_LINEAR)
    inputs=((view.astype(np.float32)/255-.449)/.226).astype(np.float16)
    logits=session.run(['logits'],{'image':inputs[None,:,:,None]})[0][0,y:y+b,x:x+a,:].astype(np.float32)
    probability=1/(1+np.exp(-np.clip(logits,-50,50)))
    maps=cv2.resize(probability,(w,h),interpolation=cv2.INTER_LINEAR)
    binary=(maps[:,:,0]>=.5).astype('uint8')
    count,labels,stats,_=cv2.connectedComponentsWithStats(binary)
    accepted=np.zeros_like(binary)
    for i in range(1,count):
        if stats[i,cv2.CC_STAT_AREA]<60:
            continue
        support=labels==i
        if (maps[:,:,0][support].mean()+maps[:,:,2][support].mean())*.5>=.60:
            accepted[support]=1
    return accepted


def metrics(mask,expected):
    binary=mask!=0
    return round(float((binary & expected).sum() / (binary | expected).sum()),4)


def usable_mask(page, regions, original):
    """Exercise actual stroke clearance separately from contour proposal quality."""
    boxes = [tuple(region['box']) for region in regions]
    spaces = _page_spaces(page, [r | {'_automatic_layout':True} for r in regions],
                          boxes, [[box] for box in boxes], [], original, np.ones(2), None)
    shared_interiors(spaces,regions)
    mask = np.zeros((page.height,page.width), dtype=bool)
    for (x,y,r,b),free,_,_ in spaces.values():
        mask[y:b,x:r] |= free
    return mask


def main():
    import onnxruntime
    parser=argparse.ArgumentParser()
    parser.add_argument('model',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    if hashlib.sha256(args.model.read_bytes()).hexdigest()!='2c1a2cec608ba68ed1e2326570d47622db5920127bf53a80e713d393c74192d7':
        raise ValueError('Modelo de referencia distinto')
    opts=onnxruntime.SessionOptions()
    opts.intra_op_num_threads=1
    opts.inter_op_num_threads=1
    s=onnxruntime.InferenceSession(str(args.model),opts,providers=['CPUExecutionProvider'])
    rows={}
    for name,_,page,_,allowed,regions in examples():
        gray=np.asarray(page.convert('L'))
        t=time.perf_counter()
        original=_text_enclosures(gray)
        old,new=np.zeros_like(gray),np.zeros_like(gray)
        extra=geometry_proposals(gray)
        for r in regions:
            match=_matching_enclosure([r['box'],*r['glyph_boxes']],np.ones(2),original)
            if match is not None:
                cv2.drawContours(old,[match[1]],-1,255,-1)
            match=match or eligible_proposal(extra,r['box'],r['glyph_boxes'],np.ones(2))
            if match:
                cv2.drawContours(new,[match[1]],-1,255,-1)
        mid=time.perf_counter()
        model=neural_proposals(s,gray)
        end=time.perf_counter()
        usable = usable_mask(page,regions,original)
        rows[name]=dict(geometry=metrics(old,allowed),expanded=metrics(new,allowed),bubblepop=metrics(model,allowed),
                        usable=metrics(usable,allowed),unsafe_pixels=int((usable & ~allowed).sum()),
                        cv_ms=round(1000*(mid-t),2),onnx_ms=round(1000*(end-mid),2))
        print(name,rows[name])
    for field in ('geometry','expanded','bubblepop','usable'):
        scores = [item[field] for item in rows.values()]
        print(field, '>=0.5', sum(score >= .5 for score in scores), 'mediana', round(median(scores),4))
    for field in ('cv_ms','onnx_ms'):
        print(field,'mediana', round(median(item[field] for item in rows.values()),2))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(rows,indent=2),encoding='utf8')


if __name__=='__main__':
    main()
