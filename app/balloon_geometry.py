"""Additional balloon interiors and shape-dependent lettering centres."""

from __future__ import annotations

import math

import cv2
import numpy as np


def geometry_proposals(gray):
    """Connected paper interiors, including inverse, serrated, edge and open balloons.

    A proposal only becomes letterable when a source line lies in it. Deliberately
    keep these separate from the OCR inventory, which has a higher precision bar.
    """
    height, width = gray.shape
    page_area = height * width
    proposals = {}
    for light in (True, False):
        source = (gray >= 187 if light else gray <= 58).astype('uint8')
        # Opening the free paper can seal narrow gaps to the page, without ever
        # filling a hole or creating new paper beyond the actual boundary.
        for gap in (0, max(5,min(24,round(min(width,height)*.035)))):
            if gap:
                # A box opening uses separable operations even at full OCR resolution.
                free = cv2.morphologyEx(source, cv2.MORPH_OPEN, np.ones((2*gap+1,)*2,np.uint8))
                free &= source
            else:
                free = source
            contours, hierarchy = cv2.findContours(free, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
            if hierarchy is None:
                continue
            for index, contour in enumerate(contours):
                if hierarchy[0,index,3] != -1:
                    continue
                x,y,w,h = cv2.boundingRect(contour)
                if (min(w,h) < 32 or not .0015*page_area <= w*h <= .80*page_area
                        or sum((x==0,y==0,x+w==width,y+h==height))>1):
                    continue
                area = cv2.contourArea(contour)
                if not .35*w*h <= area < .96*w*h or area > .62*page_area:
                    continue
                hull = cv2.contourArea(cv2.convexHull(contour))
                if not hull or area < .52*hull or cv2.arcLength(contour,True) > 12*(w+h):
                    continue
                box = x,y,x+w,y+h
                proposals.setdefault(box,(box,contour,'light' if light else 'dark'))
    return sorted(proposals.values(),key=lambda p:cv2.contourArea(p[1]))


def eligible_proposal(proposals, box, glyphs, scale):
    sx,sy = scale
    centers = [((a+c)/2/sx, (b+d)/2/sy) for a,b,c,d in glyphs]
    for bounds, contour, tone in proposals:
        x,y,r,b=bounds
        if (box[0] < x * sx or box[1] < y * sy or box[2] > r * sx or box[3] > b * sy
                or (r-x)*(b-y)*sx*sy > 135*(box[2]-box[0])*(box[3]-box[1])):
            continue
        if all(cv2.pointPolygonTest(contour,point,True) >= 3 for point in centers):
            return bounds, contour, tone
    return None


def trim_spurs(interior, distance):
    """Discard narrow tails and star tips while keeping separate broad lobes."""
    radius = min(65, max(4, round(.38*float(distance.max()))))
    hubs = distance >= radius
    core_distance = cv2.distanceTransform((~hubs).astype('uint8'),cv2.DIST_L2,3)
    return interior & (core_distance <= radius * .77)


def optical_centers(interior, preferred, *, focus=None):
    """Rank shape maxima and broad free intervals in coordinates of the mask."""
    height,width=interior.shape
    if not interior.any():
        return []
    dist=cv2.distanceTransform(np.pad(interior.astype(np.uint8),1),cv2.DIST_L2,3)[1:-1,1:-1]
    maximum=float(dist.max())
    # Geometric centroid and optical centroid differ when a symbol carves a hole.
    moments=cv2.moments(dist)
    if not moments['m00']:
        return []
    optical=round(moments['m10']/moments['m00']),round(moments['m01']/moments['m00'])
    points=[preferred,optical]
    if focus is not None:
        points.append(focus)
    work=dist.copy()
    radius=max(5,int(maximum*.7))
    for _ in range(12):
        _,peak,_,p=cv2.minMaxLoc(work)
        if peak < max(5,maximum*.40):
            break
        points.append(p)
        cv2.circle(work,p,radius,0,-1)
    # Width plateaus yield candidates off the medial axis, useful in notched balloons.
    step=max(6,height//23)
    for y in range(step//2,height,step):
        intervals=np.flatnonzero(np.diff(np.pad(interior[y],1))).reshape((-1,2))
        for a,b in sorted(intervals,key=lambda z:z[0]-z[1])[:2]:
            if b-a < width*.20:
                continue
            x=int((a+b)//2)
            if dist[y,x] >= maximum*.26:
                points.append((x,y))
    anchors=[]
    for x,y in points:
        if not (0<=x<width and 0<=y<height and interior[y,x]):
            continue
        if any(abs(x-l)<max(3,width*.045) and abs(y-t)<max(3,height*.045) for _,l,t in anchors):
            continue
        shift=math.hypot((x-optical[0])/width,(y-optical[1])/height)
        score=1.5*shift-.32*float(dist[y,x])/maximum
        if focus is not None:
            score+=1.9*math.hypot((x-focus[0])/width,(y-focus[1])/height)
        if (x,y)==preferred:
            score-=.16
        anchors.append((score,int(x),int(y)))
    return [(x,y) for _,x,y in sorted(anchors)[:24]]


def shared_interiors(spaces, regions, *, weights=None):
    """Assign the free part of multi-speaker balloons before drawing any text.

    The split is anchored at the source ink. Each side keeps its own lobe even
    when both lobes are part of one contour. No translation is moved to a
    different speaker, and manual edits remain hard obstacles.
    """
    shared={}
    for index,space in spaces.items():
        shared.setdefault(space[0],[]).append(index)
    for bounds, members in shared.items():
        if len(members)<2:
            continue
        left,top,right,bottom=bounds
        h,w=bottom-top,right-left
        yy,xx=np.ogrid[:h,:w]
        best=np.full((h,w),np.inf,np.float32)
        owner=np.full((h,w),-1,np.int32)
        # A longer line may use more of the bridge, never the other lobe's core.
        for idx in members:
            a,b,c,d=regions[idx]['box']
            x,y=(a+c)/2-left,(b+d)/2-top
            weight=min(1.25,max(.9,(len(regions[idx]['translation'])/15)**.12))
            if weights:
                weight *= weights.get(idx, 1.)
            distance=((xx-x)**2+(yy-y)**2)/weight
            better=distance<best
            owner[better]=idx
            best[better]=distance[better]
        for idx in members:
            box,free,kind,center=spaces[idx]
            home=cv2.erode((owner==idx).astype(np.uint8),np.ones((5,5),np.uint8))
            interior=free & (home!=0)
            if interior.any():
                dist=cv2.distanceTransform(interior.astype(np.uint8),cv2.DIST_L2,3)
                center=cv2.minMaxLoc(dist)[3]
            spaces[idx]=(box,interior,kind,center)


def plan_groups(spaces, regions, typeset, checkpoint=None):
    """Try alternative splits of connected interiors before committing either speaker.

    Each proposal gives all speakers distinct pixels. Prefer the largest number of
    complete blocks, then the weakest legibility and finally consistent type sizes.
    """
    by_bounds = {}
    for index, space in spaces.items():
        by_bounds.setdefault(space[0], []).append(index)
    planned = {}
    for indices in by_bounds.values():
        if len(indices) < 2:
            continue
        full = {i: spaces[i] for i in indices}
        best = None
        weights = {}
        for _ in range(3 if len(indices) <= 5 else 1):
            split = full.copy()
            shared_interiors(split, regions, weights=weights)
            layouts = {}
            for i in indices:
                if checkpoint:
                    checkpoint()
                try:
                    layouts[i] = typeset(i, split[i])
                except OSError:
                    # The region renderer reports missing or invalid fonts separately.
                    layouts[i] = None
            sizes = {i: layout[1].size for i,layout in layouts.items() if layout}
            low = min(sizes.values(), default=0)
            high = max(sizes.values(), default=0)
            grade = (len(sizes), low, low/max(1,high), sum(sizes.values()))
            if best is None or grade > best[0]:
                best = grade,split,layouts
            if not sizes or (len(sizes) == len(indices) and high <= 1.25*low):
                break
            for i in indices:
                # Increase the share of the weakest block, retaining the source
                # location and the other speakers' protected letter cores.
                factor = 1.55 if i not in sizes else min(1.4, (high/sizes[i])**.65)
                weights[i] = weights.get(i,1.) * factor
        spaces.update(best[1])
        planned.update(best[2])
    return planned


def minimum_font(region, image_size, bounds):
    """Page scale, local type and estimated body height set a legibility floor."""
    page=min(image_size)
    panel=region.get('panel_box')
    if isinstance(panel,(list,tuple)) and len(panel)==4 and all(isinstance(a,(int,float)) for a in panel):
        page=min(page,max(page*.72,max(panel[2]-panel[0],panel[3]-panel[1])))
    style=(region.get('editorial') or {}).get('style')
    factor=1.1 if style in ('shout','title','impact') else .92 if region.get('kind')=='narration' else 1
    reference=min(24,max(12,round(page*.010*factor)))
    widths=[]
    for box in region.get('glyph_boxes') or ():
        if not isinstance(box,(list,tuple)) or len(box)!=4 or not all(isinstance(i,(int,float)) for i in box):
            continue
        widths.append(box[2]-box[0] if region.get('vertical') else box[3]-box[1])
    if widths:
        short=min(bounds[2]-bounds[0],bounds[3]-bounds[1])
        reference=max(reference,min(24,round(min(float(np.median(widths))*.36,short*.085,page*.018)*factor)))
    return reference
