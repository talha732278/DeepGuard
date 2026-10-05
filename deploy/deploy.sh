#!/bin/bash
# Runs ON the Oracle VM (called over SSH by .github/workflows/deploy-backend.yml
# on every push to main that touches backend/). Not run locally, and not
# run automatically by anything else — this is the one place "update the
# server" actually happens.
#
# What this does NOT handle: checkpoints*/ are .gitignore'd in this repo
# on purpose (large binaries), so `git pull` here never touches them —
# retraining a model is a separate, deliberate, manual step (scp the new
# checkpoint up), not something this automatic pipeline does silently.
# That's intentional: a model swap should never happen as a side effect
# of an unrelated code push.

set -euo pipefail

APP_DIR=/opt/deepguard/app
VENV_DIR=/opt/deepguard/venv

echo "==> Pulling latest main"
cd "$APP_DIR"
git fetch origin main
git reset --hard origin/main

echo "==> Installing/updating dependencies"
"$VENV_DIR/bin/pip" install --no-cache-dir -r backend/requirements.txt

echo "==> Restarting the backend service"
sudo systemctl restart deepguard-backend

echo "==> Waiting for it to come back up"
for i in $(seq 1 30); do
    if curl -sf http://localhost:8000/docs > /dev/null; then
        echo "==> Deploy successful — backend responding"
        exit 0
    fi
    sleep 2
done

echo "==> FAILED: backend did not come back up within 60s after restart"
echo "==> Recent logs:"
sudo journalctl -u deepguard-backend -n 40 --no-pager
exit 1
