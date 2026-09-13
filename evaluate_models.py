"""
Phase 1 evaluation harness.

Runs every trained checkpoint against a held-out validation set and reports
accuracy / precision / recall / F1 / ROC-AUC / confusion matrix for each.

Where a checkpoint was trained on a video-level train/val split (no frame
leakage between train and val), we evaluate on that same val split.
Where a checkpoint was trained with a frame-level random split with no seed
saved, there is no way to reconstruct the original held-out set — those
results are labeled LEGACY / APPROXIMATE in the report because the "val"
frames evaluated here may overlap with frames the model saw during training,
which can inflate the numbers.
"""
import json
import os

import numpy as np
import torch
import torch.nn as nn
from PIL import Image
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    precision_recall_fscore_support,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from torch.utils.data import DataLoader, Dataset, Subset
from torchvision import datasets, models, transforms

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
SEED = 42
BATCH_SIZE = 32

transform = transforms.Compose(
    [
        transforms.Resize((224, 224)),
        transforms.ToTensor(),
        transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
    ]
)


def load_model(path, num_classes):
    model = models.resnet18(weights=None)
    model.fc = nn.Sequential(nn.Dropout(0.5), nn.Linear(model.fc.in_features, num_classes))
    model.load_state_dict(torch.load(path, map_location=device))
    model.to(device)
    model.eval()
    return model


class CleanClassImageFolder(datasets.ImageFolder):
    """ImageFolder that ignores any top-level subdirectory ending in _temp
    (leftover, non-flattened duplicate frame dumps found in video_frames_flat)."""

    def find_classes(self, directory):
        classes = sorted(
            e.name for e in os.scandir(directory) if e.is_dir() and not e.name.endswith("_temp")
        )
        class_to_idx = {cls_name: i for i, cls_name in enumerate(classes)}
        return classes, class_to_idx


def loader_from_folder(folder):
    """ImageFolder on a directory that already IS the val split."""
    dataset = datasets.ImageFolder(folder, transform=transform)
    loader = DataLoader(dataset, batch_size=BATCH_SIZE, shuffle=False, num_workers=0)
    return loader, dataset.classes


class ManifestDataset(Dataset):
    """Dataset over an exact, pre-saved list of (path, class_idx) samples —
    used to evaluate on precisely the held-out split a training run recorded,
    rather than re-deriving a split (which can't prove disjointness from
    what the model actually trained on)."""

    def __init__(self, samples, transform):
        self.samples = samples
        self.transform = transform

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, i):
        path, label = self.samples[i]
        image = Image.open(path).convert("RGB")
        if self.transform:
            image = self.transform(image)
        return image, label


def loader_from_split_file(split_path, which="val_samples"):
    """ImageFolder-equivalent loader built from a split file saved at
    training time (see train_model.py), guaranteeing eval runs on the exact
    images that were held out — not a fresh re-split of the same pool."""
    with open(split_path) as f:
        split = json.load(f)
    loader = DataLoader(
        ManifestDataset(split[which], transform), batch_size=BATCH_SIZE, shuffle=False, num_workers=0
    )
    return loader, split["classes"]


def loader_from_flat_pool(folder, val_fraction=0.2):
    """
    ImageFolder on a directory that has NEVER been split into train/val on
    disk. We carve out a fixed-seed stratified val slice for evaluation.
    NOTE: this does not guarantee these images were held out during the
    original training run, since that split's seed/indices were not saved.
    """
    dataset = CleanClassImageFolder(folder, transform=transform)
    targets = dataset.targets
    idx = np.arange(len(targets))
    _, val_idx = train_test_split(
        idx, test_size=val_fraction, random_state=SEED, stratify=targets
    )
    val_subset = Subset(dataset, val_idx.tolist())
    loader = DataLoader(val_subset, batch_size=BATCH_SIZE, shuffle=False, num_workers=0)
    return loader, dataset.classes


def run_eval(model, loader, class_names):
    all_labels, all_preds, all_probs = [], [], []
    with torch.no_grad():
        for images, labels in loader:
            images = images.to(device)
            probs = torch.softmax(model(images), dim=1).cpu().numpy()
            preds = probs.argmax(axis=1)
            all_labels.extend(labels.numpy().tolist() if hasattr(labels, "numpy") else list(labels))
            all_preds.extend(preds.tolist())
            all_probs.extend(probs.tolist())

    all_labels = np.array(all_labels)
    all_preds = np.array(all_preds)
    all_probs = np.array(all_probs)

    acc = accuracy_score(all_labels, all_preds)
    precision, recall, f1, _ = precision_recall_fscore_support(
        all_labels, all_preds, average="macro", zero_division=0
    )
    cm = confusion_matrix(all_labels, all_preds, labels=list(range(len(class_names)))).tolist()

    try:
        if len(class_names) == 2:
            roc_auc = roc_auc_score(all_labels, all_probs[:, 1])
        else:
            roc_auc = roc_auc_score(all_labels, all_probs, multi_class="ovr", average="macro")
        roc_auc = round(float(roc_auc), 4)
    except Exception as e:
        roc_auc = f"n/a ({e})"

    return {
        "n_samples": int(len(all_labels)),
        "classes": class_names,
        "accuracy_pct": round(float(acc) * 100, 2),
        "precision_macro_pct": round(float(precision) * 100, 2),
        "recall_macro_pct": round(float(recall) * 100, 2),
        "f1_macro_pct": round(float(f1) * 100, 2),
        "roc_auc": roc_auc,
        "confusion_matrix": cm,
    }


def main():
    results = {}

    # 1. Image model — checkpoints/best_model.pth (2-class: fake/real)
    # As of the 2026-09-13 retrain, train_model.py saves its exact seeded
    # train/val split to checkpoints/image_model_split.json, so eval here
    # runs on the precise held-out images — provably never seen in training.
    image_split_file = "checkpoints/image_model_split.json"
    if os.path.exists("checkpoints/best_model.pth") and os.path.exists(image_split_file):
        print(f"Evaluating: image model (checkpoints/best_model.pth) on saved val split ({image_split_file}) ...")
        model = load_model("checkpoints/best_model.pth", 2)
        loader, classes = loader_from_split_file(image_split_file, which="val_samples")
        res = run_eval(model, loader, classes)
        res["status"] = "CLEAN (evaluated on the exact seeded val split saved at training time)"
        results["image_model"] = res
        print(json.dumps(res, indent=2))
    elif os.path.exists("checkpoints/best_model.pth") and os.path.isdir("sample_data"):
        print("Evaluating: image model (checkpoints/best_model.pth) on sample_data ...")
        model = load_model("checkpoints/best_model.pth", 2)
        loader, classes = loader_from_flat_pool("sample_data")
        res = run_eval(model, loader, classes)
        res["status"] = "APPROXIMATE (val split not guaranteed disjoint from training data)"
        results["image_model"] = res
        print(json.dumps(res, indent=2))

    # 2. Legacy 2-class video model — archived, superseded by manipulation_model_v2
    legacy_ckpt = "archive/checkpoints_video/best_model.pth"
    if os.path.exists(legacy_ckpt) and os.path.isdir("video_frames_flat"):
        print(f"Evaluating: legacy video model ({legacy_ckpt}) on video_frames_flat ...")
        model = load_model(legacy_ckpt, 2)
        loader, classes = loader_from_flat_pool("video_frames_flat")
        res = run_eval(model, loader, classes)
        res["status"] = "LEGACY / APPROXIMATE (frame-level split, possible train/val leakage across frames of the same video)"
        results["legacy_video_model"] = res
        print(json.dumps(res, indent=2))

    # 3. Manipulation model (3-class: deepfake/faceswap/real) — checkpoints_video_v2
    manip_val_dir = "video_frames_v2_clean/val_flat"
    if os.path.exists("checkpoints_video_v2/best_model.pth") and os.path.isdir(manip_val_dir):
        print(f"Evaluating: manipulation model (checkpoints_video_v2/best_model.pth) on {manip_val_dir} ...")
        model = load_model("checkpoints_video_v2/best_model.pth", 3)
        loader, classes = loader_from_folder(manip_val_dir)
        res = run_eval(model, loader, classes)
        res["status"] = "CLEAN (video-level train/val split, no frame leakage)"
        results["manipulation_model_v2"] = res
        print(json.dumps(res, indent=2))
    else:
        print(f"SKIPPED manipulation model eval — {manip_val_dir} not found")

    # 4. Synthetic model (2-class: fake/real) — checkpoints_video_synthetic
    synth_val_dir = "video_frames_synthetic_clean/val_flat"
    if os.path.exists("checkpoints_video_synthetic/best_model.pth") and os.path.isdir(synth_val_dir):
        print(f"Evaluating: synthetic model (checkpoints_video_synthetic/best_model.pth) on {synth_val_dir} ...")
        model = load_model("checkpoints_video_synthetic/best_model.pth", 2)
        loader, classes = loader_from_folder(synth_val_dir)
        res = run_eval(model, loader, classes)
        res["status"] = "CLEAN (video-level train/val split, no frame leakage)"
        results["synthetic_model"] = res
        print(json.dumps(res, indent=2))
    else:
        print(f"SKIPPED synthetic model eval — {synth_val_dir} not found")

    with open("eval_results.json", "w") as f:
        json.dump(results, f, indent=2)
    print("\nSaved full results to eval_results.json")


if __name__ == "__main__":
    main()
