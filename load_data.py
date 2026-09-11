from datasets import load_dataset
import os

os.makedirs("sample_data/real", exist_ok=True)
os.makedirs("sample_data/fake", exist_ok=True)

max_per_class = 50000
real_count = 0
fake_count = 0
skipped = 0

for split_name in ["validation", "test"]:
    if real_count >= max_per_class and fake_count >= max_per_class:
        break

    print(f"--- Processing split: {split_name} ---")
    dataset = load_dataset("ComplexDataLab/OpenFake", "core", split=split_name, streaming=True)
    iterator = iter(dataset)

    while real_count < max_per_class or fake_count < max_per_class:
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
            image = example["image"]

            if image.mode != "RGB":
                image = image.convert("RGB")

            if label == "real" and real_count < max_per_class:
                image.save(f"sample_data/real/real_{real_count}.jpg")
                real_count += 1
            elif label == "fake" and fake_count < max_per_class:
                image.save(f"sample_data/fake/fake_{fake_count}.jpg")
                fake_count += 1
        except Exception:
            skipped += 1
            continue

    print(f"After {split_name}: {real_count} real, {fake_count} fake so far")

print(f"FINAL: Saved {real_count} real and {fake_count} fake images to sample_data/")
print(f"Skipped {skipped} corrupted/unreadable examples")