"""One-time step: train_audio_model.py computed its normalization mean/std
via streaming_mean_std() but only printed them to stdout, never saved them
to disk. They're required at inference time (the model was trained on
normalized input) and are exactly reproducible from the still-present raw
feature files -- this just re-runs that same deterministic computation and
persists the result next to the checkpoint.
"""
import json
import os

from train_audio_model import CHECKPOINT_DIR, streaming_mean_std

mean, std = streaming_mean_std("train")
print(f"normalization: mean={mean:.4f} std={std:.4f}")

out_path = os.path.join(CHECKPOINT_DIR, "normalization.json")
with open(out_path, "w") as f:
    json.dump({"mean": mean, "std": std}, f, indent=2)
print(f"Saved to {out_path}")
