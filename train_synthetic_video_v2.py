"""Retrain the AI-generated-video detector on DeepAction + AVGen-Bench +
GenVidBench (+ real camera footage from FaceForensics++ / Celeb-DF++).

Fixes over train_synthetic_video_model.py:
- No frame-level random_split. Every dataset is already split per video (by
  prompt / source video) into train/ and val/, so a video's frames never
  appear on both sides.
- Square crop before resizing. GenVidBench's real clips are 16:9 while several
  generators output square video; a plain Resize((224, 224)) would let the
  model separate the classes by aspect-ratio distortion alone.
- Random downscale + JPEG re-compression on BOTH classes, so resolution and
  compression level stop being a "sharp = real" shortcut.
- Class- and source-balanced sampling, so 43k GenVidBench fakes don't drown
  out the smaller generators and the 16k vript clips don't define "real".
- Validation reports per-source and video-level (mean softmax) accuracy, and
  early stopping uses video-level balanced accuracy.

Class indices match the production model: 0 = fake (AI-generated), 1 = real.

Usage: python train_synthetic_video_v2.py [CHECKPOINT_DIR] [EPOCHS]
       (set FRAMES_ROOT to read the frame folders from another drive)
"""
import io
import json
import math
import os
import random
import sys
import time
from collections import defaultdict

import torch
import torch.nn as nn
from PIL import Image
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler
from torchvision import models, transforms

SEED = 42
FAKE, REAL = 0, 1

# (root, class folder -> label, how to name the source from a video folder)
SOURCES = [
    ("video_frames_genvidbench", {"fake": FAKE, "real": REAL}, "prefix"),
    ("video_frames_avgen", {"fake": FAKE}, "prefix"),
    ("video_frames_synthetic_clean", {"fake": FAKE, "real": REAL}, "deepaction"),
    # Real camera footage only: the manipulated classes are face-swaps, not
    # AI-generated video, so they don't belong to either class here.
    ("video_frames_v2_clean", {"real": REAL}, "ffpp"),
    ("video_frames_celebdfpp", {"real": REAL}, "prefix"),
]


def source_name(root, video, rule):
    if rule == "ffpp":
        return "FF++-real"
    if rule == "deepaction":
        for i, ch in enumerate(video):
            if ch == "_" or ch.isdigit():
                return "DA-" + video[:i]
        return "DA-" + video
    name = video.split("__")[0]
    if root == "video_frames_avgen":
        return "AVGen-" + name
    return name


# Optional faster copy of the frame folders (e.g. on an SSD when the repo
# lives on a hard drive); folder names below it must match SOURCES.
FRAMES_ROOT = os.environ.get("FRAMES_ROOT", ".")


def index_split(split):
    """Returns a list of (frame_path, label, source, video_key)."""
    items = []
    for root, classes, rule in SOURCES:
        for cls, label in classes.items():
            cdir = os.path.join(FRAMES_ROOT, root, split, cls)
            if not os.path.isdir(cdir):
                continue
            for video in sorted(os.listdir(cdir)):
                vdir = os.path.join(cdir, video)
                if not os.path.isdir(vdir):
                    continue
                src = source_name(root, video, rule)
                key = f"{root}/{cls}/{video}"
                for f in sorted(os.listdir(vdir)):
                    if f.lower().endswith((".jpg", ".jpeg", ".png")):
                        items.append((os.path.join(vdir, f), label, src, key))
    return items


class SquareCrop:
    """Crops a square whose side is a random fraction of the short side
    (train) or exactly the short side, centered (val)."""

    def __init__(self, train):
        self.train = train

    def __call__(self, img):
        w, h = img.size
        short = min(w, h)
        if self.train:
            side = int(short * random.uniform(0.6, 1.0))
            x = random.randint(0, w - side)
            y = random.randint(0, h - side)
        else:
            side = short
            x, y = (w - side) // 2, (h - side) // 2
        return img.crop((x, y, x + side, y + side))


class Degrade:
    """Random downscale and/or JPEG re-encode, applied to both classes."""

    def __call__(self, img):
        if random.random() < 0.5:
            w, h = img.size
            s = random.uniform(0.35, 1.0)
            img = img.resize((max(32, int(w * s)), max(32, int(h * s))),
                             Image.BILINEAR).resize((w, h), Image.BILINEAR)
        if random.random() < 0.5:
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=random.randint(30, 95))
            buf.seek(0)
            img = Image.open(buf).convert("RGB")
        return img


NORMALIZE = transforms.Normalize(mean=[0.485, 0.456, 0.406],
                                 std=[0.229, 0.224, 0.225])

TRAIN_TF = transforms.Compose([
    SquareCrop(train=True),
    transforms.Resize((224, 224)),
    Degrade(),
    transforms.RandomHorizontalFlip(),
    transforms.ColorJitter(brightness=0.1, contrast=0.1, saturation=0.1),
    transforms.ToTensor(),
    NORMALIZE,
])

# Must match inference for this model (backend/main.py).
VAL_TF = transforms.Compose([
    SquareCrop(train=False),
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    NORMALIZE,
])


class FrameDataset(Dataset):
    def __init__(self, items, tf):
        self.items = items
        self.tf = tf

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        path, label, _, _ = self.items[i]
        img = Image.open(path).convert("RGB")
        return self.tf(img), label, i


def balanced_weights(items):
    """Half the draws per class; within a class, each source gets a share
    proportional to sqrt(its frame count), so big sources still dominate a
    bit but small generators are seen far more often than their raw size."""
    by = defaultdict(int)
    for _, label, src, _ in items:
        by[(label, src)] += 1
    share = {}
    for label in (FAKE, REAL):
        srcs = {s: n for (l, s), n in by.items() if l == label}
        tot = sum(math.sqrt(n) for n in srcs.values())
        for s, n in srcs.items():
            share[(label, s)] = 0.5 * math.sqrt(n) / tot
    return [share[(l, s)] / by[(l, s)] for _, l, s, _ in items], share


def cap_videos(items, per_source, rng):
    """Keeps at most `per_source` videos per source (for fast per-epoch val)."""
    vids = defaultdict(set)
    for _, _, src, key in items:
        vids[src].add(key)
    keep = set()
    for src, keys in vids.items():
        keys = sorted(keys)
        rng.shuffle(keys)
        keep.update(keys[:per_source])
    return [it for it in items if it[3] in keep]


def evaluate(model, loader, items, device):
    model.eval()
    fake_prob = [0.0] * len(items)
    with torch.no_grad(), torch.autocast(device.type, enabled=device.type == "cuda"):
        for x, _, idx in loader:
            x = x.to(device, non_blocking=True).to(memory_format=torch.channels_last)
            p = torch.softmax(model(x).float(), dim=1)[:, FAKE].cpu().tolist()
            for i, v in zip(idx.tolist(), p):
                fake_prob[i] = v

    frame_ok = defaultdict(lambda: [0, 0])
    vids = defaultdict(list)
    for (path, label, src, key), p in zip(items, fake_prob):
        pred = FAKE if p > 0.5 else REAL
        frame_ok[src][0] += pred == label
        frame_ok[src][1] += 1
        vids[key].append((p, label, src))

    video_ok = defaultdict(lambda: [0, 0])
    class_ok = {FAKE: [0, 0], REAL: [0, 0]}
    for key, ps in vids.items():
        mean = sum(p for p, _, _ in ps) / len(ps)
        label, src = ps[0][1], ps[0][2]
        ok = (FAKE if mean > 0.5 else REAL) == label
        video_ok[src][0] += ok
        video_ok[src][1] += 1
        class_ok[label][0] += ok
        class_ok[label][1] += 1

    def pct(a):
        return round(100 * a[0] / max(1, a[1]), 2)

    return {
        "video_balanced_acc": round((pct(class_ok[FAKE]) + pct(class_ok[REAL])) / 2, 2),
        "video_fake_acc": pct(class_ok[FAKE]),
        "video_real_acc": pct(class_ok[REAL]),
        "n_videos": {"fake": class_ok[FAKE][1], "real": class_ok[REAL][1]},
        "per_source_video_acc": {s: [pct(v), v[1]] for s, v in sorted(video_ok.items())},
        "per_source_frame_acc": {s: [pct(v), v[1]] for s, v in sorted(frame_ok.items())},
    }


def print_report(r):
    print(f"  video balanced acc {r['video_balanced_acc']}% "
          f"(fake {r['video_fake_acc']}%, real {r['video_real_acc']}%, n={r['n_videos']})")
    for s, (acc, n) in r["per_source_video_acc"].items():
        print(f"    {s:28s} {acc:6.2f}%  (n={n})")


def main():
    ckpt_dir = sys.argv[1] if len(sys.argv) > 1 else "checkpoints_video_synthetic_v2"
    epochs = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    os.makedirs(ckpt_dir, exist_ok=True)

    random.seed(SEED)
    torch.manual_seed(SEED)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print("Using device:", device)

    train_items = index_split("train")
    val_items = index_split("val")
    weights, share = balanced_weights(train_items)
    print(f"Train frames: {len(train_items)}, val frames: {len(val_items)}")
    for (label, src), s in sorted(share.items()):
        print(f"  {'fake' if label == FAKE else 'real'} {src:28s} draw share {100*s:5.2f}%")

    quick_val = cap_videos(val_items, 400, random.Random(SEED))
    print(f"Per-epoch val: {len(quick_val)} frames (<=400 videos/source); "
          f"full val at the end.")

    BATCH = 128 if device.type == "cuda" else 16
    WORKERS = 10 if device.type == "cuda" else 0
    SAMPLES_PER_EPOCH = 80_000
    PATIENCE = 4

    gen = torch.Generator().manual_seed(SEED)
    sampler = WeightedRandomSampler(weights, SAMPLES_PER_EPOCH, replacement=True, generator=gen)
    train_loader = DataLoader(FrameDataset(train_items, TRAIN_TF), batch_size=BATCH,
                              sampler=sampler, num_workers=WORKERS, pin_memory=True,
                              persistent_workers=WORKERS > 0)

    def val_loader(items):
        return DataLoader(FrameDataset(items, VAL_TF), batch_size=256, shuffle=False,
                          num_workers=WORKERS, pin_memory=True)

    quick_loader = val_loader(quick_val)

    model = models.resnet18(weights=models.ResNet18_Weights.DEFAULT)
    model.fc = nn.Sequential(nn.Dropout(0.5), nn.Linear(model.fc.in_features, 2))
    model = model.to(device).to(memory_format=torch.channels_last)

    criterion = nn.CrossEntropyLoss()
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-4, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)
    scaler = torch.amp.GradScaler(enabled=device.type == "cuda")

    history = []
    best, best_epoch, stale = -1.0, -1, 0
    for epoch in range(epochs):
        model.train()
        t0 = time.time()
        loss_sum, correct, total = 0.0, 0, 0
        for x, y, _ in train_loader:
            x = x.to(device, non_blocking=True).to(memory_format=torch.channels_last)
            y = y.to(device, non_blocking=True)
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast(device.type, enabled=device.type == "cuda"):
                out = model(x)
                loss = criterion(out, y)
            scaler.scale(loss).backward()
            scaler.step(optimizer)
            scaler.update()
            loss_sum += loss.item() * y.size(0)
            correct += (out.argmax(1) == y).sum().item()
            total += y.size(0)
        scheduler.step()

        r = evaluate(model, quick_loader, quick_val, device)
        mins = (time.time() - t0) / 60
        print(f"Epoch {epoch+1}/{epochs} | loss {loss_sum/total:.4f} | "
              f"train acc {100*correct/total:.2f}% | {mins:.1f} min")
        print_report(r)
        history.append({"epoch": epoch + 1, "train_loss": loss_sum / total,
                        "train_acc": 100 * correct / total, "val": r})

        if r["video_balanced_acc"] > best:
            best, best_epoch, stale = r["video_balanced_acc"], epoch + 1, 0
            torch.save(model.state_dict(), os.path.join(ckpt_dir, "best_model.pth"))
            print(f"  -> new best ({best}%)")
        else:
            stale += 1
            if stale >= PATIENCE:
                print(f"No improvement for {PATIENCE} epochs, stopping early.")
                break
        sys.stdout.flush()

    print(f"\nBest epoch {best_epoch} ({best}% quick-val). Full validation:")
    model.load_state_dict(torch.load(os.path.join(ckpt_dir, "best_model.pth"),
                                     map_location=device))
    full = evaluate(model, val_loader(val_items), val_items, device)
    print_report(full)
    with open(os.path.join(ckpt_dir, "train_results.json"), "w") as f:
        json.dump({"best_epoch": best_epoch, "history": history, "full_val": full,
                   "draw_share": {f"{'fake' if l == FAKE else 'real'}/{s}": v
                                  for (l, s), v in share.items()}}, f, indent=1)


if __name__ == "__main__":
    main()
