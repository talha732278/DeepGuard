"""
Evaluates the two production VIDEO models — the deepfake/face-swap temporal
GRU and the AI-generated-video detector — against DF26 (video_datasets/DF26),
a benchmark of clips from 10 generators released 2026-09 (Grok Imagine,
Kling 3.0, Veo 3.1, Wan 2.6, HunyuanVideo 1.5, LTX 2.3, Wan 2.2) that neither
model has ever trained on.

This is evaluation only — DF26's license explicitly forbids training or
fine-tuning on it. The point is to measure the real cross-generator
generalization gap, not to improve the models.

Mirrors backend/main.py's exact inference logic (frame sampling, per-frame
CNN scoring, GRU sequence aggregation, median aggregation for the synthetic
model) rather than a re-approximated version, so results reflect actual
production behavior. Heatmap/Grad-CAM generation is skipped since only the
verdict is needed here.
"""
import argparse
import json
import os
from collections import defaultdict

import cv2
import numpy as np
import torch
import torch.nn as nn
from PIL import Image
from sklearn.metrics import accuracy_score, roc_auc_score
from torchvision import models as tv_models, transforms

DF26_DIR = "video_datasets/DF26"
PROGRESS_FILE = "df26_eval_progress.jsonl"
device = torch.device("cuda" if torch.cuda.is_available() else "cpu")


def load_progress():
    """Reads any already-computed per-clip results from a prior (possibly
    interrupted) run. Returns {path: {"generator": str|None, "dfp": float,
    "sfp": float}}. This machine has already lost eval progress to an
    interruption once — every clip's result is appended here as soon as
    it's computed, so a kill never costs more than the one in-flight clip."""
    progress = {}
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                progress[rec["path"]] = rec
    return progress

transform = transforms.Compose(
    [
        transforms.Resize((224, 224)),
        transforms.ToTensor(),
        transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
    ]
)

MANIPULATION_CLASSES = ["deepfake", "faceswap", "real"]


def load_model(path, num_classes):
    model = tv_models.resnet18(weights=None)
    model.fc = nn.Sequential(nn.Dropout(0.5), nn.Linear(model.fc.in_features, num_classes))
    model.load_state_dict(torch.load(path, map_location=device))
    model.to(device)
    model.eval()
    return model


def load_feature_extractor(path):
    model = tv_models.resnet18(weights=None)
    model.fc = nn.Sequential(nn.Dropout(0.5), nn.Linear(model.fc.in_features, 3))
    model.load_state_dict(torch.load(path, map_location=device))
    model.fc = nn.Identity()
    model.to(device)
    model.eval()
    return model


class TemporalClassifier(nn.Module):
    def __init__(self, input_size=512, hidden_size=128, num_classes=3):
        super().__init__()
        self.gru = nn.GRU(input_size, hidden_size, num_layers=1, batch_first=True)
        self.dropout = nn.Dropout(0.3)
        self.fc = nn.Linear(hidden_size, num_classes)

    def forward(self, x):
        _, h_n = self.gru(x)
        h = self.dropout(h_n.squeeze(0))
        return self.fc(h)


def extract_frames_from_video(path, max_frames=10):
    """Identical sampling strategy to backend/main.py: up to max_frames
    spread evenly across the whole clip."""
    cap = cv2.VideoCapture(path)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if total <= 0:
        frames = []
        count = 0
        while len(frames) < max_frames:
            ret, frame = cap.read()
            if not ret:
                break
            if count % 15 == 0:
                frames.append(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
            count += 1
        cap.release()
        return frames

    target_indices = set(np.linspace(0, total - 1, num=min(max_frames, total), dtype=int).tolist())
    frames = []
    idx = 0
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        if idx in target_indices:
            frames.append(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
        idx += 1
    cap.release()
    return frames


def deepfake_fake_prob(frames, manipulation_model, manipulation_feature_extractor, temporal_gru):
    """Same aggregation as backend's analyze_deepfake: per-frame CNN scores
    feed a 512-dim feature sequence (padded/truncated to 10) into the GRU.
    Returns P(not real) = P(deepfake) + P(faceswap) — DF26 has no
    faceswap-specific ground truth, so any non-"real" call counts as fake."""
    frame_features = []
    with torch.no_grad():
        for f in frames:
            tensor = transform(f).unsqueeze(0).to(device)
            frame_features.append(manipulation_feature_extractor(tensor).squeeze(0))

    feat_seq = torch.stack(frame_features)
    if feat_seq.size(0) < 10:
        pad = feat_seq[-1:].repeat(10 - feat_seq.size(0), 1)
        feat_seq = torch.cat([feat_seq, pad], dim=0)
    elif feat_seq.size(0) > 10:
        feat_seq = feat_seq[:10]

    with torch.no_grad():
        gru_probs = torch.softmax(temporal_gru(feat_seq.unsqueeze(0)), dim=1)[0]
    real_prob = gru_probs[MANIPULATION_CLASSES.index("real")].item()
    return 1 - real_prob


def synthetic_fake_prob(frames, synthetic_model):
    """Same aggregation as backend's analyze_ai_generated_video: median of
    per-frame P(fake) across the sampled frames."""
    synth_scores = []
    with torch.no_grad():
        for f in frames:
            tensor = transform(f).unsqueeze(0).to(device)
            probs = torch.softmax(synthetic_model(tensor), dim=1)[0]
            synth_scores.append(probs[0].item())
    return float(np.median(synth_scores))


def iter_df26_clips(limit_per_bucket=None):
    """Yields (path, generator_or_None) for every clip; generator is None
    for real clips. limit_per_bucket caps clips per real/generator bucket,
    for a fast smoke test."""
    real_dir = os.path.join(DF26_DIR, "real")
    count = 0
    for scenario in sorted(os.listdir(real_dir)):
        scen_dir = os.path.join(real_dir, scenario)
        for fn in sorted(os.listdir(scen_dir)):
            if fn.endswith(".mp4"):
                if limit_per_bucket and count >= limit_per_bucket:
                    break
                yield os.path.join(scen_dir, fn), None
                count += 1

    fake_dir = os.path.join(DF26_DIR, "fake")
    gen_counts = defaultdict(int)
    for scenario in sorted(os.listdir(fake_dir)):
        scen_dir = os.path.join(fake_dir, scenario)
        for generator in sorted(os.listdir(scen_dir)):
            gen_dir = os.path.join(scen_dir, generator)
            for fn in sorted(os.listdir(gen_dir)):
                if fn.endswith(".mp4"):
                    if limit_per_bucket and gen_counts[generator] >= limit_per_bucket:
                        continue
                    yield os.path.join(gen_dir, fn), generator
                    gen_counts[generator] += 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit-per-bucket", type=int, default=None, help="Cap clips per real/generator bucket, for a quick smoke test")
    args = parser.parse_args()

    print("Loading models...")
    manipulation_model = load_model("checkpoints_video_v2/best_model.pth", 3)
    manipulation_feature_extractor = load_feature_extractor("checkpoints_video_v2/best_model.pth")
    temporal_gru = TemporalClassifier(num_classes=3)
    temporal_gru.load_state_dict(torch.load("checkpoints_video_v2_temporal/best_model.pth", map_location=device))
    temporal_gru.to(device)
    temporal_gru.eval()
    synthetic_model = load_model("checkpoints_video_synthetic/best_model.pth", 2)

    clips = list(iter_df26_clips(args.limit_per_bucket))
    n_real = sum(1 for _, g in clips if g is None)
    print(f"Found {len(clips)} clips ({n_real} real, {len(clips) - n_real} fake across {len(set(g for _, g in clips if g))} generators)")

    progress = load_progress()
    already_done = sum(1 for path, _ in clips if path in progress)
    if already_done:
        print(f"Resuming: {already_done}/{len(clips)} clips already in {PROGRESS_FILE}, skipping those")

    skipped = 0
    progress_fh = open(PROGRESS_FILE, "a")
    processed_this_run = 0

    for i, (path, generator) in enumerate(clips):
        if path in progress:
            continue

        frames = extract_frames_from_video(path)
        if not frames:
            skipped += 1
            continue

        dfp = deepfake_fake_prob(frames, manipulation_model, manipulation_feature_extractor, temporal_gru)
        sfp = synthetic_fake_prob(frames, synthetic_model)

        rec = {"path": path, "generator": generator, "dfp": dfp, "sfp": sfp}
        progress[path] = rec
        progress_fh.write(json.dumps(rec) + "\n")
        progress_fh.flush()
        processed_this_run += 1

        if processed_this_run % 50 == 0:
            print(f"  processed {i+1}/{len(clips)} ({processed_this_run} new this run)", flush=True)

    progress_fh.close()
    print(f"\nDone. {processed_this_run} new this run, {already_done} resumed from prior run(s), skipped {skipped} unreadable clips.\n")

    # Rebuild the per-model score lists from the full merged progress
    # (previously recorded + newly computed) so results are correct
    # whether this run started fresh or resumed.
    real_probs = {"deepfake_model": [], "synthetic_model": []}
    fake_probs_by_generator = defaultdict(lambda: {"deepfake_model": [], "synthetic_model": []})
    for path, generator in clips:
        rec = progress.get(path)
        if rec is None:
            continue
        if generator is None:
            real_probs["deepfake_model"].append(rec["dfp"])
            real_probs["synthetic_model"].append(rec["sfp"])
        else:
            fake_probs_by_generator[generator]["deepfake_model"].append(rec["dfp"])
            fake_probs_by_generator[generator]["synthetic_model"].append(rec["sfp"])

    results = {}
    for model_name in ["deepfake_model", "synthetic_model"]:
        per_generator = {}
        accs, aucs = [], []
        for generator, buckets in sorted(fake_probs_by_generator.items()):
            y_true = [0] * len(real_probs[model_name]) + [1] * len(buckets[model_name])
            y_score = real_probs[model_name] + buckets[model_name]
            if len(set(y_true)) < 2 or len(y_score) == 0:
                continue
            y_pred = [1 if s > 0.5 else 0 for s in y_score]
            acc = accuracy_score(y_true, y_pred) * 100
            try:
                auc = roc_auc_score(y_true, y_score) * 100
            except ValueError:
                auc = None
            per_generator[generator] = {
                "n_real": len(real_probs[model_name]),
                "n_fake": len(buckets[model_name]),
                "accuracy_pct": round(acc, 2),
                "roc_auc_pct": round(auc, 2) if auc is not None else None,
            }
            accs.append(acc)
            if auc is not None:
                aucs.append(auc)

        results[model_name] = {
            "per_generator": per_generator,
            "macro_avg_accuracy_pct": round(sum(accs) / len(accs), 2) if accs else None,
            "macro_avg_roc_auc_pct": round(sum(aucs) / len(aucs), 2) if aucs else None,
        }

        print(f"=== {model_name} vs DF26 (unseen generators) ===")
        for generator, r in per_generator.items():
            print(f"  {generator:30s} acc={r['accuracy_pct']:6.2f}%  auc={r['roc_auc_pct']}")
        print(f"  {'MACRO AVERAGE':30s} acc={results[model_name]['macro_avg_accuracy_pct']:6.2f}%  auc={results[model_name]['macro_avg_roc_auc_pct']}\n")

    with open("df26_eval_results.json", "w") as f:
        json.dump(results, f, indent=2)
    print("Saved full results to df26_eval_results.json")


if __name__ == "__main__":
    main()
