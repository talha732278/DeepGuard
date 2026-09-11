from huggingface_hub import list_repo_files, hf_hub_download
import os
import shutil
import random

REPO_ID = "faridlab/deepaction_v1"
OUTPUT_DIR = "video_datasets/DeepAction"

os.makedirs(f"{OUTPUT_DIR}/real", exist_ok=True)
os.makedirs(f"{OUTPUT_DIR}/fake", exist_ok=True)

files = list_repo_files(REPO_ID, repo_type="dataset")
video_files = [f for f in files if f.endswith(".mp4")]

real_files = [f for f in video_files if f.startswith("Pexels/")]

MAX_PER_CLASS = 300

# Balanced sampling across all 6 generators
generators = ['BDAnimateDiffLightning', 'CogVideoX5B', 'RunwayML', 'StableDiffusion', 'Veo', 'VideoPoet']
per_generator = MAX_PER_CLASS // len(generators)

fake_files = []
for gen in generators:
    gen_files = [f for f in video_files if f.startswith(f"{gen}/")]
    random.shuffle(gen_files)
    fake_files.extend(gen_files[:per_generator])

print(f"Real videos available: {len(real_files)}")
print(f"Fake videos selected (balanced across generators): {len(fake_files)}")

def download_set(file_list, dest_folder, label):
    count = 0
    for f in file_list[:MAX_PER_CLASS]:
        try:
            local_path = hf_hub_download(repo_id=REPO_ID, repo_type="dataset", filename=f)
            dest_filename = f.replace("/", "_")
            dest_path = os.path.join(dest_folder, dest_filename)
            shutil.copy(local_path, dest_path)
            count += 1
            if count % 50 == 0:
                print(f"{label}: {count} downloaded")
        except Exception as e:
            print(f"Error downloading {f}: {e}")
    return count

real_count = download_set(real_files, f"{OUTPUT_DIR}/real", "Real")
fake_count = download_set(fake_files, f"{OUTPUT_DIR}/fake", "Fake")

print(f"Done. Real: {real_count}, Fake: {fake_count}")
