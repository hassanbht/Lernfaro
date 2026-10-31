"""What may leave the server inside an error message, and what may not.

A document failure is usually a third-party library's sentence about *this
machine*. PyMuPDF answers, verbatim::

    Failed to open file 'C:\\Users\\ana\\AppData\\Local\\Temp\\dt-reading-8bt5719d\\broken.pdf' as type pdf.

The reading upload used to serialize that straight into its ``detail``, so a
learner who attached a damaged PDF was shown a temporary directory on the
server — a useless sentence for them and a small map of the deployment for
anyone else. Fixing the wording at each raise site is not enough: every
``OSError``, every extractor and every file-system helper writes its path into
its message, and the next one added would leak again.

So the surfaces that speak to a learner clean what they serialize. Paths are
replaced by ``[path]``, raw tracebacks are dropped, and the text is capped.
What stays is the part a learner can act on: the file they chose and what went
wrong with it. The original exception is still chained and still logged
server-side, which is where a file path belongs.

This module is deliberately in ``utils``: the reading API, the knowledge
router, the indexing journal and the chat attachment parser all need the same
policy, and none of them should have to import another surface's helpers.
"""

from __future__ import annotations

import re

__all__ = ["PATH_PLACEHOLDER", "public_error_message", "redact_paths"]

#: What a path is replaced with. Bracketed and file-name-shaped on purpose:
#: a learner reads "failed to open [path]" as "somewhere on the server", which
#: is exactly as much as they need to know.
PATH_PLACEHOLDER = "[path]"

#: A learner-facing message never needs to be longer than this. The cap keeps a
#: serialized exception tail out of a chat bubble.
MAX_PUBLIC_CHARS = 320

#: A file: URL names a location on this machine as directly as a path does.
#: Sentence punctuation ends it, so "failed (file:///x.pdf)" keeps its bracket.
_FILE_URL = re.compile(r"\bfile:(?:/{1,3})?[^\s'\"<>|,;()]*", re.IGNORECASE)

#: A Windows drive path (``C:\Temp\x.pdf``, ``C:/Temp/x.pdf``) or a UNC share
#: (``\\server\share\x.pdf``). The lookbehind keeps it from biting into a
#: word or a version string like ``v1.2/C:``.
_WINDOWS_PATH = re.compile(
    r"(?<![\w.])(?:[A-Za-z]:[\\/]|\\\\[^\s\\/]+[\\/])[^\s'\"<>|,;]*"
)

#: A POSIX absolute path with at least one directory level (``/tmp/a/x.pdf``).
#: Requiring a directory segment leaves prose alone ("read/write", "50/50")
#: while still catching every temp directory a server writes into.
_POSIX_PATH = re.compile(r"(?<![\w.:/])/(?:[\w.@+~-]+/)+[\w.@+~-]*")

#: Raw traceback prose: the frames are internal structure, not an explanation.
_TRACEBACK = re.compile(r"Traceback \(most recent call last\):.*", re.DOTALL)

_TRAILING_PUNCTUATION = ".,;:)]}"


def _trim(match: re.Match[str]) -> str:
    """Keep the punctuation that ended the path, redact only the path.

    ``'/tmp/x.pdf'`` quoted in a sentence must stay readable: replacing the
    trailing ``.`` or ``)`` inside the placeholder would swallow the sentence's
    own punctuation.
    """

    text = match.group(0)
    tail = ""
    while text and text[-1] in _TRAILING_PUNCTUATION:
        tail = text[-1] + tail
        text = text[:-1]
    return PATH_PLACEHOLDER + tail


def redact_paths(text: str) -> str:
    """Replace filesystem paths in *text* with :data:`PATH_PLACEHOLDER`."""

    cleaned = _FILE_URL.sub(PATH_PLACEHOLDER, text)
    cleaned = _WINDOWS_PATH.sub(_trim, cleaned)
    cleaned = _POSIX_PATH.sub(PATH_PLACEHOLDER, cleaned)
    return cleaned


def public_error_message(
    detail: object,
    *,
    fallback: str = "The reader could not complete that request.",
) -> str:
    """The text of *detail* that may be shown to a learner.

    Paths and tracebacks are removed, stray whitespace is collapsed, and an
    empty result becomes *fallback* rather than an HTTP 400 with no sentence.
    A message that survives is the whole point: the API keeps explaining
    "this EPUB is encrypted", it just stops explaining where the file is.
    """

    text = _TRACEBACK.sub("", str(detail or ""))
    text = redact_paths(text)
    text = re.sub(r"\s+", " ", text).strip()
    # A sentence that is nothing but redaction says less than the fallback.
    if not re.search(r"[^\W\d_]", text.replace(PATH_PLACEHOLDER, "")):
        return fallback
    if len(text) > MAX_PUBLIC_CHARS:
        text = text[: MAX_PUBLIC_CHARS - 1].rstrip() + "…"
    return text
