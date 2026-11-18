"""A loopback-only OpenAI-compatible provider for adapter conformance tests.

This is **test material**, not a product endpoint. It exists so the real
``configured-llm`` adapter — the OpenAI-compatible provider, the real SDK client,
the real HTTP boundary, the real response parser and the real domain validators —
can be exercised without a credential or an outbound connection.

Isolation rules:

* binds to ``127.0.0.1`` on an ephemeral port, in a daemon thread;
* requires the exact ``Authorization: Bearer`` value the test installed, and
  answers ``401`` otherwise;
* records **metadata only** (path, model, sizes, booleans, page-block counts),
  never prompt text, source text or the key;
* is never selected by production configuration: it is a test fixture, and the
  resolver under test still requires the operator's explicit env switch.

It answers with grounded payloads built from the pages in the request, so the
evidence checks have something real to verify: a quote it emits is a substring
of a page the adapter actually sent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import threading
import time
from typing import Any
from urllib.parse import urlsplit

MODEL = "mock-verified-model"
API_KEY = "mock-key-not-a-credential"

#: Synthetic leak canaries. Every one of these is placed in a simulated provider
#: error body; none may appear in content, exceptions, logs, responses or stored
#: artifacts. They are obviously fake and are never valid credentials.
LEAK_KEY = "sk-phase446-canary-000000000000"
LEAK_BEARER = "Bearer phase446-bearer-canary"
LEAK_EMAIL = "learner.canary@example.invalid"
LEAK_LEARNER = "learner-canary-9f3a"
LEAK_SOURCE = "CANARY-SOURCE-DOCUMENT-TEXT-DO-NOT-PERSIST"
LEAK_PROMPT = "CANARY-PROMPT-FRAGMENT-DO-NOT-PERSIST"

LEAK_CANARIES = (
    LEAK_KEY,
    LEAK_BEARER,
    LEAK_EMAIL,
    LEAK_LEARNER,
    LEAK_SOURCE,
    LEAK_PROMPT,
    API_KEY,
)
PROMPT_TOKENS = 111
COMPLETION_TOKENS = 22
TOTAL_TOKENS = 133

#: Sentences a payload can quote. Kept identical in shape to the deterministic
#: generators so the real validators accept the structure and only the values
#: differ.
_SOURCE_BLOCK = re.compile(r"<source([^>]*)>\n(.*?)\n</source>", re.S)
_ATTRIBUTE = re.compile(r'([a-zA-Z_]+)="([^"]*)"')
_SENTENCE = re.compile(r"(?<=[.!?])\s+")

#: Field names that would mean learner state crossed the boundary. Matched as
#: literals so a prompt that merely says "mastery" is not mistaken for state.
_IDENTITY_MARKERS = (
    "learner_id",
    "account_id",
    "user_id",
    "email",
    "path_id",
    "next_review_at",
    "mastery_levels",
    "repetition_states",
    "assessment_history",
)


@dataclass
class RequestRecord:
    """What the mock saw, without keeping anything it was sent."""

    path: str
    model: str
    authorization_ok: bool
    prompt_chars: int
    page_blocks: int
    has_response_format: bool
    max_tokens: int | None
    stream: bool
    saw_identity_marker: bool
    matched_identity_markers: tuple[str, ...] = ()


@dataclass
class _Page:
    page: int
    document: str
    text: str


@dataclass
class MockProvider:
    """One loopback server, one mutable behaviour, one recorded call list."""

    mode: str = "grounded"
    delay_seconds: float = 0.0
    requests: list[RequestRecord] = field(default_factory=list)
    _server: ThreadingHTTPServer | None = None

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> "MockProvider":
        provider = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):  # keep test output clean
                return

            def do_POST(self) -> None:  # noqa: N802 - http.server API
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = {}
                status, payload = provider._respond(self.path, self.headers, body)
                encoded = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def do_GET(self) -> None:  # noqa: N802
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self._server = server
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    @property
    def base_url(self) -> str:
        if self._server is None:
            raise RuntimeError("mock provider is not running")
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/v1"

    @property
    def base(self) -> str:
        if self._server is None:
            raise RuntimeError("mock provider is not running")
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    # -- behaviour ---------------------------------------------------------
    def _respond(self, path: str, headers: Any, body: dict[str, Any]) -> tuple[int, Any]:
        messages = body.get("messages") or []
        prompt = "\n".join(str(m.get("content") or "") for m in messages if isinstance(m, dict))
        pages = self._pages(prompt)
        self.requests.append(
            RequestRecord(
                path=urlsplit(path).path,
                model=str(body.get("model") or ""),
                authorization_ok=headers.get("Authorization") == f"Bearer {API_KEY}",
                prompt_chars=len(prompt),
                page_blocks=len(pages),
                has_response_format=bool(body.get("response_format")),
                max_tokens=body.get("max_tokens") or body.get("max_completion_tokens"),
                stream=bool(body.get("stream")),
                saw_identity_marker=bool(_matched_markers(prompt)),
                matched_identity_markers=_matched_markers(prompt),
            )
        )
        if self.delay_seconds:
            time.sleep(self.delay_seconds)
        if not headers.get("Authorization") == f"Bearer {API_KEY}":
            return 401, _error("unauthorized", "SECRET-PROVIDER-DETAIL-401")
        if self.mode.startswith("http_"):
            code = int(self.mode.split("_", 1)[1])
            return code, _leaky_error()
        if self.mode == "invalid_json":
            return 200, _completion("this is not json at all", usage=self._usage())
        purpose = _purpose(prompt)
        if not pages or purpose == "unknown":
            return 200, _completion("{}", usage=self._usage())
        payload = _payload(purpose, pages, prompt)
        if self.mode == "missing_fields":
            key = {"practice_draft": "questions", "course_outline": "modules", "course_lesson": "blocks"}[purpose]
            payload.pop(key, None)
        elif self.mode == "extra_fields":
            payload["unexpected_field"] = "not in the schema"
        elif self.mode == "bad_citation":
            _mutate_evidence(payload, page=pages[0].page, quote="a sentence that is not on any page")
        elif self.mode == "unsent_page":
            _mutate_evidence(payload, page=99, quote=_quote(pages[0]))
        return 200, _completion(json.dumps(payload, ensure_ascii=False), usage=self._usage())

    def _usage(self) -> dict[str, int] | None:
        if self.mode == "no_usage":
            return None
        return {
            "prompt_tokens": PROMPT_TOKENS,
            "completion_tokens": COMPLETION_TOKENS,
            "total_tokens": TOTAL_TOKENS,
        }

    @staticmethod
    def _pages(prompt: str) -> list[_Page]:
        found: list[_Page] = []
        for match in _SOURCE_BLOCK.finditer(prompt):
            attributes = dict(_ATTRIBUTE.findall(match.group(1) or ""))
            text = match.group(2)
            try:
                page = int(attributes.get("page") or 0)
            except ValueError:
                continue
            if page >= 1:
                found.append(
                    _Page(page=page, document=attributes.get("document", "notes.pdf"), text=text)
                )
        return found


def _matched_markers(prompt: str) -> tuple[str, ...]:
    """Names only: a matched field name is metadata, its value never is."""

    return tuple(marker for marker in _IDENTITY_MARKERS if marker in prompt)


def _error(kind: str, detail: str) -> dict[str, Any]:
    return {"error": {"type": kind, "message": detail}}


def _leaky_error() -> dict[str, Any]:
    """A provider error body packed with every canary the tests look for.

    Real providers echo request fragments, keys and identifiers in error
    payloads; this is that behaviour, made detectable.
    """

    return {
        "error": {
            "type": "provider_error",
            "message": (
                f"invalid api key {LEAK_KEY}; authorization {LEAK_BEARER}; "
                f"request failed for {LEAK_EMAIL} ({LEAK_LEARNER})"
            ),
            "source_echo": LEAK_SOURCE,
            "prompt_echo": LEAK_PROMPT,
            "headers": {"Authorization": f"Bearer {API_KEY}"},
        }
    }


def _completion(content: str, *, usage: dict[str, int] | None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": "chatcmpl-mock",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": MODEL,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
    }
    if usage is not None:
        payload["usage"] = usage
    return payload


def _purpose(prompt: str) -> str:
    if '"questions"' in prompt or "Number of questions" in prompt:
        return "practice_draft"
    if '"blocks"' in prompt:
        return "course_lesson"
    if '"modules"' in prompt:
        return "course_outline"
    return "unknown"


def _sentences(text: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", text).strip()
    return [part.strip() for part in _SENTENCE.split(cleaned) if len(part.strip()) >= 40]


def _quote(page: _Page) -> str:
    sentences = _sentences(page.text)
    if sentences:
        return sentences[0]
    # A page without a usable sentence: quote its whole text so the citation
    # check still sees a verbatim substring.
    return re.sub(r"\s+", " ", page.text).strip()[:400]


def _heading(page: _Page) -> str:
    for line in page.text.splitlines():
        line = line.strip()
        if 3 <= len(line) <= 90:
            return line
    return f"Page {page.page}"


def _language(prompt: str) -> str:
    match = re.search(r"Language:\s*([A-Za-z-]+)", prompt)
    return match.group(1) if match else "en"


def _payload(purpose: str, pages: list[_Page], prompt: str) -> dict[str, Any]:
    if purpose == "practice_draft":
        return _practice(pages, prompt)
    if purpose == "course_lesson":
        return _lesson(pages, prompt)
    return _outline(pages, prompt)


def _practice(pages: list[_Page], prompt: str) -> dict[str, Any]:
    language = _language(prompt)
    count = 3
    match = re.search(r"Number of questions:\s*(\d+)", prompt)
    if match:
        count = max(1, min(int(match.group(1)), 5))
    questions = []
    for page in pages[:count]:
        quote = _quote(page)
        if not quote:
            continue
        questions.append(
            {
                "prompt": f"[{language}] Which statement does page {page.page} of the source make?",
                "options": [
                    {"text": quote, "correct": True},
                    {"text": "The source makes no statement about this page.", "correct": False},
                    {"text": "The opposite of the quoted statement is given.", "correct": False},
                ],
                "explanation": f"Page {page.page} states this directly; the other options are not on it.",
                "hints": [
                    f"Re-read page {page.page} of the source.",
                    "Look for the sentence that page itself states.",
                ],
                "difficulty": "easy",
                "language": language,
                "evidence": [{"page": page.page, "quote": quote}],
            }
        )
    return {"questions": questions}


def _outline(pages: list[_Page], _prompt: str) -> dict[str, Any]:
    modules = []
    for page in pages[:3]:
        quote = _quote(page)
        heading = _heading(page)
        citation = {"document": page.document, "page": page.page, "quote": quote}
        modules.append(
            {
                "page": page.page,
                "document": page.document,
                "title": heading,
                "purpose": f"Introduce {heading} from page {page.page}.",
                "objectives": [
                    {
                        "text": f"Explain what page {page.page} states about {heading}.",
                        "evidence": [citation],
                    }
                ],
                "concepts": [{"name": heading[:120], "evidence": [citation]}],
            }
        )
    if not modules:
        return {"title": "Course", "description": "", "modules": [], "prerequisites": []}
    return {
        "title": "Mock grounded course",
        "description": "Outline proposed from the retrieved evidence pages.",
        "modules": modules,
        "prerequisites": [],
    }


def _lesson(pages: list[_Page], prompt: str) -> dict[str, Any]:
    module = "Lesson"
    match = re.search(r"Module:\s*(.+)", prompt)
    if match:
        module = match.group(1).strip()
    blocks = []
    for page in pages[:8]:
        quote = _quote(page)
        if not quote:
            continue
        blocks.append(
            {
                "heading": _heading(page),
                "body": re.sub(r"\s+", " ", page.text).strip()[:800],
                "evidence": [
                    {"document": page.document, "page": page.page, "quote": quote}
                ],
            }
        )
    return {
        "title": module,
        "blocks": blocks,
        "key_concepts": [block["heading"] for block in blocks][:8],
        "summary": f"Draft lesson for {module}.",
        "review_prompts": [f"Can you restate {module} in your own words?"],
    }


def _mutate_evidence(payload: dict[str, Any], *, page: int, quote: str) -> None:
    """Point every citation in a grounded payload at a bad page/quote."""

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if "evidence" in value and isinstance(value["evidence"], list):
                for entry in value["evidence"]:
                    if isinstance(entry, dict):
                        entry["page"] = page
                        entry["quote"] = quote
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(payload)
