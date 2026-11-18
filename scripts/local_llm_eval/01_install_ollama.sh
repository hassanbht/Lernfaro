#!/usr/bin/env bash
# Install Ollama on Ubuntu 24.04 for CPU-only, loopback-only use.
# Does NOT modify any production server configuration beyond Ollama itself.
set -euo pipefail

# Ollama's official installer.
curl -fsSL https://ollama.com/install.sh | sh

# Bind only to loopback. Create a systemd override (does not touch app config).
sudo mkdir -p /etc/systemd/system/ollama.service.d
sudo tee /etc/systemd/system/ollama.service.d/override.conf >/dev/null <<'EOF'
[Service]
Environment="OLLAMA_HOST=127.0.0.1:11434"
Environment="OLLAMA_NUM_PARALLEL=1"
Environment="OLLAMA_MAX_LOADED_MODELS=1"
EOF
sudo systemctl daemon-reload
sudo systemctl restart ollama
sleep 2
curl -s http://127.0.0.1:11434/api/version
echo
echo "Ollama bound to 127.0.0.1:11434 (loopback only)."
