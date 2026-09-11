import cv2
import os

def extract_frames(video_path, output_dir, every_n_frames=15, max_frames=10):
    os.makedirs(output_dir, exist_ok=True)
    cap = cv2.VideoCapture(video_path)
    frame_count = 0
    saved_count = 0
    while saved_count < max_frames:
        ret, frame = cap.read()
        if not ret:
            break
        if frame_count % every_n_frames == 0:
            cv2.imwrite(os.path.join(output_dir, f"frame_{saved_count}.jpg"), frame)
            saved_count += 1
        frame_count += 1
    cap.release()
    return saved_count

REAL_DIR = "video_datasets/DeepAction/real"
FAKE_DIR = "video_datasets/DeepAction/fake"
OUTPUT_DIR = "video_frames_synthetic"

os.makedirs(f"{OUTPUT_DIR}/real_temp", exist_ok=True)
os.makedirs(f"{OUTPUT_DIR}/fake_temp", exist_ok=True)

real_count = 0
for filename in os.listdir(REAL_DIR):
    if filename.endswith(".mp4"):
        video_path = os.path.join(REAL_DIR, filename)
        extract_frames(video_path, f"{OUTPUT_DIR}/real_temp/{filename}")
        real_count += 1
        if real_count % 50 == 0:
            print(f"Real videos processed: {real_count}")

fake_count = 0
for filename in os.listdir(FAKE_DIR):
    if filename.endswith(".mp4"):
        video_path = os.path.join(FAKE_DIR, filename)
        extract_frames(video_path, f"{OUTPUT_DIR}/fake_temp/{filename}")
        fake_count += 1
        if fake_count % 50 == 0:
            print(f"Fake videos processed: {fake_count}")

print(f"Done. Real: {real_count}, Fake: {fake_count}")

# --- Flatten into final structure ---
import shutil

def flatten_frames(source_dir, dest_dir):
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

real_flat = flatten_frames(f"{OUTPUT_DIR}/real_temp", f"{OUTPUT_DIR}/real")
fake_flat = flatten_frames(f"{OUTPUT_DIR}/fake_temp", f"{OUTPUT_DIR}/fake")

print(f"Flattened: {real_flat} real frames, {fake_flat} fake frames")