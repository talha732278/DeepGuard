# Container for the DeepGuard backend API only — the React frontend
# (frontend/) is deployed separately (e.g. Vercel), not part of this image.
#
# Built for Hugging Face Spaces' Docker SDK, which expects the container
# to listen on port 7860 by default.
#
# Directory layout this Dockerfile expects — mirrors this repo's own dev
# layout exactly (checkpoints*/ as siblings of backend/), so nothing in
# main.py's existing "../checkpoints/..." relative paths needed to change:
#   backend/                              <- app code, becomes the WORKDIR
#   checkpoints/best_model.pth
#   checkpoints_video_v2/best_model.pth
#   checkpoints_video_synthetic/best_model.pth
#   checkpoints_video_v2_temporal/best_model.pth
#
# Those checkpoint files are .gitignore'd in the main GitHub repo (large
# binaries, deliberately kept out of that repo's history) — whatever repo
# this image is actually built from (e.g. the Hugging Face Space's own git
# remote) needs them added explicitly, git-lfs recommended (~129MB total,
# four files ~0.9-43MB each).
#
# NOT yet handled here: Spaces' filesystem is ephemeral (wiped on every
# restart) — fine for these checkpoints (static, read-only, baked into the
# image) but NOT fine for user uploads or a local SQLite file, which must
# live in external storage (DATABASE_URL env var now supports this — see
# backend/database.py — file/upload storage migration is a separate,
# not-yet-built step).

FROM python:3.11-slim

# libgomp1 is the one system library actually needed here — torch's CPU
# backend uses OpenMP. opencv-python-headless (not opencv-python) is used
# specifically so the usual libGL/libSM/X11 dependency chain for OpenCV's
# GUI features isn't needed at all: this server has zero display/GUI use.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Installed before the rest of the app code so this (slow) layer is only
# rebuilt when dependencies actually change, not on every code edit.
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ backend/
COPY checkpoints/ checkpoints/
COPY checkpoints_video_v2/ checkpoints_video_v2/
COPY checkpoints_video_synthetic/ checkpoints_video_synthetic/
COPY checkpoints_video_v2_temporal/ checkpoints_video_v2_temporal/

WORKDIR /app/backend

# Exists so the app doesn't fail to start looking for it — on Spaces this
# directory's contents don't survive a restart (see the note above).
RUN mkdir -p uploads

ENV PORT=7860
EXPOSE 7860

CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT}"]
