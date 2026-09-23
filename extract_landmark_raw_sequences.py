"""
One more variant: instead of 11 hand-crafted geometric ratios (which may
discard useful information), feed the GRU the raw (x, y) positions of all
478 landmarks, normalized for translation (nose-tip-centered) and scale
(divided by interocular distance) so it's still pose/scale invariant but
loses none of the hand-picked-feature information loss.

Output: {train,val}_landmark_raw_sequences.pt
  sequences [n_videos, 10, 478*2], labels, video_keys, classes
"""
import os
import time

import cv2
import mediapipe as mp
import numpy as np
import torch
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision

CLASSES = ["deepfake", "faceswap", "real"]
SRC = "video_frames_v2_clean"
MODEL_PATH = "checkpoints/face_landmarker.task"
NOSE_TIP = 1
LEFT_EYE_OUTER, RIGHT_EYE_INNER = 33, 263
N_LANDMARKS = 478
N_FEATURES = N_LANDMARKS * 2


def build_landmarker():
    base_options = mp_python.BaseOptions(model_asset_path=MODEL_PATH)
    options = vision.FaceLandmarkerOptions(
        base_options=base_options, running_mode=vision.RunningMode.IMAGE, num_faces=1,
    )
    return vision.FaceLandmarker.create_from_options(options)


def normalized_landmarks(landmarks):
    pts = np.array([[lm.x, lm.y] for lm in landmarks], dtype=np.float32)
    center = pts[NOSE_TIP]
    scale = np.linalg.norm(pts[LEFT_EYE_OUTER] - pts[RIGHT_EYE_INNER])
    scale = max(scale, 1e-6)
    return ((pts - center) / scale).reshape(-1)  # [478*2]


def collect_items(split):
    items = []
    for class_idx, cls in enumerate(CLASSES):
        class_dir = os.path.join(SRC, split, cls)
        for video_folder in sorted(os.listdir(class_dir)):
            video_dir = os.path.join(class_dir, video_folder)
            if not os.path.isdir(video_dir):
                continue
            video_key = f"{cls}/{video_folder}"
            frame_paths = []
            for fname in sorted(os.listdir(video_dir)):
                if not fname.startswith("frame_"):
                    continue
                frame_idx = int(fname.split("_")[1].split(".")[0])
                frame_paths.append((frame_idx, os.path.join(video_dir, fname)))
            frame_paths.sort(key=lambda t: t[0])
            items.append((video_key, class_idx, frame_paths))
    return items


def extract_split(split, landmarker):
    items = collect_items(split)
    print(f"{split}: {len(items)} videos", flush=True)

    sequences, labels, video_keys_out = [], [], []
    t0 = time.time()

    for vi, (video_key, class_idx, frame_paths) in enumerate(items):
        feats_seq = []
        last_valid = None
        for _, path in frame_paths:
            img = cv2.imread(path)
            img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=img_rgb)
            result = landmarker.detect(mp_image)
            if result.face_landmarks:
                feats = normalized_landmarks(result.face_landmarks[0])
                last_valid = feats
            else:
                feats = last_valid if last_valid is not None else np.zeros(N_FEATURES, dtype=np.float32)
            feats_seq.append(feats)

        first_valid = next((f for f in feats_seq if f is not None), None)
        if first_valid is not None:
            feats_seq = [f if f is not None else first_valid for f in feats_seq]

        seq = np.stack(feats_seq)
        if seq.shape[0] < 10:
            pad = np.repeat(seq[-1:], 10 - seq.shape[0], axis=0)
            seq = np.concatenate([seq, pad], axis=0)
        elif seq.shape[0] > 10:
            seq = seq[:10]

        sequences.append(seq)
        labels.append(class_idx)
        video_keys_out.append(video_key)

        if (vi + 1) % 100 == 0 or (vi + 1) == len(items):
            print(f"  {vi + 1}/{len(items)} videos ({time.time() - t0:.0f}s elapsed)", flush=True)

    sequences = torch.from_numpy(np.stack(sequences)).float()
    labels = torch.tensor(labels, dtype=torch.long)
    print(f"{split}: {sequences.shape[0]} sequences in {time.time() - t0:.0f}s", flush=True)
    return sequences, labels, video_keys_out


def main():
    landmarker = build_landmarker()
    for split in ["train", "val"]:
        sequences, labels, video_keys = extract_split(split, landmarker)
        torch.save(
            {"sequences": sequences, "labels": labels, "video_keys": video_keys, "classes": CLASSES},
            f"{split}_landmark_raw_sequences.pt",
        )
        print(f"Saved {split}_landmark_raw_sequences.pt", flush=True)


if __name__ == "__main__":
    main()
