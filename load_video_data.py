from datasets import load_dataset, Video
from huggingface_hub import hf_hub_download
import os

os.makedirs("video_data/real", exist_ok=True)
os.makedirs("video_data/fake", exist_ok=True)

dataset = load_dataset("UniDataPro/deepfake-videos-dataset", streaming=True)
dataset = dataset.cast_column("video", Video(decode=False))

real_count = 0
fake_count = 0
max_per_class = 100
skipped = 0

iterator = iter(dataset["train"])

while real_count < max_per_class or fake_count < max_per_class:
    try:
        example = next(iterator)
    except StopIteration:
        print("Reached end of dataset.")
        break
    except Exception as e:
        print("Error getting next example:", repr(e))
        skipped += 1
        continue

    try:
        label = example["label"]
        hf_path = example["video"]["path"]

        # hf_path looks like: hf://datasets/REPO@REVISION/relative/file/path.mp4
        # We need just the part after the repo/revision to pass to hf_hub_download
        relative_path = hf_path.split("@")[1].split("/", 1)[1]  # correctly extracts "deepfake/1.mp4"

        downloaded_path = hf_hub_download(
            repo_id="UniDataPro/deepfake-videos-dataset",
            repo_type="dataset",
            filename=relative_path,
        )

        with open(downloaded_path, "rb") as f:
            video_bytes = f.read()

        if label == 1 and real_count < max_per_class:
            with open(f"video_data/real/real_{real_count}.mp4", "wb") as out:
                out.write(video_bytes)
            real_count += 1
        elif label == 0 and fake_count < max_per_class:
            with open(f"video_data/fake/fake_{fake_count}.mp4", "wb") as out:
                out.write(video_bytes)
            fake_count += 1

        print(f"Downloaded and saved: {relative_path} (label={label})")

    except Exception as e:
        print("Error processing example:", repr(e))
        skipped += 1
        continue

print(f"Saved {real_count} real and {fake_count} fake videos to video_data/")
print(f"Skipped {skipped} corrupted/unreadable examples")