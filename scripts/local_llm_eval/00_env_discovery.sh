#!/usr/bin/env bash
# Record the actual target hardware. Run on the Ubuntu 24.04 server itself.
set -euo pipefail

OUT="${1:-local-llm-env.txt}"
{
  echo "=== DATE ==="; date -u
  echo "=== LSB ==="; lsb_release -a 2>&1 || true
  echo "=== UNAME ==="; uname -a
  echo "=== CPU ==="; lscpu
  echo "=== MEMORY ==="; free -h
  echo "=== DISK ==="; df -h
  echo "=== DOCKER ==="; docker version 2>&1 || true; docker compose version 2>&1 || true
  echo "=== GPU (may be absent) ==="
  if command -v nvidia-smi >/dev/null 2>&1; then nvidia-smi; else echo "no nvidia-smi (CPU-only assumed)"; fi
  echo "=== OLLAMA ==="; (ollama --version 2>&1 || echo "ollama not installed")
  echo "=== PYTHON ==="; python3 --version
} | tee "$OUT"
echo "Saved to $OUT"
