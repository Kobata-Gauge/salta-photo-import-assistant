"""Standalone photo-to-Viewer calibration assistant."""
import argparse
from contextlib import redirect_stdout
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
WEIGHTS = ROOT / "gauge-colab-full"


def finite(value, label):
    try:
        value = float(value)
    except (ValueError, TypeError):
        raise ValueError(f"{label}に数値を入力してください") from None
    if not math.isfinite(value):
        raise ValueError(f"{label}は有限の数値にしてください")
    return value


def viewer_payload(low, high, unit, start, direction, actual=None, sensor_angle=None):
    low, high = finite(low,"最小値"), finite(high,"最大値")
    if high <= low:
        raise ValueError("最大値は最小値より大きくしてください")
    unit = unit.strip()
    if not unit:
        raise ValueError("単位を入力してください")
    if str(start) not in {"225","270"}:
        raise ValueError("目盛の両端を判定できません。写真で中心・両端を指定してください。")
    if direction != "clockwise":
        raise ValueError("目盛の増加方向を確認してください。現在のViewerには時計回りの設定を保存できます。")
    dial = {"low":low,"high":high,"unit":unit,"start":int(start),"span":270}
    calibration = None
    if actual not in (None,""):
        actual = finite(actual,"確認した針の指示値")
        if not low <= actual <= high:
            raise ValueError("確認した指示値がレンジ外です")
        if sensor_angle not in (None,""):
            sensor_angle = finite(sensor_angle,"センサー角度")
            if not 0 <= sensor_angle <= 360:
                raise ValueError("センサー角度は0〜360°で入力してください")
            origin = (sensor_angle-(actual-low)/(high-low)*270)%360
            calibration = {"actual":actual,"sensor_angle":sensor_angle,"origin":origin}
    elif sensor_angle not in (None,""):
        raise ValueError("センサー角度と同時に確認した針の指示値を入力してください")
    return {"schema":"salta.viewer.dial-candidate.v1","dial":dial,
            "confirmed_reading":actual if actual != "" else None,"calibration_preview":calibration}


def analyze(analyzer, path):
    from salta_gauge_reader.reader import load_image
    image = load_image(path)
    result = analyzer.analyze(path)
    return image, result


def source_fields(result):
    fields = result.get("viewer_fields", {})
    return {key:item.get("value") for key,item in fields.items()}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("image",type=Path,nargs="?")
    parser.add_argument("--window", action="store_true")
    args=parser.parse_args()
    sys.path.insert(0,str(ROOT.parent/"salta-gauge-reader"))
    if args.image and not args.window:
        from gauge_viewer_bridge import GaugeAnalyzer
        with redirect_stdout(sys.stderr):
            _,result=analyze(GaugeAnalyzer(WEIGHTS),args.image)
        print(json.dumps(result,ensure_ascii=True,allow_nan=False))
    else:
        import tkinter as tk
        from photo_import_ui import Workbench, enable_dpi
        enable_dpi()
        root=tk.Tk()
        workbench = Workbench(root)
        if args.image:
            root.after_idle(lambda: workbench.load(args.image))
        root.mainloop()


if __name__=="__main__":
    main()
