import cv2
import os
import shutil
import random
import numpy as np

RAW_REAL_DIR = "video_datasets/DeepAction/real"
RAW_FAKE_DIR = "video_datasets/DeepAction/fake"
OUTPUT_DIR = "video_frames_synthetic_clean"

TRAIN_SPLIT = 0.8

def is_frame_valid(frame, min_brightness=10, max_brightness=245):
    """Reject near-black, near-white, or corrupted frames."""
    if frame is None:
        return False
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    mean_brightness = np.mean(gray)
    if mean_brightness < min_brightness or mean_brightness > max_brightness:
        return False
    # Reject frames with very low variance (blank/static frames)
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

def split_videos_by_id(video_dir, train_split=0.8):
    """Split at the VIDEO level first, before any frame extraction."""
    videos = [f for f in os.listdir(video_dir) if f.endswith(".mp4")]
    random.shuffle(videos)
    split_point = int(len(videos) * train_split)
    return videos[:split_point], videos[split_point:]

def process_class(video_dir, class_name, train_videos, val_videos):
    total_rejected = 0
    for split_name, video_list in [("train", train_videos), ("val", val_videos)]:
        for video_file in video_list:
            video_path = os.path.join(video_dir, video_file)
            out_dir = os.path.join(OUTPUT_DIR, split_name, class_name, video_file)
            saved, rejected = extract_frames(video_path, out_dir)
            total_rejected += rejected
    return total_rejected

# --- Step 1: Split videos BEFORE touching frames ---
real_train, real_val = split_videos_by_id(RAW_REAL_DIR, TRAIN_SPLIT)
fake_train, fake_val = split_videos_by_id(RAW_FAKE_DIR, TRAIN_SPLIT)

print(f"Real videos: {len(real_train)} train, {len(real_val)} val")
print(f"Fake videos: {len(fake_train)} train, {len(fake_val)} val")

# --- Step 2: Extract frames within each split, filtering bad ones ---
real_rejected = process_class(RAW_REAL_DIR, "real", real_train, real_val)
fake_rejected = process_class(RAW_FAKE_DIR, "fake", fake_train, fake_val)

print(f"Rejected frames — Real: {real_rejected}, Fake: {fake_rejected}")

# --- Step 3: Flatten each split's frames into ImageFolder-ready structure ---
def flatten(source_dir, dest_dir):
    os.makedirs(dest_dir, exist_ok=True)
    count = 0
    for video_folder in os.listdir(source_dir):
        video_path = os.path.join(source_dir, video_folder)
        if not os.path.isdir(video_path):
            continue
        for frame_file in os.listdir(video_path):
            src = os.path.join(video_path, frame_file)
            dst = os.path.join(dest_dir, f"{video_folder}_{frame_file}")
            shutil.copy(src, dst)
            count += 1
    return count

for split_name in ["train", "val"]:
    for class_name in ["real", "fake"]:
        source = os.path.join(OUTPUT_DIR, split_name, class_name)
        dest = os.path.join(OUTPUT_DIR, f"{split_name}_flat", class_name)
        n = flatten(source, dest)
        print(f"{split_name}/{class_name}: {n} frames flattened")

# --- Step 4: Balance each split's classes independently ---
def balance(real_dir, fake_dir):
    real_files = [f for f in os.listdir(real_dir) if os.path.isfile(os.path.join(real_dir, f))]
    fake_files = [f for f in os.listdir(fake_dir) if os.path.isfile(os.path.join(fake_dir, f))]
    target = min(len(real_files), len(fake_files))

    if len(real_files) > target:
        for f in random.sample(real_files, len(real_files) - target):
            os.remove(os.path.join(real_dir, f))
    if len(fake_files) > target:
        for f in random.sample(fake_files, len(fake_files) - target):
            os.remove(os.path.join(fake_dir, f))
    return target

for split_name in ["train", "val"]:
    real_dir = os.path.join(OUTPUT_DIR, f"{split_name}_flat", "real")
    fake_dir = os.path.join(OUTPUT_DIR, f"{split_name}_flat", "fake")
    balanced_count = balance(real_dir, fake_dir)
    print(f"{split_name}: balanced to {balanced_count} per class")

print("Done. Data ready in:", OUTPUT_DIR)
print(f"  Train: {OUTPUT_DIR}/train_flat/real, {OUTPUT_DIR}/train_flat/fake")
print(f"  Val:   {OUTPUT_DIR}/val_flat/real, {OUTPUT_DIR}/val_flat/fake")