"""
Calibrates the audio spoof-detection decision into two real bands --
confident SPOOF vs UNCERTAIN -- instead of a single 0.5 softmax cutoff.

Why not three bands (REAL/SPOOF/UNCERTAIN)? Measured directly on the real
eval-set (unseen-attack) scores this script collects: SPOOF classification
can be made near-perfect precision (the model essentially never scores a
genuine bonafide clip low), but REAL precision has a hard, unavoidable
ceiling of ~61% even at the single most extreme possible threshold
(score >= 0.9999) -- a meaningful share of unseen spoofing attacks score
indistinguishable from genuine speech. That's not a threshold-tuning
problem, it's a real measured limit of this model's generalization on
novel attacks. Rather than ship a "confident REAL" that's barely better
than a coin flip, this product's own established principle (see the
UNCERTAIN-redaction work in deepguard-audio-voice-detection) is to admit
"can't tell" over a confident-sounding wrong guess -- so REAL is never
automatically asserted; only SPOOF gets a confidence band, calibrated to a
precision target measured for real on held-out unseen-attack data.

Run once after training; prints the single threshold constant to hardcode
into backend/main.py and saves the raw per-sample scores this was computed
from, so the exact numbers are reproducible without re-running the full
eval-set forward pass.
"""
import json
import os

import numpy as np
import torch
from torch.utils.data import DataLoader

from train_audio_model import AudioSpoofCNN, StreamingSpectrogramDataset

CHECKPOINT_DIR = "checkpoints_audio"
TARGET_SPOOF_PRECISION = 0.999

device = torch.device("cpu")


def collect_eval_scores():
    with open(os.path.join(CHECKPOINT_DIR, "normalization.json")) as f:
        norm = json.load(f)
    mean, std = norm["mean"], norm["std"]

    model = AudioSpoofCNN(num_classes=2).to(device)
    model.load_state_dict(torch.load(os.path.join(CHECKPOINT_DIR, "best_model.pth"), map_location=device))
    model.eval()

    eval_ds = StreamingSpectrogramDataset("eval", mean, std)
    eval_loader = DataLoader(eval_ds, batch_size=64, shuffle=False)

    all_probs, all_labels = [], []
    with torch.no_grad():
        for x, y in eval_loader:
            probs = torch.softmax(model(x.to(device)), dim=1)[:, 1]  # bonafide score
            all_probs.append(probs.numpy())
            all_labels.append(y.numpy())
    return np.concatenate(all_probs), np.concatenate(all_labels)


def find_spoof_threshold(scores, labels, target_precision):
    """Largest threshold t such that classifying every score <= t as SPOOF
    still hits >= target_precision, measured directly (no monotonicity
    assumed -- precision as a function of t can wiggle locally even though
    it trends down overall as more bonafide creep into the predicted set)."""
    candidates = np.unique(np.round(scores, 4))
    candidates.sort()

    precisions = np.empty(len(candidates))
    for i, t in enumerate(candidates):
        predicted_spoof = scores <= t
        precisions[i] = (labels[predicted_spoof] == 0).mean() if predicted_spoof.sum() else 1.0

    ok = np.where(precisions >= target_precision)[0]
    if len(ok) == 0:
        return None
    return float(candidates[ok.max()])


def main():
    print("Running the eval split through the model to collect real per-sample scores...")
    scores, labels = collect_eval_scores()
    n = len(scores)
    n_spoof = int((labels == 0).sum())
    print(f"Collected {n} eval scores ({int(labels.sum())} bonafide, {n_spoof} spoof)")

    np.savez(os.path.join(CHECKPOINT_DIR, "eval_scores.npz"), scores=scores, labels=labels)

    spoof_thresh = find_spoof_threshold(scores, labels, TARGET_SPOOF_PRECISION)
    if spoof_thresh is None:
        raise RuntimeError(f"Could not hit {TARGET_SPOOF_PRECISION:.1%} spoof precision at any threshold.")

    predicted_spoof = scores <= spoof_thresh
    spoof_precision = (labels[predicted_spoof] == 0).mean()
    spoof_recall = (labels == 0)[predicted_spoof].sum() / n_spoof
    uncertain_fraction = 1 - predicted_spoof.mean()

    # Reference-only: the best achievable REAL precision at any threshold,
    # to document why REAL isn't given its own confident band.
    real_candidates = np.unique(np.round(scores, 4))[::-1]
    best_real_precision = 0.0
    for t in real_candidates:
        predicted_real = scores >= t
        if predicted_real.sum() == 0:
            continue
        best_real_precision = max(best_real_precision, (labels[predicted_real] == 1).mean())

    print(f"\nSPOOF_THRESH={spoof_thresh:.4f}")
    print(f"  precision {spoof_precision*100:.3f}%  recall {spoof_recall*100:.2f}%  "
          f"(n={predicted_spoof.sum()}/{n_spoof} spoof caught)")
    print(f"UNCERTAIN: {uncertain_fraction*100:.2f}% of eval (everything above SPOOF_THRESH)")
    print(f"Best achievable REAL precision at ANY threshold: {best_real_precision*100:.2f}% "
          f"(reference only -- this is why REAL has no confident band)")

    results = {
        "target_spoof_precision": TARGET_SPOOF_PRECISION,
        "spoof_thresh": spoof_thresh,
        "n_eval": n,
        "spoof_precision": float(spoof_precision),
        "spoof_recall": float(spoof_recall),
        "spoof_n_flagged": int(predicted_spoof.sum()),
        "uncertain_fraction": float(uncertain_fraction),
        "best_achievable_real_precision": float(best_real_precision),
    }
    with open(os.path.join(CHECKPOINT_DIR, "calibration_results.json"), "w") as f:
        json.dump(results, f, indent=2)
    print(f"\nSaved to {CHECKPOINT_DIR}/calibration_results.json and {CHECKPOINT_DIR}/eval_scores.npz")


if __name__ == "__main__":
    main()
