"""Local Viewer boundary. Run in the upstream repository's Python environment."""
import argparse
from contextlib import redirect_stdout
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "gauge-models"


def scale_evidence(result):
    fields = {key: item.get("value") for key, item in result["viewer_fields"].items()}
    for key, value in ((result.get("exposed_needle") or {}).get("scale") or {}).items():
        if fields.get(key) is None:
            fields[key] = value
    return sum(fields.get(key) is not None
               for key in ("minimum", "maximum", "unit", "display_start", "direction"))


def rotation_candidates(result):
    points = result["keypoints"]
    # The center of the unused arc is approximately below the pivot on a
    # 225°-start dial. Prefer the nearest right-angle correction first.
    estimated = None
    if all(key in points for key in ("center", "min", "max")):
        cx, cy = points["center"]
        start, end = (math.degrees(math.atan2(y-cy, x-cx)) for x,y in (points["min"], points["max"]))
        gap = (end-start+180) % 360 - 180
        if 65 <= abs(gap) <= 115:
            estimated = round((start+gap/2-90+180) % 360-180)
    angles = [90, -90, 180]
    if estimated is not None:
        angles.sort(key=lambda angle: abs((angle-estimated+180) % 360-180))
        if min(abs((angle-estimated+180) % 360-180) for angle in [0, *angles]) > 12:
            angles.insert(0, estimated)
    return angles


def restore_coordinates(result, transform, size):
    def point(pair):
        x,y = pair
        return [float(a*x+b*y+c) for a,b,c in transform]

    result["image_size"] = list(size)
    if result["box"]:
        left,top,right,bottom = result["box"]
        corners = [point(pair) for pair in ((left,top),(right,top),(left,bottom),(right,bottom))]
        xs,ys = zip(*corners)
        result["box"] = [max(0, math.floor(min(xs))), max(0, math.floor(min(ys))),
                         min(size[0], math.ceil(max(xs))), min(size[1], math.ceil(max(ys)))]
    result["keypoints"] = {name:point(pair) for name,pair in result["keypoints"].items()}
    for item in result["ocr"]:
        item["polygon"] = [point(pair) for pair in item["polygon"]]
    needle = result.get("exposed_needle") or {}
    for name in ("center", "tip"):
        if name in needle:
            needle[name] = point(needle[name])


def sticker_address(items):
    candidates = set()
    for item in items:
        if float(item["score"]) < .65:
            continue
        text = re.sub(r"^(?:BD\s*[:#-]?\s*)", "", item["transcription"].strip().upper())
        if re.fullmatch(r"[0-9A-F]{4}", text):
            candidates.add(text)
    return next(iter(candidates)) if len(candidates) == 1 else None


class GaugeAnalyzer:
    def __init__(self, model_dir=None):
        app_data = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".cache"))
        os.environ.setdefault("YOLO_CONFIG_DIR", str(app_data / "SaltaPhotoImport" / "YOLO"))
        sys.path.insert(0, str(ROOT.parent / "salta-gauge-reader"))
        sys.path.insert(0, str(ROOT / "analog-gauge-reader"))
        from gauge_reader import GaugeReader
        from min_max_unit import GaugeDetector
        from openocr import OpenOCR
        import torch

        torch.set_num_threads(4)
        weights_root = Path(model_dir).resolve() if model_dir is not None else MODELS / "runs"
        detect, pose = (weights_root / task for task in ("detect", "pose"))
        local_ocr = ROOT / "ocr-models"
        if not local_ocr.is_dir():
            local_ocr = Path.home() / ".cache" / "openocr"
        det_ocr = local_ocr / "openocr_det_model.onnx"
        rec_ocr = local_ocr / "openocr_rec_model.onnx"
        for path in (detect/"weights/best.pt", pose/"weights/best.pt", det_ocr, rec_ocr):
            if not path.is_file():
                raise FileNotFoundError(path)
        self.detector = GaugeDetector(str(detect), str(pose))
        self.ocr = OpenOCR(backend="onnx", use_gpu="false",
                           onnx_det_model_path=str(det_ocr), onnx_rec_model_path=str(rec_ocr))
        self.reader = GaugeReader.__new__(GaugeReader)

    def analyze(self, image_path, confirmed_scale=None):
        import cv2
        import numpy as np
        from PIL import Image, ImageOps

        if confirmed_scale is not None:
            low, high, _ = confirmed_scale
            if not math.isfinite(low) or not math.isfinite(high) or high <= low:
                raise ValueError("Invalid scale")
        with Image.open(image_path) as source:
            rgb = np.asarray(ImageOps.exif_transpose(source).convert("RGB"))
        original = self.analyze_oriented(rgb, confirmed_scale)
        best = original
        best_score = (scale_evidence(original), bool(original["box"]))
        addresses = {original.get("bd_suffix")} - {None}
        height,width = rgb.shape[:2]
        for angle in rotation_candidates(original) if best_score[0] < 5 else ():
            center = ((width-1)/2, (height-1)/2)
            matrix = cv2.getRotationMatrix2D(center, angle, 1)
            cosine, sine = abs(matrix[0,0]), abs(matrix[0,1])
            rotated_width = math.ceil(round(width*cosine+height*sine, 8))
            rotated_height = math.ceil(round(height*cosine+width*sine, 8))
            matrix[:,2] += np.array([(rotated_width-width)/2, (rotated_height-height)/2])
            rotated = cv2.warpAffine(rgb, matrix, (rotated_width,rotated_height), borderMode=cv2.BORDER_REPLICATE)
            result = self.analyze_oriented(rotated, confirmed_scale)
            if result.get("bd_suffix"):
                addresses.add(result["bd_suffix"])
            score = (scale_evidence(result), bool(result["box"]))
            if score > best_score:
                restore_coordinates(result, cv2.invertAffineTransform(matrix), (width,height))
                best, best_score = result, score
                best["rotation_correction"] = angle
            if best_score[0] == 5:
                break
        if not best.get("bd_suffix") and len(addresses) == 1:
            best["bd_suffix"] = next(iter(addresses))
        return best

    def analyze_oriented(self, rgb, confirmed_scale):
        import cv2
        from PIL import Image
        from gauge_scale_reader import _normalise_openocr_output
        from gauge_ocr_geometry import scale_candidate, unit_candidate
        from salta_gauge_reader.reader import analyze_rgb

        frame = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        result = {"status":"判定不能", "image_size":list(frame.shape[1::-1]), "box":None,
                  "keypoints":{}, "ocr":[], "scale":None, "reading":None,
                  "viewer_fields":{}, "needle_fraction":None}
        detection = self.detector.process_image(frame, visualize=False)
        if detection is None:
            return result
        left, top, right, bottom = map(int, detection["box"])
        result["box"] = [left,top,right,bottom]
        points = detection["keypoints_raw"]
        result["keypoints"] = {name:[x+left,y+top] for name,(x,y) in points.items()}
        with tempfile.TemporaryDirectory(prefix="salta_gauge_") as folder:
            path = Path(folder)/"dial.jpg"
            path.write_bytes(cv2.imencode(".jpg",detection["crop"])[1].tobytes())
            raw, _ = self.ocr(str(path), save_dir=folder)
            cx, cy = result["keypoints"].get("center", ((left+right)/2, (top+bottom)/2))
            # Restrict sticker OCR to the cover around the detected needle axis.
            radius = min(right-left, bottom-top) * .16
            sticker = frame[max(top, int(cy-radius)):min(bottom, int(cy+radius)),
                            max(left, int(cx-radius)):min(right, int(cx+radius))]
            result["bd_suffix"] = None
            if sticker.size:
                sticker = cv2.resize(sticker, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
                path = Path(folder)/"sticker.png"
                path.write_bytes(cv2.imencode(".png", sticker)[1].tobytes())
                sticker_raw, _ = self.ocr(str(path), save_dir=folder)
                result["bd_suffix"] = sticker_address(_normalise_openocr_output(sticker_raw)) if sticker_raw else None
        for item in _normalise_openocr_output(raw) if raw else []:
            text = item["transcription"]
            result["ocr"].append({"text":text, "confidence":float(item["score"]),
                "polygon":[[float(x)+left,float(y)+top] for x,y in item["points"]]})
        unit = unit_candidate(result["ocr"])
        result["scale"] = {"minimum":None, "maximum":None, "unit":unit}
        result["status"] = "要確認"
        # Expose the published range heuristic separately for comparison.
        # Its extrema may be OCR artifacts or unrelated printed numbers.
        numeric = []
        for item in result["ocr"]:
            text = item["text"].strip().replace("O","0").replace("o","0")
            if item["confidence"] >= .5 and re.fullmatch(r"-?\d+(\.\d+)?",text):
                numeric.append(float(text))
        result["ocr_range_hint"] = [min(numeric),max(numeric)] if len(numeric)>=2 else None
        proposal = analyze_rgb(Image.fromarray(rgb))
        result["viewer_fields"] = proposal["fields"]
        result["viewer_warnings"] = proposal["warnings"]
        inferred = scale_candidate(result["ocr"],result["keypoints"])
        for key,value in inferred.items():
            if result["viewer_fields"].get(key,{}).get("value") is None:
                result["viewer_fields"][key] = {"value":value,"status":"要確認",
                    "reason":"OCR数字と検出した目盛の位置を照合" if key in ("minimum","maximum")
                    else "検出した目盛端点から推定"}
        if unit is not None:
            result["viewer_fields"]["unit"] = {"value":unit,"status":"要確認","reason":"OCR単位の全文一致"}
        from mounted_needle import exposed_needle
        result["exposed_needle"] = exposed_needle(rgb,result["keypoints"],result["ocr"])
        valid_points = set(points)=={"center","min","max","tip"} and all(
            0<x<right-left and 0<y<bottom-top for x,y in points.values()
        )
        if valid_points:
            cx,cy=points["center"]
            angles={key:math.atan2(y-cy,x-cx) for key,(x,y) in points.items()}
            sweep=(angles["max"]-angles["min"])%math.tau
            travel=(angles["tip"]-angles["min"])%math.tau
            # A needle very close to the minimum can fall just outside the
            # model's estimated arc. Do not turn that into a full-scale value.
            if travel>math.tau-math.radians(10):
                travel=0
            if math.radians(180)<=sweep<=math.radians(310) and travel<=sweep+math.radians(10):
                result["needle_fraction"] = min(1.0,travel/sweep)
        if confirmed_scale is not None and result["needle_fraction"] is not None:
            low, high, unit = confirmed_scale
            result["scale"] = {"minimum":low, "maximum":high, "unit":unit}
            # The upstream angle calculation needs pixel coordinates, not
            # separate x/y normalization of a non-square crop.
            vectors = {name:(x,y,1.0) for name,(x,y) in points.items()}
            if 0 < result["needle_fraction"] < 1:
                result["reading"] = float(self.reader.calculate_gauge_reading(vectors,low,high))
            else:
                result["reading"] = low+(high-low)*result["needle_fraction"]
        return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("images",nargs="+", type=Path)
    parser.add_argument("--scale",nargs=3,metavar=("MIN","MAX","UNIT"))
    parser.add_argument("--model-dir",type=Path)
    args=parser.parse_args()
    scale=(float(args.scale[0]),float(args.scale[1]),args.scale[2]) if args.scale else None
    with redirect_stdout(sys.stderr):
        reader=GaugeAnalyzer(args.model_dir)
        results=[reader.analyze(path,scale) for path in args.images]
    print(json.dumps(results,ensure_ascii=True,allow_nan=False))


if __name__=="__main__":
    main()
