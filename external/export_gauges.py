"""Export the two single-class YOLO11 networks for CPU inference."""
import sys
from pathlib import Path

import torch
from ultralytics import YOLO


def export(target):
    torch.set_num_threads(4)
    for task in ("detect", "pose"):
        src = Path(__file__).parent / "gauge-colab-full" / task / "weights" / "best.pt"
        model = YOLO(str(src)).model.float().eval().fuse()
        head = model.model[-1]
        if head.nc != 1 or (task == "pose" and list(head.kpt_shape) != [4, 3]):
            raise ValueError(f"Unexpected model layout for {task}: {getattr(head,'kpt_shape',None)}")
        head.export, head.dynamic, head.format = True, True, "onnx"
        target.mkdir(parents=True, exist_ok=True)
        torch.onnx.export(
            model, torch.zeros(1, 3, 640, 640), str(target / f"{task}.onnx"),
            input_names=["images"], output_names=["predictions"],
            dynamic_axes={"images": {2: "height", 3: "width"}, "predictions": {2: "anchors"}},
            opset_version=17, dynamo=False,
        )


if __name__ == "__main__":
    export(Path(sys.argv[1]))
