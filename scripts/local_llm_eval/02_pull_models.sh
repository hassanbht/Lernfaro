#!/usr/bin/env bash
# Pull shortlisted models. Run only after confirming free disk/RAM headroom.
set -euo pipefail

# Check free disk (need ~10 GB for 2B+4B plus runtime).
FREE_GB=$(df -BG / | awk 'NR==2{print $4}' | tr -d 'G')
echo "Free disk on /: ${FREE_GB} GB"
if [ "${FREE_GB}" -lt 10 ]; then
  echo "Insufficient free disk (need >= 10 GB). Aborting." >&2
  exit 1
fi

# Primary candidate
ollama pull qwen3.5:2b
# Quality challenger (only if headroom allows)
ollama pull qwen3.5:4b
# Optional comparison (only if sufficient RAM/disk; ~4.6 GB Q4)
# ollama pull gemma4:e2b

echo "=== Installed models ==="
ollama list
echo "=== Digests ==="
ollama show qwen3.5:2b 2>&1 | head -20
ollama show qwen3.5:4b 2>&1 | head -20
