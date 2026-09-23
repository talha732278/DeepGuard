"""
Train a small CNN directly on the 2D log-magnitude FFT spectrum (64x64),
which retains directional/angular frequency artifacts that the 64-bin
radial-average features throw away. Evaluate against the same held-out
val split as the production ResNet18, and save per-sample val predictions
for the same error-overlap/fusion comparison used for the radial features.
"""
import json
import time

import numpy as np
import torch
import torch.nn as nn
from sklearn.metrics import accuracy_score, roc_auc_score
from torch.utils.data import DataLoader, TensorDataset

SPECTRUM_PATH = "checkpoints/image_fft_spectrum2d.npz"
SPLIT_PATH = "checkpoints/image_model_split.json"
OUT_PATH = "checkpoints/image_spectrum_cnn_val_predictions.npz"
SEED = 42
BATCH_SIZE = 64
MAX_EPOCHS = 15
PATIENCE = 3

torch.manual_seed(SEED)
device = torch.device("cpu")


class SpectrumCNN(nn.Module):
    def __init__(self, num_classes=2):
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(1, 16, 3, padding=1), nn.BatchNorm2d(16), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(16, 32, 3, padding=1), nn.BatchNorm2d(32), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(32, 64, 3, padding=1), nn.BatchNorm2d(64), nn.ReLU(), nn.MaxPool2d(2),
        )
        self.classifier = nn.Sequential(
            nn.Flatten(),
            nn.Linear(64 * 8 * 8, 128), nn.ReLU(), nn.Dropout(0.5),
            nn.Linear(128, num_classes),
        )

    def forward(self, x):
        return self.classifier(self.features(x))


def main():
    data = np.load(SPECTRUM_PATH)
    train_X, train_y = data["train_X"], data["train_y"]
    val_X, val_y = data["val_X"], data["val_y"]

    split = json.load(open(SPLIT_PATH))
    classes = split["classes"]
    real_idx = classes.index("real")
    print(f"classes={classes}, real_idx={real_idx}")
    print(f"train: {train_X.shape}, val: {val_X.shape}")

    mean, std = train_X.mean(), train_X.std()
    print(f"normalization: mean={mean:.4f} std={std:.4f}")
    train_Xn = (train_X - mean) / std
    val_Xn = (val_X - mean) / std

    train_ds = TensorDataset(
        torch.from_numpy(train_Xn).unsqueeze(1).float(), torch.from_numpy(train_y).long()
    )
    val_ds = TensorDataset(
        torch.from_numpy(val_Xn).unsqueeze(1).float(), torch.from_numpy(val_y).long()
    )
    train_loader = DataLoader(train_ds, batch_size=BATCH_SIZE, shuffle=True)
    val_loader = DataLoader(val_ds, batch_size=BATCH_SIZE, shuffle=False)

    model = SpectrumCNN(num_classes=len(classes)).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3)
    criterion = nn.CrossEntropyLoss()

    # Benchmark one batch before committing to full training.
    xb, yb = next(iter(train_loader))
    t0 = time.time()
    optimizer.zero_grad()
    out = model(xb.to(device))
    loss = criterion(out, yb.to(device))
    loss.backward()
    optimizer.step()
    batch_time = time.time() - t0
    batches_per_epoch = len(train_loader)
    print(f"One batch: {batch_time:.3f}s -> est. {batch_time * batches_per_epoch / 60:.1f} min/epoch "
          f"({batches_per_epoch} batches)", flush=True)

    best_val_acc = 0.0
    best_state = None
    epochs_no_improve = 0

    for epoch in range(MAX_EPOCHS):
        model.train()
        t0 = time.time()
        total_loss = 0.0
        for xb, yb in train_loader:
            optimizer.zero_grad()
            out = model(xb.to(device))
            loss = criterion(out, yb.to(device))
            loss.backward()
            optimizer.step()
            total_loss += loss.item() * xb.size(0)
        train_loss = total_loss / len(train_ds)

        model.eval()
        correct = 0
        with torch.no_grad():
            for xb, yb in val_loader:
                out = model(xb.to(device))
                preds = out.argmax(dim=1)
                correct += (preds == yb.to(device)).sum().item()
        val_acc = correct / len(val_ds)
        elapsed = time.time() - t0
        print(f"epoch {epoch + 1}/{MAX_EPOCHS}  train_loss={train_loss:.4f}  "
              f"val_acc={val_acc * 100:.2f}%  ({elapsed:.0f}s)", flush=True)

        if val_acc > best_val_acc:
            best_val_acc = val_acc
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
            epochs_no_improve = 0
        else:
            epochs_no_improve += 1
            if epochs_no_improve >= PATIENCE:
                print(f"Early stopping at epoch {epoch + 1} (best val_acc={best_val_acc * 100:.2f}%)", flush=True)
                break

    model.load_state_dict(best_state)
    model.eval()

    probs_real = np.zeros(len(val_y), dtype=np.float32)
    with torch.no_grad():
        i = 0
        for xb, yb in val_loader:
            out = model(xb.to(device))
            probs = torch.softmax(out, dim=1)
            bs = xb.size(0)
            probs_real[i:i + bs] = probs[:, real_idx].numpy()
            i += bs

    preds = (probs_real >= 0.5).astype(int)
    preds = np.where(preds == 1, real_idx, 1 - real_idx)
    is_real = (val_y == real_idx).astype(int)

    acc = accuracy_score(val_y, preds)
    auc = roc_auc_score(is_real, probs_real)
    print(f"\nFinal spectrum-CNN val accuracy: {acc * 100:.2f}%  ROC-AUC: {auc:.4f}")
    print("For reference — production ResNet18 (spatial CNN, full images): 91.68% / 0.9744")
    print("For reference — radial-bin FFT classifier (MLP, 64-dim): 74.00% / 0.8180")

    np.savez_compressed(OUT_PATH, probs_real=probs_real, preds=preds, y=val_y, real_idx=real_idx)
    print(f"Saved val predictions to {OUT_PATH}")


if __name__ == "__main__":
    main()
