import torch
import torch.nn as nn
from torchvision import transforms, models
from PIL import Image
import cv2
import os

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

# --- Load the trained video model ---
model = models.resnet18(weights=None)
model.fc = nn.Sequential(
    nn.Dropout(0.5),
    nn.Linear(model.fc.in_features, 2)
)
model.load_state_dict(torch.load("archive/checkpoints_video/best_model.pth", map_location=device))
model = model.to(device)
model.eval()

transform = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
])

classes = ["fake", "real"]  # matches ImageFolder's alphabetical order

def extract_frames_for_test(video_path, every_n_frames=15, max_frames=10):
    cap = cv2.VideoCapture(video_path)
    frames = []
    frame_count = 0
    while len(frames) < max_frames:
        ret, frame = cap.read()
        if not ret:
            break
        if frame_count % every_n_frames == 0:
            frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            pil_image = Image.fromarray(frame_rgb)
            frames.append(pil_image)
        frame_count += 1
    cap.release()
    return frames

def analyze_video(video_path):
    frames = extract_frames_for_test(video_path)
    if not frames:
        return "Error: no frames extracted"

    fake_scores = []
    for frame in frames:
        tensor = transform(frame).unsqueeze(0).to(device)
        with torch.no_grad():
            output = model(tensor)
            probs = torch.softmax(output, dim=1)[0]
            fake_scores.append(probs[0].item())  # index 0 = "fake"

    avg_fake_score = sum(fake_scores) / len(fake_scores)
    verdict = "FAKE" if avg_fake_score > 0.5 else "REAL"
    confidence = avg_fake_score if verdict == "FAKE" else (1 - avg_fake_score)

    print(f"Video: {video_path}")
    print(f"Frames analyzed: {len(frames)}")
    print(f"Per-frame fake scores: {[round(s, 3) for s in fake_scores]}")
    print(f"Verdict: {verdict} ({confidence*100:.1f}% confidence)")

# --- Test it ---
# Replace the hardcoded line at the bottom of test_video_model.py with:
video_path = input("Enter the path to a video file: ").strip()
analyze_video(video_path)