"""Extracts frames from Microsoft AVGen-Bench (13 modern video generators:
Sora 2, Veo 3.1, Kling 2.6, Seedance, Wan 2.6, LTX-2.x, ...) as extra
"fake" data for the AI-generated-video model, using the same frame logic as
clean_and_prepare_deepaction.py (every 15th frame, max 10, brightness/std
filter).

AVGen-Bench is fake-only (no paired real footage), so this only builds the
fake side: video_frames_avgen/{train,val}/fake/<generator>__<category>__<name>/.
Merging with real footage (DeepAction's real videos) and balancing happens
in a later step, once that data is on this machine.

Split is by PROMPT, not by video: every generator renders the same prompt
set (same <category>/<name>.mp4 under each generator folder), so a per-video
split would put one generator's take on a prompt in train and another's in
val. Seeded; the exact split is saved to video_frames_avgen/split.json.

Usage: venv/Scripts/python.exe prepare_avgen_bench.py [video_datasets/AVGen-Bench]
"""
import json
import os
import random
import shutil
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np

SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join("video_datasets", "AVGen-Bench")
OUTPUT_DIR = "video_frames_avgen"
TRAIN_SPLIT = 0.8
SEED = 42
WORKERS = 12
SKIP_DIRS = {"prompts", "reference_image", "scripts", ".cache"}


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


def _imwrite(path, img):
    # cv2.imwrite silently fails on non-ASCII paths on Windows (several
    # AVGen prompt names contain accented characters), so encode in memory.
    ok, buf = cv2.imencode(".jpg", img)
    if ok:
        with open(path, "wb") as f:
            f.write(buf.tobytes())


def extract_frames(video_path, output_dir, every_n_frames=15, max_frames=10):
    os.makedirs(output_dir, exist_ok=True)
    tmp = None
    if not video_path.isascii():
        # Same Windows limitation for cv2.VideoCapture: read via an ASCII temp copy.
        fd, tmp = tempfile.mkstemp(suffix=".mp4")
        os.close(fd)
        shutil.copyfile(video_path, tmp)
    cap = cv2.VideoCapture(tmp or video_path)
    frame_count = 0
    saved_count = 0
    rejected = 0
    while saved_count < max_frames:
        ret, frame = cap.read()
        if not ret:
            break
        if frame_count % every_n_frames == 0:
            if is_frame_valid(frame):
                _imwrite(os.path.join(output_dir, f"frame_{saved_count}.jpg"), frame)
                saved_count += 1
            else:
                rejected += 1
        frame_count += 1
    cap.release()
    if tmp:
        os.remove(tmp)
    return saved_count, rejected


def _work(job):
    video_path, out_dir = job
    if os.path.isdir(out_dir) and os.listdir(out_dir):
        return 0, 0  # already done (resume)
    return extract_frames(video_path, out_dir)


def main():
    videos = []  # (generator, category, filename)
    for gen in sorted(os.listdir(SRC)):
        gdir = os.path.join(SRC, gen)
        if gen in SKIP_DIRS or not os.path.isdir(gdir):
            continue
        for cat in sorted(os.listdir(gdir)):
            cdir = os.path.join(gdir, cat)
            if os.path.isdir(cdir):
                videos += [(gen, cat, f) for f in sorted(os.listdir(cdir)) if f.endswith(".mp4")]

    prompts = sorted({(cat, f) for _, cat, f in videos})
    rng = random.Random(SEED)
    rng.shuffle(prompts)
    n_train = int(len(prompts) * TRAIN_SPLIT)
    train_prompts = set(prompts[:n_train])
    print(f"{len(videos)} videos, {len(prompts)} distinct prompts -> {n_train} train / {len(prompts) - n_train} val prompts")

    split = {"seed": SEED, "split_by": "prompt (category/filename)", "train": [], "val": []}
    jobs = []
    for gen, cat, f in videos:
        s = "train" if (cat, f) in train_prompts else "val"
        split[s].append(f"{gen}/{cat}/{f}")
        jobs.append((os.path.join(SRC, gen, cat, f),
                     os.path.join(OUTPUT_DIR, s, "fake", f"{gen}__{cat}__{os.path.splitext(f)[0]}")))
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(os.path.join(OUTPUT_DIR, "split.json"), "w") as fh:
        json.dump(split, fh, indent=1)
    print(f"train: {len(split['train'])} videos, val: {len(split['val'])} videos")

    saved = rejected = 0
    with ProcessPoolExecutor(WORKERS) as ex:
        for i, (s, r) in enumerate(ex.map(_work, jobs, chunksize=4), 1):
            saved += s
            rejected += r
            if i % 500 == 0:
                print(f"  {i}/{len(jobs)} videos", flush=True)
    print(f"Frames saved this run: {saved}, rejected: {rejected}")
    print("Done. Fake-side frames in:", OUTPUT_DIR)


if __name__ == "__main__":
    main()
