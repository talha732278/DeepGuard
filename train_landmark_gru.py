"""
Train a small GRU classifier on per-video facial-landmark-geometry feature
sequences (extract_landmark_sequences.py), mirroring train_temporal_gru.py's
architecture exactly except for the input dimensionality (11 geometric
features per frame instead of 512 CNN features) — this isolates whether
the geometry signal by itself is informative, before any fusion attempt.
"""
import json
import os

import numpy as np
import torch
import torch.nn as nn
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    precision_recall_fscore_support,
    roc_auc_score,
)
from torch.utils.data import DataLoader, TensorDataset

device = torch.device("cpu")
CHECKPOINT_DIR = "checkpoints_landmark_gru"
os.makedirs(CHECKPOINT_DIR, exist_ok=True)


class TemporalClassifier(nn.Module):
    def __init__(self, input_size, hidden_size=64, num_classes=3):
        super().__init__()
        self.gru = nn.GRU(input_size, hidden_size, num_layers=1, batch_first=True)
        self.dropout = nn.Dropout(0.3)
        self.fc = nn.Linear(hidden_size, num_classes)

    def forward(self, x):
        _, h_n = self.gru(x)
        h = self.dropout(h_n.squeeze(0))
        return self.fc(h)


def main():
    train_data = torch.load("train_landmark_features.pt")
    val_data = torch.load("val_landmark_features.pt")
    classes = train_data["classes"]
    input_size = train_data["sequences"].shape[-1]
    print(f"Classes: {classes}, input_size={input_size}")
    print(f"Train videos: {train_data['sequences'].shape[0]}, Val videos: {val_data['sequences'].shape[0]}")

    # Normalize features (z-score) using train-set statistics only.
    train_seq = train_data["sequences"]
    mean = train_seq.reshape(-1, input_size).mean(dim=0)
    std = train_seq.reshape(-1, input_size).std(dim=0) + 1e-6
    train_seq_n = (train_seq - mean) / std
    val_seq_n = (val_data["sequences"] - mean) / std

    train_ds = TensorDataset(train_seq_n, train_data["labels"])
    val_ds = TensorDataset(val_seq_n, val_data["labels"])
    train_loader = DataLoader(train_ds, batch_size=32, shuffle=True)
    val_loader = DataLoader(val_ds, batch_size=32, shuffle=False)

    model = TemporalClassifier(input_size=input_size, num_classes=len(classes)).to(device)
    criterion = nn.CrossEntropyLoss()
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-4)

    EPOCHS = 60
    PATIENCE = 10
    best_val_acc = 0.0
    epochs_without_improvement = 0

    for epoch in range(EPOCHS):
        model.train()
        correct = total = 0
        running_loss = 0.0
        for seqs, labels in train_loader:
            seqs, labels = seqs.to(device), labels.to(device)
            optimizer.zero_grad()
            out = model(seqs)
            loss = criterion(out, labels)
            loss.backward()
            optimizer.step()
            running_loss += loss.item()
            _, pred = torch.max(out, 1)
            correct += (pred == labels).sum().item()
            total += labels.size(0)
        train_acc = 100 * correct / total

        model.eval()
        val_correct = val_total = 0
        with torch.no_grad():
            for seqs, labels in val_loader:
                seqs, labels = seqs.to(device), labels.to(device)
                out = model(seqs)
                _, pred = torch.max(out, 1)
                val_correct += (pred == labels).sum().item()
                val_total += labels.size(0)
        val_acc = 100 * val_correct / val_total

        print(f"Epoch {epoch+1}/{EPOCHS} | Loss: {running_loss:.4f} | Train Acc: {train_acc:.2f}% | Val Acc: {val_acc:.2f}%", flush=True)

        if val_acc > best_val_acc:
            best_val_acc = val_acc
            epochs_without_improvement = 0
            torch.save(model.state_dict(), os.path.join(CHECKPOINT_DIR, "best_model.pth"))
        else:
            epochs_without_improvement += 1
            if epochs_without_improvement >= PATIENCE:
                print(f"No improvement for {PATIENCE} epochs, stopping early.", flush=True)
                break

    print(f"Training complete. Best validation accuracy: {best_val_acc:.2f}%")

    model.load_state_dict(torch.load(os.path.join(CHECKPOINT_DIR, "best_model.pth"), map_location=device))
    model.eval()
    all_labels, all_preds, all_probs, all_video_keys = [], [], [], []
    with torch.no_grad():
        idx = 0
        for seqs, labels in val_loader:
            seqs = seqs.to(device)
            probs = torch.softmax(model(seqs), dim=1).cpu().numpy()
            preds = probs.argmax(axis=1)
            bs = seqs.size(0)
            all_video_keys.extend(val_data["video_keys"][idx:idx + bs])
            idx += bs
            all_labels.extend(labels.numpy().tolist())
            all_preds.extend(preds.tolist())
            all_probs.extend(probs.tolist())

    all_labels = np.array(all_labels)
    all_preds = np.array(all_preds)
    all_probs = np.array(all_probs)

    acc = accuracy_score(all_labels, all_preds)
    precision, recall, f1, _ = precision_recall_fscore_support(all_labels, all_preds, average="macro", zero_division=0)
    cm = confusion_matrix(all_labels, all_preds, labels=list(range(len(classes)))).tolist()
    roc_auc = roc_auc_score(all_labels, all_probs, multi_class="ovr", average="macro")

    result = {
        "n_samples": int(len(all_labels)),
        "classes": classes,
        "accuracy_pct": round(float(acc) * 100, 2),
        "precision_macro_pct": round(float(precision) * 100, 2),
        "recall_macro_pct": round(float(recall) * 100, 2),
        "f1_macro_pct": round(float(f1) * 100, 2),
        "roc_auc_macro": round(float(roc_auc), 4),
        "confusion_matrix": cm,
    }
    print(json.dumps(result, indent=2))
    with open("landmark_gru_eval_result.json", "w") as f:
        json.dump(result, f, indent=2)

    np.savez_compressed(
        "checkpoints_landmark_gru/val_predictions.npz",
        probs=all_probs, preds=all_preds, y=all_labels,
        video_keys=np.array(all_video_keys, dtype=object),
    )
    print("Saved checkpoints_landmark_gru/val_predictions.npz")


if __name__ == "__main__":
    main()
