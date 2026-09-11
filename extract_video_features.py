"""
Phase 2: extract per-frame CNN features (frozen backbone) for every video in
video_frames_v2_clean's train/val splits, grouped into per-video sequences.
Used to train a small temporal (GRU) classifier on top, instead of naively
averaging independent per-frame predictions.

Uses checkpoints_video_v2/best_model.pth (the whole-frame baseline currently
in production) as the frozen feature extractor, so the only new variable
being tested is "temporal aggregation" vs "naive averaging" — not a
different backbone.
"""
import os
import time

import torch
import torch.nn as nn
from PIL import Image
from torch.utils.data import DataLoader, Dataset
from torchvision import models, transforms

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
CLASSES = ["deepfake", "faceswap", "real"]
SRC = "video_frames_v2_clean"

transform = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
])


def build_feature_extractor():
    model = models.resnet18(weights=None)
    model.fc = nn.Sequential(nn.Dropout(0.5), nn.Linear(model.fc.in_features, 3))
    model.load_state_dict(torch.load("checkpoints_video_v2/best_model.pth", map_location=device))
    model.fc = nn.Identity()  # strip classifier head -> 512-dim pooled features
    model.to(device)
    model.eval()
    return model


class FrameListDataset(Dataset):
    def __init__(self, items):
        self.items = items  # list of (video_key, class_idx, frame_idx, path)

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        video_key, class_idx, frame_idx, path = self.items[i]
        img = Image.open(path).convert("RGB")
        return transform(img), video_key, class_idx, frame_idx


def collect_items(split):
    items = []
    for class_idx, cls in enumerate(CLASSES):
        class_dir = os.path.join(SRC, split, cls)
        for video_folder in sorted(os.listdir(class_dir)):
            video_dir = os.path.join(class_dir, video_folder)
            if not os.path.isdir(video_dir):
                continue
            video_key = f"{cls}/{video_folder}"
            for fname in sorted(os.listdir(video_dir)):
                if not fname.startswith("frame_"):
                    continue
                frame_idx = int(fname.split("_")[1].split(".")[0])
                items.append((video_key, class_idx, frame_idx, os.path.join(video_dir, fname)))
    return items


def extract_split(split, extractor, batch_size=32):
    items = collect_items(split)
    print(f"{split}: {len(items)} frames across videos")
    dataset = FrameListDataset(items)
    loader = DataLoader(dataset, batch_size=batch_size, shuffle=False, num_workers=0)

    per_video_frames = {}  # video_key -> {frame_idx: feature_tensor}
    per_video_class = {}

    t0 = time.time()
    seen = 0
    with torch.no_grad():
        for images, video_keys, class_idxs, frame_idxs in loader:
            images = images.to(device)
            feats = extractor(images).cpu()  # [B, 512]
            for feat, vk, ci, fi in zip(feats, video_keys, class_idxs.tolist(), frame_idxs.tolist()):
                per_video_frames.setdefault(vk, {})[fi] = feat
                per_video_class[vk] = ci
            seen += images.size(0)
            if seen % 1000 < batch_size:
                print(f"  {seen}/{len(items)} frames done ({time.time()-t0:.0f}s elapsed)", flush=True)

    sequences = []
    labels = []
    video_keys_out = []
    for vk, frame_dict in per_video_frames.items():
        ordered = [frame_dict[i] for i in sorted(frame_dict.keys())]
        seq = torch.stack(ordered)  # [n_frames, 512]
        # Pad/truncate to exactly 10 frames (repeat last frame if short).
        if seq.size(0) < 10:
            pad = seq[-1:].repeat(10 - seq.size(0), 1)
            seq = torch.cat([seq, pad], dim=0)
        elif seq.size(0) > 10:
            seq = seq[:10]
        sequences.append(seq)
        labels.append(per_video_class[vk])
        video_keys_out.append(vk)

    sequences = torch.stack(sequences)  # [n_videos, 10, 512]
    labels = torch.tensor(labels, dtype=torch.long)
    print(f"{split}: {sequences.shape[0]} video sequences extracted in {time.time()-t0:.0f}s")
    return sequences, labels, video_keys_out


def main():
    extractor = build_feature_extractor()
    for split in ["train", "val"]:
        sequences, labels, video_keys = extract_split(split, extractor)
        torch.save(
            {"sequences": sequences, "labels": labels, "video_keys": video_keys, "classes": CLASSES},
            f"video_features_{split}.pt",
        )
        print(f"Saved video_features_{split}.pt")


if __name__ == "__main__":
    main()
