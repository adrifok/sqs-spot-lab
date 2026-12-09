#!/bin/bash
set -euo pipefail

dnf install -y python3-boto3
mkdir -p /opt/worker

cat > /opt/worker/worker.py <<'PYEOF'
${worker_py}
PYEOF

cat > /etc/systemd/system/worker.service <<'UNITEOF'
[Unit]
Description=docs queue worker
After=network-online.target
Wants=network-online.target

[Service]
Environment=QUEUE_URL=${queue_url}
Environment=AWS_REGION=${region}
ExecStart=/usr/bin/python3 /opt/worker/worker.py
Restart=always
RestartSec=5
DynamicUser=yes

[Install]
WantedBy=multi-user.target
UNITEOF

systemctl daemon-reload
systemctl enable --now worker
