import torch
import torch.nn as nn
from torchvision import datasets, transforms, models
from torch.utils.data import DataLoader

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
model = models.resnet18(weights=None)
model.fc = nn.Sequential(nn.Dropout(0.5), nn.Linear(model.fc.in_features, 3))
model.load_state_dict(torch.load("checkpoints_video_v2/best_model.pth", map_location=device))
model.to(device)
model.eval()

transform = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
])

val_dataset = datasets.ImageFolder("video_frames_v2_clean/val_flat", transform=transform)
val_loader = DataLoader(val_dataset, batch_size=32, shuffle=False)
classes = val_dataset.classes
print("Classes:", classes)

confusion = [[0]*3 for _ in range(3)]
with torch.no_grad():
    for images, labels in val_loader:
        images = images.to(device)
        outputs = model(images)
        preds = torch.argmax(outputs, dim=1).cpu()
        for true, pred in zip(labels, preds):
            confusion[true.item()][pred.item()] += 1

print("Confusion matrix (rows=actual, cols=predicted):")
print("           ", classes)
for i, row in enumerate(confusion):
    print(classes[i], row)