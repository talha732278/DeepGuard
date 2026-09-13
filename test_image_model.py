import torch
import torch.nn as nn
from torchvision import transforms, models
from PIL import Image

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

model = models.resnet18(weights=None)
model.fc = nn.Sequential(nn.Dropout(0.5), nn.Linear(model.fc.in_features, 2))
model.load_state_dict(torch.load("checkpoints/best_model.pth", map_location=device))
model = model.to(device)
model.eval()

transform = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
])

def predict(image_path):
    image = Image.open(image_path).convert("RGB")
    tensor = transform(image).unsqueeze(0).to(device)
    with torch.no_grad():
        output = model(tensor)
        probs = torch.softmax(output, dim=1)[0]
    classes = ["fake", "real"]  # matches your ImageFolder class order
    predicted_class = classes[torch.argmax(probs).item()]
    confidence = torch.max(probs).item() * 100
    return predicted_class, confidence

# Test on a couple of your own sample images
test_images = ["sample_data/real/real_10.jpg", "sample_data/fake/fake_10.jpg"]
for img_path in test_images:
    pred, conf = predict(img_path)
    print(f"{img_path} -> Predicted: {pred} ({conf:.1f}% confidence)")