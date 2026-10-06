"""
Train a small CNN on cached ASVspoof2019 LA log-mel-spectrogram features
(bonafide vs spoofed speech), mirroring the SpectrumCNN pattern already used
for the image model's 2D-FFT-spectrum research (train_eval_spectrum_cnn.py).

Every sample is read lazily via a direct seek()+read() into the raw feature
file rather than memory-mapping or fully loading it -- both were tried first
and repeatedly killed by this machine's background-task memory ceiling, even
though actual free system RAM was never close to exhausted (train+dev
combined is only ~6.5GB). A streaming read keeps resident memory bounded to
a few batches regardless of dataset size, which is the robust fix rather
than tuning around a limit whose exact value isn't known.

Evaluated on two held-out sets, matching the DF26 seen/unseen-generator
framing used for the video models:
  - dev:  same spoofing algorithms as train ("known attacks")
  - eval: different spoofing algorithms never seen in train/dev ("unknown
          attacks") -- the real test of whether this generalizes at all.

Train is heavily class-imbalanced (bonafide is the minority, ~1:8.8), so a
weighted loss is used and ROC-AUC / EER are reported alongside accuracy
rather than relying on accuracy alone.
"""
import json
import os
import time

import numpy as np
import torch
import torch.nn as nn
from sklearn.metrics import accuracy_score, roc_auc_score, roc_curve, classification_report
from torch.utils.data import DataLoader, Dataset

FEATURES_DIR = "audio_datasets/ASVspoof2019_LA_features"
CHECKPOINT_DIR = "checkpoints_audio"
os.makedirs(CHECKPOINT_DIR, exist_ok=True)

SEED = 42
BATCH_SIZE = 32
MAX_EPOCHS = 20
PATIENCE = 4
LEARNING_RATE = 1e-3

torch.manual_seed(SEED)
device = torch.device("cpu")


class AudioSpoofCNN(nn.Module):
    def __init__(self, num_classes=2):
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(1, 16, 3, padding=1), nn.BatchNorm2d(16), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(16, 32, 3, padding=1), nn.BatchNorm2d(32), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(32, 64, 3, padding=1), nn.BatchNorm2d(64), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(64, 128, 3, padding=1), nn.BatchNorm2d(128), nn.ReLU(),
            nn.AdaptiveAvgPool2d((1, 1)),
        )
        self.classifier = nn.Sequential(
            nn.Flatten(),
            nn.Linear(128, 64), nn.ReLU(), nn.Dropout(0.5),
            nn.Linear(64, num_classes),
        )

    def forward(self, x):
        return self.classifier(self.features(x))


def compute_eer(y_true, y_score):
    """Equal Error Rate -- the standard ASVspoof countermeasure metric, so
    results here are directly comparable to the field's own convention."""
    fpr, tpr, _ = roc_curve(y_true, y_score)
    fnr = 1 - tpr
    idx = np.nanargmin(np.abs(fnr - fpr))
    return (fpr[idx] + fnr[idx]) / 2


class StreamingSpectrogramDataset(Dataset):
    """Reads one sample at a time directly from the raw feature file via
    seek()+read() -- never memmaps or loads the whole file. Resident memory
    stays at "a few samples" regardless of split size (train/dev ~3.2GB
    each, eval ~9.1GB on disk)."""

    def __init__(self, split_name, mean, std):
        meta = np.load(f"{FEATURES_DIR}/{split_name}_meta.npz")
        self.y = meta["y"]
        self.n, self.h, self.w = (int(v) for v in meta["shape"])
        self.sample_bytes = self.h * self.w * 4  # float32
        self.raw_path = f"{FEATURES_DIR}/{split_name}_X.raw"
        self.mean = mean
        self.std = std
        self._fh = None

    def _file(self):
        if self._fh is None:
            self._fh = open(self.raw_path, "rb", buffering=0)
        return self._fh

    def __len__(self):
        return self.n

    def __getitem__(self, idx):
        f = self._file()
        f.seek(idx * self.sample_bytes)
        buf = f.read(self.sample_bytes)
        arr = np.frombuffer(buf, dtype=np.float32).reshape(self.h, self.w)
        x = (arr - self.mean) / self.std
        return torch.from_numpy(x.copy()).unsqueeze(0).float(), int(self.y[idx])


def streaming_mean_std(split_name, chunk_samples=500):
    """Computes mean/std over the whole split in bounded-size chunks,
    without ever materializing the full array."""
    meta = np.load(f"{FEATURES_DIR}/{split_name}_meta.npz")
    n, h, w = (int(v) for v in meta["shape"])
    sample_bytes = h * w * 4
    raw_path = f"{FEATURES_DIR}/{split_name}_X.raw"

    total_sum = 0.0
    total_sumsq = 0.0
    total_count = 0
    with open(raw_path, "rb", buffering=0) as f:
        for start in range(0, n, chunk_samples):
            count = min(chunk_samples, n - start)
            buf = f.read(count * sample_bytes)
            arr = np.frombuffer(buf, dtype=np.float32)
            total_sum += arr.sum(dtype=np.float64)
            total_sumsq += (arr.astype(np.float64) ** 2).sum()
            total_count += arr.size
    mean = total_sum / total_count
    var = total_sumsq / total_count - mean ** 2
    return float(mean), float(np.sqrt(var))


def evaluate(model, loader, name):
    model.eval()
    all_probs, all_labels = [], []
    with torch.no_grad():
        for x, y in loader:
            logits = model(x.to(device))
            probs = torch.softmax(logits, dim=1)[:, 1]
            all_probs.append(probs.numpy())
            all_labels.append(y.numpy())
    probs = np.concatenate(all_probs)
    labels = np.concatenate(all_labels)
    preds = (probs >= 0.5).astype(int)

    acc = accuracy_score(labels, preds)
    auc = roc_auc_score(labels, probs)
    eer = compute_eer(labels, probs)
    print(f"\n=== {name} ===")
    print(f"Accuracy: {acc*100:.2f}% | ROC-AUC: {auc:.4f} | EER: {eer*100:.2f}%")
    print(classification_report(labels, preds, target_names=["spoof", "bonafide"], digits=4))
    return {"accuracy": acc, "roc_auc": auc, "eer": eer}


def main():
    print("Computing train normalization stats (streaming)...", flush=True)
    mean, std = streaming_mean_std("train")
    print(f"normalization: mean={mean:.4f} std={std:.4f}", flush=True)

    train_ds = StreamingSpectrogramDataset("train", mean, std)
    dev_ds = StreamingSpectrogramDataset("dev", mean, std)
    eval_ds = StreamingSpectrogramDataset("eval", mean, std)
    print(f"train: {len(train_ds)}, dev: {len(dev_ds)}, eval: {len(eval_ds)}", flush=True)

    train_loader = DataLoader(train_ds, batch_size=BATCH_SIZE, shuffle=True)
    dev_loader = DataLoader(dev_ds, batch_size=BATCH_SIZE, shuffle=False)
    eval_loader = DataLoader(eval_ds, batch_size=BATCH_SIZE, shuffle=False)

    n_bonafide = int(train_ds.y.sum())
    n_spoof = int((train_ds.y == 0).sum())
    class_weights = torch.tensor([1.0, n_spoof / n_bonafide], dtype=torch.float32)
    print(f"class weights (spoof, bonafide): {class_weights.tolist()}", flush=True)

    model = AudioSpoofCNN(num_classes=2).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=LEARNING_RATE, weight_decay=1e-4)
    criterion = nn.CrossEntropyLoss(weight=class_weights)

    xb, yb = next(iter(train_loader))
    t0 = time.time()
    optimizer.zero_grad()
    out = model(xb.to(device))
    loss = criterion(out, yb.to(device))
    loss.backward()
    optimizer.step()
    batch_time = time.time() - t0
    batches_per_epoch = len(train_loader)
    print(f"One batch: {batch_time:.3f}s -> est. {batch_time*batches_per_epoch/60:.1f} min/epoch "
          f"({batches_per_epoch} batches)", flush=True)

    best_dev_auc = 0.0
    best_state = None
    epochs_without_improvement = 0

    for epoch in range(MAX_EPOCHS):
        model.train()
        running_loss = 0.0
        t0 = time.time()
        for x, y in train_loader:
            x, y = x.to(device), y.to(device)
            optimizer.zero_grad()
            out = model(x)
            loss = criterion(out, y)
            loss.backward()
            optimizer.step()
            running_loss += loss.item()

        dev_metrics = evaluate(model, dev_loader, f"Epoch {epoch+1} dev")
        elapsed = time.time() - t0
        print(f"Epoch {epoch+1}/{MAX_EPOCHS} | Loss: {running_loss:.4f} | "
              f"Dev AUC: {dev_metrics['roc_auc']:.4f} | took {elapsed/60:.1f} min", flush=True)

        if dev_metrics["roc_auc"] > best_dev_auc:
            best_dev_auc = dev_metrics["roc_auc"]
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
            epochs_without_improvement = 0
            torch.save(best_state, os.path.join(CHECKPOINT_DIR, "best_model.pth"))
            print(f"  -> New best model saved (Dev AUC: {best_dev_auc:.4f})", flush=True)
        else:
            epochs_without_improvement += 1
            if epochs_without_improvement >= PATIENCE:
                print(f"No improvement for {PATIENCE} epochs, stopping early.", flush=True)
                break

    print("\nLoading best checkpoint for final evaluation...", flush=True)
    model.load_state_dict(best_state)
    dev_final = evaluate(model, dev_loader, "FINAL dev (known attacks)")
    eval_final = evaluate(model, eval_loader, "FINAL eval (unknown attacks)")

    with open(os.path.join(CHECKPOINT_DIR, "eval_results.json"), "w") as f:
        json.dump({"dev": dev_final, "eval": eval_final, "best_dev_auc": best_dev_auc}, f, indent=2)
    print(f"\nTraining complete. Results saved to {CHECKPOINT_DIR}/eval_results.json", flush=True)


if __name__ == "__main__":
    main()
