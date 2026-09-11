"""
Phase 2: face-crop the FaceForensics-derived manipulation dataset
(deepfake/faceswap/real) before retraining, so the model looks at the face
instead of the whole frame (background/compression/studio-set shortcuts).

Only applies to video_frames_v2_clean -> video_frames_v2_clean_faces.
The other two video/image datasets (DeepAction synthetic-video, sample_data)
are general-scene AI-content detection, not face-swap detection, so face
cropping does not apply to them.
"""
import os

import torch
from facenet_pytorch import MTCNN
from PIL import Image

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
mtcnn = MTCNN(keep_all=False, device=device)

SRC = "video_frames_v2_clean"
DST = "video_frames_v2_clean_faces"
CLASSES = ["deepfake", "faceswap", "real"]
MARGIN = 0.3  # fraction of box width/height added on each side


def crop_face(img_path, out_path):
    img = Image.open(img_path).convert("RGB")
    boxes, probs = mtcnn.detect(img)
    if boxes is None:
        return False
    x1, y1, x2, y2 = boxes[0]
    w, h = x2 - x1, y2 - y1
    mx, my = w * MARGIN, h * MARGIN
    x1 = max(0, x1 - mx)
    y1 = max(0, y1 - my)
    x2 = min(img.width, x2 + mx)
    y2 = min(img.height, y2 + my)
    img.crop((x1, y1, x2, y2)).save(out_path, quality=95)
    return True


def main():
    totals = {"found": 0, "missed": 0}
    for split in ["train_flat", "val_flat"]:
        for cls in CLASSES:
            src_dir = os.path.join(SRC, split, cls)
            dst_dir = os.path.join(DST, split, cls)
            os.makedirs(dst_dir, exist_ok=True)
            files = [f for f in os.listdir(src_dir) if os.path.isfile(os.path.join(src_dir, f))]
            found = missed = 0
            for f in files:
                ok = crop_face(os.path.join(src_dir, f), os.path.join(dst_dir, f))
                if ok:
                    found += 1
                else:
                    missed += 1
            print(f"{split}/{cls}: {found} faces cropped, {missed} no-face-detected (skipped)")
            totals["found"] += found
            totals["missed"] += missed

    print(f"\nDone. Total faces cropped: {totals['found']}, skipped (no face found): {totals['missed']}")
    print(f"Output in: {DST}")


if __name__ == "__main__":
    main()
