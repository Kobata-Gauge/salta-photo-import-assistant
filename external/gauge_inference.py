"""Single-gauge CPU inference for the two exported YOLO11 networks."""
import cv2
import numpy as np
import onnxruntime as ort

POINTS = ("center", "max", "min", "tip")


def predict(session, image, threshold):
    height, width = image.shape[:2]
    gain = 640 / max(height, width)
    w, h = (max(1, round(n * gain)) for n in (width, height))
    # Match rectangular YOLO padding, including odd pixel rounding.
    dx, dy = -w % 32, -h % 32
    x, y = dx // 2, dy // 2
    resized = cv2.resize(image, (w, h))
    padded = cv2.copyMakeBorder(resized, y, dy-y, x, dx-x, cv2.BORDER_CONSTANT,
                                value=(114, 114, 114))
    tensor = cv2.dnn.blobFromImage(padded, swapRB=True)
    tensor /= 255.0
    rows = session.run(None, {"images": tensor})[0][0].T
    # A single class, and only the top detection is consumed. NMS keeps it.
    row = rows[rows[:, 4].argmax()]
    if not np.isfinite(row).all() or row[4] <= threshold:
        return None
    if len(row) == 5:
        center, half = row[:2], row[2:4] / 2
        points = np.stack((center-half, center+half))
    else:
        points = row[5:].reshape(len(POINTS), 3)[:, :2].copy()
    points -= (x, y)
    points /= np.array((w/width, h/height), dtype=np.float32)
    return np.clip(points, (0, 0), (width, height))


class GaugeDetector:
    def __init__(self, directory):
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.detect, self.pose = (
            ort.InferenceSession(str(directory / f"{task}.onnx"), options,
                                 providers=["CPUExecutionProvider"])
            for task in ("detect", "pose")
        )

    def process_image(self, frame):
        box = predict(self.detect, frame, .5)
        if box is None:
            return None
        left, top, right, bottom = box.astype(int).ravel().tolist()
        crop = frame[top:bottom, left:right]
        if not crop.size:
            return None
        points = predict(self.pose, crop, .25)
        if points is None:
            return None
        return {"box": (left, top, right, bottom), "crop": crop,
                "keypoints_raw": dict(zip(POINTS, points.tolist(), strict=True))}
