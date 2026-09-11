from huggingface_hub import hf_hub_download

print("Downloading DFDC.zip...")
dfdc_path = hf_hub_download(repo_id="ej2/df", repo_type="dataset", filename="data/DFDC.zip")
print(f"Saved to: {dfdc_path}")

labels_path = hf_hub_download(repo_id="ej2/df", repo_type="dataset", filename="data/labels.csv")
print(f"Labels saved to: {labels_path}")