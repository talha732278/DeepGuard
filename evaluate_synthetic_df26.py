"""
Compares AI-generated-video checkpoints on DF26, each with its own input
preprocessing: the production model (plain Resize((224, 224))) and the
retrained one from train_synthetic_video_v2.py (center square crop, then
resize). Each clip is decoded once and scored by every model, using the
same frame sampling and median aggregation as backend/main.py.

DF26 is evaluation only (its license forbids training on it).

Note: AVGen-Bench (now in training) has other versions of some DF26
generator families (Veo 3.1, Wan 2.6, LTX-2.3, Kling 2.6 vs DF26's 3.0), so
DF26 is no longer fully "unseen" for those; the per-generator table shows
which is which.

Usage: python evaluate_synthetic_df26.py [NEW_CHECKPOINT] [OUT_JSON]
"""
import json
import os
import sys
from collections import defaultdict

import numpy as np
import torch
from sklearn.metrics import accuracy_score, roc_auc_score
from torchvision import transforms

from evaluate_video_models_df26 import (
    device,
    extract_frames_from_video,
    iter_df26_clips,
    load_model,
)
from train_synthetic_video_v2 import VAL_TF

SQUASH_TF = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
])


def median_fake_prob(model, tf, frames):
    with torch.no_grad():
        x = torch.stack([tf(f) for f in frames]).to(device)
        return float(np.median(torch.softmax(model(x), dim=1)[:, 0].cpu().numpy()))


def summarize(real, fakes):
    per_gen, accs, aucs = {}, [], []
    for gen, scores in sorted(fakes.items()):
        y_true = [0] * len(real) + [1] * len(scores)
        y_score = real + scores
        acc = accuracy_score(y_true, [s > 0.5 for s in y_score]) * 100
        auc = roc_auc_score(y_true, y_score) * 100
        per_gen[gen] = {"n_fake": len(scores), "accuracy_pct": round(acc, 2),
                        "roc_auc_pct": round(auc, 2),
                        "fake_caught_pct": round(100 * np.mean([s > 0.5 for s in scores]), 2)}
        accs.append(acc)
        aucs.append(auc)
    return {
        "n_real": len(real),
        "real_passed_pct": round(100 * np.mean([s <= 0.5 for s in real]), 2),
        "per_generator": per_gen,
        "macro_avg_accuracy_pct": round(float(np.mean(accs)), 2),
        "macro_avg_roc_auc_pct": round(float(np.mean(aucs)), 2),
    }


def main():
    new_ckpt = sys.argv[1] if len(sys.argv) > 1 else "checkpoints_video_synthetic_v2/best_model.pth"
    out_path = sys.argv[2] if len(sys.argv) > 2 else "df26_synthetic_v2_results.json"
    models = {
        "production (squash)": (load_model("checkpoints_video_synthetic/best_model.pth", 2), SQUASH_TF),
        "v2 (center crop)": (load_model(new_ckpt, 2), VAL_TF),
    }

    clips = list(iter_df26_clips())
    real = {name: [] for name in models}
    fakes = {name: defaultdict(list) for name in models}
    skipped = 0
    for i, (path, gen) in enumerate(clips):
        frames = extract_frames_from_video(path)
        if not frames:
            skipped += 1
            continue
        for name, (model, tf) in models.items():
            p = median_fake_prob(model, tf, frames)
            (real[name] if gen is None else fakes[name][gen]).append(p)
        if (i + 1) % 200 == 0:
            print(f"  {i+1}/{len(clips)}", flush=True)

    results = {"skipped_unreadable": skipped, "new_checkpoint": new_ckpt}
    for name in models:
        r = summarize(real[name], fakes[name])
        results[name] = r
        print(f"\n=== {name}: real passed {r['real_passed_pct']}% (n={r['n_real']}) ===")
        for gen, g in r["per_generator"].items():
            print(f"  {gen:28s} acc {g['accuracy_pct']:6.2f}%  auc {g['roc_auc_pct']:6.2f}  "
                  f"fakes caught {g['fake_caught_pct']:6.2f}%  (n={g['n_fake']})")
        print(f"  {'MACRO':28s} acc {r['macro_avg_accuracy_pct']:6.2f}%  auc {r['macro_avg_roc_auc_pct']:6.2f}")

    with open(out_path, "w") as f:
        json.dump(results, f, indent=2)
    print(f"\nSaved {out_path}")


if __name__ == "__main__":
    main()
