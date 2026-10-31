"""Text-only parser adapter implementing the ``Parser`` protocol."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from deeptutor.runtime.isolated_worker import IsolatedWorkerError, run_in_isolated_process_sync
from deeptutor.utils.document_extractor import SUPPORTED_DOC_EXTENSIONS
from deeptutor.utils.document_validator import DocumentValidator

from ...base import ReadinessReport
from ...signature import ParserSignature
from ...types import TERMINAL_EXTRACTION_REASONS, ParserError

# Worker failures that mean "parsed, nothing to extract" or "not this engine's
# format" rather than a failed extraction; they stay ordinary parser failures.
_NON_TERMINAL_REMOTE_TYPES = frozenset({"EmptyDocumentError", "UnsupportedDocumentError"})


def _failure_reason(source_path: Path, exc: BaseException) -> str:
    """Stable reason for a failed native extraction; ``""`` for anything else.

    Only PDFs are classified.  The reason comes from the worker's structured
    attributes and exception class, never from the message text.  A PDF failure
    without a recognised reason (a crash, an unexpected exception) is
    ``"internal"``: it must not be mistaken for a scanned document.
    """
    if Path(source_path).suffix.lower() != ".pdf":
        return ""
    if isinstance(exc, TimeoutError):  # IsolatedWorkerTimeout: extraction never finished
        return "timeout"
    if not isinstance(exc, IsolatedWorkerError):
        return ""
    if exc.remote_type in _NON_TERMINAL_REMOTE_TYPES:
        return ""
    if exc.remote_type == "DocumentTooLargeError":
        return "too_large"
    reason = str(exc.remote_attrs.get("reason") or "")
    return reason if reason in TERMINAL_EXTRACTION_REASONS else "internal"


class TextOnlyParser:
    """Built-in PDF/Office/EPUB/text-file extraction with no external engine."""

    name = "text_only"
    needs_local_models = False

    @classmethod
    def is_available(cls) -> bool:
        return True

    def resolve_config(self) -> dict[str, Any]:
        return {}

    def supported_formats(self) -> frozenset[str]:
        return SUPPORTED_DOC_EXTENSIONS

    def signature(self, _config: dict[str, Any]) -> ParserSignature:
        return ParserSignature.build("text_only", "builtin-v1", {})

    def is_ready(self, _config: dict[str, Any]) -> ReadinessReport:
        return ReadinessReport(ready=True)

    def parse(
        self,
        source_path: Path,
        workdir: Path,
        *,
        config: dict[str, Any],
        on_output: Optional[Callable[[str], None]] = None,
    ) -> None:
        del config
        if on_output:
            on_output(f"Extracting plain text from {Path(source_path).name}...")

        stem = Path(source_path).stem
        output_path = workdir / f"{stem}.md"
        try:
            run_in_isolated_process_sync(
                "deeptutor.runtime.worker_tasks:extract_document_to_markdown",
                str(source_path),
                str(output_path),
                kwargs={
                    "max_bytes": DocumentValidator.MAX_FILE_SIZE,
                    "max_chars": None,
                },
            )
        except (IsolatedWorkerError, OSError) as exc:
            raise ParserError(
                f"text-only extraction failed for {Path(source_path).name}: {exc}",
                reason=_failure_reason(Path(source_path), exc),
            ) from exc


__all__ = ["TextOnlyParser"]
