import os
import random

real_dir = "video_frames_synthetic/real"
fake_dir = "video_frames_synthetic/fake"

real_files = [f for f in os.listdir(real_dir) if os.path.isfile(os.path.join(real_dir, f))]
fake_files = [f for f in os.listdir(fake_dir) if os.path.isfile(os.path.join(fake_dir, f))]

print(f"Before balancing: {len(real_files)} real files, {len(fake_files)} fake files")

target_count = min(len(real_files), len(fake_files))

if len(real_files) > target_count:
    excess = random.sample(real_files, len(real_files) - target_count)
    for f in excess:
        os.remove(os.path.join(real_dir, f))

if len(fake_files) > target_count:
    excess = random.sample(fake_files, len(fake_files) - target_count)
    for f in excess:
        os.remove(os.path.join(fake_dir, f))

final_real = len([f for f in os.listdir(real_dir) if os.path.isfile(os.path.join(real_dir, f))])
final_fake = len([f for f in os.listdir(fake_dir) if os.path.isfile(os.path.join(fake_dir, f))])
print(f"After balancing: {final_real} real files, {final_fake} fake files")