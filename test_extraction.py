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

# Test with your existing local video first (no download needed)
test_video = "video_data/real/real_0.mp4"
count = extract_frames(test_video, "test_extract_output")
print(f"Extracted {count} frames from local test video")