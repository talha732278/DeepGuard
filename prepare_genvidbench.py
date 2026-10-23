"""Builds 2-class (real / fake) frame data for the AI-generated-video model
from GenVidBench (Pair1 + the Kling and Sora sets from 6.7m), using the same
frame logic as prepare_avgen_bench.py (every 15th frame, brightness/std
filter) and the same train/val -> *_flat -> balanced layout as
prepare_celebdf_pp.py.

Sources (from Pair1_labels.txt, 0 = real, 1 = fake):
  real <- Pair1/vript   20,131 clips cut from only 1,746 YouTube videos
  fake <- Pair1/{pika,vc2,t2vz,ms}  13,501 VidProM prompts x 4 generators
  fake <- 6.7m/keling (Kling) and 6.7m/OpenAI_Sora

Split is by GROUP, not by clip, so near-duplicates never straddle train/val:
  - vript scenes are grouped by YouTube ID ("<id>-Scene-NNN.mp4"); scenes of
    one source video look alike, and a per-clip split would leak them.
  - the 4 Pair1 generators share the prompt UUID ("pika-<uuid>.mp4"), so all
    renders of a prompt go to the same side.
  - byte-identical files (same size + head/tail hash) are merged into the
    first copy's group.
The 19 videos the uploaders' own check could not open
(dataset_verify/video_check_results.txt) are skipped. Seeded; the exact
split is saved to OUTPUT_DIR/split.json, and per-video resolution / fps /
frame count to OUTPUT_DIR/manifest.csv (real and fake differ in resolution,
which a model can learn as a shortcut -- check before trusting val numbers).

Frames per video differ by source to keep the classes near balanced without
throwing away video diversity: more distinct videos beats more frames of the
same video. The *_flat folders are then balanced to equal counts per class.

Usage: venv/Scripts/python.exe prepare_genvidbench.py [video_datasets/GenVidBench]
  expects <root>/GenVidBench/Pair1_labels.txt (+ dataset_verify/) and the
  archives extracted to <root>/extracted/{Pair1,6.7m}/
"""
import csv
import hashlib
import json
import os
import random
import re
import shutil
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.join("video_datasets", "GenVidBench")
META = os.path.join(ROOT, "GenVidBench")
SRC = os.path.join(ROOT, "extracted")
OUTPUT_DIR = "video_frames_genvidbench"
TRAIN_SPLIT = 0.8
SEED = 42
WORKERS = 12
# max frames per video, by source
MAX_FRAMES = {"vript": 5, "pika": 2, "vc2": 2, "t2vz": 2, "ms": 2, "keling": 10, "OpenAI_Sora": 10}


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
    # cv2.imwrite silently fails on non-ASCII paths on Windows, so encode in memory.
    ok, buf = cv2.imencode(".jpg", img)
    if ok:
        with open(path, "wb") as f:
            f.write(buf.tobytes())


def extract_frames(video_path, output_dir, every_n_frames=15, max_frames=10):
    """Reads sequentially (no seeking: fragmented MP4s can't seek in OpenCV).
    Returns (saved, rejected, width, height, fps, frame_count)."""
    os.makedirs(output_dir, exist_ok=True)
    tmp = None
    if not video_path.isascii():
        # Same Windows limitation for cv2.VideoCapture: read via an ASCII temp copy.
        fd, tmp = tempfile.mkstemp(suffix=os.path.splitext(video_path)[1])
        os.close(fd)
        shutil.copyfile(video_path, tmp)
    cap = cv2.VideoCapture(tmp or video_path)
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps, n = cap.get(cv2.CAP_PROP_FPS), int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    frame_count = saved = rejected = 0
    while saved < max_frames:
        ret, frame = cap.read()
        if not ret:
            break
        if frame_count % every_n_frames == 0:
            if is_frame_valid(frame):
                _imwrite(os.path.join(output_dir, f"frame_{saved}.jpg"), frame)
                saved += 1
            else:
                rejected += 1
        frame_count += 1
    cap.release()
    if tmp:
        os.remove(tmp)
    return saved, rejected, w, h, round(fps, 2), n


def _work(job):
    video_path, out_dir, max_frames = job
    if os.path.isdir(out_dir) and os.listdir(out_dir):
        return None  # already done (resume)
    return extract_frames(video_path, out_dir, max_frames=max_frames)


def quick_hash(path, chunk=4 << 20):
    """Size + SHA-1 of the first and last 4 MB: enough to find byte-identical copies."""
    size = os.path.getsize(path)
    h = hashlib.sha1(str(size).encode())
    with open(path, "rb") as f:
        h.update(f.read(chunk))
        if size > chunk:
            f.seek(max(size - chunk, chunk))
            h.update(f.read(chunk))
    return h.hexdigest()


def group_of(source, name):
    stem = os.path.splitext(name)[0]
    if source == "vript":
        return "vript:" + re.sub(r"-Scene-\d+$", "", stem)
    if source in ("pika", "vc2", "t2vz", "ms"):
        return "vidprom:" + stem.split("-", 1)[1]
    return f"{source}:{stem.lower()}"  # keling I2V/T2V files sharing a name stay together


def collect_videos():
    """[(source, class, rel_path)] for every video to use."""
    bad = set()
    for line in open(os.path.join(META, "dataset_verify", "video_check_results.txt"), encoding="utf-8"):
        m = re.match(r"- (Pair1/\S+\.mp4)", line.strip())
        if m:
            bad.add(m.group(1))
    videos, missing = [], 0
    for line in open(os.path.join(META, "Pair1_labels.txt"), encoding="utf-8"):
        if not line.strip():
            continue
        rel, label = line.split()
        if rel in bad:
            continue
        if not os.path.exists(os.path.join(SRC, *rel.split("/"))):
            missing += 1
            continue
        videos.append((rel.split("/")[1], "real" if label == "0" else "fake", rel))
    for source in ("keling", "OpenAI_Sora"):
        base = os.path.join(SRC, "6.7m", source)
        for d, _, files in os.walk(base):
            for f in sorted(files):
                if f.lower().endswith((".mp4", ".mov", ".webm")) and not f.startswith("._"):
                    videos.append((source, "fake", os.path.relpath(os.path.join(d, f), SRC).replace(os.sep, "/")))
    print(f"{len(videos)} videos ({len(bad)} known-unreadable skipped, {missing} listed but not extracted)")
    return videos


def build_split(videos):
    # Merge byte-identical files into one group so a copy can't sit on both sides.
    print("Hashing videos for duplicate detection...", flush=True)
    with ProcessPoolExecutor(WORKERS) as ex:
        hashes = list(ex.map(quick_hash, [os.path.join(SRC, *v[2].split("/")) for v in videos], chunksize=64))
    first_group, groups, dups = {}, [], 0
    for (source, _, rel), hsh in zip(videos, hashes):
        g = group_of(source, rel.split("/")[-1])
        if hsh in first_group and first_group[hsh] != g:
            g, dups = first_group[hsh], dups + 1
        first_group.setdefault(hsh, g)
        groups.append(g)
    print(f"{dups} duplicate files merged into their first copy's group")

    rng = random.Random(SEED)
    split = {"seed": SEED, "split_by": "group (vript YouTube ID / VidProM prompt UUID / filename), duplicates merged",
             "train": [], "val": []}
    # Split each group family separately so every source keeps an 80/20 share.
    family = lambda g: g.split(":")[0]
    for fam in sorted({family(g) for g in groups}):
        uniq = sorted({g for g in groups if family(g) == fam})
        rng.shuffle(uniq)
        train_groups = set(uniq[:int(len(uniq) * TRAIN_SPLIT)])
        for (source, cls, rel), g in zip(videos, groups):
            if family(g) == fam:
                split["train" if g in train_groups else "val"].append({"video": rel, "class": cls, "source": source, "group": g})
        print(f"{fam}: {len(train_groups)} train / {len(uniq) - len(train_groups)} val groups")
    for s in ("train", "val"):
        by = {}
        for it in split[s]:
            by[it["source"]] = by.get(it["source"], 0) + 1
        print(f"{s}: {len(split[s])} videos", dict(sorted(by.items())))
    return split


def frame_dir(split_name, item):
    # Keep subfolders below the source (keling has I2V/1.mp4 and T2V/1.mp4).
    parts = item["video"].split("/")
    name = "_".join(parts[parts.index(item["source"]) + 1:])
    name = os.path.splitext(name)[0]
    return os.path.join(OUTPUT_DIR, split_name, item["class"], f"{item['source']}__{name}")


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


def balance(dirs, rng):
    counts = {name: [f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f))] for name, d in dirs.items()}
    target = min(len(files) for files in counts.values())
    for name, files in counts.items():
        if len(files) > target:
            for f in rng.sample(files, len(files) - target):
                os.remove(os.path.join(dirs[name], f))
    return target


def main():
    split_path = os.path.join(OUTPUT_DIR, "split.json")
    if os.path.exists(split_path):
        split = json.load(open(split_path))
        print("Reusing existing split.json (resume)")
    else:
        split = build_split(collect_videos())
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        with open(split_path, "w") as f:
            json.dump(split, f, indent=1)

    items = [(s, it) for s in ("train", "val") for it in split[s]]
    jobs = [(os.path.join(SRC, *it["video"].split("/")), frame_dir(s, it), MAX_FRAMES[it["source"]]) for s, it in items]
    print(f"Extracting frames from {len(jobs)} videos with {WORKERS} workers...", flush=True)
    manifest_path = os.path.join(OUTPUT_DIR, "manifest.csv")
    new_file = not os.path.exists(manifest_path)
    saved = rejected = empty = 0
    with ProcessPoolExecutor(WORKERS) as ex, open(manifest_path, "a", newline="", encoding="utf-8") as mf:
        w = csv.writer(mf)
        if new_file:
            w.writerow(["split", "class", "source", "video", "width", "height", "fps", "frames", "saved", "rejected"])
        for i, ((s, it), res) in enumerate(zip(items, ex.map(_work, jobs, chunksize=8)), 1):
            if res is not None:
                sv, rj, wd, ht, fps, n = res
                saved, rejected, empty = saved + sv, rejected + rj, empty + (sv == 0)
                w.writerow([s, it["class"], it["source"], it["video"], wd, ht, fps, n, sv, rj])
            if i % 2000 == 0:
                print(f"  {i}/{len(jobs)} videos", flush=True)
    print(f"Frames saved this run: {saved}, rejected: {rejected}, videos with no usable frame: {empty}")

    classes = ["real", "fake"]
    rng = random.Random(SEED)
    for split_name in ["train", "val"]:
        for class_name in classes:
            dest = os.path.join(OUTPUT_DIR, f"{split_name}_flat", class_name)
            if os.path.isdir(dest):
                shutil.rmtree(dest)
            n = flatten(os.path.join(OUTPUT_DIR, split_name, class_name), dest)
            print(f"{split_name}/{class_name}: {n} frames flattened")
        dirs = {c: os.path.join(OUTPUT_DIR, f"{split_name}_flat", c) for c in classes}
        print(f"{split_name}: balanced to {balance(dirs, rng)} per class")
    print("Done. Data ready in:", OUTPUT_DIR)


if __name__ == "__main__":
    main()
