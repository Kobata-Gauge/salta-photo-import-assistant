"""Read the exposed needle segment on a dial with an obscured hub."""
import math
import re

import cv2
import numpy as np


def exposed_needle(rgb, points, ocr):
    if "center" not in points or "min" not in points:
        return None
    center=np.asarray(points["center"],dtype=float)
    labels=[]
    for item in ocr:
        token=item["text"].strip().replace("−","-")
        if item["confidence"]<.55 or not item["polygon"] or not re.fullmatch(r"-?\d+(?:\.\d+)?",token):
            continue
        polygon=np.asarray(item["polygon"],dtype=float)
        height=float(np.ptp(polygon[:,1]))
        labels.append((float(token),polygon.mean(axis=0),height))
    if len(labels)<4:
        return None
    # Serial numbers and accuracy labels can occupy the same radius as the
    # scale. They usually use smaller lettering, so compare glyph height.
    typical_height=float(np.median([height for _,_,height in labels]))
    labels=[(value,p) for value,p,height in labels if height>=typical_height*.55]
    if len(labels)<4:
        return None
    radii=np.array([np.linalg.norm(p-center) for _,p in labels])
    typical=float(np.median(radii))
    labels=[(v,p) for (v,p),r in zip(labels,radii) if .73*typical<=r<=1.20*typical]
    if len(labels)<4:
        return None
    # Fit the circle through the printed scale numbers, with a prior on the
    # modeled center so sparse or noncircular layouts cannot move it far.
    xy=np.array([p-center for _,p in labels])
    matrix=2*(xy-xy.mean(axis=0))
    rhs=np.sum(xy**2,axis=1)
    rhs-=rhs.mean()
    weight=typical*.8
    offset=np.linalg.lstsq(np.vstack((matrix,np.eye(2)*weight)),
                           np.r_[rhs,0,0],rcond=None)[0]
    fitted_radii=np.linalg.norm(xy-offset,axis=1)
    if np.linalg.norm(offset)>typical*.20 or np.std(fitted_radii)>.08*np.median(fitted_radii):
        return None
    center+=offset
    radius=float(np.median([np.linalg.norm(p-center) for _,p in labels]))/.80
    if radius<40:
        return None
    def angle(point):
        x,y=point-center
        return math.degrees(math.atan2(y,x))%360
    origin=angle(np.asarray(points["min"]))
    best=None
    for sign in (1,-1):
        observed=sorted((((angle(p)-origin)*sign)%360,v) for v,p in labels)
        # The observed needle must be between two consistent OCR labels.
        for i,(a,v) in enumerate(observed):
            for b,w in observed[i+1:]:
                if b-a<90 or w<=v:
                    continue
                slope=(w-v)/(b-a)
                intercept=v-slope*a
                members=[(p,s) for p,s in observed if abs(s-(intercept+slope*p))<=slope*9]
                if len(members)<4 or any(s2<=s1 for (_,s1),(_,s2) in zip(members,members[1:])):
                    continue
                residual=sum(abs(s-intercept-slope*p)/slope for p,s in members)
                score=(len(members),-residual)
                if best is None or score>best[0]:
                    best=score,sign,members,slope
    if best is None:
        return None
    _,sign,members,slope=best
    step=min(w-v for (_,v),(_,w) in zip(members,members[1:]))
    first,last=members[0],members[-1]
    output={"value":None,"center":center.tolist(),
            "direction":"clockwise" if sign==1 else "counterclockwise"}
    if "max" in points:
        intervals=(last[1]-first[1])/step
        if abs(intervals-round(intervals))<.04:
            fitted_slope=(last[1]-first[1])/(last[0]-first[0])
            low=first[1]+round(-fitted_slope*first[0]/step)*step
            high=last[1]+round(fitted_slope*(270-last[0])/step)*step
            start_pos=first[0]+(low-first[1])/fitted_slope
            end_pos=first[0]+(high-first[1])/fitted_slope
            start_angle=(origin+sign*start_pos)%360
            nominal=min((225,270),key=lambda d:abs((start_angle+d+180)%360-180))
            observed_end=((angle(np.asarray(points["max"]))-origin)*sign)%360
            end_error=abs((end_pos-observed_end+180)%360-180)
            if (low<=first[1] and high>=last[1] and abs(start_pos)<=25 and end_error<=25
                    and abs((start_angle+nominal+180)%360-180)<=15
                    and 252<=end_pos-start_pos<=288):
                output["scale"]={"minimum":round(low,9),"maximum":round(high,9),
                                 "display_start":nominal,"direction":output["direction"]}
    direction=np.deg2rad(np.arange(0,360,.25))
    radial=np.linspace(.58,.92,86)*radius
    vectors=np.stack((np.cos(direction),np.sin(direction)),axis=1)
    grid=center+vectors[:,None,:]*radial[None,:,None]
    gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    samples=cv2.remap(gray,grid[:,:,0].astype("float32"),grid[:,:,1].astype("float32"),
                      cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE).astype(float)
    contrast=np.minimum(np.roll(samples,13,axis=0),np.roll(samples,-13,axis=0))-samples
    projected_angles=((np.rad2deg(direction)-origin)*sign)%360
    allowed=(projected_angles>=first[0]) & (projected_angles<=last[0])
    for inner,outer in ((.59,.87),(.69,.89),(.73,.91)):
        band=contrast[:,(radial>=inner*radius)&(radial<=outer*radius)]
        split=band.shape[1]//2
        coverage=np.minimum((band[:,:split]>14).mean(axis=1),(band[:,split:]>14).mean(axis=1))
        strength=np.where(allowed,np.clip(band,0,80).mean(axis=1)*coverage,0)
        peak=int(np.argmax(strength))
        others=np.abs((np.arange(len(direction))-peak+720)%1440-720)>36
        if coverage[peak]<.46 or strength[peak]<10 or strength[peak]<1.28*strength[others].max():
            continue
        projected=projected_angles[peak]
        a,v,b,w=next((a,v,b,w) for (a,v),(b,w) in zip(members,members[1:]) if a<=projected<=b)
        output.update(value=float(v+(w-v)*(projected-a)/(b-a)),
                      tip=(center+vectors[peak]*radius*outer).tolist(),
                      reason="露出した針の線と前後の読み取れた目盛から推定")
        break
    return output
