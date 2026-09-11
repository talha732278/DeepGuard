import streamlit as st
import tempfile
import os
import requests
import torch
import torch.nn as nn
import numpy as np
import cv2
from torchvision import transforms, models
from PIL import Image
from pytorch_grad_cam import GradCAM
from pytorch_grad_cam.utils.model_targets import ClassifierOutputTarget
from pytorch_grad_cam.utils.image import show_cam_on_image

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

@st.cache_resource
def load_video_model():
    model = models.resnet18(weights=None)
    model.fc = nn.Sequential(nn.Dropout(0.5), nn.Linear(model.fc.in_features, 2))
    model.load_state_dict(torch.load("archive/checkpoints_video/best_model.pth", map_location=device))
    model = model.to(device)
    model.eval()
    return model

@st.cache_resource
def load_image_model():
    model = models.resnet18(weights=None)
    model.fc = nn.Sequential(nn.Dropout(0.5), nn.Linear(model.fc.in_features, 2))
    model.load_state_dict(torch.load("checkpoints/best_model.pth", map_location=device))
    model = model.to(device)
    model.eval()
    return model

video_model = load_video_model()
image_model = load_image_model()

transform = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
])

def generate_heatmap(model, pil_image):
    """Returns a heatmap-overlaid image (as numpy array, 0-255) for the FAKE class."""
    img_resized = pil_image.resize((224, 224))
    img_np = np.array(img_resized).astype(np.float32) / 255.0

    tensor = transform(pil_image).unsqueeze(0).to(device)

    target_layer = model.layer4[-1]
    cam = GradCAM(model=model, target_layers=[target_layer])
    grayscale_cam = cam(input_tensor=tensor, targets=[ClassifierOutputTarget(0)])  # 0 = "fake"
    grayscale_cam = grayscale_cam[0, :]

    visualization = show_cam_on_image(img_np, grayscale_cam, use_rgb=True)
    return visualization

def predict_image(model, pil_image):
    tensor = transform(pil_image).unsqueeze(0).to(device)
    with torch.no_grad():
        output = model(tensor)
        probs = torch.softmax(output, dim=1)[0]
    fake_score = probs[0].item()
    verdict = "FAKE" if fake_score > 0.5 else "REAL"
    confidence = fake_score if verdict == "FAKE" else (1 - fake_score)
    return verdict, confidence * 100, fake_score

# --- Video helpers ---
def extract_frames_for_test(video_path, max_frames=10):
    """Sample up to max_frames evenly across the WHOLE video, not just its
    first few seconds — a fixed stride only ever covered the start of
    longer videos."""
    cap = cv2.VideoCapture(video_path)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if total <= 0:
        frames = []
        frame_count = 0
        while len(frames) < max_frames:
            ret, frame = cap.read()
            if not ret:
                break
            if frame_count % 15 == 0:
                frames.append(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
            frame_count += 1
        cap.release()
        return frames

    target_indices = set(np.linspace(0, total - 1, num=min(max_frames, total), dtype=int).tolist())
    frames = []
    idx = 0
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        if idx in target_indices:
            frames.append(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
        idx += 1
    cap.release()
    return frames

def analyze_video(video_path):
    frames = extract_frames_for_test(video_path)
    if not frames:
        return None, "Could not extract frames from this video."

    fake_scores = []
    for frame in frames:
        _, _, fake_score = predict_image(video_model, frame)
        fake_scores.append(fake_score)

    # Median rather than mean — one outlier frame (motion blur, occlusion,
    # a bad crop) shouldn't be able to swing the whole video's verdict.
    avg_fake_score = float(np.median(fake_scores))
    verdict = "FAKE" if avg_fake_score > 0.5 else "REAL"
    confidence = avg_fake_score if verdict == "FAKE" else (1 - avg_fake_score)

    # Find the most suspicious frame for the heatmap
    worst_frame_idx = fake_scores.index(max(fake_scores))
    worst_frame = frames[worst_frame_idx]
    heatmap = generate_heatmap(video_model, worst_frame)

    return {
        "verdict": verdict,
        "confidence": confidence * 100,
        "frame_scores": fake_scores,
        "worst_frame_idx": worst_frame_idx,
        "heatmap": heatmap,
        "original_frame": worst_frame,
    }, None

def download_video_from_url(url):
    response = requests.get(url, stream=True, timeout=30)
    response.raise_for_status()
    tmp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".mp4")
    for chunk in response.iter_content(chunk_size=8192):
        tmp_file.write(chunk)
    tmp_file.close()
    return tmp_file.name

# --- UI ---
st.title("AI Deepfake Detector")
st.write("Detect AI-generated or manipulated images and videos, with visual explanations.")

tab1, tab2, tab3 = st.tabs(["Video: Upload from PC", "Video: Paste a URL", "Image: Upload from PC"])

with tab1:
    uploaded_video = st.file_uploader("Choose a video file", type=["mp4", "mov", "avi"], key="video_upload")
    if uploaded_video is not None:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".mp4") as tmp_file:
            tmp_file.write(uploaded_video.read())
            video_path = tmp_file.name
        st.video(uploaded_video)

        with st.spinner("Analyzing video..."):
            result, error = analyze_video(video_path)

        if error:
            st.error(error)
        else:
            st.subheader(f"Verdict: {result['verdict']}")
            st.write(f"Confidence: {result['confidence']:.1f}%")
            st.write("Per-frame fake-likelihood scores:")
            st.line_chart(result["frame_scores"])

            st.write(f"Most suspicious frame (frame #{result['worst_frame_idx']}):")
            col1, col2 = st.columns(2)
            with col1:
                st.image(result["original_frame"], caption="Original frame")
            with col2:
                st.image(result["heatmap"], caption="Grad-CAM heatmap (red = influenced 'fake' verdict most)")

        os.remove(video_path)

with tab2:
    url = st.text_input("Paste a direct video URL (must end in .mp4 or similar)")
    if url and st.button("Fetch and analyze this URL"):
        try:
            with st.spinner("Downloading video..."):
                video_path = download_video_from_url(url)
            st.video(video_path)

            with st.spinner("Analyzing video..."):
                result, error = analyze_video(video_path)

            if error:
                st.error(error)
            else:
                st.subheader(f"Verdict: {result['verdict']}")
                st.write(f"Confidence: {result['confidence']:.1f}%")
                st.write("Per-frame fake-likelihood scores:")
                st.line_chart(result["frame_scores"])

                st.write(f"Most suspicious frame (frame #{result['worst_frame_idx']}):")
                col1, col2 = st.columns(2)
                with col1:
                    st.image(result["original_frame"], caption="Original frame")
                with col2:
                    st.image(result["heatmap"], caption="Grad-CAM heatmap (red = influenced 'fake' verdict most)")

            os.remove(video_path)
        except Exception as e:
            st.error(f"Could not download video: {e}")

with tab3:
    uploaded_image = st.file_uploader("Choose an image file", type=["jpg", "jpeg", "png"], key="image_upload")
    if uploaded_image is not None:
        pil_image = Image.open(uploaded_image).convert("RGB")
        st.image(pil_image, caption="Uploaded image", use_container_width=True)

        with st.spinner("Analyzing image..."):
            verdict, confidence, _ = predict_image(image_model, pil_image)
            heatmap = generate_heatmap(image_model, pil_image)

        st.subheader(f"Verdict: {verdict}")
        st.write(f"Confidence: {confidence:.1f}%")

        st.write("Visual explanation:")
        col1, col2 = st.columns(2)
        with col1:
            st.image(pil_image.resize((224, 224)), caption="Original image")
        with col2:
            st.image(heatmap, caption="Grad-CAM heatmap (red = influenced 'fake' verdict most)")