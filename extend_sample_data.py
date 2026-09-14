"""
Extends sample_data/{real,fake} with NEW images beyond what's already
downloaded, rather than re-pulling the same first N images load_data.py
already saved.

OpenFake's "core" streaming order is deterministic (fixed parquet row
order, no shuffle), so re-iterating from the start would reproduce the
same first 5,000 real / 5,000 fake images we already have. This script
counts what's already on disk, skips that many matches per label
(without decoding/saving them — cheap relative to the network fetch,
which is unavoidable either way for a sequential stream with no saved
resume cursor), then saves new images with continuing filenames.

Network transfer of the already-seen portion still happens (HF streaming
has no cheap seek), so this is not free — see the progress log for real
throughput.
"""
import os
import sys
import time

from datasets import load_dataset

TARGET_PER_CLASS = int(sys.argv[1]) if len(sys.argv) > 1 else 15000

os.makedirs("sample_data/real", exist_ok=True)
os.makedirs("sample_data/fake", exist_ok=True)

existing_real = len([f for f in os.listdir("sample_data/real") if f.endswith(".jpg")])
existing_fake = len([f for f in os.listdir("sample_data/fake") if f.endswith(".jpg")])
print(f"Already on disk: {existing_real} real, {existing_fake} fake")
print(f"Target: {TARGET_PER_CLASS} each (new: {TARGET_PER_CLASS - existing_real} real, {TARGET_PER_CLASS - existing_fake} fake)")

real_seen = 0   # matches seen so far this run (skipped + saved)
fake_seen = 0
real_count = existing_real  # saved-to-disk count, continues the filename sequence
fake_count = existing_fake
skipped = 0

t0 = time.time()
for split_name in ["validation", "test"]:
    if real_count >= TARGET_PER_CLASS and fake_count >= TARGET_PER_CLASS:
        break

    print(f"--- Processing split: {split_name} (elapsed {time.time()-t0:.0f}s) ---", flush=True)
    dataset = load_dataset("ComplexDataLab/OpenFake", "core", split=split_name, streaming=True)
    iterator = iter(dataset)

    while real_count < TARGET_PER_CLASS or fake_count < TARGET_PER_CLASS:
        try:
            example = next(iterator)
        except StopIteration:
            print(f"Reached end of {split_name} split.")
            break
        except Exception:
            skipped += 1
            continue

        try:
            label = example["label"]

            if label == "real":
                real_seen += 1
                if real_seen <= existing_real:
                    continue  # already have this one on disk
                if real_count < TARGET_PER_CLASS:
                    image = example["image"]
                    if image.mode != "RGB":
                        image = image.convert("RGB")
                    image.save(f"sample_data/real/real_{real_count}.jpg")
                    real_count += 1
            elif label == "fake":
                fake_seen += 1
                if fake_seen <= existing_fake:
                    continue
                if fake_count < TARGET_PER_CLASS:
                    image = example["image"]
                    if image.mode != "RGB":
                        image = image.convert("RGB")
                    image.save(f"sample_data/fake/fake_{fake_count}.jpg")
                    fake_count += 1
        except Exception:
            skipped += 1
            continue

        total_seen = real_seen + fake_seen
        if total_seen % 500 == 0:
            elapsed = time.time() - t0
            print(
                f"  scanned {total_seen} matches (real={real_count}/{TARGET_PER_CLASS}, "
                f"fake={fake_count}/{TARGET_PER_CLASS}, {elapsed:.0f}s, "
                f"{total_seen/elapsed:.2f} matches/s)",
                flush=True,
            )

    print(f"After {split_name}: {real_count} real, {fake_count} fake on disk so far")

print(f"\nFINAL: {real_count} real, {fake_count} fake images on disk in sample_data/")
print(f"Skipped {skipped} corrupted/unreadable examples")
print(f"Total time: {(time.time()-t0)/3600:.2f} hours")
