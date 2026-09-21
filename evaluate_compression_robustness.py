"""
Compression-robustness eval.

Real-world uploads are rarely pristine — WhatsApp, Instagram, and screenshot
sharing all re-compress images (and video frames) before a user ever uploads
them, which destroys some of the high-frequency detail these models look at.
This script measures how much each production model's accuracy actually
degrades as JPEG compression increases, using a fixed stratified subsample of
the exact held-out val splits evaluate_models.py uses (never images/frames
the model trained on) — subsampled (not the full val set) purely to keep this
CPU-only sweep's runtime bounded; the same subsample is reused across every
quality level so the accuracy-vs-quality trend isn't confounded by different
images being compared at each step.

Video frames are re-compressed as JPEG per-frame rather than re-encoding the
whole container at a target bitrate: the video models classify per-frame
features (see backend/main.py's extract_frames_from_video), so a per-frame
JPEG pass is a faithful proxy for "this frame went through a lossy
recompression pass" without needing an ffmpeg dependency.
"""
import io
import json
import os
import random

from PIL import Image
from torch.utils.data import DataLoader, Subset
from torchvision import datasets, transforms

from evaluate_models import BATCH_SIZE, ManifestDataset, load_model, run_eval

QUALITY_LEVELS = [None, 90, 70, 50, 30, 10]  # None = uncompressed baseline
SEED = 42
MAX_PER_CLASS = 300  # caps runtime on a CPU-only machine; still a real, adequately-sized measurement


def recompress_jpeg(pil_image, quality):
    buf = io.BytesIO()
    pil_image.convert("RGB").save(buf, format="JPEG", quality=quality)
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def make_transform(quality):
    ops = []
    if quality is not None:
        ops.append(transforms.Lambda(lambda img: recompress_jpeg(img, quality)))
    ops += [
        transforms.Resize((224, 224)),
        transforms.ToTensor(),
        transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
    ]
    return transforms.Compose(ops)


def subsample_manifest(samples, max_per_class):
    by_class = {}
    for path, label in samples:
        by_class.setdefault(label, []).append((path, label))
    rng = random.Random(SEED)
    subsampled = []
    for label, items in sorted(by_class.items()):
        rng.shuffle(items)
        subsampled.extend(items[:max_per_class])
    return subsampled


def subsample_folder_indices(targets, max_per_class):
    by_class = {}
    for idx, label in enumerate(targets):
        by_class.setdefault(label, []).append(idx)
    rng = random.Random(SEED)
    indices = []
    for label, idxs in sorted(by_class.items()):
        rng.shuffle(idxs)
        indices.extend(idxs[:max_per_class])
    return indices


def manifest_loader(split_path, quality, which="val_samples"):
    with open(split_path) as f:
        split = json.load(f)
    samples = subsample_manifest(split[which], MAX_PER_CLASS)
    ds = ManifestDataset(samples, make_transform(quality))
    return DataLoader(ds, batch_size=BATCH_SIZE, shuffle=False, num_workers=0), split["classes"]


def folder_loader(folder, quality):
    ds = datasets.ImageFolder(folder, transform=make_transform(quality))
    indices = subsample_folder_indices(ds.targets, MAX_PER_CLASS)
    subset = Subset(ds, indices)
    return DataLoader(subset, batch_size=BATCH_SIZE, shuffle=False, num_workers=0), ds.classes


def sweep(name, model, loader_fn):
    print(f"\n=== {name} ===", flush=True)
    results = []
    for q in QUALITY_LEVELS:
        print(f"  running quality={q!s:>12} ...", flush=True)
        loader, classes = loader_fn(q)
        res = run_eval(model, loader, classes)
        res["jpeg_quality"] = q if q is not None else "uncompressed"
        results.append(res)
        print(f"  quality={res['jpeg_quality']!s:>12}: n={res['n_samples']} accuracy={res['accuracy_pct']}%  roc_auc={res['roc_auc']}", flush=True)
    return results


def main():
    all_results = {}

    image_split_file = "checkpoints/image_model_split.json"
    if os.path.exists("checkpoints/best_model.pth") and os.path.exists(image_split_file):
        model = load_model("checkpoints/best_model.pth", 2)
        all_results["image_model"] = sweep(
            "Image AI-generation detector",
            model,
            lambda q: manifest_loader(image_split_file, q),
        )
    else:
        print("SKIPPED image model — checkpoint or split file not found", flush=True)

    manip_val_dir = "video_frames_v2_clean/val_flat"
    if os.path.exists("checkpoints_video_v2/best_model.pth") and os.path.isdir(manip_val_dir):
        model = load_model("checkpoints_video_v2/best_model.pth", 3)
        all_results["manipulation_model_v2"] = sweep(
            "Deepfake/face-swap video detector (per-frame)",
            model,
            lambda q: folder_loader(manip_val_dir, q),
        )
    else:
        print(f"SKIPPED manipulation model — {manip_val_dir} or checkpoint not found", flush=True)

    synth_val_dir = "video_frames_synthetic_clean/val_flat"
    if os.path.exists("checkpoints_video_synthetic/best_model.pth") and os.path.isdir(synth_val_dir):
        model = load_model("checkpoints_video_synthetic/best_model.pth", 2)
        all_results["synthetic_model"] = sweep(
            "AI-generated video detector (per-frame)",
            model,
            lambda q: folder_loader(synth_val_dir, q),
        )
    else:
        print(f"SKIPPED synthetic model — {synth_val_dir} or checkpoint not found", flush=True)

    with open("compression_eval_results.json", "w") as f:
        json.dump(all_results, f, indent=2)
    print("\nSaved full results to compression_eval_results.json", flush=True)


if __name__ == "__main__":
    main()
