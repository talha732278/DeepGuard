import json
import os
import random

import numpy as np
import torch
import torch.nn as nn
from sklearn.model_selection import train_test_split
from torch.utils.data import DataLoader, Subset
from torchvision import datasets, transforms, models

# --- Config ---
DATA_DIR = "sample_data"
CHECKPOINT_DIR = "checkpoints"
SPLIT_FILE = os.path.join(CHECKPOINT_DIR, "image_model_split.json")
os.makedirs(CHECKPOINT_DIR, exist_ok=True)

# Fixed seed everywhere the split depends on randomness, so the val set is
# reproducible and can be proven disjoint from train (see SPLIT_FILE below) —
# the previous version used an unseeded random_split with no saved indices,
# so eval couldn't tell whether "val" images had actually been trained on.
SEED = 42
random.seed(SEED)
np.random.seed(SEED)
torch.manual_seed(SEED)

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
print("Using device:", device)

BATCH_SIZE = 64 if device.type == "cuda" else 16
EPOCHS = 20
LEARNING_RATE = 0.0001
NUM_WORKERS = 4 if device.type == "cuda" else 0
PATIENCE = 5

# --- Data loading with augmentation (train only — val must reflect real,
# unaugmented inputs so its accuracy number means something) ---
train_transform = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.RandomHorizontalFlip(),
    transforms.RandomRotation(10),
    transforms.ColorJitter(brightness=0.1, contrast=0.1),
    transforms.ToTensor(),
    transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
])
val_transform = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
])

dataset_train_view = datasets.ImageFolder(DATA_DIR, transform=train_transform)
dataset_val_view = datasets.ImageFolder(DATA_DIR, transform=val_transform)
print("Classes found:", dataset_train_view.classes)

targets = dataset_train_view.targets
all_idx = np.arange(len(targets))
train_idx, val_idx = train_test_split(
    all_idx, test_size=0.2, random_state=SEED, stratify=targets
)

with open(SPLIT_FILE, "w") as f:
    json.dump(
        {
            "seed": SEED,
            "classes": dataset_train_view.classes,
            "train_samples": [dataset_train_view.samples[i] for i in train_idx.tolist()],
            "val_samples": [dataset_train_view.samples[i] for i in val_idx.tolist()],
        },
        f,
        indent=2,
    )
print(f"Saved train/val split ({len(train_idx)}/{len(val_idx)} images) to {SPLIT_FILE}")

train_dataset = Subset(dataset_train_view, train_idx.tolist())
val_dataset = Subset(dataset_val_view, val_idx.tolist())

train_loader = DataLoader(train_dataset, batch_size=BATCH_SIZE, shuffle=True,
                           num_workers=NUM_WORKERS, pin_memory=(device.type == "cuda"))
val_loader = DataLoader(val_dataset, batch_size=BATCH_SIZE, shuffle=False,
                         num_workers=NUM_WORKERS, pin_memory=(device.type == "cuda"))

# --- Model ---
model = models.resnet18(weights=models.ResNet18_Weights.DEFAULT)
model.fc = nn.Sequential(
    nn.Dropout(0.5),
    nn.Linear(model.fc.in_features, 2)
)
model = model.to(device)

criterion = nn.CrossEntropyLoss()
optimizer = torch.optim.Adam(model.parameters(), lr=LEARNING_RATE, weight_decay=1e-4)

# --- Resume from checkpoint if one exists ---
start_epoch = 0
checkpoint_path = os.path.join(CHECKPOINT_DIR, "latest.pth")
if os.path.exists(checkpoint_path):
    checkpoint = torch.load(checkpoint_path, map_location=device)
    model.load_state_dict(checkpoint["model_state"])
    optimizer.load_state_dict(checkpoint["optimizer_state"])
    start_epoch = checkpoint["epoch"] + 1
    print(f"Resumed from checkpoint at epoch {start_epoch}")

best_val_acc = 0.0
epochs_without_improvement = 0

for epoch in range(start_epoch, EPOCHS):
    model.train()
    running_loss = 0.0
    correct = 0
    total = 0

    for images, labels in train_loader:
        images, labels = images.to(device, non_blocking=True), labels.to(device, non_blocking=True)
        optimizer.zero_grad()
        outputs = model(images)
        loss = criterion(outputs, labels)
        loss.backward()
        optimizer.step()

        running_loss += loss.item()
        _, predicted = torch.max(outputs, 1)
        total += labels.size(0)
        correct += (predicted == labels).sum().item()

    train_acc = 100 * correct / total

    model.eval()
    val_correct = 0
    val_total = 0
    with torch.no_grad():
        for images, labels in val_loader:
            images, labels = images.to(device, non_blocking=True), labels.to(device, non_blocking=True)
            outputs = model(images)
            _, predicted = torch.max(outputs, 1)
            val_total += labels.size(0)
            val_correct += (predicted == labels).sum().item()

    val_acc = 100 * val_correct / val_total
    print(f"Epoch {epoch+1}/{EPOCHS} | Loss: {running_loss:.4f} | Train Acc: {train_acc:.2f}% | Val Acc: {val_acc:.2f}%")

    torch.save({
        "epoch": epoch,
        "model_state": model.state_dict(),
        "optimizer_state": optimizer.state_dict(),
        "val_acc": val_acc,
    }, checkpoint_path)

    if val_acc > best_val_acc:
        best_val_acc = val_acc
        epochs_without_improvement = 0
        torch.save(model.state_dict(), os.path.join(CHECKPOINT_DIR, "best_model.pth"))
        print(f"  -> New best model saved (Val Acc: {val_acc:.2f}%)")
    else:
        epochs_without_improvement += 1
        if epochs_without_improvement >= PATIENCE:
            print(f"No improvement for {PATIENCE} epochs, stopping early.")
            break

print(f"Training complete. Best validation accuracy: {best_val_acc:.2f}%")