"""
Phase 2: train a small GRU classifier on top of cached per-video frame
feature sequences (video_features_train.pt / video_features_val.pt from
extract_video_features.py). Tests whether letting the model see frame
ORDER/consistency (temporal modeling) beats naive per-frame-then-average.
"""
import json
import os

import torch
import torch.nn as nn
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    precision_recall_fscore_support,
    roc_auc_score,
)
from torch.utils.data import DataLoader, TensorDataset

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
CHECKPOINT_DIR = "checkpoints_video_v2_temporal"
os.makedirs(CHECKPOINT_DIR, exist_ok=True)


class TemporalClassifier(nn.Module):
    def __init__(self, input_size=512, hidden_size=128, num_classes=3):
        super().__init__()
        self.gru = nn.GRU(input_size, hidden_size, num_layers=1, batch_first=True)
        self.dropout = nn.Dropout(0.3)
        self.fc = nn.Linear(hidden_size, num_classes)

    def forward(self, x):
        _, h_n = self.gru(x)  # h_n: [1, B, hidden]
        h = self.dropout(h_n.squeeze(0))
        return self.fc(h)


def main():
    train_data = torch.load("video_features_train.pt")
    val_data = torch.load("video_features_val.pt")
    classes = train_data["classes"]
    print("Classes:", classes)
    print(f"Train videos: {train_data['sequences'].shape[0]}, Val videos: {val_data['sequences'].shape[0]}")

    train_ds = TensorDataset(train_data["sequences"], train_data["labels"])
    val_ds = TensorDataset(val_data["sequences"], val_data["labels"])
    train_loader = DataLoader(train_ds, batch_size=32, shuffle=True)
    val_loader = DataLoader(val_ds, batch_size=32, shuffle=False)

    model = TemporalClassifier(num_classes=len(classes)).to(device)
    criterion = nn.CrossEntropyLoss()
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-4)

    EPOCHS = 40
    PATIENCE = 8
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
            print(f"  -> New best model saved (Val Acc: {val_acc:.2f}%)", flush=True)
        else:
            epochs_without_improvement += 1
            if epochs_without_improvement >= PATIENCE:
                print(f"No improvement for {PATIENCE} epochs, stopping early.", flush=True)
                break

    print(f"Training complete. Best validation accuracy: {best_val_acc:.2f}%")

    # Full eval with sklearn metrics on the best checkpoint
    model.load_state_dict(torch.load(os.path.join(CHECKPOINT_DIR, "best_model.pth"), map_location=device))
    model.eval()
    all_labels, all_preds, all_probs = [], [], []
    with torch.no_grad():
        for seqs, labels in val_loader:
            seqs = seqs.to(device)
            probs = torch.softmax(model(seqs), dim=1).cpu().numpy()
            preds = probs.argmax(axis=1)
            all_labels.extend(labels.numpy().tolist())
            all_preds.extend(preds.tolist())
            all_probs.extend(probs.tolist())

    import numpy as np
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
        "roc_auc": round(float(roc_auc), 4),
        "confusion_matrix": cm,
        "status": "CLEAN (video-level split, per-video temporal GRU classifier, frozen whole-frame-baseline CNN features)",
    }
    print(json.dumps(result, indent=2))
    with open("temporal_eval_result.json", "w") as f:
        json.dump(result, f, indent=2)


if __name__ == "__main__":
    main()
