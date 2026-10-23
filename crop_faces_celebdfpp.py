"""Face-crops the Celeb-DF++ frames from prepare_celebdf_pp.py
(video_frames_celebdfpp -> video_frames_celebdfpp_faces), keeping the exact
same videos and train/val split, so a model trained on these is a fair A/B
against the whole-frame run.

Uses YuNet -- the same detector and default settings backend/main.py already
ships for its face-presence gate -- rather than the MTCNN used by the older
crop_faces_manipulation.py, because YuNet is what inference would use if
face crops are adopted. Same 0.3 margin as that script. Frames with no face
detected are skipped (and counted).

Usage: python crop_faces_celebdfpp.py [SRC] [DST]  (any folder with the same
{split}/{real,deepfake,faceswap}/<video>/ layout, e.g. video_frames_v2_clean)
"""
import os
import random
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor

import cv2

SRC = sys.argv[1] if len(sys.argv) > 1 else "video_frames_celebdfpp"
DST = sys.argv[2] if len(sys.argv) > 2 else "video_frames_celebdfpp_faces"
YUNET = os.path.join("backend", "data", "face_detection_yunet_2023mar.onnx")
CLASSES = ["real", "deepfake", "faceswap"]
MARGIN = 0.3  # fraction of box width/height added on each side
SEED = 42
WORKERS = 12

_det = None


def crop_video(args):
    """Crops every frame of one video folder. Returns (found, missed)."""
    global _det
    if _det is None:
        _det = cv2.FaceDetectorYN_create(YUNET, "", (320, 320))
    src_dir, dst_dir = args
    os.makedirs(dst_dir, exist_ok=True)
    found = missed = 0
    for f in sorted(os.listdir(src_dir)):
        img = cv2.imread(os.path.join(src_dir, f))
        h, w = img.shape[:2]
        _det.setInputSize((w, h))
        _, faces = _det.detect(img)
        if faces is None or len(faces) == 0:
            missed += 1
            continue
        x, y, bw, bh = faces[faces[:, 14].argmax()][:4]  # most confident face
        mx, my = bw * MARGIN, bh * MARGIN
        x1, y1 = int(max(0, x - mx)), int(max(0, y - my))
        x2, y2 = int(min(w, x + bw + mx)), int(min(h, y + bh + my))
        if x2 - x1 < 16 or y2 - y1 < 16:
            missed += 1
            continue
        cv2.imwrite(os.path.join(dst_dir, f), img[y1:y2, x1:x2], [cv2.IMWRITE_JPEG_QUALITY, 95])
        found += 1
    return found, missed


def flatten(source_dir, dest_dir):
    os.makedirs(dest_dir, exist_ok=True)
    count = 0
    for video_folder in os.listdir(source_dir):
        video_path = os.path.join(source_dir, video_folder)
        if not os.path.isdir(video_path):
            continue
        for frame_file in os.listdir(video_path):
            shutil.copy(os.path.join(video_path, frame_file),
                        os.path.join(dest_dir, f"{video_folder}_{frame_file}"))
            count += 1
    return count


def balance_three(dirs, rng):
    counts = {name: [f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f))] for name, d in dirs.items()}
    target = min(len(files) for files in counts.values())
    for name, files in counts.items():
        if len(files) > target:
            for f in rng.sample(files, len(files) - target):
                os.remove(os.path.join(dirs[name], f))
    return target


def main():
    jobs, keys = [], []
    for split in ["train", "val"]:
        for cls in CLASSES:
            for vid in sorted(os.listdir(os.path.join(SRC, split, cls))):
                jobs.append((os.path.join(SRC, split, cls, vid), os.path.join(DST, split, cls, vid)))
                keys.append((split, cls))
    print(f"Cropping faces in {len(jobs)} video folders with {WORKERS} workers...", flush=True)
    stats = {}
    with ProcessPoolExecutor(WORKERS) as ex:
        for i, ((found, missed), key) in enumerate(zip(ex.map(crop_video, jobs, chunksize=8), keys), 1):
            s = stats.setdefault(key, [0, 0])
            s[0] += found
            s[1] += missed
            if i % 500 == 0:
                print(f"  {i}/{len(jobs)} videos", flush=True)
    for (split, cls), (found, missed) in sorted(stats.items()):
        print(f"{split}/{cls}: {found} faces cropped, {missed} no-face (skipped, {100 * missed / max(1, found + missed):.1f}%)")

    rng = random.Random(SEED)
    for split in ["train", "val"]:
        for cls in CLASSES:
            dest = os.path.join(DST, f"{split}_flat", cls)
            if os.path.isdir(dest):
                shutil.rmtree(dest)
            print(f"{split}/{cls}: {flatten(os.path.join(DST, split, cls), dest)} frames flattened")
        dirs = {c: os.path.join(DST, f"{split}_flat", c) for c in CLASSES}
        print(f"{split}: balanced to {balance_three(dirs, rng)} per class")
    print("Done. Data ready in:", DST)


if __name__ == "__main__":
    main()
