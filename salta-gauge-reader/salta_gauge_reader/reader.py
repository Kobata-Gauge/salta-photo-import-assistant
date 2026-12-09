from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import warnings

import cv2
import numpy as np
from PIL import Image, ImageOps


class ImageInputError(ValueError):
    """Missing, corrupt, unsupported or excessively large image."""


def field(value=None, reason="根拠が不足しています", status=None):
    return {"value": value, "status": status or ("要確認" if value is not None else "判定不能"), "reason": reason}


def load_image(path):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as source:
                if source.format not in ("JPEG", "PNG"):
                    raise ValueError("JPG / JPEG / PNG のみ対応しています")
                return ImageOps.exif_transpose(source).convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ImageInputError(f"画像を開けません: {exc}") from exc


def _ocr_raw(image):
    if os.name != "nt":
        return [], "Windows OCR は Windows のみ対応です"
    try:
        with tempfile.TemporaryDirectory(prefix="salta_ocr_") as folder:
            path = Path(folder) / "input.png"
            image.save(path)
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-File", str(Path(__file__).with_name("ocr.ps1")), "-ImagePath", str(path)],
                capture_output=True, timeout=45, creationflags=0x08000000,
            )
            if result.returncode:
                return [], "Windows OCR が利用できません（OSのOCR言語機能を確認してください）"
            words = json.loads(result.stdout.decode("utf-8-sig"))
            return words if isinstance(words, list) else [words], None
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return [], f"OCR を保留しました: {type(exc).__name__}"


def _ocr(image):
    words, error = _ocr_raw(image)
    if error:
        return words, error
    wide,_=_ocr_raw(image.resize((1200,600)))
    numeric=[]
    for w in wide:
        if re.fullmatch(r'\d+(?:\.\d+)?',w['text']):
            x,y,width,height=w['box']
            numeric.append({'text':w['text'],'box':[x/2,y,width/2,height]})
    numeric.sort(key=lambda w:w['box'][0])
    merged=[]
    for w in numeric:
        x,y,width,height=w['box']
        previous=next((v for v in merged if 0<=x-v['box'][0]-v['box'][2]<height*.4 and abs(y-v['box'][1])<height*.2),None)
        if previous:
            px,py,pw,ph=previous['box']; previous['text']+=w['text']
            previous['box']=[px,min(py,y),x+width-px,max(py+ph,y+height)-min(py,y)]
        else: merged.append(w)
    for w in merged:
        x,y,width,height=w['box']
        if len(w['text'])>=2 and '.' not in w['text']:
            left,top=max(0,int(x)-2),max(0,int(y)-2)
            crop=np.array(image.convert('L'))[top:min(600,int(y+height)+7),left:min(600,int(x+width)+3)]
            count,_,stats,centroids=cv2.connectedComponentsWithStats((crop<130).astype('uint8'))
            dots=[(cx+left,cy+top) for (bx,by,bw,bh,area),(cx,cy) in zip(stats[1:],centroids[1:]) if 2<=area<=max(20,height*.65) and bw<height*.22 and bh<height*.22 and y+height*.72<cy+top<y+height+6 and x+width*.15<cx+left<x+width*.85]
            if len(dots)==1:
                index=max(1,min(len(w['text'])-1,round((dots[0][0]-x)/width*len(w['text']))))
                w['raw_text']=w['text']; w['text']=w['text'][:index]+'.'+w['text'][index:]
                w['decimal_evidence']='画像内の小数点成分を検出'
        overlaps=[v for v in words if abs(x+width/2-v['box'][0]-v['box'][2]/2)<18 and abs(y+height/2-v['box'][1]-v['box'][3]/2)<18]
        if not overlaps:
            words.append(w)
    enlarged,_=_ocr_raw(image.resize((1200,1200)))
    for w in enlarged:
        box=[v/2 for v in w['box']]
        def overlaps(v):
            x,y,w,h=v['box']; a,b,c,d=box
            intersection=max(0,min(x+w,a+c)-max(x,a))*max(0,min(y+h,b+d)-max(y,b))
            return intersection>min(w*h,c*d)*.5
        if not any(overlaps(v) for v in words):
            words.append({'text':w['text'],'box':box})
    binary=image.convert('L').point(lambda value: 255 if value > 150 else 0).convert('RGB')
    extra,_ = _ocr_raw(binary)
    for word in extra:
        x,y,w,h=word['box']
        duplicates=[v for v in words if abs(x+w/2-v['box'][0]-v['box'][2]/2)<18 and abs(y+h/2-v['box'][1]-v['box'][3]/2)<18]
        if not duplicates or (re.fullmatch(r'(?:[mkMµμ]?Pa|bar|mbar|psi|MPa|kPa)',word['text']) and not any(v['text']==word['text'] for v in duplicates)):
            words.append(word)
    # Place disconnected text groups on a conventional text line, then map
    # OCR boxes back. No glyph inference or network model is involved.
    gray = cv2.cvtColor(np.array(image),cv2.COLOR_RGB2GRAY)
    mask = (gray < 140).astype('uint8')*255
    contours,_ = cv2.findContours(mask,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
    boxes=[]
    for c in contours:
        x,y,w,h=cv2.boundingRect(c)
        radius=np.linalg.norm(np.array([x+w/2,y+h/2])-300)/280
        if .25 < radius < .78 and 2 <= h <= 70 and 1 <= w <= 100:
            boxes.append([x,y,x+w,y+h])
    # Merge adjacent digits, decimals, negative signs, and unit letters.
    changed=True
    while changed:
        changed=False
        for i in range(len(boxes)):
            for j in range(i+1,len(boxes)):
                a,b=boxes[i],boxes[j]
                gap=max(a[0],b[0])-min(a[2],b[2])
                overlap=min(a[3],b[3])-max(a[1],b[1])
                if gap <= 12 and overlap >= -2 and max(a[2],b[2])-min(a[0],b[0]) < 110 and max(a[3],b[3])-min(a[1],b[1])<=70:
                    boxes[i]=[min(a[0],b[0]),min(a[1],b[1]),max(a[2],b[2]),max(a[3],b[3])]
                    boxes.pop(j); changed=True; break
            if changed: break
    boxes=[b for b in boxes if b[3]-b[1]>=10 and b[2]-b[0]>=4][:36]
    if boxes:
        sheet=Image.new('RGB',(1920,180*((len(boxes)+5)//6)),'white')
        maps=[]
        for i,(x,y,r,b) in enumerate(boxes):
            left,top=max(0,x-3),max(0,y-3)
            crop=image.crop((left,top,min(600,r+3),min(600,b+3)))
            ox,oy=(i%6)*320+15,(i//6)*180+15
            sheet.paste(crop.resize((crop.width*2,crop.height*2)),(ox,oy))
            maps.append((ox,oy,left,top,crop.width*2,crop.height*2))
        extra,error=_ocr_raw(sheet)
        for word in extra:
            x,y,w,h=word['box']
            match=next((m for m in maps if m[0]<=x+w/2<=m[0]+m[4] and m[1]<=y+h/2<=m[1]+m[5]),None)
            if match is None: continue
            ox,oy,left,top,_,_=match
            box=[left+(x-ox)/2,top+(y-oy)/2,w/2,h/2]
            cx,cy=box[0]+box[2]/2,box[1]+box[3]/2
            if any(abs(cx-(v['box'][0]+v['box'][2]/2)) < 18 and abs(cy-(v['box'][1]+v['box'][3]/2)) < 18 for v in words):
                continue
            words.append({'text':word['text'],'box':box})
    return words, None


def _point(angle, radius=1):
    a = math.radians(angle)
    return np.array([math.cos(a), -math.sin(a)]) * radius


def _angle(point):
    return math.degrees(math.atan2(-point[1], point[0])) % 360


def _ellipse(rgb):
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 50, 140)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]
    dark_contours, _ = cv2.findContours(binary, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    contours = list(contours) + list(dark_contours)
    options = []
    h, w = gray.shape
    for contour in contours:
        if len(contour) < 60:
            continue
        (x, y), (a, b), rotation = cv2.fitEllipse(contour)
        if min(a, b) < min(w, h) * .3 or max(a, b) > max(w, h) * 1.15 or min(a, b)/max(a, b) < .65:
            continue
        area = math.pi * a * b / 4
        if abs(cv2.contourArea(contour) / area - 1) > .15:
            continue
        theta=math.radians(rotation)
        basis=np.array([[math.cos(theta),-math.sin(theta)],[math.sin(theta),math.cos(theta)]])
        local=(contour.reshape(-1,2)-np.array([x,y]))@basis
        radial=np.linalg.norm(local/np.array([a/2,b/2]),axis=1)
        # Area alone admits a dial plus its pipe as a false ellipse. Require
        # the contour itself to stay close to the proposed boundary.
        if np.quantile(abs(radial-1),.9)>.045:
            continue
        options.append((area, (x, y), (a/2, b/2), rotation))
    return max(options, key=lambda e: e[0]) if options else None


def _ticks_band(image, lower=.69, upper=.95):
    """Radial dark runs, excluding center/needle and the bezel."""
    gray = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2GRAY)
    angles = np.arange(0, 360, .125)
    radii = np.linspace(lower, upper, max(60,round((upper-lower)*350)))
    a = np.deg2rad(angles)[:, None]
    xs = np.rint(300 + 280 * radii * np.cos(a)).astype(int)
    ys = np.rint(300 - 280 * radii * np.sin(a)).astype(int)
    samples=gray[ys,xs].astype(float)
    # A bezel is dark over many adjacent angles. A tick is darker than its
    # tangential neighbours: remove the bezel without treating it as a line.
    background=(np.roll(samples,16,axis=0)+np.roll(samples,-16,axis=0))/2
    dark=(samples < 180) & (background-samples > 22)
    dark=cv2.morphologyEx(dark.astype('uint8'),cv2.MORPH_CLOSE,np.ones((1,7),dtype='uint8')).astype(bool)
    runs=[]
    for row in dark:
        indices=np.flatnonzero(row)
        segments=np.split(indices,np.where(np.diff(indices)>1)[0]+1)
        segments=[s for s in segments if len(s) and radii[s[-1]]>lower+(upper-lower)*.4]
        runs.append(max(segments,key=len) if segments else np.array([],dtype=int))
    scores=np.array([len(run) for run in runs])
    indices = np.flatnonzero(scores >= 12)
    groups = np.split(indices, np.where(np.diff(indices) > 1)[0] + 1)
    groups = [g for g in groups if len(g)]
    if len(groups) > 1 and groups[0][0] == 0 and groups[-1][-1] == 2879:
        groups[0] = np.r_[groups[-1]-2880, groups[0]]
        groups.pop()
    ticks = []
    for g in groups:
        if len(g) > 40:
            continue
        i = int(g[np.argmax(scores[g % 2880])]) % 2880
        hit = runs[i]
        ticks.append({"angle": float(angles[i]), "inner": float(radii[hit[0]]), "outer": float(radii[hit[-1]]), "length": float(radii[hit[-1]]-radii[hit[0]])})
    if ticks:
        typical=float(np.median([t['length'] for t in ticks]))
        ticks=[t for t in ticks if t['length'] >= typical*.65 and t['inner'] < upper-.04]
    ticks=sorted(ticks, key=lambda t:t['angle'])
    if len(ticks)>=12:
        angles=np.array([t['angle'] for t in ticks])
        period=float(np.median(np.diff(angles)))
        tolerance=max(1.0,period*.2)
        # Text can contain short radial strokes but does not form a sustained
        # chain with the same pitch as the surrounding scale. Keep sizeable
        # chains, including both sides of a modest occlusion.
        unseen=set(range(len(ticks)))
        retained=set()
        while unseen:
            component={unseen.pop()}; pending=list(component)
            while pending:
                i=pending.pop()
                for j in list(unseen):
                    distance=abs((angles[j]-angles[i]+180)%360-180)
                    if abs(distance-period)<tolerance:
                        unseen.remove(j); component.add(j); pending.append(j)
            if len(component)>=max(5,len(ticks)*.2):
                retained.update(component)
        if retained:
            ticks=[t for i,t in enumerate(ticks) if i in retained]
    return ticks


def _ticks(image):
    """Search radial bands; rank by repeated pitch and the 270-degree arc."""
    candidates=[]
    for lower,upper in ((.48,.98),(.52,.76),(.60,.84),(.69,.95),(.77,.99)):
        ticks=_ticks_band(image,lower,upper)
        if len(ticks)<8:
            continue
        angles=np.array([t['angle'] for t in ticks])
        gaps=np.diff(np.r_[angles,angles[0]+360])
        largest=float(max(gaps))
        pitch=float(np.median(gaps))
        regular=float(np.mean(abs(gaps-pitch)<max(1,pitch*.2)))
        arc_quality=max(0,1-abs(largest-90)/45)
        score=len(ticks)*regular**2*arc_quality*(1+.15*(upper-lower))
        candidates.append((score,ticks))
    return max(candidates,key=lambda c:c[0])[1] if candidates else []


def _number(text):
    clean = text.replace("−", "-").replace("–", "-").strip()
    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", clean):
        return None
    return float(clean)


def _solve(words, ticks):
    numbers, units = [], []
    for word in words:
        x, y, w, h = word["box"]
        p = (np.array([x+w/2, y+h/2])-300)/280
        r = np.linalg.norm(p)
        n = _number(word["text"])
        # A run of zeros commonly means a leading digit was occluded or
        # omitted by OCR. Keep its raw overlay, but do not use it as zero.
        if n is not None and not re.fullmatch(r'0{2,}',word['text']) and .37 < r < .86:
            numbers.append((n, _angle(p), float(r)))
        if re.fullmatch(r"(?:[mkMµμ]?Pa|bar|mbar|psi|kgf/cm[²2]|°C|°F|%|MPa|kPa)", word["text"]):
            units.append(word["text"])
    unit = field(next(iter(set(units))), "OCRで単位表記を検出") if len(set(units)) == 1 else field(reason="単位が欠落、または複数の単位があります")
    candidates = []
    if any(re.search(r"[×xX]\s*10|10\^|[⁰¹²³⁴⁵⁶⁷⁸⁹]", w['text']) for w in words):
        return [], unit
    # Do not combine distinct radial scales.
    if len(numbers) < 3 or np.ptp([n[2] for n in numbers]) > .18:
        return [], unit
    for start in (225, 270):
        for direction, sign in (("clockwise", -1), ("counterclockwise", 1)):
            samples = [((round((angle-start)*sign, 6)) % 360, val) for val, angle, _ in numbers]
            samples = [(0.0 if p>352 else p,v) for p,v in samples]
            if any(p > 275 for p, _ in samples):
                continue
            samples.sort()
            pos, vals = np.array(samples).T
            if np.ptp(pos) < 100 or np.any(np.diff(vals) <= 0):
                continue
            slope, intercept = np.polyfit(pos, vals, 1)
            span = slope*270
            if slope <= 0 or max(abs(vals-(pos*slope+intercept))) > abs(span)*.025:
                continue
            positions = sorted(((t["angle"]-start)*sign) % 360 for t in ticks)
            positions = sorted(0.0 if p > 357 else p for p in positions)
            active = [p for p in positions if p <= 273]
            if len(active) < 8 or sum(278 < p < 352 for p in positions) > 2:
                continue
            if min(active) > 8 or max(active) < 262:
                continue
            deltas = np.diff(active)
            step = float(np.median(deltas))
            regular = np.mean(abs(deltas-step) < max(1, step*.18)) > .85
            endpoint = pos[0] < 8 and pos[-1] > 262
            lo = float(vals[0]) if pos[0] < 8 else float(intercept)
            hi = float(vals[-1]) if pos[-1] > 262 else float(intercept+span)
            reason = "数値の増加順と270°の目盛列が整合（OCR候補の確認が必要）"
            numeric_step = np.diff(vals)
            subdivisions = []
            for j in range(len(pos)-1):
                left = int(np.argmin(abs(np.array(active)-pos[j])))
                right = int(np.argmin(abs(np.array(active)-pos[j+1])))
                if right > left and abs(active[left]-pos[j]) < 5 and abs(active[right]-pos[j+1]) < 5:
                    subdivisions.append(float((vals[j+1]-vals[j])/(right-left)))
            minor = None
            if regular and len(subdivisions) >= 2 and np.ptp(subdivisions) < abs(span)*.002:
                minor = round(float(np.median(subdivisions)), 8)
                # Infer an unread endpoint using whole tick subdivisions,
                # rather than returning a noisy linear-fit intercept.
                if pos[0]>=8:
                    first_index=int(np.argmin(abs(np.array(active)-pos[0])))
                    lo=float(vals[0]-(first_index+round(active[0]/step))*minor)
                if pos[-1]<=262:
                    last_index=int(np.argmin(abs(np.array(active)-pos[-1])))
                    hi=float(vals[-1]+(len(active)-1-last_index+round((270-active[-1])/step))*minor)
            # Major spacing requires repeated long ticks as well as numeric labels.
            lengths = np.array([t["length"] for t in ticks])
            longs = [t for t in ticks if t["length"] > np.median(lengths)*1.6]
            long_pos = sorted(((t["angle"]-start)*sign) % 360 for t in longs if ((t["angle"]-start)*sign) % 360 <= 273)
            major = None
            base=float(np.min(numeric_step))
            multiples=numeric_step/base
            if len(long_pos) >= 3 and np.max(abs(multiples-np.round(multiples))) < .05:
                major_angle = float(np.median(np.diff(long_pos)))
                if abs(major_angle*slope-base) < abs(span)*.04:
                    major = round(base, 8)
            candidates.append({
                "display_start": field(start, reason), "direction": field(direction, reason),
                "minimum": field(round(lo, 8), reason if pos[0]<8 else "端点数字が不足。目盛分割数から推定" if minor is not None else "端点数字の不足を等間隔の直線近似から推定"),
                "maximum": field(round(hi, 8), reason if pos[-1]>262 else "端点数字が不足。目盛分割数から推定" if minor is not None else "端点数字の不足を等間隔の直線近似から推定"),
                "major_interval": field(major, "複数の長い目盛と数値差を照合" if major is not None else "主目盛の繰り返しを確定できません"),
                "minor_interval": field(minor, "複数の数値区間で目盛の分割数を照合" if minor is not None else "反射・遮蔽・非等間隔の可能性"),
                "unit": unit, "angle_span": field(270, "270°テンプレート仮定。実測確定値ではありません"),
            })
    return candidates, unit


def analyze_image(image_path):
    """Analyze a JPEG/PNG locally; returns JSON-serializable proposals, never writes Viewer data."""
    return analyze_rgb(load_image(image_path))


def analyze_rgb(image):
    """Analyze an already oriented RGB image without modifying the caller's image."""
    begin = time.perf_counter()
    image = image.copy()
    result = {"version": "0.0.3", "image_size": list(image.size), "coordinate_system": "EXIF適用後の画像・左上原点px", "observations": [],
              "status": "判定不能", "fields": {k: field() for k in ("unit", "minimum", "maximum", "major_interval", "minor_interval", "display_start", "direction")},
              "candidates": [], "overlay": {"center": None, "ticks": [], "texts": []}, "warnings": [], "assumptions": ["単針・等間隔・角度幅270°", "楕円のアフィン補正（厳密な台形補正ではない）"]}
    result["fields"]["angle_span"] = field(270, "テンプレート仮定")
    image.thumbnail((1600, 1600))
    scales = np.array(result["image_size"])/np.array(image.size)
    ellipse = _ellipse(np.array(image))
    if ellipse is None:
        result["warnings"].append("対応する盤面外周を検出できません")
        result["elapsed_seconds"] = round(time.perf_counter()-begin, 3)
        return result
    _, center, axes, angle = ellipse
    a = math.radians(angle)
    rotation = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    # Symmetric affine correction preserves the camera's approximate up direction.
    transform = rotation @ np.diag(280/np.array(axes)) @ rotation.T
    affine = np.c_[transform, np.array([300, 300])-transform@center]
    normalized = Image.fromarray(cv2.warpAffine(np.array(image), affine, (600, 600), borderValue=(255,255,255)))
    inverse = cv2.invertAffineTransform(affine)
    def original(p, turn=0):
        p = np.array(p, dtype=float)
        # PIL's counterclockwise transpose, around pixel center 299.5.
        for _ in range(turn):
            p = np.array([599-p[1], p[0]])
        return ((inverse[:,:2]@p+inverse[:,2])*scales).round(2).tolist()
    result["overlay"]["center"] = (np.array(center)*scales).round(2).tolist()
    seen_errors = set()
    interpretations = []
    for turn in range(4):
        upright = normalized.rotate(90*turn)
        words, error = _ocr(upright)
        if error:
            seen_errors.add(error)
            break
        ticks = _ticks(upright)
        result['observations'].extend({'text':w['text'],'raw_text':w.get('raw_text',w['text']),'value':_number(w['text']),'rotation_ccw':turn*90,'reason':w.get('decimal_evidence','OCR候補・目盛値とは未確定')} for w in words if _number(w['text']) is not None)
        proposals, unit = _solve(words, ticks)
        texts = [{"text": w["text"], "polygon": [original(p, turn) for p in ((w["box"][0],w["box"][1]), (w["box"][0]+w["box"][2],w["box"][1]), (w["box"][0]+w["box"][2],w["box"][1]+w["box"][3]), (w["box"][0],w["box"][1]+w["box"][3]))]} for w in words]
        if turn == 0:
            result["overlay"]["texts"] = texts
            result["fields"]["unit"] = unit
        for proposal in proposals:
            if any(re.fullmatch(r'0{2,}',w['text']) for w in words):
                seen_errors.add("OCRの連続ゼロ表記は先頭桁欠落の可能性があるため数値照合から除外しました。残りの数値と目盛を照合しています")
            start = proposal["display_start"]["value"]
            end = start + (-270 if proposal["direction"]["value"] == "clockwise" else 270)
            proposal["image_rotation_ccw"] = turn*90
            proposal["overlay"] = {"center": result["overlay"]["center"], "start": original(300+280*.91*_point(start), turn), "end": original(300+280*.91*_point(end), turn), "texts": texts,
                "ticks": [{"line": [original(300+280*t["inner"]*_point(t["angle"]), turn), original(300+280*t["outer"]*_point(t["angle"]), turn)]} for t in ticks]}
            interpretations.append(proposal)
    result["warnings"].extend(sorted(seen_errors))
    result["candidates"] = interpretations
    if interpretations:
        result["status"] = "要確認"
        for key in result["fields"]:
            values = [p[key]["value"] for p in interpretations]
            result["fields"][key] = interpretations[0][key] if all(v == values[0] for v in values) else field(reason="複数の整合候補があり一意に決まりません")
        if len(interpretations) == 1:
            result["overlay"] = interpretations[0]["overlay"]
        else:
            result["warnings"].append("正立方向または始点の解釈が複数あります。候補別の重ね表示を確認してください")
    else:
        ticks = _ticks(normalized)
        result["overlay"]["ticks"] = [{"line": [original(300+280*t["inner"]*_point(t["angle"])), original(300+280*t["outer"]*_point(t["angle"]))]} for t in ticks]
        result["warnings"].append("正立方向・数値列・端点・270°目盛列の整合を確定できません。針位置からは推定しません")
    if result['status']=='判定不能' and result['fields']['unit']['value'] is not None:
        result['status']='要確認'
    result["warnings"].append("v0.0.3: 実写真の検証範囲は2種類です。候補を写真と照合してください")
    result["elapsed_seconds"] = round(time.perf_counter()-begin, 3)
    return result
