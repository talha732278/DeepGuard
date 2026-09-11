from datasets import load_dataset

dataset = load_dataset("ComplexDataLab/OpenFake", "core", split="validation", streaming=True)

count = 0
for example in dataset:
    count += 1
print(f"Validation split has {count} examples (streamed count)")