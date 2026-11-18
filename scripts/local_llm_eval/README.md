# Phase 4.47 — Local LLM evaluation scripts (Ubuntu 24.04 target)

These scripts are reproducible helpers for evaluating a CPU-only local LLM
(Ollama) on the SmartTutor target server. They are **test material only**:
they never activate a production provider, never change production defaults,
and never place model weights inside the Git-tracked application tree.

Model weights live in Ollama's own store (`~/.ollama/models`), never in the
repository.

## Target hardware (per Phase 4.47)

- Ubuntu 24.04 LTS
- 4 vCPU, 8 GiB RAM, 32 GB storage
- No GPU assumed
- Single local inference worker (concurrency = 1)

## Usage order

1. `00_env_discovery.sh` — record OS/CPU/RAM/disk/GPU/docker.
2. `01_install_ollama.sh` — install Ollama (CPU-only) and bind to loopback.
3. `02_pull_models.sh` — pull the shortlisted models (run only with free disk/RAM).
4. `03_benchmark_resources.sh` — memory/CPU while idle and under load.
5. `04_benchmark_inference.py` — latency/throughput/JSON for the benchmark prompts.
6. `05_integration_proof.sh` — configured-llm vertical proof against loopback.

## Safety

- Ollama is bound to `127.0.0.1:11434` only. Never expose it publicly.
- No cloud fallback is activated. `DEEPTUTOR_*_PROVIDER` stays unset or
  `configured-llm` only after an explicit operator approval.
- These scripts do not stage, commit or push anything.
