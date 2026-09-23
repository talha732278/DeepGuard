"""
Extract radial-averaged FFT power-spectrum features for the image dataset,
reusing the exact seeded train/val split saved by train_model.py.

Output: checkpoints/image_fft_features.npz
  train_X, train_y, val_X, val_y  (float32 feature arrays, int labels)
"""
import json
import time

import numpy as np
from PIL import Image

SPLIT_PATH = "checkpoints/image_model_split.json"
OUT_PATH = "checkpoints/image_fft_features.npz"
N_BINS = 64


def radial_fft_features(gray, n_bins=N_BINS):
    f = np.fft.fftshift(np.fft.fft2(gray))
    mag = np.log1p(np.abs(f))
    h, w = mag.shape
    cy, cx = h // 2, w // 2
    y, x = np.indices((h, w))
    r = np.sqrt((x - cx) ** 2 + (y - cy) ** 2).astype(np.int32)
    r_max = r.max()
    bin_edges = np.linspace(0, r_max, n_bins + 1)
    bin_idx = np.digitize(r.ravel(), bin_edges) - 1
    bin_idx = np.clip(bin_idx, 0, n_bins - 1)
    sums = np.bincount(bin_idx, weights=mag.ravel(), minlength=n_bins)
    counts = np.bincount(bin_idx, minlength=n_bins)
    return (sums / np.maximum(counts, 1)).astype(np.float32)


def extract(samples, split_name):
    n = len(samples)
    X = np.zeros((n, N_BINS), dtype=np.float32)
    y = np.zeros((n,), dtype=np.int64)
    t0 = time.time()
    for i, (path, label) in enumerate(samples):
        im = Image.open(path).convert("L").resize((224, 224))
        gray = np.asarray(im, dtype=np.float32)
        X[i] = radial_fft_features(gray)
        y[i] = label
        if (i + 1) % 500 == 0 or (i + 1) == n:
            elapsed = time.time() - t0
            rate = (i + 1) / elapsed
            eta = (n - (i + 1)) / rate if rate > 0 else 0
            print(
                f"[{split_name}] {i + 1}/{n} "
                f"({elapsed:.0f}s elapsed, {eta:.0f}s remaining)",
                flush=True,
            )
    return X, y


def main():
    split = json.load(open(SPLIT_PATH))
    print(f"classes={split['classes']} seed={split['seed']}", flush=True)

    print("Extracting train features...", flush=True)
    train_X, train_y = extract(split["train_samples"], "train")

    print("Extracting val features...", flush=True)
    val_X, val_y = extract(split["val_samples"], "val")

    np.savez_compressed(
        OUT_PATH,
        train_X=train_X,
        train_y=train_y,
        val_X=val_X,
        val_y=val_y,
    )
    print(f"Saved to {OUT_PATH}", flush=True)
    print(f"train_X={train_X.shape} val_X={val_X.shape}", flush=True)


if __name__ == "__main__":
    main()
