"""
Run the production image ResNet18 checkpoint on the same held-out val split
used for the FFT-feature experiment, and save per-sample predictions/probs
so they can be compared against the FFT classifier for error overlap.

Output: checkpoints/image_cnn_val_predictions.npz  (probs_real, preds, y)
"""
import json

import numpy as np
import torch
import torch.nn as nn
from PIL import Image
from torchvision import models, transforms

SPLIT_PATH = "checkpoints/image_model_split.json"
CHECKPOINT_PATH = "checkpoints/best_model.pth"
OUT_PATH = "checkpoints/image_cnn_val_predictions.npz"

device = torch.device("cpu")

transform = transforms.Compose(
    [
        transforms.Resize((224, 224)),
        transforms.ToTensor(),
        transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
    ]
)


def main():
    split = json.load(open(SPLIT_PATH))
    classes = split["classes"]
    real_idx = classes.index("real")
    val_samples = split["val_samples"]
    n = len(val_samples)
    print(f"classes={classes}, real_idx={real_idx}, val n={n}")

    model = models.resnet18(weights=None)
    model.fc = nn.Sequential(nn.Dropout(0.5), nn.Linear(model.fc.in_features, len(classes)))
    model.load_state_dict(torch.load(CHECKPOINT_PATH, map_location=device))
    model.to(device)
    model.eval()

    y = np.zeros(n, dtype=np.int64)
    probs_real = np.zeros(n, dtype=np.float32)

    with torch.no_grad():
        for i, (path, label) in enumerate(val_samples):
            image = Image.open(path).convert("RGB")
            x = transform(image).unsqueeze(0).to(device)
            logits = model(x)
            probs = torch.softmax(logits, dim=1)[0]
            probs_real[i] = probs[real_idx].item()
            y[i] = label
            if (i + 1) % 1000 == 0 or (i + 1) == n:
                print(f"{i + 1}/{n}", flush=True)

    preds = (probs_real >= 0.5).astype(np.int64)
    preds = np.where(preds == 1, real_idx, 1 - real_idx)

    acc = (preds == y).mean()
    print(f"CNN val accuracy (sanity check): {acc * 100:.2f}%")

    np.savez_compressed(OUT_PATH, probs_real=probs_real, preds=preds, y=y, real_idx=real_idx)
    print(f"Saved to {OUT_PATH}")


if __name__ == "__main__":
    main()
