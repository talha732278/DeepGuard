"""Builds 3-class (real / deepfake / faceswap) frame data from Celeb-DF++,
in the same layout clean_and_prepare_faceforensics.py produces, so the same
training scripts can consume it (alone, or merged with the FaceForensics
frames in video_frames_v2_clean).

Class mapping:
  real     <- Celeb-real + YouTube-real
  deepfake <- FaceSwap/Celeb-DF-v2 (the original Celeb-DF DeepFake videos,
              same family as FaceForensics' "Deepfakes")
  faceswap <- the 7 modern FaceSwap methods (BlendFace, GHOST, HifiFace,
              InSwapper, MobileFaceSwap, SimSwap, UniFace)
FaceReenact / TalkingFace are skipped: they are not face swaps, and the
model has no class for them.

Split: the official List_of_testing_videos.txt is respected -- those videos
only ever go to val, never train. Videos are read straight out of the zip
(one temp file at a time) rather than extracting all 47 GB. Seeded, and the
exact video lists are saved to OUTPUT_DIR/split.json.

Usage: venv/Scripts/python.exe prepare_celebdf_pp.py [path/to/Celeb-DF++.zip]
"""
import json
import os
import random
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np

ZIP_PATH = sys.argv[1] if len(sys.argv) > 1 else r"D:\Celeb-DF++\Celeb-DF++.zip"
OUTPUT_DIR = "video_frames_celebdfpp"
SEED = 42
WORKERS = 12

FACESWAP_METHODS = ["BlendFace", "GHOST", "HifiFace", "InSwapper", "MobileFaceSwap", "SimSwap", "UniFace"]
# Videos sampled per source. Real is the scarcest class (890 videos total),
# so everything else is sampled to roughly match it.
SAMPLES = {
    # source folder (relative to the zip's top dir): (class, n_train, n_val)
    "Celeb-real": ("real", None, None),            # None = take all
    "YouTube-real": ("real", None, None),
    "Celeb-synthesis/FaceSwap/Celeb-DF-v2": ("deepfake", 700, 178),
    **{f"Celeb-synthesis/FaceSwap/{m}": ("faceswap", 100, 26) for m in FACESWAP_METHODS},
}


def is_frame_valid(frame, min_brightness=10, max_brightness=245):
    if frame is None:
        return False
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    mean_brightness = np.mean(gray)
    if mean_brightness < min_brightness or mean_brightness > max_brightness:
        return False
    if np.std(gray) < 5:
        return False
    return True


def extract_frames(video_path, output_dir, every_n_frames=15, max_frames=10):
    os.makedirs(output_dir, exist_ok=True)
    cap = cv2.VideoCapture(video_path)
    frame_count = 0
    saved_count = 0
    rejected = 0
    while saved_count < max_frames:
        ret, frame = cap.read()
        if not ret:
            break
        if frame_count % every_n_frames == 0:
            if is_frame_valid(frame):
                cv2.imwrite(os.path.join(output_dir, f"frame_{saved_count}.jpg"), frame)
                saved_count += 1
            else:
                rejected += 1
        frame_count += 1
    cap.release()
    return saved_count, rejected


_zip = None


def _work(job):
    """job = (member, out_dir). Pulls one video out of the zip to a temp
    file, extracts its frames, deletes the temp file."""
    global _zip
    if _zip is None:
        _zip = zipfile.ZipFile(ZIP_PATH)
    member, out_dir = job
    if os.path.isdir(out_dir) and os.listdir(out_dir):
        return 0, 0  # already done (resume)
    tmp = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False)
    try:
        with _zip.open(member) as src:
            shutil.copyfileobj(src, tmp, 8 * 1024 * 1024)
        tmp.close()
        return extract_frames(tmp.name, out_dir)
    finally:
        tmp.close()
        os.remove(tmp.name)


def build_split(names, top):
    test_list = next(n for n in names if n.endswith("List_of_testing_videos.txt"))
    with zipfile.ZipFile(ZIP_PATH) as z:
        test = {l.split()[-1] for l in z.read(test_list).decode().splitlines() if l.strip()}
    rng = random.Random(SEED)
    split = {"seed": SEED, "zip_top_dir": top, "train": [], "val": []}
    for folder, (cls, n_train, n_val) in SAMPLES.items():
        vids = sorted(n[len(top):] for n in names if n.startswith(top + folder + "/") and n.endswith(".mp4"))
        pool_val = [v for v in vids if v in test]
        pool_train = [v for v in vids if v not in test]
        tr = pool_train if n_train is None else rng.sample(pool_train, min(n_train, len(pool_train)))
        va = pool_val if n_val is None else rng.sample(pool_val, min(n_val, len(pool_val)))
        split["train"] += [{"video": v, "class": cls} for v in sorted(tr)]
        split["val"] += [{"video": v, "class": cls} for v in sorted(va)]
        print(f"{folder}: {len(tr)} train / {len(va)} val -> {cls}")
    return split


def frame_dir(split_name, item):
    # Same filename appears under every method folder, so prefix the source.
    parts = item["video"].split("/")
    source = parts[-2]
    return os.path.join(OUTPUT_DIR, split_name, item["class"], f"{source}__{parts[-1]}")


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
    with zipfile.ZipFile(ZIP_PATH) as z:
        names = z.namelist()
    top = names[0].split("/")[0] + "/"  # "Celeb-DF-v3/"

    split_path = os.path.join(OUTPUT_DIR, "split.json")
    if os.path.exists(split_path):
        split = json.load(open(split_path))
        print("Reusing existing split.json (resume)")
    else:
        split = build_split(names, top)
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        with open(split_path, "w") as f:
            json.dump(split, f, indent=1)

    jobs = [(top + item["video"], frame_dir(s, item)) for s in ("train", "val") for item in split[s]]
    print(f"Extracting frames from {len(jobs)} videos with {WORKERS} workers...", flush=True)
    saved = rejected = 0
    with ProcessPoolExecutor(WORKERS) as ex:
        for i, (s, r) in enumerate(ex.map(_work, jobs, chunksize=4), 1):
            saved += s
            rejected += r
            if i % 250 == 0:
                print(f"  {i}/{len(jobs)} videos", flush=True)
    print(f"Frames saved this run: {saved}, rejected: {rejected}")

    classes = ["real", "deepfake", "faceswap"]
    rng = random.Random(SEED)
    for split_name in ["train", "val"]:
        for class_name in classes:
            dest = os.path.join(OUTPUT_DIR, f"{split_name}_flat", class_name)
            if os.path.isdir(dest):
                shutil.rmtree(dest)
            n = flatten(os.path.join(OUTPUT_DIR, split_name, class_name), dest)
            print(f"{split_name}/{class_name}: {n} frames flattened")
        dirs = {c: os.path.join(OUTPUT_DIR, f"{split_name}_flat", c) for c in classes}
        print(f"{split_name}: balanced to {balance_three(dirs, rng)} per class")
    print("Done. Data ready in:", OUTPUT_DIR)


if __name__ == "__main__":
    main()
