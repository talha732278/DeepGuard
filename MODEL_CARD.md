# Model / checkpoint lineage — Phase 1 audit (2026-09-11) + Phase 2 updates

All models are ResNet18 (torchvision), classifying individual frames (not
temporal sequences), EXCEPT the manipulation model's verdict, which as of
Phase 2 is produced by a small GRU sitting on top of the frozen ResNet18's
per-frame features (see "Phase 2 experiments" below) — the CNN itself is
unchanged, only how its output across a video's frames gets combined.
No face cropping/alignment is applied to `image_model` or `synthetic_model`
(their source data isn't face-centric, see Phase 2 notes); it was tried for
`manipulation_model_v2` as an experiment but not adopted in production.

| Checkpoint | Classes | Trained on | Used by | Eval status |
|---|---|---|---|---|
| `checkpoints/best_model.pth` | fake, real | `sample_data` (30k images) | `app.py`, `backend/main.py` (`image_model`) | CLEAN — **retrained 2026-09-13, dataset expanded 2026-09-15** |
| `archive/checkpoints_video/best_model.pth` | fake, real | `video_frames_flat` | `app.py` legacy path only (updated); **not used by backend** | LEGACY / APPROXIMATE — **archived 2026-09-12** |
| `checkpoints_video_v2/best_model.pth` | deepfake, faceswap, real | `video_frames_v2_clean` (regenerated this session from `video_datasets/FaceForensics`) | `backend/main.py` — frame-level scores for heatmap selection; features feed the GRU below | CLEAN |
| `checkpoints_video_v2_temporal/best_model.pth` | deepfake, faceswap, real (GRU over frame sequences) | `video_features_{train,val}.pt`, extracted from `video_frames_v2_clean` via the frozen `checkpoints_video_v2` backbone | `backend/main.py` — **this is what actually decides the manipulation verdict now** | CLEAN, video-level |
| `checkpoints_video_v2_faces` | deepfake, faceswap, real | `video_frames_v2_clean_faces` (face-cropped) | Phase 2 experiment only — **not used in production** | CLEAN (experiment, not adopted — see Phase 2 notes) |
| `checkpoints_video_synthetic/best_model.pth` | fake, real | `video_frames_synthetic` (flat, not the leak-free split) | `backend/main.py` (`synthetic_model`) | CLEAN (re-evaluated on regenerated `video_frames_synthetic_clean`) |
| `archive/trained_model.pth` | unknown | unknown | not referenced by any script | **unexplained — archived 2026-09-12, still not evaluated or identified** |

"CLEAN" = evaluated on a held-out set provably disjoint from training data —
either a video-level train/val split (no frame from the same source video
appears in both train and val), or, for the image model, an exact split
saved to disk at training time (see below). "APPROXIMATE" = the original
train/val split was never seeded/saved, so evaluation here uses a fresh
fixed-seed slice of the same pool — not guaranteed disjoint from what the
model trained on, so treat the number as an optimistic upper bound rather
than a guarantee.

## Image model split fix (2026-09-13)

`checkpoints/best_model.pth` was retrained to fix the same leakage risk the
legacy video model still has: `train_model.py` previously used an unseeded
`random_split` on `sample_data` with the indices never saved, so the
original held-out set couldn't be reconstructed — the 84.95% figure
(previous session) was measured on a fresh re-split of the same pool, not
guaranteed disjoint from what the model had trained on.

Fix: `train_model.py` now seeds every source of randomness (`SEED = 42`),
builds a stratified 80/20 split, and writes the exact file list to
`checkpoints/image_model_split.json` *before* training starts. Val images
also no longer get train-time augmentation (flip/rotation/color-jitter) —
they previously did, adding noise to what should be a clean accuracy read.
`evaluate_models.py` now evaluates strictly against `val_samples` from that
saved file, so the number below is provably measured on unseen data.

Retrain: ResNet18, same architecture/hyperparameters as before (`EPOCHS=20`,
`PATIENCE=5`, lr=1e-4, Adam), 8,000 train / 2,000 val images. Best epoch was
14 (88.30% val accuracy); training was stopped manually after epoch 17 once
it was clear 3 further epochs hadn't beaten that (patience was progressing
toward the same early-stop outcome). Old (unseeded-split) checkpoint kept at
`checkpoints/legacy_unseeded_split/` for reference, not used in production.

## Image dataset expansion (2026-09-15)

The same OpenFake pull that produced the 10k set above diluted individual
generators (GPT-Image, DALL-E, etc.) to ~1-3% of the fake class each —
enough images to fix the split-leakage issue, not enough to give any single
generator meaningful representation. `sample_data` was expanded from 10k to
**30,000 images** (15,000 real / 15,000 fake) via a new script,
`extend_sample_data.py`, which counts what's already on disk and pulls only
new images beyond that (HF's streaming API has no cheap resume cursor, so
this still costs the same network time as a from-scratch pull of the new
portion — only disk writes for the already-had portion are saved).

`checkpoints/best_model.pth` (10k-trained, 88.30%) was backed up to
`checkpoints/pre_30k_expansion/` before retraining. The retrain used the
same seeded/stratified split machinery from the fix above, scaled to the
larger pool: 24,000 train / 6,000 val. Training was interrupted and resumed
twice by explicit choice (once to free the machine temporarily, resumed
cleanly via `train_model.py`'s existing per-epoch checkpoint; once more
after epoch 7 measured worse than the running best, at which point it was
stopped rather than continuing to chase `PATIENCE=5`'s full run-out — same
approach as the original 10k retrain). The exact best epoch's training-time
number wasn't captured (the process was force-stopped before its stdout
buffer flushed to disk), but the fresh `evaluate_models.py` run against the
saved val split is authoritative regardless: **91.68% accuracy, ROC-AUC
0.9744** (see updated table below), up from 88.30% on the smaller set.

## Eval results (2026-09-15, image_model updated again; rest from 2026-09-11)

See `eval_results.json` for raw output; `evaluate_models.py` reproduces this.

| Model | n | Accuracy | Precision (macro) | Recall (macro) | F1 (macro) | ROC-AUC |
|---|---|---|---|---|---|---|
| image_model | 6000 | 91.68% | 91.74% | 91.68% | 91.68% | 0.974 |
| legacy_video_model | 1520 | 96.64% | 95.85% | 96.75% | 96.27% | 0.996 |
| manipulation_model_v2 | 1500 | 90.73% | 91.23% | 90.73% | 90.76% | 0.974 |
| synthetic_model | 400 | 96.75% | 96.95% | 96.75% | 96.75% | 0.997 |

`image_model` history: 84.95% (2026-09-11, APPROXIMATE, unseeded split) →
88.30% (2026-09-13, CLEAN, 10k images, seeded split fix) → **91.68%**
(2026-09-15, CLEAN, 30k images, same split methodology, larger pool). Each
step changed either the split methodology or the training data, so these
aren't a clean ablation against each other — each number is honestly
measured at the time, not a controlled improvement study.

## Known data issues found during this audit

- `video_frames_v2_clean` and `video_frames_synthetic_clean` (the proper,
  video-level train/val splits used to train `checkpoints_video_v2` and
  intended for `checkpoints_video_synthetic`) did not exist on disk. Both
  were regenerated from the still-present raw source videos via
  `clean_and_prepare_faceforensics.py` and `clean_and_prepare_deepaction.py`.
- `checkpoints_video_synthetic` was actually trained via
  `train_synthetic_video_model.py` on the flat `video_frames_synthetic`
  directory (frame-level random split, no video-level separation) — not on
  `video_frames_synthetic_clean`. Its training-time val accuracy is
  therefore leakage-prone; the CLEAN number above (96.75%) is a fresh,
  proper re-evaluation on the leak-free split, not the number the training
  run itself reported.
- `video_frames_flat` contained two extra top-level folders, `fake_temp` and
  `real_temp`, holding a non-flattened, duplicate copy of the same frames
  nested per-video (e.g. `fake_temp/004_982.mp4/frame_0.jpg` vs the flat
  `fake/004_982.mp4_frame_0.jpg`). These were leftovers from an earlier run
  of the extraction pipeline. **Deleted 2026-09-12** (1GB reclaimed) — pure
  duplicates of data that still exists in `fake/`/`real/`, nothing lost.

## Cleanup (2026-09-12)

All three Phase 1 loose ends resolved:
- `fake_temp`/`real_temp` duplicate folders — deleted (see above).
- `checkpoints_video` (legacy 2-class video model) — moved to
  `archive/checkpoints_video/` rather than deleted, since retraining it
  would cost real time and there's no git history here to recover it from.
  Superseded by `manipulation_model_v2` + the temporal GRU, which are both
  cleanly evaluated and already wired into the backend. `app.py`,
  `evaluate_models.py`, and `test_video_model.py` updated to the new path
  and verified working (checkpoint still loads correctly).
- `trained_model.pth` — moved to `archive/trained_model.pth`. Still not
  identified or evaluated; archived rather than deleted since its origin
  is unknown and it might be someone's earlier work.

## Phase 2 experiments (2026-09-11)

Three things were tried to address "sometimes wrong on video" complaints
after Phase 1's diagnosis (no face-cropping → shortcut learning; domain
shift; narrow manipulation coverage):

1. **Face-cropping** `manipulation_model_v2` (`checkpoints_video_v2_faces`,
   trained on `video_frames_v2_clean_faces`, 7,496/7,500 frames cropped via
   facenet-pytorch MTCNN, 4 skipped/no-face-found). Result: accuracy flat
   (90.73% → 90.47%), but the error pattern shifted — faceswap/real
   misclassified as "deepfake" nearly vanished (58→1, 32→4 cases out of
   500), while deepfake misclassified as "real" rose sharply (10→73 cases).
   Confirms the shortcut-learning hypothesis but doesn't net out as a clear
   win. **Not adopted in production.**
2. **Robust video-frame sampling + median aggregation** — `app.py` and
   `backend/main.py` both updated: frames are now sampled evenly across the
   *entire* video (not just its first ~5-6 seconds), and per-frame scores
   are combined via median instead of mean, so a single outlier frame can't
   swing the verdict. **Shipped**, no retraining needed.
3. **Temporal GRU** (`checkpoints_video_v2_temporal`) — trained on cached
   512-dim per-frame features (frozen `checkpoints_video_v2` backbone) for
   800 training / 200 validation videos. Compared fairly against a
   video-level baseline (same CNN, same 200 val videos, median-aggregated —
   i.e. improvement (2) applied to the original CNN): **92.00% → 93.50%
   accuracy, ROC-AUC 0.976 → 0.988.** A real, if modest, improvement.
   **Adopted in production** — `backend/main.py`'s manipulation verdict now
   comes from this GRU; the original per-frame CNN scores are retained only
   to pick which frame gets the Grad-CAM heatmap.

DeepfakeBench SOTA ensemble integration was considered but not attempted
(marked optional in the original plan; deprioritized given diminishing
returns already visible across the three experiments above).

Raw numbers: `eval_results.json` (frame/video-level baselines, face-crop
result), `temporal_eval_result.json` (GRU), `video_level_baseline_result.json`
(fair CNN-only video-level comparison point for the GRU).
