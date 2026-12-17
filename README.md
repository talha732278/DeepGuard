# DeepGuard

**An AI-generated content and deepfake detector** — upload an image or video, tell it what to check for, and get a verdict from a real trained model, with a Grad-CAM heatmap showing exactly what it looked at.

[![CI](https://github.com/Umar-khan6/ai-deepfake-detector/actions/workflows/ci.yml/badge.svg)](https://github.com/Umar-khan6/ai-deepfake-detector/actions/workflows/ci.yml)

## Why this exists

Most "AI detector" demos either run a black-box model with no visibility into accuracy, or — worse — fake the analysis entirely (client-side canvas tricks dressed up as "forensics"). This project takes the opposite approach on both counts: every verdict comes from a real ResNet18/GRU model that ran on your upload, and every accuracy number in this README is a measured result on held-out data, documented (including the ones that didn't pan out) in [`MODEL_CARD.md`](./MODEL_CARD.md).

## What it detects

| Category | Media type | Model | Measured accuracy |
|---|---|---|---|
| AI-generated images | Image | ResNet18 (2-class) | **91.68%**, ROC-AUC 0.974 |
| Deepfake / face-swap | Video | ResNet18 on YuNet face crops, scored per person (3-class); whole-frame CNN + temporal GRU as fallback when no face is tracked | **94.04%** video-level accuracy (FF++ + Celeb-DF++ val, n=738) |
| AI-generated video | Video | ResNet18 on center-square crops (2-class) | **94.29%** video-level balanced accuracy (GenVidBench + AVGen-Bench + DeepAction + real footage val, n=15,769) |

The frontend makes you pick a category explicitly — it won't guess, and it won't run a video-model check on an image (or vice versa). Uploading a file that doesn't match the selected category returns a clear error instead of a fabricated result.

> All three numbers above are CLEAN: each is measured on a held-out val set that's provably disjoint from what its model trained on (split per video / per prompt / per source clip, so no video's frames land on both sides — see `MODEL_CARD.md`). The image model's training set was expanded 10k→30k images on 2026-09-15 (91.68%). Both video models were retrained on 2026-10-23 on much broader data (Celeb-DF++, AVGen-Bench, GenVidBench added). The old AI-generated-video number (96.75%) came from a frame-level random split that leaked frames of the same video into val, so it isn't comparable.

## How it works

1. **Upload** — an image or video, through the React frontend
2. **Pick a category** — which of the three detectors above should run
3. **Real inference** — the FastAPI backend validates the file is genuinely the type it claims to be (never trusts the client), then runs the actual PyTorch model:
   - Deepfake/face-swap videos are scored **per person**: every face is detected (YuNet), tracked across frames, and scored by a face-crop model, and the video is called by its most suspicious person — so one swapped face among real people isn't averaged away. If no person is visible often enough, the older whole-frame **temporal GRU** path is used instead
   - A **Grad-CAM heatmap** is generated on the most relevant frame, highlighting the region that most influenced the decision
   - The verdict is reported as **UNCERTAIN** only when the upload itself can't be analyzed reliably — too blurry, too small, or effectively blank — checked with real pixel statistics (Laplacian-variance edge detection, pixel-stddev flatness), not model confidence. Every other upload gets the model's real best call, shown alongside its confidence % so a shaky guess is visible rather than hidden behind a hedge
   - The **deepfake/face-swap check specifically also requires a visible face** (via `cv2.FaceDetectorYN`/YuNet) in most of its sampled frames — that model was trained only on human face-swap footage, so a video of an animal or an object gets flagged UNCERTAIN ("no face visible") instead of a meaningless confident guess. The AI-generated image/video checks aren't face-specific, so this gate doesn't apply to them — they're trained on general content and genuinely can judge a photo of, say, a bird
4. **Result** — verdict, confidence, a per-class probability breakdown, the heatmap, and a plain-language explanation, all saved to your account history and downloadable as a **PDF report** at any time
   - Every upload gets a **SHA-256 evidence hash**, computed from the exact bytes saved on disk — lets anyone confirm which file a given verdict belongs to
   - Video results include a **frame-by-frame timeline**: the per-frame fake-probability score plotted against its real timestamp in the source video (not just an unordered bag of sampled frames) — shown both as a color-coded strip and as merged, labeled time ranges (e.g. `00:00–00:08 likely AI → 00:10 suspicious → 00:11 likely real`), on-screen and in the PDF report
   - Images get a **real EXIF metadata readout** — camera make/model, lens, software, capture timestamp, and GPS coordinates (with a map link) when the file actually has them. Most AI-generated images and photos shared through messaging apps have none of this, and that absence is shown honestly rather than hidden
   - Videos get **real technical metadata** — codec, frame rate, resolution (via OpenCV), and, when the file's container actually has one, its embedded creation date (via `hachoir`). Most re-encoded or dataset videos never had this field set at all — MP4's container format then reports a fixed zero-value sentinel (1904-01-01) instead of leaving it blank, which is filtered out rather than ever shown as if it were a real date.
   - Images and videos both get a **real C2PA Content Credentials check** — reads any cryptographically signed provenance manifest embedded by tools like Adobe Firefly (via the official `c2pa-python` bindings), reporting who/what created or signed the file, any declared source type (several AI tools explicitly declare "AI-generated" here — an independent signal alongside the model's own verdict), and, honestly, whether the signature actually validates against a trusted authority rather than just whether a manifest is present. Most files today carry no C2PA data at all — adoption is still early — and that absence is shown as such
   - A **compression warning badge** flags heavily re-compressed uploads (common after WhatsApp/Instagram/repeated re-sharing) — purely informational, it never changes the verdict. Images get a real estimated JPEG encoder quality (read from the file's own quantization table); the threshold is calibrated to a measured accuracy drop, not a guess — see `MODEL_CARD.md`'s compression-robustness eval
5. **Self-service confirmation** — an UNCERTAIN result isn't the final answer: the uploader is shown the exact options the model was choosing between (e.g. REAL / FAKE, or REAL / DEEPFAKE / FACESWAP for a face-swap check) and picks which it actually is, right on the dashboard or later from their upload history. That choice overwrites the verdict, and the record keeps a note that it was originally flagged UNCERTAIN — no admin or reviewer step involved

## Tech stack

- **Backend:** FastAPI, SQLAlchemy (SQLite), JWT auth (`python-jose` + `passlib`/`bcrypt`), PyTorch/torchvision, OpenCV, Grad-CAM (`pytorch-grad-cam`), PDF reports (`reportlab`)
- **Frontend:** React 19, React Router v7, Framer Motion, Lucide icons, Axios
- **Testing:** pytest (backend, real-model integration tests) + Jest/React Testing Library (frontend)
- **CI:** GitHub Actions — see the badge above

## Project structure

```
backend/              FastAPI app (auth, /analyze/image, /analyze/video, history)
  tests/              pytest suite — real inference, isolated test DB/uploads
frontend/             React app (landing page, auth, analyze dashboard)
  src/pages/           Landing, Login, Signup, Dashboard
archive/               Superseded models kept for reference, not used in production
checkpoints*/          Active trained model weights (gitignored — see Setup)
*.py (root)            Data download/prep/training/eval scripts
evaluate_models.py     Unified evaluation harness for every checkpoint
MODEL_CARD.md          Full model lineage, eval numbers, and experiment log
```

## Getting started

### Prerequisites
- Python 3.11+ with a virtual environment
- Node.js 18+ / npm
- Trained model checkpoints (see note below — these are large binaries and not in this repo)

### 1. Backend

```bash
cd backend
pip install -r ../requirements.txt
cp .env.example .env   # then set a real JWT_SECRET_KEY (command is in the file)
python -m uvicorn main:app --reload --port 8000
```

Signup requires email verification before a new account can log in. `BREVO_API_KEY` + `BREVO_FROM_EMAIL` (see `backend/.env.example`) send the real verification email via [Brevo](https://brevo.com); without them, the backend just logs the verification link to the console instead — fine for local dev, but real signups in production need both set. `BREVO_FROM_EMAIL` must be verified as a sender in the Brevo dashboard first (no domain ownership needed, just a confirmed sender email).

The backend expects trained checkpoints at `checkpoints/`, `checkpoints_video_v2/`, `checkpoints_video_v2_temporal/`, `checkpoints_video_synthetic/`, and (for per-person deepfake scoring) `checkpoints_video_faces/` (relative to the project root) — these are gitignored (hundreds of MB, not suited to git). Without them, the server still starts, but returns a `503` on analysis endpoints instead of crashing (this is what lets CI run without them — see `MODEL_CARD.md` and `backend/tests/test_api.py`).

### 2. Frontend

```bash
cd frontend
npm install
npm start
```

Opens `http://localhost:3000`, talking to the backend at `http://localhost:8000`.

## Running the tests

```bash
# Backend — real model inference, isolated test DB/uploads (never touches your real data)
cd backend
pytest tests/ -v

# Frontend
cd frontend
npx react-scripts test --watchAll=false
npm run build   # production build check
```

CI runs both automatically on every push — see `.github/workflows/ci.yml`. Note the backend suite adapts to whether checkpoints are present: locally (with real weights) all tests run against real inference; in CI (no weights, by design) the model-dependent tests skip cleanly while auth/validation tests still run for real.

## Deployment

Three separate free services, connected rather than bundled onto one box:

- **Frontend** — Vercel, auto-deploys on every push to `main` (no manual step, ever, after the initial connect). Vercel's Hobby plan blocks deploys whose commit author isn't a collaborator on the project, so this repo pins a **local** git identity (`git config --local user.email umarkhan655020@gmail.com`) that must not drift back to a machine-global one — a `pre-commit` hook enforces this automatically once enabled via `git config core.hooksPath .githooks` (one-time, per clone).
- **Database + file storage** — Supabase (Postgres + Storage), lives independently of the backend so app redeploys never risk the data — `DATABASE_URL` in `backend/.env` points at it (see `backend/.env.example`; defaults to local SQLite if unset, for local dev)
- **Backend** — an Oracle Cloud "Always Free" VM, running the FastAPI app directly in a venv via systemd (not Docker — see `Dockerfile` at the repo root, kept as a valid alternative for e.g. Google Cloud Run, but the VM path is simpler to auto-restart and matches exactly how this app has always been run in dev)

Backend deploys are automatic too: `.github/workflows/deploy-backend.yml` SSHes into the VM and runs `deploy/deploy.sh` on every push to `main` that touches `backend/**`, restarting the service and health-checking it before declaring success. One-time VM bootstrap is `deploy/setup-vm.sh` — see the comments in that file and in `deploy/deploy.sh` for exactly what's automatic versus what's a deliberate manual step (notably: retraining a model and copying up a new checkpoint is *never* automatic — `checkpoints*/` are `.gitignore`'d on purpose, so a code deploy can never silently swap a model out from under you).

## API overview

| Endpoint | Method | Auth | Purpose |
|---|---|---|---|
| `/signup`, `/login` | POST | — | Account creation, JWT issuance (login requires a verified email) |
| `/verify-email` | POST | — | Consume a signup verification token, marks the account verified |
| `/resend-verification` | POST | — | Re-send the verification email for an unverified account |
| `/analyze/image` | POST | ✅ | AI-generated-image detection |
| `/analyze/video` | POST | ✅ | `detection_type` = `deepfake` or `ai_generated` |
| `/my-uploads` | GET | ✅ | Per-user analysis history |
| `/my-uploads/{id}/report` | GET | ✅ | Downloadable PDF report for one analysis |
| `/model-transparency` | GET | — | Real eval numbers powering the `/transparency` page |
| `/my-uploads/{id}/confirm` | POST | ✅ | Resolve an UNCERTAIN verdict by picking the real answer |

## Known limitations

- Generalization to unseen generators is measured, not assumed, on [DF26](https://huggingface.co/datasets/DF26/DF26) (10 generators from 2026-09, never trained on). After the 2026-10 retrain the AI-generated-video model went from coin-flip (macro ROC-AUC 51.7) to **74.6**, and passes 93% of real DF26 clips (was 69%). It is still **near chance on image-to-video generators** (Hunyuan/LTX/Wan i2v catch only 3–5% of fakes): those start from a real photo, and almost all training data is text-to-video. DF26's fakes are fully generated, not face swaps, so the deepfake/face-swap model isn't expected to catch them (it passes 96% of DF26's real clips). Full per-generator tables in `MODEL_CARD.md`
- Partial edits aren't detected: a real video with one AI-generated or AI-inserted object will most likely come back REAL. The AI-generated-video model only learned fully generated videos and scores whole frames; nothing locates *where* an edit is (the Grad-CAM heatmap shows where the model looked, not edited regions). Also stated on the public `/transparency` page
- The face-crop deepfake model is weaker than the old whole-frame model on FF++'s own face-swap class (76% vs 86% video-level), while far stronger on Celeb-DF++'s modern swap methods (88–100% vs 4–27%) — see `MODEL_CARD.md`
- No production deployment/hosting config yet — this is a local-dev setup
- Full experiment history, including approaches that were tried and *not* adopted, is in `MODEL_CARD.md` — worth reading before trusting any single number here (face-cropping was first tried and rejected on FF++ alone in 2026-09; with Celeb-DF++ added it became a clear win and was adopted 2026-10-23)

##Live Demo##
url:https://ai-deepfake-detector-nu.vercel.app/

## Acknowledgments

- [FaceForensics++](https://github.com/ondyari/FaceForensics) — deepfake/face-swap training data
- [DeepAction](https://huggingface.co/datasets/faridlab/deepaction_v1) — AI-generated video training data
- [Celeb-DF++](https://github.com/OUC-VAS/Celeb-DF-PP) — deepfake/face-swap training data
- [AVGen-Bench](https://huggingface.co/datasets/microsoft/AVGen-Bench) and [GenVidBench](https://huggingface.co/datasets/jian-0/GenVidBench) — AI-generated video training data
- [DF26](https://huggingface.co/datasets/DF26/DF26) — evaluation only (license forbids training)
- [DeepfakeBench](https://github.com/SCLBD/DeepfakeBench) — vendored as a reference benchmark suite (not currently wired into the training pipeline)
