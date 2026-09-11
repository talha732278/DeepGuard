from huggingface_hub import HfApi

api = HfApi()
info = api.dataset_info("ej2/df", files_metadata=True)
for f in info.siblings:
    if f.rfilename in ["data/FaceForensics++.zip", "data/DFDC.zip"]:
        size_gb = f.size / (1024**3) if f.size else "unknown"
        print(f"{f.rfilename}: {size_gb:.2f} GB" if isinstance(size_gb, float) else f"{f.rfilename}: size unknown")