"""
Extract fixed-length log-mel-spectrogram features for the ASVspoof2019 LA
partition (train/dev/eval), caching them as dense .npz arrays the same way
the FFT/landmark research scripts already cache their features in this repo.

Loads audio via soundfile, not torchaudio.load() — torchaudio's torchcodec
backend fails to load on this machine (see deepguard-repo-and-account-quirks
memory). torchaudio's pure-torch ops (MelSpectrogram, resample) still work
once a waveform tensor already exists.

Clips are fixed to 4.0s (64000 samples @ 16kHz) by zero-padding (short) or
center-cropping (long) before the mel transform, so every sample in a split
produces an identically-shaped spectrogram and can be cached as one dense
array instead of a list of variable-length tensors.
"""
import gc
import os
import time

import numpy as np
import soundfile as sf
import torch
import torchaudio

LA_ROOT = "audio_datasets/ASVspoof2019_LA/LA"
OUT_DIR = "audio_datasets/ASVspoof2019_LA_features"
os.makedirs(OUT_DIR, exist_ok=True)

SAMPLE_RATE = 16000
FIXED_SECONDS = 4.0
FIXED_LEN = int(SAMPLE_RATE * FIXED_SECONDS)

mel_transform = torchaudio.transforms.MelSpectrogram(
    sample_rate=SAMPLE_RATE, n_fft=512, win_length=400, hop_length=160, n_mels=80
)

SPLITS = {
    "train": ("ASVspoof2019_LA_train", "ASVspoof2019.LA.cm.train.trn.txt"),
    "dev": ("ASVspoof2019_LA_dev", "ASVspoof2019.LA.cm.dev.trl.txt"),
    "eval": ("ASVspoof2019_LA_eval", "ASVspoof2019.LA.cm.eval.trl.txt"),
}


def load_fixed_length(path):
    audio, sr = sf.read(path, dtype="float32")
    waveform = torch.from_numpy(audio).unsqueeze(0)
    if sr != SAMPLE_RATE:
        waveform = torchaudio.functional.resample(waveform, sr, SAMPLE_RATE)

    n = waveform.shape[1]
    if n < FIXED_LEN:
        waveform = torch.nn.functional.pad(waveform, (0, FIXED_LEN - n))
    elif n > FIXED_LEN:
        start = (n - FIXED_LEN) // 2
        waveform = waveform[:, start:start + FIXED_LEN]
    return waveform


def extract_split(split_name, folder_name, protocol_name):
    """Writes X via plain sequential binary writes (with periodic flush +
    fsync) instead of a numpy memmap. A first attempt used np.memmap
    (mode='w+') and OOM-killed on the eval split (~8.5GB) -- Windows seems
    to accumulate dirty mmap pages in RAM faster than it writes them back,
    which a plain buffered file write + fsync avoids. Loading later uses a
    read-only np.memmap against this raw file, which is safe (no dirty
    pages to accumulate when only reading)."""
    protocol_path = f"{LA_ROOT}/ASVspoof2019_LA_cm_protocols/{protocol_name}"
    flac_dir = f"{LA_ROOT}/{folder_name}/flac"

    with open(protocol_path) as f:
        rows = [line.split() for line in f.read().splitlines()]

    n = len(rows)
    n_frames = FIXED_LEN // 160 + 1
    print(f"[{split_name}] {n} files, X shape ({n}, 80, {n_frames})")

    x_path = f"{OUT_DIR}/{split_name}_X.raw"
    y = np.zeros(n, dtype=np.int64)
    system_ids = []
    filenames = []

    t0 = time.time()
    with open(x_path, "wb") as fout:
        for i, parts in enumerate(rows):
            filename, system_id, label = parts[1], parts[3], parts[4]
            waveform = load_fixed_length(f"{flac_dir}/{filename}.flac")
            mel = mel_transform(waveform)
            log_mel = torch.log(mel + 1e-9).squeeze(0).numpy().astype(np.float32)
            fout.write(log_mel.tobytes())
            y[i] = 1 if label == "bonafide" else 0
            system_ids.append(system_id)
            filenames.append(filename)

            if (i + 1) % 2000 == 0:
                fout.flush()
                os.fsync(fout.fileno())
                elapsed = time.time() - t0
                rate = (i + 1) / elapsed
                eta = (n - i - 1) / rate
                print(f"  {i+1}/{n} ({rate:.1f} files/s, ETA {eta/60:.1f} min)", flush=True)

        fout.flush()
        os.fsync(fout.fileno())

    meta_path = f"{OUT_DIR}/{split_name}_meta.npz"
    np.savez_compressed(
        meta_path, y=y, system_ids=np.array(system_ids), filenames=np.array(filenames),
        shape=np.array([n, 80, n_frames]),
    )
    elapsed = time.time() - t0
    print(f"[{split_name}] done in {elapsed/60:.1f} min -> {x_path} + {meta_path}")
    print(f"[{split_name}] label balance: bonafide={int(y.sum())}, spoof={int((y==0).sum())}")


if __name__ == "__main__":
    for split_name, (folder_name, protocol_name) in SPLITS.items():
        extract_split(split_name, folder_name, protocol_name)
        gc.collect()
    print("All splits extracted.")
