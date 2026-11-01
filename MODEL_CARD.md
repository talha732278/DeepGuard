# Model / checkpoint lineage — Phase 1 audit (2026-09-11) + Phase 2 updates

All models are ResNet18 (torchvision), classifying individual frames (not
temporal sequences), EXCEPT the manipulation model's verdict, which as of
Phase 2 is produced by a small GRU sitting on top of the frozen ResNet18's
per-frame features (see "Phase 2 experiments" below) — the CNN itself is
unchanged, only how its output across a video's frames gets combined.
No face cropping/alignment is applied to `image_model` or `synthetic_model`
(their source data isn't face-centric, see Phase 2 notes); it was tried for
`manipulation_model_v2` as an experiment but not adopted in production.
**Updated 2026-10-23:** both video models were retrained on broader data and
face crops ARE now in production for the deepfake/face-swap check (per-person
scoring); the synthetic model now uses center-square crops. See "Video model
retrain (2026-10-23)" right below the table.

| Checkpoint | Classes | Trained on | Used by | Eval status |
|---|---|---|---|---|
| `checkpoints/best_model.pth` | fake, real | `sample_data` (30k images) | `app.py`, `backend/main.py` (`image_model`) | CLEAN — **retrained 2026-09-13, dataset expanded 2026-09-15** |
| `archive/checkpoints_video/best_model.pth` | fake, real | `video_frames_flat` | `app.py` legacy path only (updated); **not used by backend** | LEGACY / APPROXIMATE — **archived 2026-09-12** |
| `checkpoints_video_v2/best_model.pth` | deepfake, faceswap, real | `video_frames_v2_clean` (regenerated this session from `video_datasets/FaceForensics`) | `backend/main.py` — frame-level scores for heatmap selection; features feed the GRU below | CLEAN |
| `checkpoints_video_v2_temporal/best_model.pth` | deepfake, faceswap, real (GRU over frame sequences) | `video_features_{train,val}.pt`, extracted from `video_frames_v2_clean` via the frozen `checkpoints_video_v2` backbone | `backend/main.py` — **this is what actually decides the manipulation verdict now** | CLEAN, video-level |
| `checkpoints_video_v2_faces` | deepfake, faceswap, real | `video_frames_v2_clean_faces` (face-cropped) | Phase 2 experiment only — **not used in production** | CLEAN (experiment, not adopted — see Phase 2 notes) |
| `checkpoints_video_synthetic/best_model.pth` | fake, real | **since 2026-10-23:** GenVidBench + AVGen-Bench + DeepAction fakes vs vript + Pexels + FF++/Celeb-DF++ real footage, per-video split (`train_synthetic_video_v2.py`) | `backend/main.py` (`synthetic_model`, center-square crop) | CLEAN, video-level. Previous checkpoint kept at `checkpoints_video_synthetic/pre_v2_retrain/` |
| `checkpoints_video_faces/best_model.pth` | deepfake, faceswap, real | **2026-10-23:** YuNet face crops of FF++ (`video_frames_v2_clean`) + Celeb-DF++ (`video_frames_celebdfpp_faces`) | `backend/main.py` (`face_model`) — **decides the deepfake/face-swap verdict, per person**; the GRU row above is the fallback when no person is tracked | CLEAN on FF++; Celeb-DF++ val shares identities with train (see below) |
| `checkpoints_audio/best_model.pth` | spoof, bonafide | ASVspoof2019 LA (ODC-BY licensed) | `backend/main.py` (`audio_model`) — standalone Audio Check only (Video Check's secondary audio-track signal was removed 2026-10-26, see "Audio / voice-spoof detection" below) | CLEAN — speaker-disjoint, unseen-attack-type eval, see "Audio / voice-spoof detection" below |
| `archive/trained_model.pth` | unknown | unknown | not referenced by any script | **unexplained — archived 2026-09-12, still not evaluated or identified** |

"CLEAN" = evaluated on a held-out set provably disjoint from training data —
either a video-level train/val split (no frame from the same source video
appears in both train and val), or, for the image model, an exact split
saved to disk at training time (see below). "APPROXIMATE" = the original
train/val split was never seeded/saved, so evaluation here uses a fresh
fixed-seed slice of the same pool — not guaranteed disjoint from what the
model trained on, so treat the number as an optimistic upper bound rather
than a guarantee.

## Video model retrain (2026-10-23)

Done on a second machine (RTX A4000) after downloading and hash-verifying
Celeb-DF++ (58 GB), AVGen-Bench (20.1 GB, 3,009 videos, 13 generators) and a
75.9 GB sample of GenVidBench (Pair1: 20,131 real vript clips + 13,501 each
from pika / VideoCrafter2 / ModelScope / Text2Video-Zero, plus Kling and Sora).

### AI-generated video (`synthetic_model`)

**Fixed a leak first.** The old `train_synthetic_video_model.py` split
*frames* with an unseeded `random_split`, so frames of one video landed on
both sides and its 96.75% isn't comparable to anything below.
`train_synthetic_video_v2.py` uses only per-video splits:
- vript is split by source YouTube ID (its 20,131 clips come from 1,746 videos).
- GenVidBench fakes are split by prompt, shared across all four generators.
- AVGen is split by prompt.
- FF++, Celeb-DF++ and DeepAction keep their existing per-video splits.

**Shortcut guard.** Measured: real vript is 92% 1280x720 at 30 fps, while
ModelScope is 256x256 and Text2Video-Zero 512x512. A plain `Resize((224,224))`
squashes the 16:9 real frames and leaves the square fakes undistorted, so
shape alone could separate the classes. Training therefore uses:
- a random square crop (center crop at val and in `backend/main.py`)
- random downscale and JPEG re-encode on BOTH classes
- class- and source-balanced sampling (sqrt of each source's size), 80k
  frames per epoch

ModelScope/Text2Video-Zero were kept (user decision) and land at 99%/96%,
not a suspicious 100%.

**Data:** 194,250 train / 48,257 val frames. Fakes: 43,441 GenVidBench +
2,408 AVGen + 240 DeepAction videos. Real: 16,159 vript + 712 Celeb-DF++ +
400 FF++ + 80 Pexels. Best epoch 11 of 15 (early stopping on video-level
balanced accuracy), 7 min/epoch.

**Held-out val (video level, mean softmax), n = 11,520 fake + 4,249 real:**
**94.29% balanced** (fake caught 97.6%, real passed 91.0%). By source:
- 97–100%: ms, vc2, pika, t2vz, Seedance, Veo 3.1, MOVA, Wan 2.2, Celeb/YouTube/FF++ real.
- vript real 90.6%, GenVidBench Kling 81%.
- Weak: AVGen LTX-2 78%, Ovi 70%, **Sora 2 58%**.
- DeepAction subsets are tiny (6–20 videos).

Full numbers: `synthetic_v2_train_results.json`.

**DF26** (`evaluate_synthetic_df26.py` → `df26_synthetic_v2_results.json`,
2,691 clips, same frame sampling + median aggregation as the backend):

| | old production | retrained |
|---|---|---|
| real clips passed | 69.4% | **93.0%** |
| macro accuracy | 52.67% | **67.68%** |
| macro ROC-AUC | 51.66 | **74.57** |

Per generator (retrained), ROC-AUC: Grok Imagine 96.4, Veo 3.1 93.3, Wan
2.6 89.9, Kling 3.0 88.5, Hunyuan t2v 87.6, LTX 2.3 t2v 76.1, Wan 2.2 t2v
72.7. **Correction (2026-10-26):** an earlier version of this section
claimed image-to-video generators are categorically "still at chance" —
that's only true of the open-weight i2v models (Hunyuan i2v 49.8, LTX i2v
48.6, Wan 2.2 i2v 42.8, 3–5% of fakes caught). Per DF26's own README, all
four *commercial-API* generators it tests (Grok Imagine, Kling 3.0, **Veo
3.1**, Wan 2.6) are **also i2v-only in this dataset** — there's no separate
"Veo text-to-video" row at all — and they're nowhere near chance (85–96
ROC-AUC). "i2v" isn't itself the gap; the open-weight i2v architectures
specifically are. Fixing those needs i2v training data and/or temporal
modelling.

**ROC-AUC vs. actual catch rate at the production threshold (found
2026-10-26, via a real user-reported miss).** A user generated two videos
with Gemini (Veo) of a real person — one image-to-video from a photo, one
from a text prompt — and both were confidently misclassified REAL by the
live app. ROC-AUC measures ranking quality across every possible cutoff;
`analyze_ai_generated_video` uses one fixed threshold (median per-frame
synthetic-score > 0.5). The already-saved DF26 eval
(`df26_synthetic_v2_results.json`) has the real per-generator numbers at
that actual threshold, and they tell a more honest story than the ROC-AUC
column alone:

| Generator | ROC-AUC | Fakes actually caught |
|---|---|---|
| Grok Imagine | 96.4 | 84.4% |
| Veo 3.1 | 93.3 | **76.0%** |
| Wan 2.6 | 89.9 | 62.4% |
| Kling 3.0 | 88.5 | 51.0% |
| Hunyuan t2v | 87.6 | 54.6% |
| LTX 2.3 t2v | 76.1 | 33.6% |
| Wan 2.2 t2v | 72.7 | 34.0% |
| Hunyuan i2v | 49.8 | 5.2% |
| LTX i2v | 48.6 | 4.4% |
| Wan 2.2 i2v | 42.8 | 3.0% |

A separate, fresh 100-clip sample (Veo 3.1, "direct to camera, casual"
scenario — the exact category of the user's videos) measured **71/100
caught**, confirming the saved 76.0% figure, not a fluke of the saved eval
run. The model genuinely has learned signal on Veo (high ROC-AUC, real
separation between real and fake score distributions) — the *threshold*
just wasn't tuned to use it fully.

**Threshold calibrated and shipped, same day.** Collected real per-clip
raw scores (not just the aggregate verdict) for all 271 DF26 real clips
plus a 20-per-generator sample across all 10 fake generators (471 clips
total), then swept the cutoff:

| Threshold | Real-pass rate | Veo 3.1 caught | Grok caught | Hunyuan t2v caught | LTX t2v caught |
|---|---|---|---|---|---|
| 0.50 (old default) | 93.0% (250/271→19 misflagged) | 80.0% | 75.0% | 45.0% | 40.0% |
| **0.40 (shipped)** | **92.25% (250/271→21 misflagged)** | **90.0%** | **80.0%** | **55.0%** | **45.0%** |
| 0.20 | 89.7% | 90.0% | 80.0% | 60.0% | 45.0% |
| 0.05 | 83.4% | — | — | — | — |

0.40 is the real sweet spot: **2 more real clips misflagged out of 271**
(93.0% → 92.25%) buys **+5 to +10 points of fake-catch across every
generator the model has real signal on** (Veo, Grok, Hunyuan t2v, LTX
t2v) — and the genuinely-at-chance open-weight i2v generators (Hunyuan
i2v, LTX i2v, Wan 2.2 i2v) don't move at all either way, confirming
they're a training-data gap, not a threshold one. Pushing further (0.2,
0.05) buys little extra on the learnable generators while real-pass rate
keeps falling — diminishing returns past 0.4.

Shipped as `SYNTHETIC_VIDEO_THRESHOLD = 0.4` in `backend/main.py`
(`analyze_ai_generated_video`), replacing the untuned `0.5` default — the
same "calibrate against real per-sample scores before touching the
cutoff" discipline already used for `AUDIO_CONFIDENT_SPOOF_THRESHOLD`
below. Calibration script and raw per-clip scores are not committed to
the repo (ad-hoc investigation, not a maintained tool); rerun the same
methodology (median per-frame synthetic-score, `max_frames=10`, DF26 real
+ per-generator fake samples) if this needs revisiting after any future
retrain.

Caveat: AVGen contains other versions of some DF26 families (Veo 3.1, Wan
2.6, LTX-2.3, Kling 2.6), so DF26 is no longer fully unseen for those. Grok
Imagine and HunyuanVideo are, and Grok is the best row.

### Deepfake / face-swap (`face_model`, per person)

Two models trained with `train_model1_v2.py` on FF++ + Celeb-DF++ combined
(~8.9k–9k frames per class), compared with `evaluate_deepfake_combo.py` →
`deepfake_combo_eval.json`:
- one on YuNet face crops: `crop_faces_celebdfpp.py` on both datasets, a face
  was found in 94% of FF++ frames
- one on whole frames

Both are measured at video level on the FF++ + Celeb-DF++ val videos (n=738):

| | 3-class video acc | real vs fake |
|---|---|---|
| production (whole frame + GRU, FF++ only) | 50.95% | 61.65% |
| retrained, whole frame | 67.62% | 74.66% |
| **retrained, face crops** | **94.04%** | **94.17%** |

Face crops, per source:
- **Celeb-DF++:** modern swaps (BlendFace, GHOST, HifiFace, InSwapper,
  MobileFaceSwap, SimSwap, UniFace) 88–100%, against 4–27% for production.
  Celeb-DF-v2 97.8% (was 20.8%), Celeb-real 93.5% (70.4%), YouTube-real
  95.7% (70.0%).
- **FF++:** real 97% (95%), deepfake 88% (98%), **faceswap 76% (86%)**. So
  some ground is lost on FF++'s own swap class. Unlike the FF++-only crop
  experiment of 2026-09, it does not turn fakes into "real" en masse.
- 4/738 val videos had no face and use the GRU fallback, as in the backend.

Caveat: Celeb-DF++'s official test videos share identities with its training
videos, so the Celeb-DF++ numbers are optimistic in absolute terms. Both
retrained models see the same split, so the comparison holds.

**DF26 for this model** (backend per-person path; 78 clips fell back to the
GRU): macro ROC-AUC 46.7 (production 49.9, whole-frame 41.7), real clips
passed 96.3% (production 81.2%). DF26's fakes are fully AI-generated videos,
not face swaps, so no face-swap model catches them. The plan had said "only
install if it beats whole-frame on DF26". It does beat the retrained
whole-frame model there, but DF26 isn't the relevant test for this check.
The adoption decision rests on the in-domain val above.

### Quality gate recalibration

`calibrate_blur_threshold.py` → `blur_calibration.json` (150 clips each from
DF26 real, DF26 fake, AVGen, FF++). At the old `BLUR_VARIANCE_THRESHOLD = 80`:
- 69% of real DF26 clips and 61% of DF26 fakes came back UNCERTAIN ("too
  blurry"); their median per-clip Laplacian variance is only ~47–53.

After a radius-3 Gaussian blur, p95 is ≤5.3 in every dataset. **New threshold:
10.** It flags 100% of the blurred copies and 4–7% of the originals.

## Audio / voice-spoof detection (2026-10-06/07, backend+frontend wired 2026-10-07)

A fourth, independent model family — human speech vs. synthetic TTS/
voice-conversion audio — trained on
[ASVspoof2019 LA](https://datashare.ed.ac.uk/handle/10283/3336) (the
logical-access partition: TTS + voice-conversion spoofs, not the PA/replay
partition), ODC-BY licensed. Uses the dataset's own official train/dev/eval
split, which is speaker-disjoint **and** has train/dev share the same
"known" spoofing algorithms while eval uses different "unknown" ones — the
same seen-vs-unseen-generator framing as the DF26 evaluation above, just
for audio.

`AudioSpoofCNN` (`train_audio_model.py`, reused verbatim in
`backend/main.py`): a small 4-conv-block CNN + adaptive pooling over
80-mel log-spectrograms (4.0s fixed-length, 16kHz, pad/center-crop),
class-weighted loss for the ~8.8:1 spoof:bonafide imbalance.

| | Accuracy | ROC-AUC | EER |
|---|---|---|---|
| Dev (known attacks) | 99.96% | 0.99999977 | 0.01% |
| **Eval (unknown attacks)** | 70.03% | **0.9775** | **5.85%** |

0.9775 AUC on spoofing algorithms never seen in training is a genuinely
good generalization result — unlike the video models' DF26 near-chance
finding above, this is real learned signal, not memorization. EER 5.85%
beats ASVspoof2019's own classic published baselines (LFCC-GMM/CQCC-GMM,
~8-9% EER), though it's well above specialized SOTA (RawNet2/AASIST,
sub-1%) — expected from a simple from-scratch CNN, not a claim of SOTA.

**Threshold calibration — done 2026-10-07** (`calibrate_audio_threshold.py`,
results in `checkpoints_audio/calibration_results.json`). At the plain 0.5
softmax cutoff originally shipped, eval precision/recall was skewed on
unseen attack types — spoof: precision 100%/recall 67%; bonafide:
precision 26%/recall 100% — even though the ROC-AUC above shows the
underlying scores still rank correctly most of the time. Regenerating the
real per-sample eval-set scores (never previously saved) and sweeping
every possible cutoff found this **isn't a tunable-threshold problem**:
SPOOF classification can be made near-perfect precision (genuine bonafide
clips essentially never score this low), but REAL precision has a hard,
measured ceiling of **~78.5%, and only at ~50% recall there** — even at
the single most extreme possible cutoff (score ≈ 1.0). A real share of
unseen spoofing attacks score indistinguishable from genuine speech, no
matter where the line is drawn.

Given that ceiling, REAL is **deliberately never asserted automatically**
from this model — matching this product's own established principle
(admit "can't tell" over a confident-sounding wrong guess, the same
reasoning behind the UNCERTAIN-redaction work below). Only SPOOF gets a
confidence band: `AUDIO_CONFIDENT_SPOOF_THRESHOLD = 0.9986`, the largest
threshold still hitting ≥99.9% measured precision on the real eval set —
**99.90% precision / 88.54% recall**, a real improvement over the old
naive cutoff on *both* axes (was 100%/66.6%). Any score above that
threshold is `UNCERTAIN` (confidence/breakdown redacted, same as the
quality-gate path), which is **20.52% of the eval set** — an honest,
measured cost of refusing to guess on genuinely ambiguous unseen-attack
cases rather than a tuning target to minimize at all costs.

**UX consequence, found and fixed the same session**: since real
(bonafide) clips score above `AUDIO_CONFIDENT_SPOOF_THRESHOLD` **99.24% of
the time** on the measured eval set, Video Check's secondary audio-track
signal would show "UNCERTAIN" on almost every genuine video — noise, not
information, for the common case. Fixed by only rendering the "Audio
track analysis" section (frontend and PDF report alike) when it actually
fires `SPOOF`; the backend signal itself is unchanged and still catches
88.54% of real spoofed-voice cases when present. The standalone Audio
Check page is unaffected — there, UNCERTAIN is the direct, honest answer
to the question the user explicitly asked, not noise.

**Wording fix, same session**: the standalone Audio Check's UNCERTAIN
verdict is now *displayed* as **INCONCLUSIVE** everywhere (detail page,
History, Activity Calendar, PDF report, the public `/verify` page) —
purely a display relabel (`verdictLabel()` on the frontend, `_verdict_label()`
in `report.py`); the underlying `verdict` value stored and returned by the
API is still literally `"UNCERTAIN"`. Rationale: since this is the common
case (~99% of genuine audio), "UNCERTAIN" reads like a failure/error state
rather than the expected honest answer it actually is. Image/video's own
UNCERTAIN is
unaffected — that one really is a quality-gate failure, not the common
outcome. `build_audio_explanation`'s text also dropped the literal word
"UNCERTAIN" from its sentence to match.

Video Check's audio sub-section also now distinguishes **"no audio track
at all"** (`NO_AUDIO` verdict from `extract_video_audio_analysis`, shown
explicitly as "No audio track was found in this video") from a genuine
extraction failure (model unavailable, corrupt stream — stays silent, as
before, since claiming "no audio" there would be misleading when there
might actually be an audio track that just couldn't be read).

**Self-service confirmation disabled for audio, then for every media type,
same day.** Image/video/audio's UNCERTAIN results used to prompt the
uploader to confirm which it actually is (`compute_review_status` →
`needs_confirmation`) — a deliberate original design for genuinely rare
quality-gate misses. Disabled first for audio alone (its UNCERTAIN,
displayed as INCONCLUSIVE, is the *expected* outcome for ~99% of genuine
real audio under the calibrated threshold, not a rare edge case — self-
reporting a verdict the model structurally can't verify, REAL precision
caps at ~78.5%, isn't meaningful confirmation there), then extended to
image and video for product-wide consistency by explicit decision: no
media type asks the uploader to self-report a verdict the model couldn't
determine. `compute_review_status` now unconditionally returns
`"auto_approved"` for every verdict. The `/confirm-verdict` endpoint,
`verdict_options_for`, and the frontend confirm-prompt UI are all still
live as infrastructure (for any historical upload already sitting in
`needs_confirmation` from before this change) — they just never trigger
for new analyses anymore, for any media type. Video Check's secondary
audio-track signal was never part of the confirmation flow to begin with
(no independent Upload record of its own).

**Video Check's secondary audio-track signal removed 2026-10-26.**
Everything above describing it (the UNCERTAIN-noise fix, the `NO_AUDIO`
distinction, the confirmation-flow note) is historical — accurate for
when it was live, no longer true of the product today. By explicit user
decision, Video Check no longer extracts or scores a video's audio
track at all; voice-spoof detection is standalone Audio Check's job
only now. `extract_video_audio_analysis()` was deleted from
`backend/main.py`, and `/analyze/video` no longer populates
`audio_analysis` on new `Upload` rows. The `audio_analysis` DB column,
`UploadOut.audio_analysis` schema field, and the PDF report's "Audio
Track Analysis" section were all deliberately left in place — already-
analyzed videos from before this change keep showing their real stored
result in History/old PDF reports rather than having it retroactively
hidden; the column simply never gets written to again for anything
new.

Not pursued: RawNet2/AASIST or other specialized anti-spoofing
architectures (the simple CNN was the deliberate first-pass choice);
WaveFake or other supplementary datasets (ASVspoof2019 LA alone was
judged sufficient for a first real result).

**Quality gate added 2026-10-07**, matching the image/video `UNCERTAIN`
pattern: `assess_audio_quality` flags a clip as `UNCERTAIN`
("too quiet to analyze reliably") via RMS energy, calibrated against 100
real ASVspoof2019 LA training clips (bonafide + spoof, seeded sample) —
measured RMS min 0.0543, p1 0.0572, p5 0.0733, median 0.1236;
`AUDIO_RMS_SILENCE_THRESHOLD = 0.01` sits with a >5x margin below the real
minimum measured, same methodology as `BLUR_VARIANCE_THRESHOLD`. Computed
on the raw uploaded file before any zero-padding, so a short-but-real clip
is never penalized for duration alone. `predict_audio` checks this first
and skips the model forward pass entirely when quiet — and, per the
redaction policy below, returns no confidence/class_scores in that case
either, for the standalone check and for Video Check's secondary audio
signal alike.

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

## DF26 unseen-generator evaluation (2026-09-15)

The eval results above measure in-distribution accuracy — held-out data
drawn from the *same* pool the models trained on. That says nothing about
how they handle content from generators they've never seen, which is the
realistic deployment scenario. To measure that honestly, the two video
production checkpoints (`checkpoints_video_v2_temporal`, the deepfake/
face-swap verdict; `checkpoints_video_synthetic`, the AI-generated-video
verdict) were evaluated against
[DF26](https://huggingface.co/datasets/DF26/DF26), a benchmark released
2026-09 containing 271 real + 2,420 fake talking-head clips from 10
generators (Grok Imagine, Kling 3.0, Veo 3.1, Wan 2.6, HunyuanVideo 1.5,
LTX 2.3, Wan 2.2) — none represented in either model's training data
(FaceForensics++'s `Deepfakes`/`FaceSwap` methods; DeepAction's
`BDAnimateDiffLightning`/`CogVideoX5B`/`RunwayML`/`StableDiffusion`/`Veo`/
`VideoPoet`). DF26's license is evaluation-only — this measures the
models, it never trains on DF26.

**Gap, named explicitly (2026-10-26): the image model has no equivalent
unseen-generator evaluation at all.** Only the two video models were ever
checked against generators they'd never seen — DF26 is video-only, and no
comparable held-out, generator-labeled image benchmark has been sourced
or run. The image model's 91.68% accuracy / 0.9744 ROC-AUC above is
in-distribution only (OpenFake's own held-out split), the same caveat
this section opens with. This isn't "checked and found fine" — it's
untested. Don't read the image model's in-distribution number as
evidence it generalizes to generators (newer Midjourney/Flux/etc.) the
way the video numbers above are backed by a real cross-generator check.

`evaluate_video_models_df26.py` mirrors `backend/main.py`'s exact
inference logic (same frame sampling, GRU feature-sequence aggregation,
median aggregation) rather than an approximation, and treats the
deepfake/face-swap model's prediction as "fake" whenever it says anything
other than "real" (DF26 has no faceswap-specific ground truth to compare
against). For each generator, the eval set is all 271 real clips plus that
generator's fake clips — same methodology as DF26's own paper, for direct
comparability.

| Generator | Deepfake/face-swap model<br>(acc / ROC-AUC) | AI-generated-video model<br>(acc / ROC-AUC) |
|---|---|---|
| Grok Imagine | 50.43% / 39.49 | 44.89% / 34.60 |
| HunyuanVideo 1.5 (I2V) | 47.05% / 46.92 | 47.05% / 45.17 |
| HunyuanVideo 1.5 (T2V) | 47.42% / 47.82 | 62.36% / 66.17 |
| Kling 3.0 | 60.77% / 64.09 | 43.71% / 28.54 |
| LTX 2.3 (I2V) | 54.43% / 59.84 | 53.69% / 57.25 |
| LTX 2.3 (T2V) | 46.86% / 41.78 | 56.27% / 60.10 |
| Veo 3.1 | 47.35% / 35.91 | 50.11% / 46.32 |
| Wan 2.2 (I2V) | 50.92% / 52.59 | 55.35% / 57.09 |
| Wan 2.2 (T2V) | 57.56% / 64.44 | 52.95% / 56.99 |
| Wan 2.6 | 50.64% / 45.72 | 60.47% / 64.38 |
| **Macro average** | **51.34% / 49.86** | **52.69% / 51.66** |

**Both models are, on average, indistinguishable from random guessing**
(ROC-AUC ≈ 50) against generators they haven't trained on — and on some
individual generators (Grok Imagine vs. the deepfake model, Kling 3.0 vs.
the synthetic model), AUC drops *below* 50, meaning the model's ranking is
actively anti-correlated with the truth, worse than a coin flip. A few
generators land somewhat better (Kling 3.0, Wan 2.2/2.6, LTX 2.3, roughly
55-65%), but nothing here supports a claim of real-world robustness to
current-generation content. This is a direct, measured confirmation of the
narrow-training-data diagnosis that motivated this work — not a new
finding in kind, but the first time it's backed by numbers instead of
architectural reasoning alone. Fixing it requires actual training-data
diversity (Celeb-DF++ for face-swap, GenVidBench/AVGen-Bench for
AI-generated video) — deferred to a more capable machine than this one;
DF26 itself cannot be used for that, by license.

## Known limitation: partial edits / AI-inserted objects (2026-10-09)

The AI-generated-video model (`checkpoints_video_synthetic`) was trained
only on videos generated end to end (DeepAction; AVGen-Bench is prepared
for the next retrain), and `backend/main.py` scores each sampled frame as a
whole and takes the median. A real video with a single AI-generated or
AI-inserted object (local inpainting, an object composited into one region
of a few frames) is therefore outside what it learned, and will most likely
come back **REAL**: the edit covers a small fraction of a few frames, and no
part of the pipeline localizes manipulated regions. The Grad-CAM heatmap
shows where the model looked, not a segmentation of edited pixels.

Detecting this would need a different kind of model (pixel-level
manipulation localization) trained on partially-edited video, plus new UI to
show where the edit is. That's research-scale work, out of scope for this
project. It's stated as a limitation here, in `README.md`, and on the public
`/transparency` page rather than left for someone to discover.

## Per-person deepfake scoring for multi-person videos (2026-10-09)

**The problem.** The production deepfake/face-swap path classifies whole
frames (224px) and the temporal GRU gives one verdict per video. YuNet ran on
every video but only its face *count* was used. With several people in the
shot, one swapped face is a small part of each frame, so its signal is
diluted, and even a FAKE verdict couldn't say which person.

**What's built** (`analyze_people` in `backend/main.py`):
1. Every face YuNet finds in each of the 10 sampled frames is kept, with its
   box.
2. `track_faces` groups faces into people across frames **by position**: a
   face joins the nearest person last seen within 1.5 face widths.
   - Measured on held-out Celeb-DF++ clips before choosing this: the same
     person moved at most ~1 face width between samples, while two people
     side by side were several widths apart.
   - Appearance features were measured too and rejected. The face model's
     features aren't identity embeddings: same-person cosine similarity went
     as low as 0.41, while two different people reached 0.83.
3. People seen in fewer than a third of sampled frames are dropped, the same
   ratio as the face-presence gate.
4. Each person's face crops (YuNet box + 0.3 margin, matching training) go
   through a **face-crop** model. Softmax is averaged per person, the
   aggregation the model was evaluated with.
5. **The video is called by its most suspicious person** (highest
   1 − P(real)). The verdict, confidence and class scores are that person's.
   The explanation names who was flagged.
6. The timeline and per-frame heatmaps follow each frame's most suspicious
   face crop.
7. `analysis_meta.people` stores per-person verdicts, confidence, frames
   seen, and a thumbnail. The dashboard lists them when there are 2+ people.
   Thumbnails stay behind login: the public `/verify` response doesn't
   include `analysis_meta`.

**Now active (2026-10-23)** — see "Video model retrain" above. (Original note: it only runs when a face-crop checkpoint
exists at `checkpoints_video_faces/best_model.pth`. Without one, the deepfake
check is exactly the whole-frame GRU path as before. That checkpoint should
come from the combined FaceForensics + Celeb-DF++ face-crop run, and only be
installed if it beats whole-frame on DF26. The earlier FF++-only face-crop
ablation hurt (deepfake→real false negatives 10→73), so this isn't assumed.)

**Evidence so far (Celeb-DF++ only, not production).**
- A face-crop model trained on Celeb-DF++ alone reached 94.98% video-level
  accuracy on the official test videos, vs 75.84% for the same videos and
  split as whole frames. Celeb-real went 49.1% → 85.2%.
  - Caveat: Celeb-DF's official split shares identities between train and
    test, so both numbers are optimistic. The comparison holds; the absolute
    level doesn't.
- With that model, side-by-side test videos built from held-out clips
  (a real person next to a different person's SimSwap fake) were called
  FACESWAP with the correct person flagged, on either side of the frame.
  Real + real stayed REAL. Tracking held each person in 9–10/10 frames.

## Position-only tracking conflates different people across cuts — fixed with a real face-identity embedding (2026-10-24)

**Found live, not in a test suite.** A user ran a real deepfake/face-swap
check on a cut-heavy promo video (a TV drama trailer, several short scenes,
different actors). The result showed no per-person breakdown and a single
REAL verdict — `track_faces`'s position-only matching (described above) had
silently stitched **four different real actors** into one fake "Person 1"
track (9 of 10 sampled frames), purely because each one's face happened to
land within 1.5 face-widths of the previous detection across a scene cut.
Confirmed directly against the real file: extracted the 10 sampled frames,
ran the production face detector, and visually inspected each crop — frames
0/2/3 are one man, 1/4 are one woman, 6/7/9 are a second man, 8 is a second
woman, none of them the same person as any other.

This is a real correctness risk, not a cosmetic one: per-person scoring's
whole point is catching one swapped face among real people without
averaging it away (see above). Silently merging unrelated people defeats
that — in a compilation where only one scene is a genuine deepfake, its
signal would get diluted into several unrelated real people's scores.

**Two candidate fixes were measured against the real video before picking
one, not assumed:**
1. **Per-frame color histogram correlation** (whole-frame, to detect scene
   cuts; and separately, just the face crop, to compare appearance
   directly). Neither worked: whole-frame correlation at genuine cuts
   (0.18–0.25) overlapped completely with correlation *within* one
   continuous panning shot (0.39–0.43) — motion inside a shot looks just
   as different as a hard cut. Face-crop color histograms were worse:
   different people under similar warm lighting scored *higher* (0.82–0.89)
   than the same person across one continuous shot (0.46–0.70). Color
   histograms track lighting, not identity — discarded. (This is the same
   conclusion the original per-person design above reached testing the face
   model's own internal features as an identity signal: same-person
   similarity as low as 0.41, different-person as high as 0.83. A classifier
   trained to distinguish real/deepfake/faceswap has no reason to also
   encode identity.)
2. **A dedicated, pretrained face-verification embedding** (VGGFace2 via
   `facenet-pytorch`, already used once in this repo for
   `crop_faces_manipulation.py`'s MTCNN cropping, now wired into the live
   backend for the first time). Measured on the same real video, with
   ground truth re-confirmed against the actual face crops: same-person
   cosine similarity 0.62–0.96, different-person 0.03–0.63 — not a perfect
   separation (a narrow 0.62–0.63 overlap band) but a real, usable signal,
   unlike either histogram approach.

**Shipped:** `track_faces` now requires both position proximity (unchanged)
*and* `FACE_IDENTITY_MIN_SIM = 0.6` embedding similarity to the track's
first detection before joining a face to it — either condition failing
starts a new track. `analyze_people` computes one embedding per detected
face crop via the new `_embed_face()` helper. Re-run against the real video:
the four actors now come out as four separate tracks (3, 2, 3, and 1
detections), all under the existing 4-of-10 minimum, so `analyze_people`
correctly returns `None` and the check falls back to the whole-frame GRU
path — an honest "no single person was visible consistently enough to score
individually," not a confident wrong attribution. Re-verified against three
genuine continuous single-shot FaceForensics clips to confirm no regression:
all three still track as one person across 9–10/10 frames with the new gate
active.

**New production dependency, flagged explicitly:** `facenet-pytorch`
downloads its VGGFace2 weights (~112MB) on first load, cached under
`~/.cache/torch` — unlike every other checkpoint in this repo, which ships
via `scp` rather than a runtime download. A production VM needs outbound
internet on first startup (or the weight file pre-cached) for this path to
work; if the embedder fails to load, `track_faces` falls back to the
original position-only behavior rather than crashing (same defensive-load
pattern as every other model in this file). Added `facenet-pytorch==2.5.3`
to `backend/requirements.txt`. 4 new backend tests (`test_track_faces_*`
identity-gating cases, plus an end-to-end `analyze_people` regression test
reproducing the exact conflation scenario) — 152 passed / 3 skipped
locally, up from 148/3 before this fix. **Not yet deployed to production**
— pending a decision on the new dependency/download tradeoff above.

**Known scope boundary, documented rather than built (2026-10-25):** this
fix stops per-person scoring from *misattributing* identity across a scene
cut. It does not make per-person scoring work on cut-heavy, multi-scene
compilation videos (e.g. a TV drama promo cutting between many short
scenes/actors) — that's a sampling-density limitation, not a tracking bug.
Every video is still sampled at exactly 10 frames spread evenly across its
whole duration; a person needs to appear in at least 4 of those 10 to be
scored individually (`FACE_PRESENCE_MIN_RATIO`). In a compilation where each
actor is only on screen for a few seconds, no one clears that bar even with
perfect detection and perfect identity-matching — the check correctly falls
back to the whole-frame path (an honest "no single person was visible
consistently enough," not a wrong guess) rather than naming anyone
specifically.

**Explicit product decision: not fixing this now.** The real fix would be
scene-aware sampling (detect shot boundaries, sample a few frames per scene
instead of uniformly across the whole video) — scoped and rejected for now:
it would need either a new dependency (a quick histogram-based cut detector,
tried as part of this same session's investigation, did not reliably tell a
hard cut apart from camera motion within one continuous shot — a real
detector is a separate, uncalibrated effort) or a hand-built one, and would
roughly multiply per-video inference/Grad-CAM/embedding compute (more total
frames analyzed) on a backend that is CPU-only and has already brushed a
deploy health-check timeout once before. Per-person scoring's validated use
case remains sustained multi-person content — an interview, a call, two
people in one continuous shot — where it already works correctly (Celeb-DF++
side-by-side tests, 9–10/10 frames tracked per person). Revisit only if
compilation-style uploads turn out to be a meaningful share of real traffic.

## Fact-checking assistant (2026-10-25)

A fifth feature family, and the first in this project with no trained model
of its own: a user types a claim (optionally attached to an image/video,
either a fresh upload or one already run through the deepfake/AI-generation
checks above) and gets back **SUPPORTED** / **CONTRADICTED** / **UNCLEAR**,
a short explanation, and the sources used — via one Brave Search call feeding
up to 5 snippets into Claude Haiku 4.5 (plus the image, or one representative
video frame, when media is attached, so the verdict reasons about what's
actually depicted and not just the claim text). Two entry points share the
same backend call and the same `fact_checks` table: a standalone
`/dashboard/factcheck` page, and an always-visible (not collapsible) section
embedded directly in `AnalysisResult.js` for an already-analyzed upload. A zero-results search
short-circuits to `UNCERTAIN` ("no relevant sources found") without ever
calling Claude — the same quality-gate-before-inference pattern used
everywhere else in this app (the blur/blank/no-face gates above, the audio
RMS-silence gate), just applied to a search result instead of a pixel
statistic.

**Design decision: no agentic re-search loop.** Claude gets exactly one Brave
Search call's worth of results per check, never decides on its own to search
again, and never asks a follow-up question. If a result comes back thin, the
user re-runs the check themselves (optionally rephrasing the claim) rather
than the backend absorbing an open-ended, unbounded number of extra Brave +
Claude calls per check. This was a deliberate cost/simplicity trade-off, not
an oversight — see the cost model below.

**Cost model (measured, not assumed):** Claude Haiku 4.5 is $1.00 / $5.00 per
1M input/output tokens; Brave Search's paid plan is $5 per 1,000 requests
($0.005/search, with $5 free credit covering roughly the first 1,000
searches/month). One check (one Brave call + Claude tokens for the claim, 5
snippets, optional image, and a short structured response) runs **~$0.01**.
At 100 checks/day (~3,000/month) that's roughly $24/month; at 1,000
checks/day (~30,000/month), roughly $286/month.

**Metering and safety ceiling:** each fact-check costs 2 credits (see
`backend/billing.py`), which is what pays for the external calls. Separately, a
hard per-user `FACT_CHECK_DAILY_LIMIT = 100` (UTC calendar day) is checked
before any external call is made and rejects the 101st request with HTTP
429. It is a safety ceiling against a stolen login or a runaway script, not
a product limit: normal use never reaches it, and it is deliberately not
shown in the UI or the stats API. The existing "Your Profile" stats card
gained a 4th verdict-badge row ("Fact Checks"), following the exact
pattern already used for the Images/Deepfake/AI-Generated-Video rows.

**Explicitly out of scope for this build:**
- **No self-service confirmation/review step.** Matches this app's existing
  product-wide decision (see "Self-service confirmation disabled for audio,
  then for every media type" above) to never ask a user to confirm a result
  the system itself produced.
- **No numeric confidence score.** An LLM's self-reported confidence would be
  fake precision sitting next to this app's actually-calibrated CNN
  confidences (the audio/image/video thresholds above, each backed by a real
  measured eval curve) — only the three flat verdict categories are shown.
- **No claim auto-extraction from audio or captions.** Speech transcription
  isn't built in this app yet, so the user always types the claim by hand.
- **No History-page integration.** Standalone checks get their own
  lightweight "recent checks" list on the Fact Check page itself rather than
  joining the existing upload-shaped History table/schema.

Tested with Brave/Claude both monkeypatched (test doubles, no real network
calls or API keys needed to run the suite) covering the happy path with
sources, the zero-results-skips-Claude-entirely path, the 11th-check daily-
cap rejection, cross-user ownership on `upload_id`, and malformed-file
rejection on the standalone upload path. One real bug was caught before
ship: the standalone video path extracted its one representative frame but
never deleted the now-unneeded original video file afterward, silently
leaking a full video into `uploads/` on every standalone video fact-check;
fixed by removing the source video once its frame is extracted, the same
cleanup instinct already applied to the invalid-file path.

## Geolocation (2026-10-26)

A sixth feature family, and like the fact-checking assistant, built on no
model trained in this project: a standalone `/dashboard/geolocation` page
takes one uploaded image and returns where it was likely taken, combining
two independent signals rather than trusting either alone:

1. **EXIF GPS**, when present — reused from the existing
   `extract_image_metadata` (already shipped 2026-09-15, see the EXIF
   metadata section above). Exact, but easily absent (most app-shared
   images strip it) or, in principle, falsified.
2. **GeoCLIP** (`geoclip==1.3.0`, MIT license) — a pretrained CLIP-style
   image→GPS embedding model, used as-is with no fine-tuning on this
   project's own data, the same "adopt a pretrained third-party model
   outright" pattern already used for the face-identity embedding
   (`facenet-pytorch`'s VGGFace2, see above). Returns its top-5 GPS
   candidates with relative-likelihood scores, always run — even when EXIF
   is already present — specifically so a mismatch between the two signals
   can be detected at all.

**Measured accuracy (GeoCLIP's own published IM2GPS3k benchmark, not
re-measured on this project's data — no labeled geolocation eval set exists
here):** 14.11% of images within 1km (street level), 34.47% within 25km
(city level), 50.65% within 200km (region level), 69.67% within 750km
(country level), 83.82% within 2500km (continent level). This is
meaningfully worse than EXIF when EXIF is present and accurate — the UI
treats GeoCLIP as a cross-check / fallback, never a replacement for real
GPS metadata.

**Measured performance on this CPU-only machine:** first model load
downloads weights and takes ~363s (one-time, cached under the same
`~/.cache` pattern facenet-pytorch's VGGFace2 download already uses);
subsequent loads ~22.5s (paid once at server startup, not per-request, same
as every other model in this file); single-image inference ~17s.

**Mismatch detection:** `MISMATCH_THRESHOLD_KM = 200` — chosen well above
GeoCLIP's own city-level (25km) uncertainty band so ordinary model
imprecision doesn't produce false-positive mismatches; only a genuine
large-scale disagreement (e.g. falsified or wildly wrong EXIF, or a
visually ambiguous image) crosses it. Not a trained/calibrated threshold
(no ground-truth mismatch dataset exists to calibrate against) — a
reasoned starting point, disclosed as such rather than presented as tuned.

**New production dependency: `geoclip==1.2.3`**, plus `geopy==2.5.0` for
reverse geocoding (place names) via Nominatim (OpenStreetMap's free
service, no API key, 1 req/sec rate limit respected via `geopy`'s own
`RateLimiter`).

**Correction, 2026-10-26 (caught during the first real Contabo deploy, not
in local dev):** this section originally pinned `geoclip==1.3.0` and bumped
`Pillow` from `11.3.0` to `13.0.0` to satisfy it, with a claim that this was
"verified empirically" against `moviepy==2.2.1`'s separate `Pillow<12.0`
pin. That verification was real but insufficiently rigorous: it ran the
test suite against an **already-installed, incrementally-mutated local
venv**, never against a genuinely fresh `pip install -r requirements.txt`
— which is exactly what `deploy/deploy.sh` does on a real server, and
exactly where this broke. `Pillow==13.0.0` and `moviepy==2.2.1`'s pin
cannot coexist at all (`>=13.0.0,<14` vs. `<12.0` — disjoint ranges, not an
overly-conservative pin); pip's resolver was correct to refuse it, and no
single Pillow version could have satisfied both. The actual fix: `geoclip`
only tightened its Pillow requirement to `>=13.0.0,<14` in 1.3.0 (released
2026-10-25, a security-motivated pin bump for TIFF/PDF decoding, not a
model/API change); one version back, `geoclip==1.2.3` requires
`Pillow<13,>=9.0`, which overlaps cleanly with moviepy's range — so
`Pillow` is back at its original `11.3.0`, no bump needed at all. Verified
properly this time: a clean `pip install --dry-run -r requirements.txt`
resolves with no conflicts, a real (non-dry-run) install succeeded, GeoCLIP
still loads correctly under 1.2.3 (reused its already-cached weights,
confirming the model itself is unchanged between versions), and the full
208-test backend suite passes against the actually-corrected environment.
**Lesson for next time:** "verified empirically" needs to mean a fresh
resolve, not a test run against a venv that got to its current state
through a series of individual `pip install` commands — the two can
silently diverge, and only the fresh resolve is what production actually
does.

The interactive map itself still uses Leaflet + OpenStreetMap tiles (free,
no API key) — the free base check (EXIF + GeoCLIP) has no Google Maps
Platform dependency at all.

Tested with GeoCLIP monkeypatched to a fake model double (no real 17s
inference needed to run the suite) covering: EXIF-only (model unavailable),
visual-only (no EXIF), agreement (no mismatch), and disagreement (mismatch
flagged with the real `geopy.distance.geodesic` great-circle distance).
Also live-verified end-to-end via a real uploaded JPEG with synthetic EXIF
GPS tags: real GeoCLIP inference, real Nominatim reverse-geocoding, and a
correctly-flagged mismatch all confirmed working against the actually
running backend, not just the mocked test suite.

### Street View verification — a second, explicitly-triggered paid step (2026-10-26)

The base check above never looks at real-world imagery — GeoCLIP's top
candidates are a blind nearest-neighbor guess. A "Verify with Street View"
button (not automatic — see the cost reasoning below) fetches real
Street View/satellite photos at GeoCLIP's own top-3 candidates and asks
Claude Haiku 4.5's vision to visually compare them against the uploaded
photo, the same architectural pattern `findpiclocation.com`'s paid "Deep
Search" tier uses and conceptually the same agentic-tool-use shape as this
project's own fact-checking assistant, just pointed at Google Maps imagery
instead of Brave Search.

**Real Google Maps Platform pricing (verified against
`developers.google.com/maps/billing-and-pricing/pricing`, not the many
SEO-blog cost pages that surfaced first in search — those were cross-checked
against the primary source rather than trusted directly):** Street View
Static images $7.00/1,000 after a 10,000/month free quota; Maps Static
(satellite) images $2.00/1,000 after the same free quota; the Street View
**metadata/coverage check is free and unlimited** — called first, so a
candidate with no real Street View coverage falls back to a satellite image
instead of silently paying for a blank placeholder.

**Real cost per verification run:** up to 3 image fetches (worst case all
Street View) ≈ $0.021, plus one Claude Haiku 4.5 vision call (original
photo + up to 3 comparison images) ≈ $0.0075 → **~$0.03/run**, roughly 2-3x
a fact-check. Costs 2 credits per run, and is also bounded by a per-user
`STREETVIEW_VERIFY_DAILY_LIMIT = 100`/day safety ceiling (same pattern and
purpose as `FACT_CHECK_DAILY_LIMIT`: stop a runaway script, not meter normal
use) so a bug can't burn through Google's shared free quota. At this project's
actual (FYP) traffic scale, real spend is expected to stay at $0 — the
10,000/month free Street View quota alone covers roughly 3,300 verification
runs before any money is spent.

**Design decision: explicit button, not automatic.** Considered three
options (always-on, confidence-gated auto-escalation, explicit button) and
chose the explicit button — it's the only one that guarantees the base
check stays free regardless of traffic, matches this app's established
pattern of gating costly LLM calls behind explicit user action + a daily
cap (fact-checking's own `FACT_CHECK_DAILY_LIMIT`), and matches
`findpiclocation.com`'s own real product structure (free tier vs. a
separately-triggered paid "Deep Search").

**No fabricated numeric confidence** — the verdict is a flat `MATCH` /
`NO_MATCH` / `UNCERTAIN` plus a plain-language explanation, the exact same
decision already made for the fact-checking assistant and for the same
reason: an LLM's self-reported confidence number would be fake precision
sitting next to this app's actually-calibrated CNN confidences.

**Prompt refined against real OSINT geolocation-verification practice
(2026-10-26).** Researched how professional open-source verification
actually works (argosatlas.com's published methodology, cross-checked
against the general photo-geolocation literature) before changing
anything, rather than guessing at better wording. The real standard: a
match needs at least two independent, specific, corroborating details
(e.g. a building's shape *and* a legible sign), never one vague
resemblance, specifically to guard against "urban twins" — generically
similar-looking places (common chain-store architecture, typical
vegetation, standard road markings) that aren't actually the same
location. `VERIFY_LOCATION_TOOL`'s tool description and the prompt text
sent to Claude were both tightened to state this explicitly and instruct
`UNCERTAIN` over a confident `MATCH` when evidence is thin or generic —
no new fields, no schema change, same `MATCH`/`NO_MATCH`/`UNCERTAIN`
verdict shape, just a stricter evidentiary bar baked into the existing
prompt.

**Reversed the base check's original "stateless" design.** The first cut of
this feature deliberately wrote nothing to the database. Building real
history (so a user can review past checks, and so the verification cap
above has something durable to count) meant reversing that: `/geolocate` now
persists a `GeolocationCheck` row (EXIF result, visual candidates, mismatch
flag) and keeps the uploaded file on disk, matching every other analysis
endpoint instead of being the one exception. `/geolocate/{id}/verify` looks
the file back up by id rather than requiring a second upload. A "Your
recent checks" list (mirroring fact-check's own recent-checks list) and a
dashboard Overview stats row/tile (`Geolocations` verdict-style row +
"X/10 Street View verifications today" tile, mirroring the Fact Checks
row) complete the parity with how fact-checking is integrated into the
rest of the dashboard.

Tested with Street View/satellite fetches and the Claude vision call all
monkeypatched to test doubles (no real per-request billing or 17s GeoCLIP
inference needed to run the suite) covering: missing API key(s) (DEV MODE
fallback), the free coverage-check gating Street View vs. satellite fetch,
the 3-candidate cap, unavailable imagery at a candidate, a Claude API
failure (degrades to UNCERTAIN, but the already-fetched comparison images
are still returned rather than wasted), endpoint ownership (404 for another
user's check), the daily cap (429 past the limit), and the stats
aggregation additions.

## Plans, credits, payments and team workspaces (2026-11-01)

Not a model: this section records the commercial layer added around the
detectors, because it changes what a user can see of a model's output and
because several of its design choices came from real failures found while
testing. No detection model, threshold or evaluation number changed.

**Credits.** Every check costs credits: image 1, audio 1, video 3, fact-check
2, geolocation 1, Street View verification 2 (weighted by what each check
really costs to run). A new account gets 3 free credits, once, for life. The
balance is never a stored counter: it is the sum of an append-only ledger
(`credit_transactions`), split into three buckets spent in a fixed order,
free first, then plan credits, then paid top-ups, so credits that cost real
money are used last. A charge takes a row lock (Postgres), is refunded
automatically if the check raises for any reason (bad file, model
unavailable, unexpected 500), and refuses with HTTP 402 when the balance
cannot cover it.

**Plans (USD).** Starter $10/month (50 credits), Pro $29/month (200), Team
$99/month (1000, five seats). Annual billing is ten times the monthly price.
Unused plan credits roll over up to twice the monthly allotment; credits
above that cap are never removed, they just stop accumulating. Top-up packs
(20 credits $5, 60 credits $13, 150 credits $30) never expire and cost at
least the Starter rate per credit, so subscribing is always the cheaper
route. Annual plans are paid once but credits arrive monthly, granted lazily
when the balance is next read (no scheduler to run or to fail).

**What each plan unlocks.** A free account gets the verdict, confidence and
a short explanation for every check, nothing else. The supporting evidence
(heatmaps and frame timeline, EXIF/video metadata, C2PA, file fingerprint),
the PDF report with QR verification, the verification certificate,
geolocation and the fact-check assistant come with Starter; Street View
verification needs Pro; Team has Pro's features. Buying credits alone never
unlocks any of this. Access follows the account's *current* plan each time a
result is read: upgrading unlocks earlier results, cancelling locks them
again, `past_due` keeps access while the card is retried.

**Locked data is removed on the server, not hidden in the browser.** The
blurred panels in the UI are decorative placeholders; the response for a free
account does not contain the withheld values at all (checked against the raw
response in the live test). Which sections are locked depends only on the
media type, never on what a particular file contains, so the lock cannot be
used to infer whether a file has EXIF or C2PA data. Endpoints that are plan
features refuse with 403 *before* any credit is charged.

**Security finding fixed on the way.** Heatmaps and uploaded originals were
served from a public static folder, so anyone who guessed a filename could
read any user's upload and bypass the paywall. The folder is no longer
public; images are served through short-lived (2 hour) HMAC-signed links,
and unsigned, tampered, expired or path-traversal requests are refused.
Separately, uploads used to be saved under the client's filename, so two
users uploading `photo.jpg` overwrote each other's file and heatmap; stored
names now carry a random prefix.

**Payments.** Stripe (test mode so far) via one module, `payments.py`, which
is the only code that imports the SDK. Prices are created inline at checkout
from a server-side catalogue; nothing price-related is accepted from the
browser. Webhooks are signature-verified and idempotent (each event id is
recorded; a replay does nothing), a top-up's paid amount is checked against
the catalogue before credits are granted, and only the first invoice and real
renewals grant plan credits (mid-cycle proration invoices do not). Changing
plan: upgrades apply at once with a prorated charge and top the plan bucket
up to the new allotment (to the allotment, not by a fixed difference, so
switching down and up cannot mint credits); downgrades are scheduled for the
end of the paid period with a Stripe subscription schedule and change nothing
until then; cancelling keeps the plan until the period ends.

**Problems found only by running against real Stripe** (unit tests with
hand-written payloads had not found any of them):
1. Stripe does not guarantee event order. `invoice.paid` arrived before
   `checkout.session.completed`, so the first handler found no local
   subscription, ignored the invoice and recorded the event as processed; the
   customer paid and got nothing. Fixed: the invoice handler now builds the
   subscription from Stripe's own metadata, and the later checkout event
   cannot knock an active plan back to "incomplete".
2. Checkout creates its inline product as inactive, and Stripe refuses to
   move a subscription onto an inactive product. Plan changes now create an
   active product first.
3. The first upgrade granted "the difference in monthly credits" each time,
   so downgrade/upgrade loops minted credits. Replaced by the top-up-to-
   allotment rule above.
4. The API version in use replaced `iterations` with `duration` on schedule
   phases; the earlier request failed with `unknown parameter`.
5. The billing portal saved Stripe Link as the default payment method, which
   the page reported as "no payment method on file". The page now describes
   cards, Link, bank accounts and other types, and Checkout is limited to
   cards.
6. A React development double-run of an effect sent a one-time team
   invitation token twice; the second request showed a false error after a
   successful join.

**Team workspaces.** The owner buys Team, creates a workspace and invites up
to four people by email (a hashed, single-use, seven-day token tied to the
invited address). Everyone shares one credit pool: the owner's ledger, with
each charge recording who spent it. The owner is the only admin: they remove
members, set an optional monthly credit limit per member (0 means none may be
spent), and see everyone's history. Members get Team's features while the
owner's Team plan is active; if it lapses they fall back to their own free
account and nothing is deleted. A member is shown only their own remaining
allowance (or "Team credits" when they have no limit), never the pool size or
its buckets, and the API response does not contain them. Limits are enforced
before the pool is touched and refunds net out of usage.

**Deliberately not built / not verified.**
- Real-money (live mode) payments have not been run; everything above was
  exercised in a Stripe sandbox with test cards.
- The Dec 1 style renewal (including a scheduled downgrade taking effect) is
  covered by unit tests with Stripe-shaped payloads, not by a Stripe test
  clock.
- Team is a flat price, not per seat; there is no API access on any plan.
- Plan credits are not clawed back on a refund or chargeback.
- Competitor comparison (rollover, credit policies) was not researched, so
  the pricing page makes no competitor claims.

**Tests.** Roughly 155 new backend tests (ledger, plans and webhooks, gating,
account/billing, teams) and about 115 new or changed frontend tests. On the
development machine the only backend failures are the 11 tests that need the
`sample_data/` images (identical on the untouched main branch), and 59 skip
for want of model checkpoints.

## Compression-robustness evaluation (2026-09-22)

Real-world uploads are rarely pristine — WhatsApp, Instagram, and repeated
re-sharing all re-compress images and video before a user ever uploads them,
which can destroy the high-frequency detail these models rely on.
`evaluate_compression_robustness.py` measures this directly: each production
model was re-evaluated on a fixed, stratified 300-per-class subsample of its
real held-out val split (the same one `evaluate_models.py` uses), re-encoded
as JPEG at decreasing quality levels before inference. The same subsample is
reused across every quality level so the trend reflects compression, not a
different set of images. Subsampled rather than the full val set purely to
keep this CPU-only sweep's runtime bounded — 300/class is still an
adequately-sized measurement, not a full production eval. Video frames are
re-compressed as JPEG per-frame (not the whole container at a target
bitrate): the video models classify per-frame features, so this is a
faithful proxy for "this frame went through a lossy recompression pass"
without an ffmpeg dependency.

| JPEG quality | Image model<br>(acc / ROC-AUC) | Deepfake/face-swap model<br>(acc / ROC-AUC) | AI-generated-video model<br>(acc / ROC-AUC) |
|---|---|---|---|
| Uncompressed | 91.67% / 0.9730 | 90.33% / 0.9724 | 96.75% / 0.9972 |
| 90 | 91.83% / 0.9737 | 90.00% / 0.9722 | 96.75% / 0.9972 |
| 70 | 91.50% / 0.9730 | 90.00% / 0.9721 | 97.25% / 0.9973 |
| 50 | 92.17% / 0.9755 | 89.89% / 0.9716 | 96.75% / 0.9971 |
| 30 | 92.17% / 0.9746 | 89.33% / 0.9717 | 97.25% / 0.9969 |
| 10 | 90.33% / 0.9711 | **83.78% / 0.9599** | 96.00% / 0.9975 |

**More reassuring than assumed going in: all three models hold essentially
flat accuracy and ROC-AUC all the way down to JPEG quality 30** — the
differences at 90/70/50/30 are within the noise expected at this sample
size, not a real trend. A genuine, measured degradation only appears at
quality 10, and only clearly on the deepfake/face-swap model (accuracy
90.33% -> 83.78%, ROC-AUC 0.972 -> 0.960); the image and AI-generated-video
models still show no clear drop even there. This means these models are
more resilient to ordinary social-media-grade recompression than the
project assumed when this eval was proposed — the badge shown to users
(`backend/main.py`'s `COMPRESSION_QUALITY_THRESHOLD = 20`, `assess_image_
compression`/`assess_video_compression`) is calibrated to this measured
breakpoint, not a guessed "WhatsApp-grade" quality level, and only fires in
the range this eval actually found to matter.

The video-upload badge itself can't reuse this exact quality-estimation
method: it works on the compressed container (bitrate vs. resolution/fps —
"bits per pixel", `VIDEO_COMPRESSION_BPP_THRESHOLD` in `backend/main.py`),
since no per-frame JPEG quantization data is recoverable from a decoded
video frame without parsing the codec bitstream directly. That threshold is
a standard video-encoding heuristic, not measured the same way the number
above was — flagged as such in the code comment.

## Ensemble/multi-signal detection — explored, not adopted (2026-09-23)

Every production model here is a single spatial CNN (the deepfake/face-swap
model adds a temporal GRU on cached CNN features, but still only one signal
type). The DF26 results above show the real cost of that: near-chance
performance against generators the CNN never trained on. The deepfake-
detection literature suggests combining genuinely different signal types —
spatial CNN, frequency-domain artifacts, facial-landmark geometry — into an
ensemble can generalize better than any one signal alone, since a generator
that fools a spatial CNN doesn't necessarily fool a frequency-domain or
geometry-based classifier the same way. Three candidate signals were built
and rigorously evaluated against the held-out val splits already used by
the production models — same protocol as every other measured result in
this file (no train/val leakage, held-out fusion evaluation, real data).

**Methodology, applied identically to all three:** train a classifier on
the candidate signal alone (to measure standalone quality), then check
*error overlap* against the relevant production model — of the cases the
production model gets wrong, what fraction does the candidate signal get
right? — before ever building a fusion layer, since a signal whose errors
are a strict subset of the CNN's errors is redundant regardless of how
fusion is implemented. Where overlap looked promising, a learned fusion
classifier (logistic regression on `[cnn_prob, signal_prob, cnn_confidence]`)
was trained on part of the val set and evaluated on a genuinely held-out
remainder of it, compared against the production model alone on that same
held-out slice.

| Signal | Data / model | Standalone acc / AUC | Recovers of CNN's errors | Learned-fusion delta vs. CNN alone |
|---|---|---|---|---|
| Radial-bin FFT power spectrum (64-dim MLP) | Image model's 30k train/6k val split | 74.00% / 0.8180 | 38.7% | +0.12 pt acc / -0.0079 AUC |
| 2D log-magnitude FFT spectrum (small CNN, 64x64) | Same split | 76.50% / 0.8514 | 43.7% | +0.17 pt acc / -0.0047 AUC |
| Facial-landmark geometry (11 hand-crafted ratios, GRU) | Deepfake/face-swap model's 800 train/200 val FaceForensics videos, mediapipe FaceLandmarker (478 points incl. iris) | 54.50% / 0.7063 | 30.8% (of only 13 CNN errors) | +0.00 pt acc |
| Raw normalized landmark coordinates (956-dim, GRU) | Same video split | 56.00% acc / **0.6220 AUC** (worse — collapsed to never predicting "faceswap") | not tested (strictly worse than the ratio variant on every metric) | not tested |

**Honest conclusion: none of these signals produced a defensible accuracy
improvement once properly fused and evaluated on held-out data**, despite
each catching some genuinely different mistakes in isolation (the
"recovers of CNN's errors" column is real and non-trivial for the first
three). A naive weighted-average fusion consistently made accuracy *worse*
than the CNN alone — averaging also drags down cases the CNN already had
right. A properly learned fusion recovered that loss but only back to
roughly flat (+0.0 to +0.17 accuracy points on a few-thousand-sample
held-out slice — within noise, not a real effect) — the errors each signal
fixes and the new errors it introduces roughly cancel out. The video
landmark signal was the weakest of all: barely above the ~50% majority-
class baseline standalone, and the richer raw-coordinate variant made
things worse (lower ROC-AUC, mode-collapsed to never predicting one of the
three classes) rather than better — evidence the limiting factor here is
signal quality/dataset size, not feature-engineering choices, since giving
the model strictly more raw information did not help.

**Why this is a legitimate result, not a failed attempt:** each candidate
was benchmarked for CPU feasibility before committing to a full run,
extracted at full scale against real data (30k images; all 1,000 deepfake/
face-swap videos), trained with the same held-out-split discipline as every
adopted model in this project, and evaluated with a fusion protocol
designed specifically to avoid the trap of eyeballing "some errors got
fixed" without checking whether new errors were introduced elsewhere. This
mirrors the earlier, already-documented decision not to adopt MTCNN face-
cropping for the deepfake/face-swap model (flat accuracy, worse false-
negative pattern) — a tested hypothesis that didn't pan out, reported
honestly rather than omitted. Ensemble/multi-signal detection remains the
one gap-list item genuinely unbuilt, but "unbuilt" here means "tried and
not adopted," not "never attempted." The most likely path to a real
improvement is more/better-labeled training data (the Celeb-DF++/AVGen-
Bench/GenVidBench expansion already planned for the upgraded machine) — see
the DF26 section above — rather than more signal-type variants on the
existing generator-narrow training data.

## Confidence-aware verdicts (2026-09-15, replaced 2026-09-17)

All three production endpoints (`predict_image`, `analyze_deepfake`,
`analyze_ai_generated_video`) originally routed their final verdict
through a shared `apply_uncertainty()` check: below **60% confidence**,
the displayed verdict became `UNCERTAIN` instead of a forced REAL/FAKE
(or DEEPFAKE/FACESWAP/AI-GENERATED) call. The DF26 results above were
exactly why this existed: a model can be confidently wrong or
barely-better-than-chance, and forcing a binary label either way
misrepresents that.

**This was replaced on 2026-09-17** with a quality-based check instead
(`assess_image_quality` / `assess_video_quality`): `UNCERTAIN` is now
reserved for input the model genuinely couldn't get a usable look at —
too blurry (Laplacian-variance edge detection), too small, or
effectively blank (near-zero pixel variance) — not for low model
confidence. Every other case now shows the model's real best call, even
when its own confidence is close to a coin flip; the exact confidence %
and `class_scores` breakdown are shown alongside it so the user can judge
that for themselves rather than have it hidden behind a hedge.

**Known trade-off, by explicit product decision:** this means a video
scored against an unseen generator it was never trained on (see the DF26
cross-generator numbers above, macro ROC-AUC ~50 — a coin flip) will now
get a confident-looking DEEPFAKE/AI-GENERATED/REAL label rather than
`UNCERTAIN`, even though the model has no real signal in that case. The
confidence % is still shown next to the verdict and stays low/noisy on
those cases, so the information isn't hidden — but it's no longer
surfaced as its own honest label the way it was under the old threshold.
Unit-tested in `backend/tests/test_api.py` (`test_assess_image_quality_*`,
`test_assess_video_quality_*`), calibrated against real Laplacian-variance
and pixel-stddev measurements taken from this repo's own sample image and
FaceForensics video frames (see comments above `BLUR_VARIANCE_THRESHOLD`
in `backend/main.py`), not arbitrary numbers.

**Tightened further, 2026-10-07: an `UNCERTAIN` result no longer ships a
real/fake-leaning number alongside it either.** Until now, a quality-gated
`UNCERTAIN` result still returned its full `confidence`/`class_scores`
breakdown (and, for video, a per-frame `fake_pct` timeline and Grad-CAM
heatmap) — the explanation text correctly named the quality problem, but
the numbers next to it still leaked the model's underlying lean, which
defeats the point of saying "we couldn't tell." User's explicit ask: when
`UNCERTAIN` fires for the reasons above, show only the verdict and the
real reason — nothing else. `predict_image`/`analyze_deepfake`/
`analyze_ai_generated_video`/`predict_audio` (see below) now return
`confidence=None, class_scores=None` (plus `heatmap_path=None,
timeline=None` for video) whenever `quality_issue` is set, and the video
paths skip their whole per-frame Grad-CAM loop in that case too — a real
compute saving on this CPU-only setup, not just a display change. `face_count`
(deepfake check) is the one exception kept: it's a factual detection count
supporting a "no face visible" reason, not a real/fake-leaning number.
`backend/schemas.py`'s `UploadOut.confidence` became `Optional[float]` to
allow this. New end-to-end tests assert the redaction through the real
endpoints, not just the pure quality functions.

## Face-presence gate for the deepfake/face-swap check (2026-09-17)

`manipulation_model`/`temporal_gru` were trained exclusively on
FaceForensics — human face-swap videos. Nothing previously stopped a user
from picking the "Deepfake/Face-Swap" category on a video with no face at
all (an animal, a landscape); the model would still run and, after the
confidence-threshold removal above, would now confidently label it
REAL/DEEPFAKE/FACESWAP with literally no relevant signal behind the call.

Fixed by extending `assess_video_quality()` with an optional
`require_face` check, wired into `analyze_deepfake` only (not
`analyze_ai_generated_video` or `predict_image` — see "No face
cropping/alignment" at the top of this doc: those two aren't face-centric
models, so this doesn't apply to them). A video is flagged `UNCERTAIN`
("no face visible") when a face isn't detected in at least a third of its
sampled frames — high enough to tolerate a face briefly turning away or
leaving frame, low enough to catch content that was never about a face to
begin with.

Face detection uses `cv2.FaceDetectorYN` (YuNet, ONNX,
`backend/data/face_detection_yunet_2023mar.onnx`, ~230KB, from the
official OpenCV Zoo) — **not** `cv2.CascadeClassifier`/Haar cascades,
which were tried first and don't work in this environment: the installed
`opencv-python==5.0.0.93` neither exposes `CascadeClassifier` in its
Python bindings nor ships any bundled cascade XML files, confirmed by
testing rather than assumed. Loaded defensively at startup, same pattern
as every checkpoint in this file — `face_detector` is `None` (with a
startup warning) rather than crashing if the ONNX file is ever missing,
and the face-presence check is simply skipped (not treated as "no face
found") in that case.

Verified against real data, not just unit tests: a real bird photo from
this repo's own `sample_data/real/` correctly detects zero faces; the same
real FaceForensics frames used elsewhere in this doc correctly detect one
face each. End-to-end through the live `/analyze/video` endpoint: a
synthetic video built from that bird photo returned `UNCERTAIN` ("no face
visible") despite the model itself reporting 72% confidence on its raw
guess; the same real FaceSwap clip used throughout this doc still returned
its normal `FACESWAP` verdict at 77% confidence, unaffected.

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
