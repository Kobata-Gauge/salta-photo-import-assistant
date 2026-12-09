"""Associate OCR labels with learned dial geometry."""
from itertools import combinations
import math
import re
from statistics import median


def unit_candidate(items):
    canonical = {"bar":"bar", "mbar":"mbar", "psi":"psi", "kpa":"kPa",
                 "mpa":"MPa", "hpa":"hPa", "pa":"Pa", "kgf/cm2":"kgf/cm²", "%":"%"}
    units = set()
    for item in items:
        if item["confidence"] < .5:
            continue
        text = item["text"].strip().replace(" ","").replace("²","2")
        unit = text if text in {"mPa","MPa","Pa","kPa","hPa","GPa","µPa","μPa"} else canonical.get(text.lower())
        if unit:
            units.add(unit)
    return next(iter(units)) if len(units)==1 else None


def scale_candidate(items, points):
    if not all(key in points for key in ("center","min","max")):
        return {}
    cx,cy=points["center"]

    def polar(x,y):
        return math.degrees(math.atan2(y-cy,x-cx))%360,math.hypot(x-cx,y-cy)

    start,r0=polar(*points["min"])
    end,r1=polar(*points["max"])
    nominal=min((225,270),key=lambda angle:abs((start-(360-angle)+180)%360-180))
    if abs((start-(360-nominal)+180)%360-180)>14 or min(r0,r1)<10:
        return {}
    sweep=(end-start)%360
    sign=1
    if not 250<=sweep<=290:
        sweep=(start-end)%360
        sign=-1
    if not 250<=sweep<=290:
        return {}
    direction="clockwise" if sign==1 else "counterclockwise"
    fields={"display_start":nominal,"direction":direction,"angle_span":270}
    radius=(r0+r1)/2
    labels=[]
    for item in items:
        token=item["text"].strip().replace("−","-").replace("–","-")
        if item["confidence"]<.55 or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)",token):
            continue
        polygon=item["polygon"]
        if not polygon:
            continue
        angle,distance=polar(*(sum(axis)/len(axis) for axis in zip(*polygon)))
        # Numeric logos and accuracy ratings usually lie inside the scale row.
        if not .48<=distance/radius<=1.04:
            continue
        travel=((angle-start)*sign)%360
        if travel>350:
            travel-=360
        if -10<=travel<=sweep+10:
            labels.append((travel/sweep,float(token)))
    labels.sort()
    best=None
    for (p0,v0),(p1,v1) in combinations(labels,2):
        if p1-p0<.35 or v1<=v0:
            continue
        slope=(v1-v0)/(p1-p0)
        offset=v0-slope*p0
        members=[(p,v) for p,v in labels if abs(v-(offset+slope*p))<=slope*.052]
        if len(members)<4 or members[-1][0]-members[0][0]<.56:
            continue
        if any(q<=p or w<=v for (p,v),(q,w) in zip(members,members[1:])):
            continue
        error=sum(abs(v-offset-slope*p)/slope for p,v in members)
        score=(len(members),-error)
        if best is None or score>best[0]:
            best=(score,members)
    if best is None:
        return fields
    members=best[1]
    unrelated=[(p,v) for p,v in labels if (p,v) not in members]
    if len(unrelated)>=2 and unrelated[-1][0]-unrelated[0][0]>.35:
        # Two plausible rows or widespread misreads need manual review.
        return fields
    step=min(w-v for (_,v),(_,w) in zip(members,members[1:]))
    # Use the observed number grid to infer a missing edge. Require several
    # independent labels to agree on the nearest grid position.
    slopes=[(w-v)/(q-p) for (p,v),(q,w) in combinations(members,2) if q-p>.25]
    slope=median(slopes)
    anchor=members[0][1]
    if any(abs((v-anchor)/step-round((v-anchor)/step))>.06 for _,v in members):
        return fields
    for key,target in (("minimum",0),("maximum",1)):
        estimates=[v+(target-p)*slope for p,v in members]
        guesses=[round((estimate-anchor)/step) for estimate in estimates]
        vote=max(set(guesses),key=guesses.count)
        value=anchor+vote*step
        if guesses.count(vote)>=math.ceil(len(guesses)*.75) and abs(median(estimates)-value)<=step*.32:
            fields[key]=round(value,9)
    return fields
