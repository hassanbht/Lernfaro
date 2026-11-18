#!/usr/bin/env bash
# Controlled local vertical proof through the existing configured-llm path.
# Requires: Ollama running on 127.0.0.1:11434 with the model pulled.
# Does NOT activate production generation; uses a temp DEEPTUTOR_HOME and env gate.
set -euo pipefail

MODEL="${1:-qwen3.5:2b}"
CTX="${2:-4096}"
HOME_DIR="${DEEPTUTOR_HOME:-/tmp/deeptutor-local-proof}"
mkdir -p "$HOME_DIR"

export DEEPTUTOR_HOME="$HOME_DIR"
export DEEPTUTOR_COURSE_FACTORY_PROVIDER=configured-llm
export DEEPTUTOR_COURSE_FACTORY_APPROVED_MODEL="$MODEL"
export DEEPTUTOR_COURSE_FACTORY_LANGUAGES=en
export LLM_BASE_URL="http://127.0.0.1:11434/v1"
export LLM_MODEL="$MODEL"
export LLM_API_KEY="sk-no-key-required"
export LLM_BINDING="openai"

echo "Configured-llm proof: model=$MODEL ctx=$CTX (loopback only)"
echo "Run the backend and invoke course outline generation via the existing API."
echo "Verify: real HTTP request to 127.0.0.1:11434, schema validation, review state, no mastery/SRS changes."
echo "See deeptutor/learning/tests/test_configured_provider_conformance.py for the automated equivalent."
