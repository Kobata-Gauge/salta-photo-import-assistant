"""Prepare YOLO detection and pose data from the supplied Roboflow export."""
import argparse
from collections import defaultdict
import io
import os
from pathlib import Path
import random
from zipfile import ZipFile

from PIL import Image
import yaml

ROOT = Path(__file__).resolve().parent / "gauge-models"


def prepare(archive, limit):
    counts = {}
    with ZipFile(archive) as source:
        for split in ("train", "valid", "test"):
            images = sorted(n for n in source.namelist() if n.startswith(f"{split}/images/") and n.lower().endswith((".jpg", ".jpeg", ".png")))
            random.Random(42).shuffle(images)
            if limit:
                images = images[:limit if split == "train" else max(32, limit // 4)]
            counts[split] = [0, 0]
            for name in images:
                stem = Path(name).stem
                labels = defaultdict(list)
                for line in source.read(f"{split}/labels/{stem}.txt").decode().splitlines():
                    cls, *box = line.split()
                    labels[int(cls)].append(tuple(map(float, box)))
                if not labels[1]:
                    continue
                data = source.read(name)
                for task in ("detect", "pose"):
                    for kind in ("images", "labels"):
                        (ROOT/task/kind/split).mkdir(parents=True, exist_ok=True)
                (ROOT/"detect"/"images"/split/Path(name).name).write_bytes(data)
                (ROOT/"detect"/"labels"/split/f"{stem}.txt").write_text("\n".join("0 " + " ".join(map(str,b)) for b in labels[1]))
                counts[split][0] += 1
                if any(len(labels[k]) != 1 for k in (1,0,2,3,4)):
                    continue
                x,y,w,h = labels[1][0]
                with Image.open(io.BytesIO(data)) as image:
                    iw,ih = image.size
                    l,t = max(0,int((x-w/2)*iw)),max(0,int((y-h/2)*ih))
                    r,b = min(iw,round((x+w/2)*iw)),min(ih,round((y+h/2)*ih))
                    if r <= l or b <= t:
                        continue
                    points = [((labels[k][0][0]*iw-l)/(r-l),(labels[k][0][1]*ih-t)/(b-t)) for k in (0,2,3,4)]
                    if not all(0 <= v <= 1 for pair in points for v in pair):
                        continue
                    image.convert("RGB").crop((l,t,r,b)).save(ROOT/"pose"/"images"/split/f"{stem}.jpg")
                (ROOT/"pose"/"labels"/split/f"{stem}.txt").write_text("0 0.5 0.5 1 1 " + " ".join(f"{a:.7f} {b:.7f} 2" for a,b in points))
                counts[split][1] += 1
        for name in ("README.dataset.txt","README.roboflow.txt"):
            (ROOT/name).write_bytes(source.read(name))
    for task in ("detect","pose"):
        config = dict(path=str(ROOT/task), train="images/train", val="images/valid", test="images/test", names={0:"gauge"})
        if task == "pose":
            config.update(kpt_shape=[4,3], flip_idx=[])
        (ROOT/task/"data.yaml").write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    print("Prepared detect/pose by split:",counts,flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("archive",type=Path)
    parser.add_argument("--limit",type=int,default=0)
    parser.add_argument("--epochs",type=int,default=20)
    parser.add_argument("--imgsz",type=int,default=320)
    parser.add_argument("--device",default="cpu",help="cpu or CUDA device index, e.g. 0")
    parser.add_argument("--batch",type=int,default=8)
    parser.add_argument("--workers",type=int,default=0)
    parser.add_argument("--task",choices=("detect","pose","both"),default="both")
    options = parser.parse_args()
    ROOT.mkdir(exist_ok=True)
    os.environ["YOLO_CONFIG_DIR"] = str(ROOT/"config")
    os.environ["OMP_NUM_THREADS"] = "4"
    archive = options.archive.resolve()
    os.chdir(ROOT)
    prepare(archive,options.limit)
    from ultralytics import YOLO
    import torch
    torch.set_num_threads(4)
    for task in ("detect","pose") if options.task=="both" else (options.task,):
        model = YOLO("yolo11n.pt" if task=="detect" else "yolo11n-pose.pt")
        model.train(data=str(ROOT/task/"data.yaml"), epochs=options.epochs, imgsz=options.imgsz,
                    batch=options.batch,device=options.device,workers=options.workers,
                    project=str(ROOT/"runs"),name=task,exist_ok=True,
                    plots=False,fliplr=0,close_mosaic=0,mosaic=0)


if __name__=="__main__":
    main()
