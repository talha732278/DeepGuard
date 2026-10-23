"""
Compares deepfake/face-swap model candidates at VIDEO level (mean softmax
over a video's frames, as summarize_person in backend/main.py does):

- production: checkpoints_video_v2 CNN features -> temporal GRU, whole frame
  (the current live path, analyze_deepfake_whole_frame)
- combo_whole: train_model1_v2.py on FF++ + Celeb-DF++ whole frames
- combo_faces: train_model1_v2.py on FF++ + Celeb-DF++ YuNet face crops

on (1) the FF++ and Celeb-DF++ val videos, per source, and (2) DF26 (real vs
fake, any non-"real" call counts as fake). On DF26 the face model follows
the backend's per-person path: YuNet faces tracked into people, the video
called by its most suspicious person, falling back to the production
whole-frame GRU when no person is visible in enough frames.

Usage: python evaluate_deepfake_combo.py [FRAMES_ROOT]
"""
import json
import os
import sys
from collections import defaultdict

import numpy as np
import torch
from PIL import Image
from sklearn.metrics import roc_auc_score

sys.path.insert(0, os.path.abspath("backend"))
os.chdir("backend")  # main.py resolves checkpoints relative to backend/
import main  # noqa: E402
os.chdir("..")

from evaluate_video_models_df26 import extract_frames_from_video, iter_df26_clips  # noqa: E402

CLASSES = main.MANIPULATION_CLASSES  # deepfake, faceswap, real
REAL = CLASSES.index("real")
FR = sys.argv[1] if len(sys.argv) > 1 else "."
dev = main.device


def load(path):
    return main.load_model(path, 3)


def probs_batch(model, imgs):
    with torch.no_grad():
        x = torch.stack([main.transform(i) for i in imgs]).to(dev)
        return torch.softmax(model(x), dim=1).cpu().numpy()


def gru_probs(imgs):
    """The live whole-frame path: CNN features (padded/truncated to 10) -> GRU."""
    with torch.no_grad():
        x = torch.stack([main.transform(i) for i in imgs]).to(dev)
        feats = main.manipulation_feature_extractor(x)
        if feats.size(0) < 10:
            feats = torch.cat([feats, feats[-1:].repeat(10 - feats.size(0), 1)])
        return torch.softmax(main.temporal_gru(feats[:10].unsqueeze(0)), dim=1)[0].cpu().numpy()


def val_videos(roots):
    """Yields (source, class, whole_frame_paths, face_frame_paths)."""
    for split_root, face_split_root, tag in roots:
        for cls in CLASSES:
            cdir = os.path.join(split_root, "val", cls)
            for vid in sorted(os.listdir(cdir)):
                src = f"{tag}-{cls}" if tag == "FF++" else vid.split("__")[0]
                wf = [os.path.join(cdir, vid, f) for f in sorted(os.listdir(os.path.join(cdir, vid)))]
                fdir = os.path.join(face_split_root, "val", cls, vid)
                ff = [os.path.join(fdir, f) for f in sorted(os.listdir(fdir))] if os.path.isdir(fdir) else []
                yield src, cls, wf, ff


def score_val(models):
    roots = [
        (os.path.join(FR, "video_frames_v2_clean"), os.path.join(FR, "video_frames_v2_clean_yunet_faces"), "FF++"),
        (os.path.join(FR, "video_frames_celebdfpp"), "video_frames_celebdfpp_faces", "CDF"),
    ]
    stats = {m: defaultdict(lambda: [0, 0, 0]) for m in models}  # src -> [3-class ok, binary ok, n]
    no_face = 0
    for src, cls, wf, ff in val_videos(roots):
        whole = [Image.open(p).convert("RGB") for p in wf]
        faces = [Image.open(p).convert("RGB") for p in ff]
        for name, (kind, model) in models.items():
            if kind == "gru":
                avg = gru_probs(whole)
            elif kind == "whole":
                avg = probs_batch(model, whole).mean(0)
            else:
                if faces:
                    avg = probs_batch(model, faces).mean(0)
                else:  # backend falls back to the whole-frame GRU too
                    no_face += 1
                    avg = gru_probs(whole)
            pred = int(avg.argmax())
            s = stats[name][src]
            s[0] += CLASSES[pred] == cls
            s[1] += (pred == REAL) == (cls == "real")
            s[2] += 1
    out = {}
    for name, per in stats.items():
        tot = np.sum(list(per.values()), axis=0)
        out[name] = {
            "video_acc_3class": round(100 * tot[0] / tot[2], 2),
            "video_acc_real_vs_fake": round(100 * tot[1] / tot[2], 2),
            "n": int(tot[2]),
            "per_source_3class_acc": {s: [round(100 * v[0] / v[2], 1), v[2]] for s, v in sorted(per.items())},
        }
    out["face_model_videos_without_any_face"] = no_face
    return out


def df26_face_suspicion(model, frames):
    """Backend per-person logic without heatmaps; None -> no person tracked."""
    boxes = [main._detect_faces(f) for f in frames]
    min_frames = max(1, int(np.ceil(len(frames) * main.FACE_PRESENCE_MIN_RATIO)))
    tracks = [t for t in main.track_faces(boxes) if len(t) >= min_frames]
    if not tracks:
        return None
    worst = 0.0
    for track in tracks:
        crops = [main._crop_face(frames[fi], boxes[fi][bi]) for fi, bi in track]
        worst = max(worst, 1 - float(probs_batch(model, crops).mean(0)[REAL]))
    return worst


def score_df26(models):
    scores = {m: ([], defaultdict(list)) for m in models}
    fallback = 0
    clips = list(iter_df26_clips())
    for i, (path, gen) in enumerate(clips):
        frames = extract_frames_from_video(path)
        if not frames:
            continue
        gru_fake = 1 - float(gru_probs(frames)[REAL])
        for name, (kind, model) in models.items():
            if kind == "gru":
                s = gru_fake
            elif kind == "whole":
                s = 1 - float(probs_batch(model, frames).mean(0)[REAL])
            else:
                s = df26_face_suspicion(model, frames)
                if s is None:
                    fallback += 1
                    s = gru_fake
            real, fakes = scores[name]
            (real if gen is None else fakes[gen]).append(s)
        if (i + 1) % 300 == 0:
            print(f"  DF26 {i+1}/{len(clips)}", flush=True)
    out = {"face_model_fell_back_to_whole_frame": fallback}
    for name, (real, fakes) in scores.items():
        per, accs, aucs = {}, [], []
        for gen, fs in sorted(fakes.items()):
            y = [0] * len(real) + [1] * len(fs)
            sc = real + fs
            acc = 100 * np.mean([(s > 0.5) == bool(t) for s, t in zip(sc, y)])
            auc = 100 * roc_auc_score(y, sc)
            per[gen] = {"acc": round(acc, 2), "auc": round(auc, 2),
                        "fakes_caught": round(100 * np.mean([s > 0.5 for s in fs]), 1)}
            accs.append(acc)
            aucs.append(auc)
        out[name] = {"real_passed": round(100 * np.mean([s <= 0.5 for s in real]), 1),
                     "macro_acc": round(float(np.mean(accs)), 2),
                     "macro_auc": round(float(np.mean(aucs)), 2), "per_generator": per}
    return out


def main_():
    models = {
        "production_gru": ("gru", None),
        "combo_whole": ("whole", load("checkpoints_video_combo_whole/best_model.pth")),
        "combo_faces": ("faces", load("checkpoints_video_combo_faces/best_model.pth")),
    }
    results = {"val": score_val(models)}
    print(json.dumps(results["val"], indent=1), flush=True)
    results["df26"] = score_df26(models)
    for name in models:
        r = results["df26"][name]
        print(f"DF26 {name}: real passed {r['real_passed']}%, macro acc {r['macro_acc']}%, macro AUC {r['macro_auc']}")
        for g, v in r["per_generator"].items():
            print(f"   {g:28s} acc {v['acc']:6.2f}  auc {v['auc']:6.2f}  caught {v['fakes_caught']}%")
    print("face model fell back on", results["df26"]["face_model_fell_back_to_whole_frame"], "DF26 clips")
    with open("deepfake_combo_eval.json", "w") as f:
        json.dump(results, f, indent=1)


if __name__ == "__main__":
    main_()
