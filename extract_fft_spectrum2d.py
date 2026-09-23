"""
Extract 2D log-magnitude FFT spectra (resized to 64x64) for the image
dataset, reusing the exact seeded train/val split saved by train_model.py.

Unlike extract_fft_features.py (which radially averages the spectrum into
64 bins, discarding directional/angular structure), this keeps the full 2D
spectrum so a small CNN can learn directional frequency artifacts too.

Output: checkpoints/image_fft_spectrum2d.npz
  train_X, train_y, val_X, val_y  (float32 [N,64,64] arrays, int labels)
"""
import json
import time

import numpy as np
from PIL import Image

SPLIT_PATH = "checkpoints/image_model_split.json"
OUT_PATH = "checkpoints/image_fft_spectrum2d.npz"
SPEC_SIZE = 64


def spectrum2d(gray, out_size=SPEC_SIZE):
    f = np.fft.fftshift(np.fft.fft2(gray))
    mag = np.log1p(np.abs(f)).astype(np.float32)
    im = Image.fromarray(mag)
    im = im.resize((out_size, out_size), Image.BILINEAR)
    return np.asarray(im, dtype=np.float32)


def extract(samples, split_name):
    n = len(samples)
    X = np.zeros((n, SPEC_SIZE, SPEC_SIZE), dtype=np.float32)
    y = np.zeros((n,), dtype=np.int64)
    t0 = time.time()
    for i, (path, label) in enumerate(samples):
        im = Image.open(path).convert("L").resize((224, 224))
        gray = np.asarray(im, dtype=np.float32)
        X[i] = spectrum2d(gray)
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

    print("Extracting train spectra...", flush=True)
    train_X, train_y = extract(split["train_samples"], "train")

    print("Extracting val spectra...", flush=True)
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
