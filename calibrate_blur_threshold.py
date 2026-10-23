"""
Measures how backend/main.py's video quality gate (Laplacian-variance blur
check, flagged when >50% of sampled frames fall below
BLUR_VARIANCE_THRESHOLD) behaves on real web video, to recalibrate it.

For each clip: the same 10-frame sampling as the backend, each frame's blur
variance as-is AND after a Gaussian blur of radius 3 px (the "genuinely
blurry" reference the original threshold was set against). Reports, per
dataset, the share of clips that would be flagged UNCERTAIN at several
candidate thresholds, for both the original and the blurred copies.

Usage: python calibrate_blur_threshold.py [PER_SOURCE_LIMIT]
"""
import glob
import json
import os
import random
import sys

import cv2
import numpy as np
from PIL import ImageFilter

from evaluate_video_models_df26 import extract_frames_from_video

THRESHOLDS = [10, 20, 30, 40, 50, 60, 80]


def blur_var(pil_image):
    gray = cv2.cvtColor(np.array(pil_image.convert("RGB")), cv2.COLOR_RGB2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 150
    rng = random.Random(0)
    sources = {
        "DF26 real": glob.glob("video_datasets/DF26/real/*/*.mp4"),
        "DF26 fake": glob.glob("video_datasets/DF26/fake/*/*/*.mp4"),
        "AVGen fake": glob.glob("video_datasets/AVGen-Bench/**/*.mp4", recursive=True),
        "FF++ real": glob.glob("video_datasets/FaceForensics/original_sequences/**/*.mp4", recursive=True),
    }
    results = {}
    for name, paths in sources.items():
        paths = sorted(paths)
        rng.shuffle(paths)
        sharp, blurred = [], []
        for p in paths[:limit]:
            frames = extract_frames_from_video(p)
            if not frames:
                continue
            sharp.append([blur_var(f) for f in frames])
            blurred.append([blur_var(f.filter(ImageFilter.GaussianBlur(3))) for f in frames])

        def flagged(clips, t):
            return round(100 * np.mean([np.mean([v < t for v in c]) > 0.5 for c in clips]), 1)

        med = [float(np.median(c)) for c in sharp]
        results[name] = {
            "n": len(sharp),
            "clip_median_blur_percentiles": {q: round(float(np.percentile(med, q)), 1) for q in (5, 25, 50, 75)},
            "blurred_clip_median_p95": round(float(np.percentile([np.median(c) for c in blurred], 95)), 1),
            "pct_flagged": {t: flagged(sharp, t) for t in THRESHOLDS},
            "pct_flagged_after_blur3": {t: flagged(blurred, t) for t in THRESHOLDS},
        }
        print(name, json.dumps(results[name]), flush=True)
    with open("blur_calibration.json", "w") as f:
        json.dump(results, f, indent=1)


if __name__ == "__main__":
    main()
