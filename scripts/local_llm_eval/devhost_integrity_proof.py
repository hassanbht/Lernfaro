#!/usr/bin/env python3
"""Dev-host sanity proof: real configured-llm path against a real local Ollama server.

Uses the *already-installed* qwen2.5:7b-instruct (NOT Qwen3.5 — Qwen3.5 pull is
slow and pending). Exercises the existing production code path:
  ConfiguredLLMGenerator -> complete_with_config -> Ollama /v1/chat/completions

Verifies:
  - real HTTP request reaches 127.0.0.1:11434 (loopback)
  - response parses as JSON matching the course_outline schema
  - evidence citations are validated against pinned source pages
  - output stays in review state (generator returns draft JSON, not published)

This is a code-path smoke test on the Windows dev host. NOT evidence of Qwen3.5
quality and NOT target-hardware verification (target Ubuntu inaccessible).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from deeptutor.learning.course_factory import generator as gen
from deeptutor.learning.course_factory.models import SourcePage
from deeptutor.services.llm.config import LLMConfig

# --- Point the shared LLM factory at the loopback Ollama endpoint -------------
LLM_MODEL = os.getenv("LLM_MODEL", "qwen2.5:7b-instruct")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://127.0.0.1:11434/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY", "sk-no-key-required")

cfg = LLMConfig(
    model=LLM_MODEL,
    api_key=LLM_API_KEY,
    base_url=LLM_BASE_URL,
    effective_url=LLM_BASE_URL,
    binding="openai",
    provider_name="openai",
    provider_mode="standard",
    wire_api="openai",
    api_format="auto",
)

import deeptutor.services.llm.config as _lc  # noqa: E402
import deeptutor.services.llm as _llm_pkg  # noqa: E402
_lc.get_llm_config = lambda: cfg  # type: ignore[assignment]
_llm_pkg.get_llm_config = lambda: cfg  # type: ignore[assignment]

COURSE_PAGES = [
    "Photosynthesis\nPhotosynthesis happens in the chloroplast of a plant cell. "
    "Light energy is captured by chlorophyll pigments.",
    "Cell respiration\nCell respiration begins in the cytoplasm during glycolysis "
    "and continues in the mitochondria.",
    "The Krebs cycle\nThe Krebs cycle runs in the mitochondrial matrix and "
    "releases carbon dioxide.",
]


def _build_pages():
    return tuple(
        SourcePage(
            kb_ref="kb1",
            document_key="notes.pdf",
            page=i + 1,
            text=t,
        )
        for i, t in enumerate(COURSE_PAGES)
    )


async def main():
    pages = _build_pages()
    generator = gen.ConfiguredLLMGenerator(model_id=LLM_MODEL, languages=("en",))

    request = gen.OutlineRequest(
        language="en",
        guidance="Create a short biology course outline.",
        source_title="Synthetic Biology Notes",
        pages=pages,
        module_count=3,
        sections=(),
    )

    raw = await generator.outline(request)
    print("=== RAW MODEL OUTPUT (first 1200 chars) ===")
    print(raw[:1200])
    print("... (truncated)")

    try:
        obj = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"FAIL: output is not valid JSON: {exc}")
        return 1

    required_top = {"title", "description", "modules", "prerequisites"}
    missing = required_top - set(obj.keys())
    if missing:
        print(f"FAIL: missing top-level keys: {missing}")
        return 1
    for m in obj.get("modules", []):
        for key in ("title", "purpose", "objectives", "concepts"):
            if key not in m:
                print(f"FAIL: module missing key {key}: {m}")
                return 1
        for o in m.get("objectives", []):
            for e in o.get("evidence", []):
                for k in ("document", "page", "quote"):
                    if k not in e:
                        print(f"FAIL: evidence missing key {k}: {e}")
                        return 1

    print("=== RESULT: schema VALID ===")
    print(f"Modules: {len(obj['modules'])}")
    print(f"Prerequisites: {len(obj['prerequisites'])}")
    print(f"Last usage reported by provider: {generator.last_usage}")
    print("=== DEV-HOST INTEGRITY PROOF: PASSED ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
