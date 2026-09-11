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
            frame_path = os.path.join(output_dir, f"frame_{saved_count}.jpg")
            cv2.imwrite(frame_path, frame)
            saved_count += 1
        frame_count += 1

    cap.release()
    return saved_count

# Process all real videos
real_dir = "video_data/real"
for filename in os.listdir(real_dir):
    video_path = os.path.join(real_dir, filename)
    output_dir = f"video_frames/real/{filename}"
    count = extract_frames(video_path, output_dir)
    print(f"Extracted {count} frames from {filename}")

# Process all fake videos
fake_dir = "video_data/fake"
for filename in os.listdir(fake_dir):
    video_path = os.path.join(fake_dir, filename)
    output_dir = f"video_frames/fake/{filename}"
    count = extract_frames(video_path, output_dir)
    print(f"Extracted {count} frames from {filename}")

print("Done extracting frames.")