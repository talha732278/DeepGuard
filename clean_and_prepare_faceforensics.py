import cv2
import os
import shutil
import random
import numpy as np

REAL_DIR = "video_datasets/FaceForensics/original_sequences/youtube/c23/videos"
DEEPFAKE_DIR = "video_datasets/FaceForensics/manipulated_sequences/Deepfakes/c23/videos"
FACESWAP_DIR = "video_datasets/FaceForensics/manipulated_sequences/FaceSwap/c23/videos"
OUTPUT_DIR = "video_frames_v2_clean"

TRAIN_SPLIT = 0.8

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

def split_videos_by_id(video_dir, train_split=0.8):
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

# --- Step 1: Split each class's videos BEFORE extraction ---
real_train, real_val = split_videos_by_id(REAL_DIR, TRAIN_SPLIT)
deepfake_train, deepfake_val = split_videos_by_id(DEEPFAKE_DIR, TRAIN_SPLIT)
faceswap_train, faceswap_val = split_videos_by_id(FACESWAP_DIR, TRAIN_SPLIT)

print(f"Real: {len(real_train)} train, {len(real_val)} val")
print(f"Deepfake: {len(deepfake_train)} train, {len(deepfake_val)} val")
print(f"FaceSwap: {len(faceswap_train)} train, {len(faceswap_val)} val")

# --- Step 2: Extract frames, filtering bad ones ---
r1 = process_class(REAL_DIR, "real", real_train, real_val)
r2 = process_class(DEEPFAKE_DIR, "deepfake", deepfake_train, deepfake_val)
r3 = process_class(FACESWAP_DIR, "faceswap", faceswap_train, faceswap_val)
print(f"Rejected frames — Real: {r1}, Deepfake: {r2}, FaceSwap: {r3}")

# --- Step 3: Flatten ---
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

classes = ["real", "deepfake", "faceswap"]
for split_name in ["train", "val"]:
    for class_name in classes:
        source = os.path.join(OUTPUT_DIR, split_name, class_name)
        dest = os.path.join(OUTPUT_DIR, f"{split_name}_flat", class_name)
        n = flatten(source, dest)
        print(f"{split_name}/{class_name}: {n} frames flattened")

# --- Step 4: Balance each split across all 3 classes ---
def balance_three(dirs):
    counts = {}
    for name, d in dirs.items():
        files = [f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f))]
        counts[name] = files
    target = min(len(files) for files in counts.values())
    for name, files in counts.items():
        if len(files) > target:
            excess = random.sample(files, len(files) - target)
            for f in excess:
                os.remove(os.path.join(dirs[name], f))
    return target

for split_name in ["train", "val"]:
    dirs = {c: os.path.join(OUTPUT_DIR, f"{split_name}_flat", c) for c in classes}
    balanced = balance_three(dirs)
    print(f"{split_name}: balanced to {balanced} per class")

print("Done. Data ready in:", OUTPUT_DIR)