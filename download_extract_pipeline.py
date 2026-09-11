from datasets import load_dataset, Video
from huggingface_hub import hf_hub_download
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

# --- Config ---
REPO_ID = "UniDataPro/deepfake-videos-dataset"  # swap for DeepSpeak repo id tomorrow
MAX_VIDEOS_PER_CLASS = 5  # small test run; increase on Kaggle tomorrow
FRAMES_OUTPUT_DIR = "video_frames_flat"

os.makedirs(f"{FRAMES_OUTPUT_DIR}/real", exist_ok=True)
os.makedirs(f"{FRAMES_OUTPUT_DIR}/fake", exist_ok=True)

dataset = load_dataset(REPO_ID, streaming=True)
dataset = dataset.cast_column("video", Video(decode=False))

real_count = 0
fake_count = 0
skipped = 0

iterator = iter(dataset["train"])

while real_count < MAX_VIDEOS_PER_CLASS or fake_count < MAX_VIDEOS_PER_CLASS:
    try:
        example = next(iterator)
    except StopIteration:
        print("Reached end of dataset.")
        break
    except Exception as e:
        print("Error getting example:", repr(e))
        skipped += 1
        continue

    try:
        label = example["label"]  # 1 = real, 0 = fake for this dataset
        hf_path = example["video"]["path"]
        relative_path = hf_path.split("@")[1].split("/", 1)[1]

        # Download the video temporarily
        downloaded_path = hf_hub_download(
            repo_id=REPO_ID, repo_type="dataset", filename=relative_path
        )

        # Decide destination folder
        class_name = "real" if label == 1 else "fake"
        count = real_count if label == 1 else fake_count

        if count < MAX_VIDEOS_PER_CLASS:
            output_dir = f"{FRAMES_OUTPUT_DIR}/{class_name}/video_{count}"
            num_frames = extract_frames(downloaded_path, output_dir)
            print(f"Video {relative_path} -> {num_frames} frames saved to {output_dir}")

            if label == 1:
                real_count += 1
            else:
                fake_count += 1

        # Delete the raw video immediately to save space — this is the key trick for Kaggle's 20GB limit
        os.remove(downloaded_path)

    except Exception as e:
        print("Error processing example:", repr(e))
        skipped += 1
        continue

print(f"Done. Processed {real_count} real and {fake_count} fake videos into frames.")
print(f"Skipped {skipped} problematic examples.")