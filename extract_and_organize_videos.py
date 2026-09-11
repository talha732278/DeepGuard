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

# --- Config: paths matching FaceForensics++'s official folder structure ---
REAL_VIDEOS_DIR = "video_datasets/FaceForensics/original_sequences/youtube/c23/videos"
FAKE_DIRS = [
    "video_datasets/FaceForensics/manipulated_sequences/Deepfakes/c23/videos",
    "video_datasets/FaceForensics/manipulated_sequences/FaceSwap/c23/videos",
]
OUTPUT_DIR = "video_frames_flat"

os.makedirs(f"{OUTPUT_DIR}/real", exist_ok=True)
os.makedirs(f"{OUTPUT_DIR}/fake", exist_ok=True)

# --- Process real videos ---
real_video_count = 0
for filename in os.listdir(REAL_VIDEOS_DIR):
    if filename.endswith(".mp4"):
        video_path = os.path.join(REAL_VIDEOS_DIR, filename)
        frames_saved = extract_frames(video_path, f"{OUTPUT_DIR}/real_temp/{filename}")
        real_video_count += 1
        if real_video_count % 50 == 0:
            print(f"Real videos processed: {real_video_count}")

# --- Process fake videos (both Deepfakes and FaceSwap combined) ---
fake_video_count = 0
for fake_dir in FAKE_DIRS:
    for filename in os.listdir(fake_dir):
        if filename.endswith(".mp4"):
            video_path = os.path.join(fake_dir, filename)
            frames_saved = extract_frames(video_path, f"{OUTPUT_DIR}/fake_temp/{filename}")
            fake_video_count += 1
            if fake_video_count % 50 == 0:
                print(f"Fake videos processed: {fake_video_count}")

print(f"Done extracting. Real videos: {real_video_count}, Fake videos: {fake_video_count}")

# --- Flatten into final structure ImageFolder expects ---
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

real_flat_count = flatten_frames(f"{OUTPUT_DIR}/real_temp", f"{OUTPUT_DIR}/real")
fake_flat_count = flatten_frames(f"{OUTPUT_DIR}/fake_temp", f"{OUTPUT_DIR}/fake")

print(f"Flattened: {real_flat_count} real frames, {fake_flat_count} fake frames")
print(f"Final training data ready in: {OUTPUT_DIR}/real and {OUTPUT_DIR}/fake")