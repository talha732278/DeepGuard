import os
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

real_count = flatten_frames("video_frames/real", "video_frames_flat/real")
fake_count = flatten_frames("video_frames/fake", "video_frames_flat/fake")

print(f"Flattened {real_count} real frames and {fake_count} fake frames")