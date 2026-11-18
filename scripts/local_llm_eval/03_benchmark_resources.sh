#!/usr/bin/env bash
# Measure CPU/RAM of Ollama with one model loaded, idle and under load.
# Usage: 03_benchmark_resources.sh <model> <context> <output_tokens>
set -euo pipefail

MODEL="${1:-qwen3.5:2b}"
CTX="${2:-4096}"
OUTTOK="${3:-256}"
DUR="${4:-60}"

echo "Model=$MODEL ctx=$CTX out_tokens=$OUTTOK duration=${DUR}s"

# Warm-up: load model with the requested context.
curl -s http://127.0.0.1:11434/api/generate -d \
  "{\"model\":\"$MODEL\",\"prompt\":\"warmup\",\"options\":{\"num_ctx\":$CTX,\"num_predict\":8},\"stream\":false}" >/dev/null

echo "=== Idle (model loaded) ==="
ps -o pid,rss,pcpu,comm -C ollama 2>/dev/null || true
free -h

# Under load: sustained generation for DUR seconds in background, sample.
python3 - "$MODEL" "$CTX" "$OUTTOK" "$DUR" <<'PY' &
import json, sys, time, urllib.request
model, ctx, outtok, dur = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
end = time.time() + dur
while time.time() < end:
    data = {"model": model, "prompt": "Explain photosynthesis in one paragraph.", "options": {"num_ctx": ctx, "num_predict": outtok}, "stream": False}
    try:
        urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:11434/api/generate", data=json.dumps(data).encode(), headers={"Content-Type":"application/json"}), timeout=120)
    except Exception as e:
        print("err", e)
PY
LOADER=$!

# Sample every second.
for i in $(seq 1 "$DUR"); do
  rss=$(ps -o rss= -C ollama 2>/dev/null | awk '{s+=$1} END{print s}')
  cpu=$(ps -o pcpu= -C ollama 2>/dev/null | awk '{s+=$1} END{print s}')
  avail=$(free -m | awk '/^Mem:/{print $7}')
  echo "t=${i}s rss_kb=${rss} cpu_pct=${cpu} avail_mb=${avail}"
  sleep 1
done
wait "$LOADER" 2>/dev/null || true

echo "=== Peak summary (manual: take max rss/cpu from above) ==="
PYEOF_PLACEHOLDER=""
