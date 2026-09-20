#!/bin/bash
# One-time setup on a fresh Oracle Cloud VM (Ubuntu). Run this ONCE,
# manually, right after the VM exists and you can SSH into it.
# .github/workflows/deploy-backend.yml + deploy.sh handle every update
# AFTER this — this script is not part of that automatic pipeline.
#
# Usage (as root or via sudo), from inside a clone of this repo on the VM:
#   sudo bash deploy/setup-vm.sh https://github.com/<you>/ai-deepfake-detector.git

set -euo pipefail

REPO_URL="${1:?Usage: sudo bash setup-vm.sh <git-repo-url>}"
DEPLOY_USER=deepguard
APP_ROOT=/opt/deepguard

echo "==> Installing system packages"
apt-get update
apt-get install -y python3.11 python3.11-venv git curl

echo "==> Creating the deploy user"
id -u "$DEPLOY_USER" &>/dev/null || useradd -m -s /bin/bash "$DEPLOY_USER"

echo "==> Cloning the repo"
mkdir -p "$APP_ROOT"
chown "$DEPLOY_USER":"$DEPLOY_USER" "$APP_ROOT"
sudo -u "$DEPLOY_USER" git clone "$REPO_URL" "$APP_ROOT/app"

echo "==> Creating the venv and installing backend dependencies"
sudo -u "$DEPLOY_USER" python3.11 -m venv "$APP_ROOT/venv"
sudo -u "$DEPLOY_USER" "$APP_ROOT/venv/bin/pip" install --no-cache-dir -r "$APP_ROOT/app/backend/requirements.txt"

echo "==> Installing the systemd service"
cp "$APP_ROOT/app/deploy/deepguard-backend.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable deepguard-backend

echo "==> Letting $DEPLOY_USER restart/inspect just this one service without a password"
echo "$DEPLOY_USER ALL=(ALL) NOPASSWD: /bin/systemctl restart deepguard-backend, /bin/journalctl -u deepguard-backend *" \
    > /etc/sudoers.d/deepguard-deploy
chmod 440 /etc/sudoers.d/deepguard-deploy

cat <<'EOF'

==> System-level setup done. Three things still need doing by hand:

1. Create backend/.env on the VM (copy backend/.env.example, fill in real values):
     su - deepguard
     cp /opt/deepguard/app/backend/.env.example /opt/deepguard/app/backend/.env
     nano /opt/deepguard/app/backend/.env
   Set: JWT_SECRET_KEY (generate with `python3 -c "import secrets; print(secrets.token_hex(32))"`),
        ALLOWED_ORIGINS=<your real Vercel URL>,
        DATABASE_URL=<your real Supabase Postgres connection string>

2. Copy the trained model checkpoints onto this VM — they're .gitignore'd
   in the repo on purpose (large binaries), so git clone never brings
   them. Run this from your own machine, not the VM:
     scp -r checkpoints checkpoints_video_v2 checkpoints_video_synthetic checkpoints_video_v2_temporal \
         deepguard@<this-vm-ip>:/opt/deepguard/app/

3. Start it, then wire up the automatic pipeline:
     sudo systemctl start deepguard-backend
     sudo systemctl status deepguard-backend   # confirm it's actually up
   Then add DEPLOY_HOST / DEPLOY_USER=deepguard / DEPLOY_SSH_KEY as GitHub
   Actions secrets (repo Settings -> Secrets and variables -> Actions) —
   DEPLOY_SSH_KEY is a private key whose matching public key is authorized
   for the deepguard user on this VM. Never paste a real private key into
   chat; add it directly in GitHub's UI.

4. Put nginx in front of it for HTTPS (Vercel serves the frontend over
   HTTPS, and browsers block a secure page calling a plain-HTTP API):
     apt-get install -y nginx certbot python3-certbot-nginx
     cp deploy/nginx-deepguard.conf /etc/nginx/sites-available/deepguard
     nano /etc/nginx/sites-available/deepguard   # replace YOUR_HOSTNAME
     ln -s /etc/nginx/sites-available/deepguard /etc/nginx/sites-enabled/
     nginx -t && systemctl reload nginx
     certbot --nginx -d YOUR_HOSTNAME   # rewrites the file in place to add HTTPS
   No domain? A free wildcard-DNS hostname like <this-vm-ip>.sslip.io
   resolves straight to this server and works fine with certbot.

After that, every push to main touching backend/ deploys itself.
EOF
