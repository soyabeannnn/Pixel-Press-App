#!/bin/bash
# Paste this whole file into User data (Stage 5 and the launch template in Stage 6).
# To release new code, push a new tag and change VERSION in a new template version.
set -euxo pipefail
VERSION=v1.0.0
REPO=https://github.com/soyabeannnn/Pixel-Press-App.git
BUCKET=pixelpress-group40-images

dnf install -y python3.13 python3.13-pip git
git clone --depth 1 --branch "$VERSION" "$REPO" /opt/pixelpress
cd /opt/pixelpress
python3.13 -m venv venv
venv/bin/pip install --no-cache-dir -r requirements.txt
curl -fsSo global-bundle.pem https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem

TOKEN=$(curl -fsX PUT http://169.254.169.254/latest/api/token -H "X-aws-ec2-metadata-token-ttl-seconds: 300")
ID=$(curl -fs -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/instance-id)
printf 'BUCKET=%s\nINSTANCE_ID=%s\n' "$BUCKET" "$ID" > /etc/pixelpress.env

useradd -r -s /sbin/nologin pixelpress
# Threads let a worker answer /health while it processes an image. Without them a busy
# server fails its health checks and Auto Scaling replaces it in the middle of test T5.
cat > /etc/systemd/system/pixelpress.service <<'UNIT'
[Unit]
After=network-online.target
Wants=network-online.target
[Service]
User=pixelpress
WorkingDirectory=/opt/pixelpress
EnvironmentFile=/etc/pixelpress.env
# Give memory back after each image. Without this, large images exhaust the 1 GiB.
Environment=MALLOC_MMAP_THRESHOLD_=1048576
ExecStart=/opt/pixelpress/venv/bin/gunicorn --workers 2 --threads 8 --timeout 60 --no-control-socket --bind 0.0.0.0:8080 app:app
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now pixelpress
