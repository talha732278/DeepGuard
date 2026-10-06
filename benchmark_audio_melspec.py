import time
import random
import numpy as np
import soundfile as sf
import torch
import torchaudio

LA_ROOT = "audio_datasets/ASVspoof2019_LA/LA"
PROTOCOL = f"{LA_ROOT}/ASVspoof2019_LA_cm_protocols/ASVspoof2019.LA.cm.train.trn.txt"
FLAC_DIR = f"{LA_ROOT}/ASVspoof2019_LA_train/flac"

with open(PROTOCOL) as f:
    lines = [l.split() for l in f.read().splitlines()]

random.seed(42)
sample = random.sample(lines, 200)

mel_transform = torchaudio.transforms.MelSpectrogram(
    sample_rate=16000, n_fft=512, win_length=400, hop_length=160, n_mels=80
)

durations = []
t0 = time.time()
for parts in sample:
    filename = parts[1]
    path = f"{FLAC_DIR}/{filename}.flac"
    audio, sr = sf.read(path, dtype="float32")
    waveform = torch.from_numpy(audio).unsqueeze(0)
    if sr != 16000:
        waveform = torchaudio.functional.resample(waveform, sr, 16000)
    mel = mel_transform(waveform)
    log_mel = torch.log(mel + 1e-9)
    durations.append(waveform.shape[1] / 16000)
elapsed = time.time() - t0

n = len(sample)
print(f"Processed {n} files in {elapsed:.2f}s -> {elapsed/n*1000:.1f} ms/file")
print(f"Avg clip duration: {sum(durations)/n:.2f}s")

full_counts = {"train": 25380, "dev": 24986, "eval": 71933}
per_file = elapsed / n
for split, count in full_counts.items():
    est = per_file * count
    print(f"{split}: {count} files -> est. {est/60:.1f} min")
total = sum(full_counts.values())
print(f"TOTAL ({total} files) -> est. {per_file*total/60:.1f} min")
