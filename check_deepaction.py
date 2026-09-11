from huggingface_hub import list_repo_files, hf_hub_download
import os

REPO_ID = "faridlab/deepaction_v1"
OUTPUT_DIR = "video_datasets/DeepAction"

os.makedirs(f"{OUTPUT_DIR}/real", exist_ok=True)
os.makedirs(f"{OUTPUT_DIR}/fake", exist_ok=True)

files = list_repo_files(REPO_ID, repo_type="dataset")
video_files = [f for f in files if f.endswith(".mp4")]

real_files = [f for f in video_files if f.startswith("Pexels/")]
fake_files = [f for f in video_files if not f.startswith("Pexels/")]

print(f"Real videos available: {len(real_files)}")
print(f"Fake (AI-generated) videos available: {len(fake_files)}")

MAX_PER_CLASS = 300  # adjust based on how much you want

def download_set(file_list, dest_folder, label):
    count = 0
    for f in file_list[:MAX_PER_CLASS]:
        try:
            local_path = hf_hub_download(repo_id=REPO_ID, repo_type="dataset", filename=f)
            dest_filename = f.replace("/", "_")
            dest_path = os.path.join(dest_folder, dest_filename)
            import shutil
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