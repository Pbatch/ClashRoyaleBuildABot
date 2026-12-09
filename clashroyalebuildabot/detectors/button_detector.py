"""Detect Clash Royale UI buttons on non-battle screens with YOLO26n.

Returns each button's class name, normalised [0, 1] centre (x, y), size
(width, height) and confidence, so both the screen detector and external
API/MCP clients can locate and tap controls anywhere on screen regardless
of layout shifts.
"""

import os

import cv2
import numpy as np

from clashroyalebuildabot.constants.paths import MODELS_DIR
from clashroyalebuildabot.detectors import openvino_model
from clashroyalebuildabot.game.screens import ButtonDetection

MODEL_PATH = os.path.join(MODELS_DIR, "buttons.xml")

# Class order the model was trained on (screens/train_buttons.py).
BUTTON_CLASSES: tuple[str, ...] = (
    "battle",
    "play_again",
    "ok",
    "close_x",
    "cancel",
    "continue",
    "claim",
    "reload",
    "copy_to_deck",
    "battle_tab",
    "cards_tab",
    "shop_tab",
    "clan_tab",
    "season_tab",
)

DEFAULT_THRESHOLD = 0.5
DEFAULT_IOU_THRESHOLD = 0.45


def decode(
    raw: np.ndarray,
    input_size: tuple[int, int],
    *,
    threshold: float = DEFAULT_THRESHOLD,
    iou_threshold: float = DEFAULT_IOU_THRESHOLD,
) -> list[ButtonDetection]:
    """Decode one frame's YOLO (4 + nc, N) output into ButtonDetections."""
    input_h, input_w = input_size
    out = raw.T  # (N, 4 + nc)
    boxes = out[:, :4]
    scores = out[:, 4:]
    cls_ids = scores.argmax(axis=1)
    confs = scores[np.arange(len(scores)), cls_ids]
    keep = confs >= threshold
    boxes, cls_ids, confs = boxes[keep], cls_ids[keep], confs[keep]
    if len(boxes) == 0:
        return []
    xywh = [
        [float(cx - w / 2), float(cy - h / 2), float(w), float(h)]
        for cx, cy, w, h in boxes
    ]
    indices = cv2.dnn.NMSBoxes(xywh, confs.tolist(), threshold, iou_threshold)
    if len(indices) == 0:
        return []
    detections: list[ButtonDetection] = []
    for idx in np.array(indices).flatten():
        cid = int(cls_ids[idx])
        if not (0 <= cid < len(BUTTON_CLASSES)):
            continue
        cx, cy, w, h = boxes[idx]
        detections.append(
            ButtonDetection(
                name=BUTTON_CLASSES[cid],
                x=float(np.clip(cx / input_w, 0.0, 1.0)),
                y=float(np.clip(cy / input_h, 0.0, 1.0)),
                width=float(np.clip(w / input_w, 0.0, 1.0)),
                height=float(np.clip(h / input_h, 0.0, 1.0)),
                conf=float(confs[idx]),
            )
        )
    detections.sort(key=lambda d: d.conf, reverse=True)
    return detections


class ButtonDetector:
    """OpenVINO YOLO26n UI button detector."""

    def __init__(
        self,
        model_path: str = MODEL_PATH,
        threshold: float = DEFAULT_THRESHOLD,
        iou_threshold: float = DEFAULT_IOU_THRESHOLD,
    ) -> None:
        self._model = openvino_model.load(model_path)
        self.threshold = threshold
        self.iou_threshold = iou_threshold

    def run(self, image: np.ndarray) -> list[ButtonDetection]:
        input_h, input_w = self._model.input_size
        resized = cv2.resize(
            image, (input_w, input_h), interpolation=cv2.INTER_AREA
        )
        raw = self._model(resized[None])[0]
        return decode(
            raw,
            (input_h, input_w),
            threshold=self.threshold,
            iou_threshold=self.iou_threshold,
        )
