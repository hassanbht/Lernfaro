# PDF Backend Pilot

## Scope

This document records the first migration seam for PDF processing in the
private commercial product.  It is intentionally limited to text extraction
from PDF bytes and does not claim pypdfium2 parity or remove PyMuPDF.

## Adapter contract

The pilot abstraction lives in `deeptutor/utils/pdf_text.py`.

Protocol: `PdfTextBackend`

- `name: str`
- `extract_text(data: bytes, *, filename: str = "") -> PdfTextResult`

Data types:

- `PdfTextPage(page_number: int, text: str)` — one physical page, using the
  existing 1-based page convention.
- `PdfTextResult(pages: tuple[PdfTextPage, ...])` — immutable extraction
  result with `page_count`.

Behavior:

- Input is PDF bytes only.
- Encrypted documents that cannot be opened with an empty password raise
  `CorruptDocumentError`.
- Other read failures raise `PdfTextExtractionError` or another `Exception`.
- The backend owns document resource cleanup.
- No raw PyMuPDF document, page, pixmap, or backend-specific object is
  exposed to callers.

Default implementation: `PyMuPDFTextBackend`, which preserves the historical
PyMuPDF text-extraction behavior.

Factory: `get_pdf_text_backend()` returns the default backend.  It is not a
product setting or user-facing engine selector.

## Pilot call site

Only `deeptutor/utils/document_extractor.py::_extract_pdf` uses the new
backend.  It preserves:

- `--- Page N ---` page markers;
- image-marker enrichment through the existing `extract_pdf_images` path;
- summary notes;
- fallback to pypdf;
- encrypted-document failure behavior;
- public `extract_text_from_bytes` return contracts.

The other PyMuPDF call sites are intentionally unchanged in this phase.

## Capabilities intentionally not moved yet

- Rendering (`page_render.py`, `source_visuals.py`, `primitives.py`)
- Embedded image extraction (`document_images.py`)
- Page catalogs and physical-page evidence (`source_pages.py`)
- Metadata and outline extraction (`extract.py`, `source_pages.py`)
- Annotation writing/export (`reading/export.py`)
- MinerU tiny-scan normalization (`normalization.py`)
- Research PDF extraction (`primitives.py`)
- Learning evidence page text enrichment (`lesson_evidence.py`)
- Optional PyMuPDF4LLM parser engine

These capabilities require separate adapters and regression tests before
migration.

## Future capability plan

1. Define separate capability-oriented protocols for rendering, image
   extraction, metadata/outline, and annotation writing.
2. Implement pypdfium2 adapters for validated read/render capabilities.
3. Keep PyMuPDF as a development migration reference only.
4. Add golden tests for text, rendering, crops, page numbering, coordinates,
   and evidence references.
5. Update dependency and license documentation only after owner approval.

## Available text adapters

Two adapters now implement `PdfTextBackend`:

1. `PyMuPDFTextBackend` (`name = "pymupdf"`)
   - Historical/default implementation.
   - Uses `fitz.open(stream=data, filetype="pdf")`.
   - Preserves encrypted-document handling with an empty password.
   - Remains available as a migration reference.

2. `Pypdfium2TextBackend` (`name = "pypdfium2"`)
   - Uses `pypdfium2.PdfDocument(data)`.
   - Uses `page.get_textpage()` and `text_page.get_text_range()`.
   - Returns the same `PdfTextResult` / `PdfTextPage` types.
   - Releases text-page, page, and document resources in `finally` blocks.
   - Treats password-related `PdfiumError` failures as `CorruptDocumentError`.
   - Treats other read/extraction failures as `PdfTextExtractionError`.

## Behaviors tested for Pypdfium2

Verified by the focused tests in
`tests/utils/test_pdf_text_backends.py` (pypdfium2 5.14.0):

- Protocol compliance with `PdfTextBackend`.
- Single-page text extraction.
- Multi-page extraction, page count, page order, and 1-based numbering.
- Empty/whitespace-only pages.
- Malformed PDF bytes raise `PdfTextExtractionError`.
- Encrypted PDFs without a supplied password raise `CorruptDocumentError`.
- Resource cleanup when page extraction fails.
- Normalized text parity with `PyMuPDFTextBackend` on a synthetic two-page PDF.

## Compatibility differences and limitations

- Pypdfium2 has no direct equivalent to PyMuPDF's `get_text(sort=True)` in
  the verified API. Text ordering is therefore compared after normalization,
  not byte-for-byte.
- Pypdfium2 does not expose PyMuPDF-style `is_encrypted` / `authenticate("")`
  in the verified API. Encrypted documents are detected from password-related
  errors when opening without a password.
- Pypdfium2's high-level annotation, rendering, metadata, outline, and image
  APIs are outside this phase and were not evaluated here.
- `pypdfium2` is currently available in the development environment but is
  not declared as a direct dependency in `pyproject.toml` or requirements
  files.

## Production default

`get_pdf_text_backend()` still returns `PyMuPDFTextBackend`.  The default has
not changed because this phase only validates text extraction.  A separate
migration review is required before switching the default, including test
coverage, performance, and licensing review.

## Licensing note

Retaining `PyMuPDFTextBackend` in the repository does not establish
permission to deploy PyMuPDF in a proprietary commercial service.  PyMuPDF
remains dual-licensed under AGPL-3.0 or an Artifex commercial license.  The
purpose of retaining it is to preserve a future option if an appropriate
commercial license is obtained.

## Phase 1.8 validation update

### Test coverage added

`tests/utils/test_pdf_text_backends.py` now also covers:

- Rotated pages, verifying page count, page order, and extracted text.
- A 25-page document, verifying page count and first/last page markers.
- Whitespace-only pages.
- Mixed ASCII text, numbers, punctuation, and formula-like strings.
- Truncated PDF bytes.
- Existing single-page, multi-page, empty-page, malformed-byte, and
  encrypted-document cases remain present.

### Fixtures and characteristics actually validated

Verified with synthetic PDFs generated by the locally installed PyMuPDF:

- Two-page and 25-page digital text-layer PDFs.
- Rotated first page.
- Empty/whitespace-only page.
- Formula-like ASCII content (`E = m c^2`,
  `sum_{i=1}^{n} i = n(n+1)/2`, numeric values).
- Malformed and truncated PDF bytes.
- Encrypted PDF without a supplied password.

Not validated:

- Persian/Arabic text. The available PyMuPDF font insertion path produced
  presentation-form or reversed-codepoint output rather than a reliable
  normalized Persian fixture. This remains explicitly unresolved.
- Correct-password encrypted documents through `PdfTextBackend`, because the
  current public text-extraction API has no password parameter.
- Real-world PDFs with complex layout, embedded fonts, tables, or scanned
  pages.

### Pypdfium2/PyMuPDF text-extraction differences

Verified:

- On the synthetic two-page fixture, normalized page text matched between
  Pypdfium2 and PyMuPDF.
- On the rotated fixture, both backends returned the same two page texts in
  the same order.
- Whitespace differs: Pypdfium2 returned a single space for a
  whitespace-only page, while PyMuPDF returned trailing whitespace plus a
  newline. The normalized comparison treats both as empty.

Still unverified:

- Equivalent behavior to PyMuPDF's `get_text(sort=True)`. No sorted-text
  comparison was performed.
- Reading order for multi-column or complex layouts.
- Persian/Arabic normalization and right-to-left ordering.
- Math or symbol fidelity beyond the simple ASCII formula strings above.

### Performance and memory results

Method:

- Synthetic PDFs generated locally with PyMuPDF.
- 5 warm-up runs and 30 timed repetitions per backend.
- Median, minimum, and maximum elapsed time recorded.
- Python `tracemalloc` peak recorded as a Python-allocation indicator.

Environment:

- Python 3.14
- pypdfium2 5.14.0 (PDFium core 156.0.8076.0)
- PyMuPDF 2.0 (MuPDF 1.28.5)

Observed (median elapsed time):

| Case | Pages | Input size | Pypdfium2 | PyMuPDF |
|---|---:|---:|---:|---:|
| Short text | 2 | 1,131 bytes | 1.055 ms | 1.210 ms |
| Larger text | 100 | 33,957 bytes | 8.978 ms | 11.842 ms |

Python `tracemalloc` peaks:

| Case | Pypdfium2 | PyMuPDF |
|---|---:|---:|
| Short text | 3,844 bytes | 5,764 bytes |
| Larger text | 14,070 bytes | 20,283 bytes |

Limitation: `tracemalloc` does not reliably capture native PDFium or MuPDF
allocations. These measurements are Python-level indicators only and are not
a complete memory comparison. No performance threshold was added to the
regression tests.

### Dependency-readiness findings

Verified against the repository:

- Production code imports `pypdfium2` directly only in
  `deeptutor/utils/pdf_text.py`.
- `pypdfium2` is **not** declared in `pyproject.toml`,
  `packaging/deeptutor-cli/pyproject.toml`, `requirements/cli.txt`,
  `requirements/dev.txt`, or the inspected Docker files.
- The package is currently available transitively or through the local
  environment, not as a direct project dependency.
- No version constraint for `pypdfium2` exists in the repository.
- Installed validation version: `pypdfium2` 5.14.0, PDFium core
  156.0.8076.0.

Recommendation for a separate dependency phase:

- Declare `pypdfium2` as a direct dependency before making it the default.
- Start from the tested version as the floor. A conservative initial
  constraint for review is `pypdfium2>=5.14.0,<5.15.0`, pending broader
  platform and CI validation. This is a proposed review constraint, not an
  assertion of compatibility with every 5.14.x release.
- Keep `PyMuPDF` available while the migration reference is needed.

### Remaining blockers before a production-default switch

1. pytest and required plugins are unavailable in this environment, so the
   focused regression suite was not executed by pytest.
2. Persian/Arabic text extraction is not yet validated.
3. Sorted-text/read-order equivalence is not verified.
4. Performance and memory comparisons are limited to Python-level
   measurements on synthetic ASCII PDFs.
5. `pypdfium2` is not yet declared as a direct dependency.
6. Rendering, image extraction, metadata, outlines, coordinates, and
   annotations remain outside the current backend.
7. A separate migration review is required before changing
   `get_pdf_text_backend()`.

### Updated next validation steps

1. Run the focused backend tests in a fully provisioned environment.
2. Add reliable Persian/Arabic fixtures or document why they cannot be
   generated with available tooling.
3. Compare reading order on multi-column or complex layouts.
4. Add direct dependency declaration and platform checks in a separate phase.
5. Extend capability-oriented adapters for rendering, image extraction,
   metadata, outlines, and annotations.
6. Reassess the production default only after those results.

## Phase 1.9 dependency declaration

### Selected constraint

- `pypdfium2>=5.14.0,<5.15.0`
- Basis: the only version actually tested in this repository is `pypdfium2==5.14.0`,
  reporting PDFium core `156.0.8076.0`.
- This is a conservative initial constraint, not a claim that every 5.14.x release
  has been validated.

### Manifests changed

- `pyproject.toml`
  - Added `pypdfium2>=5.14.0,<5.15.0` to the full-app `dependencies` list.
  - Added the same constraint to the `[project.optional-dependencies].cli` list.
- `packaging/deeptutor-cli/pyproject.toml`
  - Added the same constraint to the CLI package runtime dependencies.
- `requirements/cli.txt`
  - Added `pypdfium2>=5.14.0,<5.15.0`.

### Manifests intentionally left unchanged

- `requirements/server.txt` and `requirements/partners.txt`: they include `cli.txt`,
  so the dependency is inherited rather than duplicated.
- `requirements/dev.txt`: it includes `server.txt`, which includes `cli.txt`.
- `requirements.txt`: it includes `partners.txt`, which includes `server.txt` and
  therefore `cli.txt`.
- Dockerfiles and Compose files: they install through the requirements files and
  package metadata rather than independently enumerating this runtime dependency.
- `pyproject.toml` `[project.optional-dependencies].server`, `partners`, and other
  extras: they delegate to `cli` or `server`, which now carries the dependency.

### Installation paths audited

- Main package `deeptutor`: owns `deeptutor/utils/pdf_text.py`; dependency now
  declared in `pyproject.toml`.
- CLI package `deeptutor-cli`: ships the same `deeptutor` code; dependency now
  declared in `packaging/deeptutor-cli/pyproject.toml`.
- Source installs using `.[cli]`, `.[server]`, `.[partners]`, and `.[dev]`:
  inherit the CLI dependency through their existing delegation.
- Docker/CI installs using `requirements.txt`: inherit through
  `partners.txt -> server.txt -> cli.txt`.
- Docker runner image: does not install `pypdfium2`; it does not import
  `deeptutor.utils.pdf_text`.

### Verification performed

Verified:
- `pyproject.toml` parses as valid TOML.
- `packaging/deeptutor-cli/pyproject.toml` parses as valid TOML.
- Both files contain `pypdfium2>=5.14.0,<5.15.0`.
- `requirements/cli.txt` contains `pypdfium2>=5.14.0,<5.15.0`.
- `Pypdfium2TextBackend` and `PyMuPDFTextBackend` import successfully in the
  current environment.
- `get_pdf_text_backend()` still returns `PyMuPDFTextBackend`.
- Installed local version used for these checks: `pypdfium2` 5.14.0
  (PDFium core 156.0.8076.0).

Blocked:
- pytest is not installed in the current environment, so the focused regression
  suite was not executed by pytest.
- Exact command for a provisioned environment:
  `PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_document_extractor.py`

### Production status

- Production default remains `PyMuPDFTextBackend`.
- Both `PyMuPDFTextBackend` and `Pypdfium2TextBackend` remain available.
- No backend implementation, default, selector, rendering, image-extraction,
  metadata, outline, coordinate, or annotation code was changed.
- PyMuPDF remains in the repository and its existing dependency declaration is
  preserved for possible future licensed use. This change does not make
  PyMuPDF commercially deployable or resolve licensing obligations.

### Remaining blockers

1. pytest and required plugins remain unavailable in this environment.
2. Persian/Arabic text extraction remains unvalidated.
3. Sorted-text/read-order equivalence remains unverified.
4. Complex-layout reading order remains unverified.
5. Performance and memory comparisons remain limited to Python-level
   measurements on synthetic ASCII PDFs.
6. A separate migration review is still required before changing
   `get_pdf_text_backend()`.

## Phase 2.0 isolated regression validation

### Test environment

- Location: `C:/Users/h.behtooei/AppData/Local/Temp/opencode/deeptutor-phase2-venv`
- Type: temporary virtual environment using `--system-site-packages`; pytest and
  pytest-asyncio were installed into the venv. No global Python installation
  was modified.
- Python: 3.14.3
- pypdfium2: 5.14.0 (PYPDFIUM_INFO), PDFium core 156.0.8076.0 (PDFIUM_INFO)
- PyMuPDF: 2.0 (MuPDF 1.28.5)
- pytest: 9.1.1
- pytest-asyncio: 1.4.0

### Regression tests executed

Command:

`PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_document_extractor.py`

Result: 64 passed, exit status 0.

### Tests added in Phase 2.0

- `test_complex_two_column_reading_order`
  - Uses a deterministic two-column PDF with six distinguishable text blocks.
  - Verifies page count, page numbering, presence of all headings/content, and
    that content-stream order places the left column before the right column
    for both backends.

### Persian, mixed-direction, and mathematical text

Verified:
- Existing ASCII formula-like test remains present and passing:
  `E = m c^2`, `sum_{i=1}^{n} i = n(n+1)/2`, and numeric values.

Blocked:
- No reliable Persian/Arabic fixture could be generated with locally available
  tools and fonts. PyMuPDF font insertion and ReportLab both produced
  non-normalized, reversed, or presentation-form output rather than a trustworthy
  Persian text-layer fixture.
- No repository-owned Persian PDF was found outside `develop/`.
- Mixed Persian/English and RTL text therefore remain unvalidated.

Untested:
- Persian word-level extraction.
- Mixed Persian/English sentence extraction.
- RTL reading order with Latin identifiers, dates, and mathematical expressions.

### Complex reading order

Verified on a deterministic two-column fixture:
- Both backends returned one page with the expected page number.
- Both backends preserved content-stream order: left column before right column.
- Both backends included all six known text blocks.

Partially verified / observed separately:
- PyMuPDF's default `get_text()` follows content-stream order.
- PyMuPDF's `get_text(sort=True)` separately produced coordinate-based
  two-column reading order in a manual check, interleaving headings and
  paragraphs across columns rather than preserving content-stream order.
- pypdfium2 has no sort option in the tested API; it follows content-stream
  order.

Implication: normalized text equality does not imply equivalent reading order.
The production backend currently uses PyMuPDF's default unsorted extraction, so
its behavior matches pypdfium2 on the tested content-stream fixture but differs
from PyMuPDF's optional sorted extraction.

### Performance observations

Method:
- Synthetic PDFs generated locally with PyMuPDF.
- 5 warm-up runs and 30 timed repetitions per backend.
- Median elapsed time recorded.

Observed:
- 2-page PDF, 1,131 bytes: Pypdfium2 1.055 ms; PyMuPDF 1.210 ms.
- 100-page PDF, 33,957 bytes: Pypdfium2 8.978 ms; PyMuPDF 11.842 ms.

Limitation:
- Python `tracemalloc` peaks were recorded but do not reliably capture native
  PDFium or MuPDF allocations. Complete native memory comparison remains
  unverified.
- Timing results are exploratory and not proof of general performance superiority.

### Remaining blockers before a production-default migration

1. Persian/Arabic text extraction remains unvalidated.
2. Mixed-direction text remains unvalidated.
3. Complex reading-order behavior is only partially verified; only one
   deterministic two-column content-stream fixture was tested.
4. PyMuPDF `get_text(sort=True)` behavior is not reproduced by either backend
   and remains a separate capability question.
5. Real-world PDFs with complex layouts, embedded fonts, tables, or scanned
   pages remain untested.
6. A separate migration review is still required before changing
   `get_pdf_text_backend()`.

## Phase 2.1 reliable Persian/RTL fixture validation

### Fixture provenance

- Fixture file: `tests/fixtures/pdf_text/persian_mixed.pdf`
- Generator: Microsoft Print to PDF via a local PowerShell/.NET `System.Drawing.Printing.PrintDocument`
  script using the installed Tahoma font. No font files were copied into the
  repository, and no network downloads were used.
- The PDF contains four text lines:
  1. `سلام دنیا. این یک آزمون متن فارسی است.`
  2. `شناسه: ABC-123، تاریخ: 2026-10-22، مقدار: 42.`
  3. `فرمول: E = m c^2 و مجموع i=1 تا n.`
  4. `پاراگراف دوم برای بررسی ترتیب بلوک‌ها.`
- The fixture is a binary test asset and does not require a system font at test
  execution time.

### Independent validation of the fixture text layer

Verified with three independent methods:
- `pypdf.PdfReader.extract_text()` recovered the intended Persian words and the
  mixed English/number tokens, but with Persian presentation forms for the first
  word (`س` + `U+FEFC` + `م`) rather than the base sequence `سلام`.
- `PyMuPDF.get_text()` agreed with `pypdf` on the presentation-form output.
- `pypdfium2` recovered base Persian characters for the first word and the other
  Persian words, while reordering the mixed Latin/number segment.

Conclusion: the fixture has a trustworthy text layer, but the Unicode sequence
recovered depends on the extraction engine. The fixture demonstrates both
character recovery and mixed-direction extraction differences.

### Results for Pypdfium2

Verified:
- Base Persian words were extracted: `سلام` (as recovered by pypdfium2),
  `دنیا`, `این`, `یک`, `آزمون`, `متن`, `فارسی`, `است`, `شناسه`,
  `تاریخ`, `مقدار`, `فرمول`, `مجموع`, `پاراگراف`, and `دوم`.
- Mixed tokens were present: `ABC`, `123`, `2026`, `10`, `22`, and `42`.
- Formula tokens were present: `E = m c^2` and `i=1`.
- The second paragraph occurred after the formula line in extracted text.
- Page count and 1-based page numbering were correct.

Partially verified:
- One source Persian yeh (`U+06CC`) was recovered by pypdfium2 as Arabic yeh
  (`U+064A`) for `دنیا` because the generated PDF text layer stores that code
  point. This is a fixture/font mapping limitation, not an assertion failure in
  the final test, which uses the actual recovered code point.

### Results for PyMuPDF

Verified:
- Mixed tokens were present: `ABC`, `123`, `42`, and `E = m c^2`.
- Page count and 1-based page numbering were correct.

Blocked/partially verified:
- PyMuPDF extracted the first Persian word as `س` + `U+FEFC` + `م`
  (presentation forms), not the base sequence `سلام`.
- PyMuPDF split the mixed date and number sequence across separate lines.
- PyMuPDF's result is therefore useful as a comparison baseline but does not
  demonstrate base Persian character recovery.

### Mixed-direction reading order

Observed:
- pypdfium2 recovered base Persian characters but reordered the embedded
  Latin/number segment relative to the independent `pypdf`/PyMuPDF output.
- PyMuPDF and `pypdf` preserved the source order of the mixed segment but used
  presentation forms for the first Persian word.
- No sorting heuristic was added. The difference is documented rather than
  hidden.

### Test results

Command:

`PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_document_extractor.py`

Result: 66 passed, exit status 0.

### Remaining blockers

1. The fixture demonstrates pypdfium2 base-character recovery, but only for one
   generated PDF and one font.
2. Mixed-direction order differs between engines and remains a separate
   capability question.
3. Presentation-form output from PyMuPDF is not equivalent to base Persian
   character recovery.
4. Real-world PDFs with embedded fonts, complex layouts, tables, or scanned
   pages remain untested.
5. A separate migration review is still required before changing
   `get_pdf_text_backend()`.

## Licensing and runtime separation

The pilot abstraction must not be presented as a commercial-runtime license
decision.  PyMuPDF remains a dependency in this phase.  Commercial runtime
licensing, Artifex terms, and AGPL compliance are separate owner decisions.
Development-time compatibility testing does not change the product's
licensing position.
## Phase 2.2 — Persian fixture portability and font/layout coverage

### Ignored fixture resolution

- The original `tests/fixtures/pdf_text/persian_mixed.pdf` was ignored by the
  general `*.pdf` rule in `.gitignore`.
- A narrow exception `!tests/fixtures/pdf_text/persian_mixed.pdf` was added to
  `.gitignore` (alongside the existing lightrag bridge exceptions), preserving
  the general `*.pdf` ignore rule.
- Verification: `git check-ignore tests/fixtures/pdf_text/persian_mixed.pdf`
  now exits with status 1 (not ignored). `git status --short
  --untracked-files=all` reports the fixture as an untracked file
  (`?? tests/fixtures/pdf_text/persian_mixed.pdf`).
- The fixture has not been staged or committed.

### Fixture provenance and font embedding

- Producer: `Microsoft: Print To PDF` (metadata `producer`).
- Author metadata: `Hassan Behtooei - Kplus Software`.
- Creation date: `D:20261022113505+02'00'`.
- PDF format: 1.7, 1 page.
- Embedded font: a single subset CIDFont (`CIDFont+F1`, Type0, Identity-H
  encoding, TrueType-based). The font name table was not independently
  decoded, but the rendering characteristics and the available system fonts
  indicate Tahoma (the font used when printing from the source application).
- Redistribution suitability: NOT established. Tahoma is a Microsoft font
  distributed with Windows; its end-user license does not grant unrestricted
  redistribution in a commercial repository. The presence of an embedded subset
  does not by itself clear redistribution. This is reported as an unresolved
  blocker rather than an approval.
- The test suite does not require Tahoma or Microsoft Print to PDF at runtime;
  it only reads the already-embedded text layer from the committed fixture.

### Fixture usage robustness

- `tests/utils/test_pdf_text_backends.py` now derives the fixture path from
  `Path(__file__).resolve().parents[1] / "fixtures" / "pdf_text"` via
  `_FIXTURE_DIR`, `_fixture_path`, and `_read_fixture`. The path does not
  depend on the caller's current working directory (verified by running the
  suite from `C:\`).
- `_read_fixture` raises an explicit failure (via `pytest.fail`) when the
  fixture is missing or is not a valid PDF (`%PDF` prefix check), rather than
  silently skipping coverage.
- No font files were copied into the repository and no runtime font
  dependency was added.

### Additional font/layout fixtures

- No second binary Persian fixture was created in this phase.
- Reason: the only locally available font with Persian/Arabic coverage is
  Tahoma (via Microsoft Print to PDF); no LibreOffice, pandoc, or other PDF
  generation tool is installed, and `fontTools` is not available to validate
  alternative fonts. Producing another fixture would either reuse Tahoma
  (no new font evidence) or rely on an unvalidated font.
- The existing two-column reading-order test (`test_complex_two_column_reading_order`)
  remains and exercises layout ordering using PyMuPDF-generated PDFs at test time.

### Persian extraction assertions (per fixture)

For `persian_mixed.pdf` (Pypdfium2):
- Page count 1 and 1-based numbering `[1]`.
- Base Persian words present: `سلام`, `دنيا`, `این`, `یک`, `آزمون`, `متن`,
  `فارسی`, `است`, `شناسه`, `تاریخ`, `مقدار`, `فرمول`, `مجموع`,
  `پاراگراف`, `دوم`.
- Mixed tokens present: `ABC`, `123`, `2026`/`10`/`22`, `42`.
- Formula tokens present: `E = m c^2`, `i=1`.
- Block order: `پاراگراف` occurs after `فرمول`.
- One source yeh (`U+06CC`) is recovered as Arabic yeh (`U+064A`) for
  `دنيا` because the generated text layer stores that code point (fixture/font
  mapping limitation, not an engine bug).

For `persian_mixed.pdf` (PyMuPDF):
- Page count 1.
- Mixed tokens present: `ABC`, `123`, `42`, `E = m c^2`.
- First Persian word recovered as `س` + `U+FEFC` + `م` (presentation forms),
  not the base sequence `سلام`; `سلام` is asserted absent.
- Date/number sequence is split across separate lines.

### Observed engine differences

- Pypdfium2 recovers base Persian characters for this fixture; PyMuPDF returns
  presentation forms for the first word.
- Mixed-direction order differs: Pypdfium2 reorders the embedded Latin/number
  segment relative to PyMuPDF/pypdf output; PyMuPDF preserves source order but
  uses presentation forms.
- No sorting heuristic or protocol change was introduced; differences are
  documented, not normalized away.

### Test results

Command (from repository root):

`PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_document_extractor.py`

Result: 66 passed, exit status 0, 0 skipped, 0 failures.

Same command run from `C:\` with absolute test paths: 66 passed, exit status 0.

### Remaining limitations

1. Persian coverage is still limited to one generated PDF and one (likely
   Tahoma) font; licensing suitability of the embedded font is unresolved.
2. No second Persian-capable font or generation path is available locally.
3. Mixed-direction ordering remains an open capability question; no heuristic
   was added.
4. Real-world Persian PDFs, tables, and complex layouts remain untested.
5. PyMuPDF presentation-form behavior is fixture-specific and not asserted as
   a universal guarantee across dependency-permitted versions.

## Phase 2.3 — Audit of Persian PDF fixture embedding rights

### Provenance

- File: `tests/fixtures/pdf_text/persian_mixed.pdf`
- PDF version: 1.7, 1 page.
- Producer metadata: `Microsoft: Print To PDF`.
- Author metadata: `Hassan Behtooei - Kplus Software`.
- Creation/modification date: `D:20261022113505+02'00'`.
- Title: `document`. No encryption.

### Embedded-font properties (verified by direct inspection)

- Font object: Type0 / CIDFont (`/BaseFont /CIDFont+F1`), descendant CIDFont,
  `/CIDToGIDMap /Identity`, encoding `Identity-H`.
### Official Microsoft sources consulted

1. Font redistribution FAQ — https://learn.microsoft.com/en-us/typography/fonts/font-faq
   (last updated 2024-11-19)
   - "Although the redistribution of fonts supplied with Windows is generally
     not allowed, 'document font embedding' is a special case which is allowed
     in some circumstances."
   - "If an application follows the rules and restrictions defined in the
     OpenType or TrueType specification, you can use it to embed Windows
     supplied fonts in any document file it creates."
   - "In general, there are no special restrictions around the distribution of
     documents that contain embedded Windows' fonts (unless you are using an
     application that is specifically licensed for home, student, or
     non-commercial use)."
   - "The applications you use to create the documents may limit commercial
     use."
   - "Apart from the document embedding rights described previously, you may
     not redistribute the Windows fonts."
   - Embedding levels: restricted (no embedding), print and preview (read-only),
     editable, installable (full embedding).

2. Embedded Fonts (Win32) —
   https://learn.microsoft.com/en-us/windows/win32/gdi/embedded-fonts
   (last updated 2021-01-07)
   - "An application cannot be distributed along with documents that contain
     embedded fonts, nor can an application itself contain an embedded font."
   - "It may be a violation ... to embed any fonts where embedding is not
     permitted or to fail to observe the following guidelines on embedding fonts."
   - fsType interpretation: bit 1 set => embedding not permitted; bit 2 set =>
     read-only embedding.

3. Tahoma font family —
   https://learn.microsoft.com/en-us/typography/font-list/tahoma
   (last updated 2025-07-25)
   - Tahoma is "Exclusively included with Microsoft products and services where
     applicable"; download listed as "N/A".
   - Licensing pointer: "Font redistribution FAQ for Windows"; extended rights
     via Monotype for many Microsoft-supplied fonts.
   - Copyright 2018 Microsoft Corporation. All rights reserved.

### Classification

Evidence supports retaining this particular PDF as a repository test fixture,
with documented residual uncertainty:

- The embedded Tahoma font's fsType is `0x0008`, the **Editable embedding**
  level (corrected in Phase 4.2; the original text said "installable"), and the
  No-subsetting bit is clear. Whether the stream is a subset was not established
  (it carries 4,495 glyphs and 23 tables). Embedding flags alone do not establish
  legal permission.
- Microsoft's FAQ states document embedding is allowed when the producing
  application follows the OpenType/TrueType embedding rules, and that there are
  no special restrictions on distributing documents containing embedded
  Windows fonts (absent a home/student/non-commercial application license).
- Microsoft Print to PDF is a standard Windows system component, not a
  home/student/non-commercial-only application.
- This classification applies to distributing this document fixture only. It
  does not authorize redistributing Tahoma.ttf, bundling Tahoma as an
  application font, or embedding Tahoma in arbitrary product-generated
  documents.

Residual uncertainty:
- Whether Microsoft Print to PDF's embedding behavior is independently
  verifiable as fully compliant with the OpenType embedding rules. This audit
  relies on it being a first-party Windows tool.
- The Win32 embedded-fonts document states that "an application cannot be
  distributed along with documents that contain embedded fonts." Whether a
  source repository's test fixtures fall under that clause is an open
  interpretation question.
- The FAQ notes that creating applications may impose their own commercial-use
  limits.

### Unresolved owner/legal question

Whether the repository's distribution model (source repository containing test
fixtures with embedded Windows fonts) is covered by Microsoft's "no special
restrictions on distributing documents" statement, or whether the Win32
"application cannot be distributed along with documents containing embedded
fonts" clause applies. This is a narrow legal-interpretation question for the
owner/legal reviewer; no code or fixture change is made pending that decision.

### Git ignore diagnostics

- `git check-ignore tests/fixtures/pdf_text/persian_mixed.pdf` exits 1 (not
  ignored).
- An unrelated PDF remains ignored by the general `*.pdf` rule.
- `git status --short --untracked-files=all` reports
  `?? tests/fixtures/pdf_text/persian_mixed.pdf`.

### Test results (Phase 2.3)

Command:
`PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_document_extractor.py`

Result: 66 passed, exit status 0, 0 skipped, 0 failures.

### Distinction preserved

Permission to retain this document fixture is not equivalent to permission to
redistribute or bundle the Tahoma font file. The latter remains prohibited by
Microsoft's general redistribution terms. No standalone font file was
extracted or redistributed during this audit.

### Replacement fixture necessity

Not currently necessary based on available evidence. If the owner/legal
reviewer concludes otherwise, the smallest safe follow-up would be to remove
the .gitignore exception and document the fixture as locally required but not
redistributable; no replacement fixture would be created in this phase.

- Embedded stream: xref 8, `/FontFile2`, FlateDecode, Length1 335748 bytes;
  first bytes `\x00\x01\x00\x00` (TrueType sfnt). The stream retains the full
  TrueType table directory (23 tables).
- Name table (platform 3): family/full/postscript name = `Tahoma`.
- OS/2 table version: 3.
- OS/2 `fsType`: `0x0008` (decimal 8). **Correction (Phase 4.2):** in the
  OpenType OS/2 specification 0x0002 is Restricted License, 0x0004 Preview &
  Print and 0x0008 **Editable** embedding; 0x0000 is Installable. The value is
  therefore the Editable level, not "installable", and bit 3 is not reserved.
  Bit 8 (No subsetting, 0x0100) is clear; whether the stream is a subset was not
  established (4,495 glyphs, full table directory). See
  `COMMERCIAL_LICENSE_AND_DATA_PROCESSING_AUDIT.md`.
- A ToUnicode CMap is present (xref 10), supporting Unicode text recovery.
- No standalone font file was extracted or redistributed during this audit.


## Phase 2.4 - PDF text geometry and reading-order feasibility

Feasibility and evidence gathering only. No production behavior, dependency
declaration, adapter, or protocol was changed. `get_pdf_text_backend()` still
returns `PyMuPDFTextBackend`; both adapters remain available.

Labels used below: **Verified** = asserted by a committed test or reproduced
directly with the installed libraries; **Observed** = seen in throw-away probe
scripts (not committed) on the fixtures named; **Inference** = reasoning from
the evidence, not demonstrated; **Untested** / **Blocked** as stated.

### Environment and inspected APIs

- Python 3.14.3 in the Phase 2.0 venv (`deeptutor-phase2-venv`); the venv
  resolves `pypdfium2` and `fitz` from `C:\Python314\Lib\site-packages`.
- pypdfium2 5.14.0 (bundled PDFium 156.0.8076.0). PyMuPDF 2.0 (imported as
  `fitz`, which emits a FutureWarning recommending `import pymupdf`).
- pypdfium2 `PdfTextPage`: `count_chars`, `get_text_range(index, count)`,
  `get_text_bounded(left, bottom, right, top)`, `get_charbox(index, loose)`,
  `count_rects` / `get_rect` (one rectangle per text line; `count_rects()` must
  be called first), `get_index(x, y, x_tol, y_tol)`, `get_textobj(index)`,
  `search`. `PdfPage`: `get_size` (rotated), `get_bbox` / `get_mediabox`
  (unrotated), `get_rotation`, `get_objects(filter=[FPDF_PAGEOBJ_TEXT],
  textpage=...)`; `PdfTextObj.extract()` / `get_bounds()`.
- Raw PDFium used for per-character facts: `FPDFText_GetUnicode`,
  `FPDFText_GetTextIndexFromCharIndex`, `FPDFText_IsGenerated`,
  `FPDFText_HasUnicodeMapError`, `FPDFText_IsHyphen`, `FPDFText_GetCharOrigin`,
  `FPDFText_GetFontSize`.
- PyMuPDF: `page.get_text("words" | "blocks" | "rawdict")` with and without
  `sort=True`; `page.rect`, `page.rotation`.
- Raw engine objects are not exposed through `PdfTextBackend`; the new tests
  keep all PDFium handles inside the test module.

### What the experiment measures

Per character: PDFium char index, Unicode value, text index, generated flag,
tight box (left, bottom, right, top), baseline origin, font size, and the text
object (content-stream position) it belongs to. Per fixture: the string from
`get_text_range`, PyMuPDF default and `sort=True` output, and the text-object
sequence in content-stream order. Fixtures: `persian_mixed.pdf` (unchanged);
a deterministic Latin two-column page (natural and deliberately shuffled
content-stream order); the same with a full-width title; a heading/paragraph
page (18 pt vs 10 pt); rotated copies (90/180/270). The Latin pages are
labelled as Latin layout tests only; they say nothing about Persian or RTL.

### Character index versus Unicode string (pypdfium2)

- **Verified** (ASCII two-column fixture and the Persian fixture): char index
  equals text index for every character, `count_chars()` equals
  `len(get_text_range())` (160 for the Persian fixture), and
  `chr(FPDFText_GetUnicode(i)) == text[i]`.
- **Verified**: PDFium inserts generated characters. Line ends carry
  generated `\r\n` and some inter-word spaces are generated; they have boxes.
  Space boxes have (near) zero height.
- **Observed**: a ligature code point (U+FB01) in an Arial-embedded test PDF is
  reported as two chars (`f`, `i`) that share one identical box, so char count
  can exceed glyph count and two indices can map to one rectangle.
- **Observed (risk to the existing adapter, not changed)**: an end-of-line
  hyphen is reported as U+0002 by `FPDFText_GetUnicode`, flagged
  `FPDFText_IsHyphen`, and `get_text_range` returns U+FFFE in its place
  (`inter` U+FFFE `national`), whereas `get_text_bounded` returns U+0002.
  PyMuPDF keeps `inter-` plus a newline. `Pypdfium2TextBackend` uses
  `get_text_range`, so hyphenated line breaks would surface U+FFFE.
- **Untested / Blocked**: non-BMP characters (UCS-2 limit documented by
  pypdfium2). PyMuPDF `insert_text` truncated U+1D465 to U+1D54 in the test
  PDF's own text layer, so a valid non-BMP fixture could not be produced with
  the available tools. Unmapped characters (`HasUnicodeMapError`) did not
  occur in any fixture.
- **Inference**: index equality cannot be assumed in general (hyphen markers,
  excluded characters, ligatures). A layout layer should map via
  `FPDFText_GetTextIndexFromCharIndex` rather than assume the indices match.

### Coordinates, units, rotation

- **Verified**: PDFium char boxes are PDF user-space points (1/72 in) with a
  bottom-left origin and y increasing upward. A fitz baseline at y=96 from the
  top yields box bottom 746.0 on an 842 pt page. Boxes are finite, ordered
  (left <= right, bottom <= top) and inside `get_bbox()` for both the ASCII and
  Persian fixtures.
- **Verified** (90/180/270): `/Rotate` does not change char boxes or
  `get_bbox()`; `get_size()` returns the rotated display size. PyMuPDF word
  boxes are also unrotated but top-left based (y downward); `page.rect` is
  rotated. Any display-space geometry therefore needs an explicit transform.
- **Observed**: using a char box or page handle after it was closed raises a
  ctypes `ArgumentError` (not `PdfiumError`); an out-of-range index raises
  `PdfiumError("Failed to get charbox.")`; closing the document closes its
  pages and text pages (their `raw` becomes `None`); closing twice is harmless.
  The handle-closure and out-of-range cases are covered by tests.
- **Untested**: non-zero MediaBox origin, CropBox differing from MediaBox,
  `/UserUnit`, glyph runs on rotated text matrices (`FPDFText_GetCharAngle`).
- **Verified**: `get_text_bounded` cleanly separates the two Latin columns at
  a known x. Its output order inside each column still follows content-stream
  order on the shuffled page.

### Content-stream order versus geometry

- **Verified**: `page.get_objects(filter=[FPDF_PAGEOBJ_TEXT])` plus
  `PdfTextObj.extract()` exposes content-stream order, independent of the order
  `get_text_range` produces.
- **Verified**: on the shuffled Latin page the stream order is
  RIGHT HEADING, Right line two, LEFT HEADING, Left line two, Right line one,
  Left line one. Both engines' default output follows (roughly) this order;
  PDFium also joins `Left line one.` and `Right line one.` into one line
  because they share a baseline.
- **Verified (Persian fixture)**: content-stream order equals the authored
  logical order (after the fold described in the next section). PDFium
  `get_text_range` is a permutation of the same characters, not the logical
  sequence. For this fixture, text-object order is therefore the best logical
  source and geometry only supplies line and column structure.
- **Inference only**: other producers (Word export, LibreOffice, InDesign,
  scanners with OCR layers) may emit visual order; this fixture was produced by
  Microsoft Print to PDF, which emits logical order. This was not tested.

### Persian fixture (`persian_mixed.pdf`, used as-is)

Logical Unicode sequence, visual position, content-stream order, and PDFium
text order are four different things for this file:

- **Verified**: the four lines group cleanly by baseline (zero spread inside
  each line) and run top to bottom.
- **Verified**: Persian characters advance right to left (left edge
  non-increasing across the word for "Persian"), Latin runs advance left to
  right (`ABC` strictly increasing), so RTL and LTR runs are distinguishable
  from character boxes.
- **Observed**: the page is laid out with an LTR paragraph direction around RTL
  runs: the sentence-final period is drawn at the far right of lines 1, 2 and
  4, and line 2 reads visually, left to right, as
  `shenase : ABC-123 , 42 : meghdar , 22-10-2026 : tarikh .` (Persian words
  transliterated). Rendered and checked by eye at 3x and 6x.
- **Verified**: the hyphenated date is drawn as separate groups, so
  left-to-right geometry reads `22-10-2026` while the stream text is
  `2026-10-22`. Geometry alone cannot recover the logical date here.
- **Observed**: character boxes exist for base Persian letters, Latin
  identifiers, Western digits, punctuation, and formula symbols (`E = m c^2`,
  `i=1`); all but 32 of the 160 characters (generated characters and some
  spaces) map back to a text object through `get_textobj`.
- **Observed**: PyMuPDF raw characters concatenate to the logical text with the
  presentation form U+FEFC for the lam-alef ligature (consistent with Phase
  2.1); PDFium object text keeps the base letters lam + alef.
- Comparison fold used by the probes and by the stream-order test, and nothing
  else: whitespace and ZWNJ removed, U+064A folded to U+06CC (the fixture text
  layer stores U+064A for two words and drops the ZWNJ in line 4). U+FEFC is
  folded to lam + alef only for PyMuPDF output in the probes.
- Not generalized to other Persian PDFs, fonts, or producers. The licensing
  classification of the fixture is unchanged.

### Strategy comparison (probe output; match per expected line, after fold)

Persian fixture, four lines (Y = equals the logical line after fold):

| Strategy | L1 | L2 | L3 | L4 | Main mismatch cause |
| --- | --- | --- | --- | --- | --- |
| PDFium `get_text_range` order | n | n | n | n | final period placed first; mixed-run reordering; date groups reversed |
| PyMuPDF default | Y | n | n | n | lines 2 to 4 split into fragments by line/block segmentation (12 lines in total) |
| PyMuPDF `sort=True` | n | n | n | n | words ordered by x ascending (LTR) |
| Content-stream text objects, grouped by baseline | Y | Y | Y | Y | none (this generator emits logical order) |
| Coordinates, x ascending | n | n | n | n | RTL letters and words reversed |
| Coordinates, x descending | n | n | n | n | Latin and digit runs reversed (`ABC` becomes `CBA`) |
| Throw-away RTL-aware runs, paragraph = RTL | n | n | n | n | run order reversed relative to the layout |
| Throw-away RTL-aware runs, paragraph = LTR | n | n | Y | Y | trailing period (L1); hyphenated date group and neutral punctuation (L2) |

Cause classes: L1 differs only by the sentence-final period (similarity
0.968 for the PDFium text order); L2 is dominated by date-group reversal and
neutral punctuation placement. None of the mismatches were Unicode extraction
errors beyond the documented U+064A / ZWNJ fixture quirks. The "RTL-aware"
rows are a deliberately naive experiment (script classes, neutrals joined to
equal neighbours, otherwise to the paragraph direction); they are not a
proposed algorithm.

Latin layouts (expected: column-major, left column then right column):

| Fixture | PDFium text | PyMuPDF default | PyMuPDF `sort=True` | Stream order | Simple y,x sort | Column split (shared global gap) |
| --- | --- | --- | --- | --- | --- | --- |
| Two columns, natural stream | Y | Y | n (columns joined in rows) | Y | n (interleaves) | Y |
| Two columns, shuffled stream | n | n | n | n | n | Y |
| Natural + full-width title | Y | Y | title line only | Y | title line only | n (no shared gap) |
| Shuffled + full-width title | n | n | title line only | n | title line only | n |

The column-split probe is a throw-away heuristic (a vertical gap of at least
12 pt common to every baseline line). It failed on the spanning-title page
because the title covers the gap. **Inference**: recursive or banded
partitioning could handle this case; it was not built or tested.

Heading versus paragraph (Latin): **Verified** that `FPDFText_GetFontSize`
(18 vs 10) and the larger heading-to-body gap distinguish the heading from its
paragraph. Reported font weight was 0 for both lines in this test, so weight
is not a usable signal here.

### Tests added

New file `tests/utils/test_pdf_text_geometry.py`, 26 tests, test-only; it is
not imported by production code. Coverage: char index versus Unicode (ASCII and
Persian), generated characters, finite in-bbox boxes (ASCII and Persian),
bottom-left origin, regions of known text, rotation invariance (90/180/270),
bounded column extraction, stream order via text objects (shuffled), naive
coordinate order interleaving columns, column gap and its loss under a spanning
title, heading font size and gap, Persian stream order equals logical order,
Persian PDFium text is a permutation of the stream characters, Persian line
grouping, RTL versus LTR run direction, visual versus logical date order,
PyMuPDF word-box origin and `sort=True` column merging, and handle cleanup
after a geometry error and after document close. No test asserts a general
reading-order result. Some assertions pin installed-library behavior
(PyMuPDF `sort=True` merging, PDFium zero-height space boxes) and may need
revisiting after a library upgrade.

### Test command and results

Required command:

`PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_document_extractor.py`

Result: 66 passed, 0 skipped, 0 failed, exit status 0 (run with the venv's
`pytest.exe`; warnings were reported but not itemised).

Including the new file: 92 passed, 0 skipped, 0 failed, exit status 0. The
new file alone: 26 passed.

### Limitations

- Evidence comes from one Persian PDF (one generator, one font) and a handful
  of synthetic Latin pages. Complex layouts (tables, footnotes, floats,
  multi-level columns, rotated text, vertical text), scanned or OCR layers,
  Arabic/Persian PDFs from other producers, and real formula typesetting were
  not tested.
- Character geometry is reliable enough to find lines and columns in the
  tested cases, but it cannot establish logical Unicode order for mixed
  bidirectional lines; for this fixture the content stream can.
- The hyphenation marker (U+FFFE) behavior of `get_text_range` is a separate
  text-extraction finding and is not addressed here.

### Is a separate layout-aware reading-order layer justified?

**Inference, not proof:** yes, as a separate optional capability in a later
phase. Both engines' default output depends on content-stream order (shuffled
pages mis-order columns; `sort=True` merges columns into rows; PDFium
mixed-direction text differs from the logical stream). Geometry can supply
line and column structure, and content-stream order can supply within-line
logical order for this producer. It should be designed against a broader
licensed or generated corpus (several RTL producers, real multi-column
documents) before any production-default or behavior change. No universal
reading-order solution has been found or claimed.

## Phase 2.5 - Pypdfium2 Unicode fidelity and character-index contract audit

Diagnosis and regression coverage only. No production code was changed:
`deeptutor/utils/pdf_text.py` is byte-identical to its Phase 2.4 state, the
production default is still `PyMuPDFTextBackend`, both adapters remain
available, and no dependency declaration was touched.

Labels: **Verified** = asserted by a committed test; **Observed** = seen in
throw-away probes (not committed) or characterized without a dedicated test;
**Inference** = reasoning, not demonstrated; **Untested** / **Blocked** as
stated. All findings are for the installed versions below and for synthetic
PDFs; none is a claim about arbitrary real-world PDFs.

### Environment

- Python 3.14.3; pytest 9.1.1 (Phase 2.0 venv `deeptutor-phase2-venv`).
- pypdfium2 5.14.0, PDFium core 156.0.8076.0, PyMuPDF 2.0 (`fitz` import).

### Fixtures: hand-built PDFs with an explicit ToUnicode map

Phase 2.4 could not create non-BMP or U+FFFE fixtures because PyMuPDF
`insert_text` rewrites the text layer (U+1D465 became U+1D54). The new test
module builds minimal PDFs directly (one non-embedded Helvetica Type1 font,
WinAnsi encoding, a `/ToUnicode` CMap): every printable ASCII code maps to
itself and a chosen carrier character can map to any Unicode string. This
makes the intended code points exact by construction. Limits: only a
non-embedded simple font, only the ToUnicode path, no CID/Identity-H fonts, no
embedded glyph programs. The mapping is the only thing varied; results may
differ for other producers and font encodings (untested). The existing Persian
fixture and the Phase 2.4 fitz fixtures were reused where relevant.

### Installed API behavior

- `PdfTextPage.get_text_range(index, count)` (**Verified from source and
  tests**): `index`/`count` are PDFium character-list positions, converted with
  `FPDFText_GetTextIndexFromCharIndex` (excluded chars are skipped); the buffer
  is UTF-16 and decoded with `errors="ignore"`.
- `get_text_bounded(left, bottom, right, top)` calls `FPDFText_GetBoundedText`
  with the page bbox by default and decodes the same way.
- `count_chars()` returns the PDFium character-list length; `get_charbox(i)`
  returns `(left, bottom, right, top)` in PDF points and raises `PdfiumError`
  for an out-of-range index.
- The raw bindings `FPDFText_GetTextIndexFromCharIndex`,
  `FPDFText_GetCharIndexFromTextIndex`, `FPDFText_GetUnicode`,
  `FPDFText_IsGenerated`, `FPDFText_IsHyphen`, `FPDFText_HasUnicodeMapError`
  are exposed in `pypdfium2.raw` (used only inside the tests).
- The documented "limited to UCS-2" warning did not materialize for decoding
  in 5.14.0: both text APIs returned correct astral characters (see below).
  **Inference**: the practical consequence is on the character list and
  slicing, not on whole-page strings.

### Which quantities are interchangeable?

| Pair | Result |
| --- | --- |
| PDFium char index vs returned-text index | Identical on every tested fixture except when a character is excluded from the text (see U+FFFE below); then `FPDFText_GetTextIndexFromCharIndex` returns -1 for it and shifts every later index by one |
| PDFium char index vs UTF-16 position in the returned string | Identical in all tested cases (**Verified**) |
| UTF-16 position vs Python code-point index | Differ whenever an astral character is present: 3 astral characters give 7 code points but 10 UTF-16 units / PDFium chars |
| Any of the above vs grapheme or glyph | Not equal: `e` + U+0301 is 2 PDFium chars and 2 code points for 1 grapheme; one `fi` glyph is 2 PDFium chars sharing one box |

Slicing `get_text_range(index, count)` inside an astral pair silently drops the
half (`get_text_range(1,1)` on a pair returns an empty string) because of
`errors="ignore"`; a slice covering the whole pair returns the character
(**Verified**). A layout layer must therefore slice on pair boundaries or use
the text-index translation functions.

### Generated spaces and line breaks

- Persian fixture (**Verified**): 160 PDFium chars equal the 160-character
  string; 12 chars are generated (3 CR LF pairs and 6 spaces; the other 20
  spaces are real glyphs). Generated chars have zero-size boxes at the line end
  or word gap, and each maps to the same text index.
- Generated line breaks are `\r\n`, never `\n`, in both text APIs.
- A generated CRLF is absent when PDFium turns a line-end hyphen into its
  marker (below).

### U+FFFE and hyphen behavior

Hand-built Helvetica pages, `get_text_range` vs `get_text_bounded` vs PyMuPDF:

| Case | `get_text_range` | `get_text_bounded` | PyMuPDF |
| --- | --- | --- | --- |
| `well-known` | `well-known` | same | same |
| `inter-` / next line `national` | `inter` U+FFFE `national` | `inter` U+0002 `national` | `inter-` newline `national` |
| same, next line `National`, `123`, 100 pt gap, x offset, line above | marker in every case | U+0002 | hyphen kept |
| soft hyphen U+00AD mid-word | U+00AD kept | same | same |
| U+00AD at line end | marker (U+FFFE) | U+0002 | U+00AD kept |
| U+2010, U+2011, U+2212 at line end | kept, CRLF kept | same | kept |
| `-` as last line of page; hyphen followed by a same-line object; `x -` / `5` (space before hyphen); `-` at end of page 1 with the word on page 2 | `-` kept | same | kept |
| glyph code mapped to explicit U+FFFE mid-line | char excluded: `ab` | `a` U+FFFE `b` | `a` U+FFFE `b` |
| glyph code mapped to U+0002 | excluded: `ab` | `a` U+0002 `b` | falls back to the glyph character |
| glyph code mapped to U+0000 | `a` U+FFFE `b` | `ab` | falls back to the glyph character |
| glyph code mapped to U+FFFF | falls back to the glyph character | same | `a` U+FFFF `b` |

**Interpretation (evidence-supported):**

- **Verified**: a U+FFFE in `get_text_range` output corresponds, in the hyphen
  cases, to `FPDFText_IsHyphen(i) == 1` and `FPDFText_GetUnicode(i) == 0x02`:
  PDFium's intentional hyphen/soft-hyphen marker, not a missing mapping and not
  generator-specific (reproduced with the hand-built font; Phase 2.4 saw it
  with an embedded Arial fixture). Consistent with the upstream behavior cited
  in the task; the cited upstream tests were not re-read in this phase.
- **Verified**: it is not exclusive. A glyph mapped to U+0000 also yields
  U+FFFE in the range output with `IsHyphen == 0`, so U+FFFE alone is
  ambiguous; `FPDFText_IsHyphen` on the char index disambiguates.
- **Verified**: a genuine U+FFFE in the PDF's text layer does not appear in
  `get_text_range` output at all (the char is excluded), so output U+FFFE is
  never a faithful copy of a source U+FFFE; `get_text_bounded` does keep it.
- **Verified**: the ordinary hyphen is replaced in the string by the marker and
  the CR LF is suppressed, so the original `-` and the line break are lost
  from the text; the glyph box is retained.
- **Observed rule (not a documented guarantee)**: the marker is produced for
  U+002D or U+00AD that ends a line when another line follows on the same page,
  where the hyphen is not preceded by a space, regardless of the continuation
  text or geometry. Not produced for U+2010/U+2011/U+2212, for a same-line
  continuation, on the last line, or across a page boundary. The exact PDFium
  rule is **unresolved**.
- `get_text_bounded` returns the raw U+0002, which is ambiguous with a
  glyph explicitly mapped to U+0002; the hyphen flag is the only reliable
  discriminator.
- No stripping, replacement, or word-joining was applied anywhere.

### Ligatures and shared bounding boxes

Observed and tested (carrier mapped to the listed Unicode value):

| ToUnicode value | PDFium chars returned | Boxes | PyMuPDF |
| --- | --- | --- | --- |
| U+FB01 | `f`, `i` (2) | identical | U+FB01 kept |
| U+FB00 | `ff` (2) | identical | U+FB00 kept |
| U+FB03 | `ffi` (3) | identical | U+FB03 kept |
| U+FB06 | `st` (2) | identical | U+FB06 kept |
| two code points `fi` | `fi` (2) | identical | `fi` |
| U+FEFC | lam + alef (2) | identical | U+FEFC kept |
| U+FB50 | U+0671 (1) | n/a | U+FB50 kept |
| two separate glyphs `f`,`i` | `fi` (2) | distinct | `fi` |
| combining U+0301 after `e` | 2 chars | distinct (own box) | kept |

- **Verified**: PDFium normalizes the tested Latin ligature and Arabic
  presentation-form code points to base letters; one glyph can produce several
  chars with exactly one shared box, so a char cannot be mapped to one glyph,
  and a box does not identify one Python character.
- **Inference**: the same normalization explains the Phase 2.1 observation that
  PDFium returned base lam + alef where PyMuPDF returned U+FEFC.
- **Untested**: embedded-font ligatures with a one-to-many ToUnicode map from
  other producers, other presentation-form ranges, and ligature substitution by
  the font rather than the ToUnicode map (Phase 2.4's Arial observation is
  consistent but not re-verified).

### Non-BMP and mixed Persian/English text

- **Verified** (three astral characters, U+1D465, U+1F600, U+10000, via
  ToUnicode): `get_text_range` and `get_text_bounded` return the exact string;
  PDFium exposes each astral character as two chars (surrogate halves) sharing
  one box; PyMuPDF also returns the correct string. The backend returns the
  correct non-BMP text for these cases.
- **Untested**: CID/Identity-H fonts, embedded astral glyphs, emoji fonts, a
  lone surrogate mapping (the builder cannot encode one).
- Persian fixture (**Verified**): base Persian characters, English identifiers,
  digits, punctuation, and formula tokens are unchanged from earlier phases;
  `get_text_range` equals `get_text_bounded` on it and the backend returns
  that string, with `\r\n` line breaks.

### `get_text_range` versus `get_text_bounded`

- **Verified equal** for in-page text on the Persian fixture, two-column pages
  (natural and shuffled), multi-line ASCII, empty pages, `/Rotate` 180 and 270,
  and an offset MediaBox; both use `\r\n`.
- **Verified different**: line-end hyphen (U+FFFE vs U+0002), glyphs mapped to
  U+FFFE/U+0002/U+0000 (see table), and **clipping**: `get_text_range`
  includes text outside the page box or CropBox, whereas `get_text_bounded` and
  PyMuPDF exclude it. A page with `in page` and off-page `off page` returned
  both words from the backend (**Verified**). Clipping policy is therefore a
  behavior difference from the PyMuPDF baseline; hidden or off-page text
  becomes part of extracted text with the current adapter.
- **Verified (characterization)**: with `/Rotate 90`, PDFium returns lines in
  reversed order (bottom line first) in both APIs, independent of
  content-stream order, while PyMuPDF keeps the top-to-bottom order (`/Rotate`
  180 and 270 matched upright). The cause inside PDFium is not established.
- `get_text_bounded` is therefore **not** a drop-in replacement: it leaves the
  raw U+0002 marker, drops NUL-mapped chars, and changes clipping, while it
  does not change line-break characters or ordering in the tested cases.
- Malformed, truncated, and encrypted documents are covered by the existing
  backend tests (unchanged and passing); empty pages return an empty string in
  both APIs.

### Resource cleanup

**Verified** with real objects: when text extraction fails on page 2 of a
3-page document, the backend raises `PdfTextExtractionError` mentioning page 2
and every document, page, and text-page handle created is closed (`raw` is
`None`). The earlier fake-module cleanup test is untouched.

### Code change

None. The criteria for a minimal correction were not met: the hyphen marker,
off-page text inclusion, and presentation-form normalization are real
differences from the PyMuPDF baseline, but the public contract
(`PdfTextBackend.extract_text` returns one text entry per page) does not define
the expected result for them, and every candidate fix (restore `-`, drop the
marker, join words, clip with `get_text_bounded`, translate normalized
characters) would be a policy choice affecting meaning or multiple behaviors.

### Decisions required from the owner

1. How to represent PDFium's hyphen marker: keep U+FFFE (status quo), restore
   `-` plus a line break, or drop it and join, using `FPDFText_IsHyphen` rather
   than string matching.
2. Whether `Pypdfium2TextBackend` should exclude text outside the page box and
   CropBox as PyMuPDF does.
3. Whether PDFium's normalization of ligatures and Arabic presentation forms is
   acceptable for downstream search and display.

### Tests

New file `tests/utils/test_pdf_text_fidelity.py` (44 tests): index and Unicode
alignment (ASCII, non-BMP, excluded and NUL-mapped characters, combining mark,
astral-pair slicing), Persian generated characters and range/bounded agreement,
hyphen and U+FFFE cases (including soft hyphen, other dashes, boundary cases,
and the backend's current output), ligatures and shared boxes, range versus
bounded (rotation, MediaBox, clipping), non-BMP through the backend, and
cleanup on a real failure. Several tests characterize known limitations (for
example the backend returning U+FFFE); they pin current behavior, not desired
behavior, and will need an explicit decision when the owner chooses a policy.

Command:

`PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_pdf_text_geometry.py tests/utils/test_document_extractor.py`

Result: 92 passed, 0 skipped, 0 failed, exit status 0. With
`tests/utils/test_pdf_text_fidelity.py` added: 136 passed, 0 skipped, 0 failed,
exit status 0. Warnings: PytestWarning messages about failing to remove stale
`%TEMP%\pytest-of-<user>` directories on Windows (environmental); the count
varied between 8 and 13 per run. No test depends on them.

### Remaining text-fidelity risks before a production-default migration

- Hyphenated line breaks lose the hyphen and the line break and leak U+FFFE
  into extracted text; the exact trigger rule is unresolved.
- Off-page and CropBox-excluded text is included in `get_text_range` output.
- Ligature and presentation-form normalization differs from PyMuPDF.
- `/Rotate 90` ordering differs from PyMuPDF; its cause is unknown.
- Results come from non-embedded-font and ToUnicode-only synthetic PDFs plus
  one Persian fixture; embedded fonts, CID fonts, real producers, tables,
  scanned/OCR layers, and vertical or rotated text runs remain untested.
- Index equality (char index = UTF-16 position) held in every tested case but
  is not guaranteed in general; use the text-index translation functions.
- No claim is made that extraction is Unicode-correct or production-ready.

## Phase 2.6 - Safely restoring pypdfium2 line-end hyphens

One narrow production change to `Pypdfium2TextBackend`, plus regression tests.
The production default is still `PyMuPDFTextBackend`, both adapters remain
available, `PyMuPDFTextBackend` and the `PdfTextBackend` protocol and result
types are unchanged, and no dependency declaration was touched. PDFium itself
is not changed: the adapter post-processes what PDFium returns.

Labels follow Phase 2.5: **Verified** = asserted by a committed test;
**Observed** = seen in throw-away probes; **Policy** = an owner decision, not
PDFium behavior. Everything applies to pypdfium2 5.14.0 / PDFium 156.0.8076.0
and to hand-built PDFs (non-embedded Helvetica, ToUnicode map).

### Owner decisions applied

1. When PDFium reliably identifies a line-end hyphen, keep the hyphen and
   restore the line break as `-\n` (**Policy**).
2. Never join the words on either side of the hyphen.
3. Never replace or delete U+FFFE based only on the returned string.
4. If the marker cannot be mapped safely, change nothing.
5. Keep PDFium's expansion of tested ligatures and presentation forms; add no
   blanket Unicode normalization.
6. CropBox / off-page filtering is a later phase and is not implemented here.

### Reproduced behavior before the change

Each row shows `get_text_range()` (what the adapter used to return verbatim)
and the low-level metadata, for a two-line page unless noted (**Observed**;
the cases are also pinned by tests, see below).

| Case | `get_text_range()` | `get_text_bounded()` | Metadata |
| --- | --- | --- | --- |
| Line-end ASCII `-` (`inter-` / `national`) | `inter￾national` | `inter\x02national` | char 5: `IsHyphen`=1, unicode U+0002, text index 5, range unit at 5 = U+FFFE; no generated CRLF |
| Line-end soft hyphen U+00AD | `inter￾national` | `inter\x02national` | identical to ASCII `-` (PDFium reports U+0002 for both; PyMuPDF keeps U+00AD) |
| Mid-word `well-known` | `well-known` | `well-known` | no flags |
| Line-end U+2010 / U+2011 / U+2212 | `inter<dash>\r\nnational` | same | no `IsHyphen`; generated CR and LF kept |
| Glyph mapped to U+0000 (mid-line `a~b`) | `a￾b` | `ab` | `IsHyphen`=0, unicode U+0000, text index = char index |
| Glyph mapped to U+FFFE (mid-line) | `ab` | `a￾b` | char excluded: text index -1, every later text index is one lower |
| Final line `inter-` (also last line of page 1 of 2) | `inter-` | `inter-` | no flags, no marker |
| Astral char before the hyphen (`a<U+1F600>b inter-`) | marker at UTF-16 unit 10 (code point 9) | marker is U+0002 | hyphen char 10, text index 10 |
| One excluded U+FFFE glyph before the hyphen (`a~b inter-`) | `ab inter￾national`, marker at unit 8 | - | hyphen char 9, text index 8 |
| Ligature U+FB03 before the hyphen (`a<U+FB03>b inter-`) | `affib inter￾national` | - | hyphen char 11, text index 11 |
| NUL-mapped glyph and a hyphen on one line | two U+FFFE in the string | - | only the second is flagged `IsHyphen` |

Not reproduced reliably, so not claimed: a marker that is the very last
character of the returned text (probes found no PDF that produces one), and
hyphens in embedded, CID or real-producer fonts.

### How the metadata was verified

For every U+FFFE in `get_text_range()` output the probes called
`FPDFText_GetCharIndexFromTextIndex`, `FPDFText_IsHyphen`,
`FPDFText_GetUnicode` and `FPDFText_GetTextIndexFromCharIndex`. In all
reproduced hyphen cases the flagged char had unicode U+0002, translated back
to the same text position, and that position held U+FFFE in the returned
string. For the NUL-mapped glyph the same position held U+FFFE but
`IsHyphen` was 0. A genuinely mapped U+FFFE never appears in range output (its
char has text index -1).

### Index-to-output mapping used

Returned text position = UTF-16 code-unit offset in the string returned by
`get_text_range()`. The adapter walks the string, advancing the offset by 2 for
code points above U+FFFF and 1 otherwise, so astral text and expanded
ligatures before a marker do not move the lookup. At each U+FFFE it asks PDFium
for the char index of that text position and rewrites the character only if
all of these hold:

1. the char index is non-negative;
2. `FPDFText_IsHyphen(char)` is 1;
3. `FPDFText_GetUnicode(char)` is U+0002;
4. `FPDFText_GetTextIndexFromCharIndex(char)` returns the same text position
   (round trip).

The first U+FFFE is never matched to the first hyphen: each U+FFFE is checked
by its own position. A marker that fails any check, and every other character,
is left exactly as PDFium returned it. A marker with no text after it becomes
`-` without `\n`.

Proven limits: the mapping assumes `get_text_range()` is called for the whole
page (index 0, all chars) as the adapter does; it was checked with astral
chars, excluded U+FFFE chars, NUL-mapped glyphs, ligature expansion and
multiple hyphens on one page. It was not checked with embedded or CID fonts,
vertical text, or pages where PDFium's character list is built differently.

### The correction

`deeptutor/utils/pdf_text.py`: `Pypdfium2TextBackend.extract_text` passes the
page text through the private `_restore_line_end_hyphens`, which uses the check
above. Each marker becomes `-\n`. `\n` (not PDFium's `\r\n`) matches the owner
decision and PyMuPDF. The break is restored exactly where PDFium suppressed
it, including when PDFium treated a later text object on the same baseline as
the next line (**Verified**, test below), so the adapter follows PDFium's own
line decision rather than inventing one. If an extra PDFium call fails, the
existing per-page `PdfTextExtractionError` path closes document, page and
text page (**Verified**).

Why not the alternatives: replacing every U+FFFE with `-` would corrupt
NUL-mapped glyphs; replacing U+0002 globally cannot work on range output;
switching to `get_text_bounded()` would change clipping, NUL handling and
hyphen representation (Phase 2.5) and still carries a raw U+0002.

### Known consequences and limitations

- **Soft hyphen becomes ASCII hyphen.** PDFium reports U+0002 for both `-` and
  U+00AD, so a line-end U+00AD is returned as `-`; PyMuPDF keeps U+00AD
  (**Verified**). Policy follows the owner decision to preserve the visible
  hyphen.
- The exact rule PDFium uses to decide that a hyphen is line-end remains
  unknown. Hyphens it does not flag (last line; a following line that is only
  a space or starts with an excluded glyph; the second of two stacked hyphen
  lines in one probe) are unchanged and keep PDFium's own output, including
  `\r\n` (**Observed**).
- A genuine U+FFFE mapping is still dropped by PDFium and cannot be recovered
  through `get_text_range()` (**Verified**). A NUL-mapped glyph still appears
  as U+FFFE (**Verified**).
- Cross-engine equality is only asserted for the ASCII line-end hyphen case.
- Remaining Phase 2.5 differences (off-page and CropBox text, `/Rotate 90`
  line order) are unchanged.

### Tests

New class `TestLineEndHyphenRestoration` in
`tests/utils/test_pdf_text_fidelity.py` replaces the Phase 2.5 test
`test_backend_currently_surfaces_the_marker_as_u_fffe` (which pinned the old
output). The low-level diagnostic tests for the marker are kept.
Expected outcomes:

| Test | Expected backend text |
| --- | --- |
| line-end hyphen, words not joined | `inter-\nnational` (equals PyMuPDF text minus its final `\n`) |
| several hyphens on a page | `a well-\nknown and tele-\nphone` |
| line-end soft hyphen | `inter-\nnational` (PyMuPDF: `inter\xad\nnational\n`) |
| later text object on the same baseline | `inter-\nx\r\nnational` |
| mid-word hyphen | `well-known` |
| U+2010 / U+2011 / U+2212 at line end | `inter<dash>\r\nnational` |
| NUL-mapped glyph | `a￾b` |
| NUL glyph next to a marker | `a￾b inter-\nnational` |
| genuine U+FFFE mapping | `ab`; with a hyphen after two excluded chars: `ab inter-\nnational` |
| last line / end of page 1 | `inter-` (no newline invented) |
| astral char before the hyphen | `a\U0001f600b inter-\nnational` |
| ligature U+FB03 before the hyphen | `affib inter-\nnational` |
| two pages with hyphens | `inter-\nnational`, `tele-\nphone` |
| Persian fixture | equals `get_text_range()` (unchanged) |

Helper-level tests with a stub of the raw API check that a marker is left
alone when the char index is missing, the hyphen flag is 0 or an error, the
code point is not U+0002 or the round trip disagrees; that UTF-16 (not
code-point) positions are passed to PDFium; and that a trailing marker gets no
`\n`. A failure inside the repair closes all three handles.

### Execution

Command:

```
PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_pdf_text_geometry.py tests/utils/test_pdf_text_fidelity.py tests/utils/test_document_extractor.py
```

Run with the Phase 2.0 venv interpreter (`python -m pytest`): exit 0,
161 passed, 0 skipped, 0 failed, 15-17 warnings across runs. The warnings are
not itemized in the `-q` output; Phase 2.5 attributed the same kind to stale
`%TEMP%` pytest directories, which this phase did not re-verify. The Phase 2.5
run of the same files plus document extractor had 136 tests; this phase adds 26
tests and replaces 1, a net of 25.

### Accepted and deferred decisions

- **Ligatures and presentation forms (accepted).** pypdfium2's expansion of
  the tested U+FB00, FB01, FB03, FB06, U+FEFC and U+FB50 into base characters
  is kept. No NFC or NFKC normalization was added, and PyMuPDF output is not
  rewritten.
- **CropBox / off-page filtering (deferred).** The target is compatibility
  with the existing PyMuPDF extraction, which excludes text outside the page
  box and CropBox. Implementing it needs separate coordinate and rotation
  validation (including `/Rotate`, offset MediaBox and CropBox), so
  `get_text_range()` still includes such text.

### Remaining text-fidelity risks before layout-aware ordering

Line order under `/Rotate 90`, multi-column reading order, off-page and
CropBox text, unknown PDFium hyphen trigger rule, U+00AD collapsed to `-`,
dropped genuine U+FFFE, NUL-mapped glyphs shown as U+FFFE, and everything
untested in Phase 2.5 (embedded and CID fonts, lone surrogates, real
producers, scanned or OCR layers, vertical text). This phase does not claim
Unicode correctness or production readiness for pypdfium2.

## Phase 2.7 - CropBox, off-page text, rotation and hyphen-interaction audit

A feasibility audit only. No production code changed: `deeptutor/utils/pdf_text.py`
(including the Phase 2.6 hyphen restoration) and `document_extractor.py` are
untouched, `get_pdf_text_backend()` still returns `PyMuPDFTextBackend`, both
adapters remain available, and no dependency declaration was touched. CropBox
filtering, a coordinate transform and any rotation heuristic are **not**
implemented and **not** fixed. The new tests only pin what the installed
engines do on synthetic fixtures and give a later phase an acceptance
specification.

Labels: **Verified** = asserted by a committed test in
`tests/utils/test_pdf_text_geometry.py`; **Observed** = seen in throw-away
probes, not pinned by a test; **Proposed** = an implementation idea, untested in
production; **Unresolved** = not established. Everything holds only for the
installed versions and the hand-built fixtures below.

### Installed versions

| Component | Version |
| --- | --- |
| Python | 3.14.3 |
| pypdfium2 | 5.14.0 (PDFium 156.0.8076.0) |
| PyMuPDF (`fitz`) | 2.0 (MuPDF 1.28.5) |
| pytest | 9.1.1 |

### Fixtures

All PDFs are built in memory by the test helper `_page_box_pdf` (one page,
non-embedded Helvetica 14 pt, labels placed with `Tm` in PDF user space: origin
bottom-left, y up, points). Default MediaBox is `[0 0 595 842]`. The rotation
grid is built with PyMuPDF `insert_text(rotate=...)` + `set_rotation()`. Nothing
is written to the repository and nothing is downloaded.

| Fixture | Page boxes | Text (x, y baseline) | Visible text expected by PyMuPDF |
| --- | --- | --- | --- |
| baseline | Media 0 0 595 842 | ALPHA (100,700), BRAVO (100,600), CHARLIE (100,500) | ALPHA, BRAVO, CHARLIE |
| all-inside-cropbox | Crop 50 450 400 750 | same | all three |
| outside-cropbox-inside-mediabox | Crop 50 550 400 750 | same | ALPHA, BRAVO |
| outside-mediabox | Media 0 0 595 842 | ALPHA (100,700), RIGHTOFF (700,700), BELOWOFF (100,-60), LEFTOFF (-100,650), ABOVEOFF (100,900) | ALPHA |
| offset-cropbox | Media 0 0 595 842, Crop 200 300 500 700 | INCROP1 (250,650), INCROP2 (250,500), LEFTOUT (100,650), BELOWOUT (250,200), RIGHTOUT (520,650) | INCROP1, INCROP2 |
| offset-mediabox | Media 100 100 500 900 | MBIN1 (172,800), MBIN2 (172,780), MBLEFT (50,800), MBBELOW (172,50) | MBIN1, MBIN2, and the last glyph T of MBLEFT (it overlaps x=100) |
| offset-mediabox-and-cropbox | Media 100 100 500 900, Crop 150 150 450 850 | same | MBIN1, MBIN2 |
| crop larger than media | Crop -50 -50 800 900 | ALPHA (100,700), RIGHTOFF (700,700) | ALPHA |
| inherited CropBox | CropBox only on the /Pages node: 50 500 400 750 | ALPHA (100,700), CROPOUT (100,400) | ALPHA |
| three lines, /Rotate 0/90/180/270 | Media 0 0 595 842 | LINE ONE (172,800), LINE TWO (172,780), LINE THREE (172,760), stream in that order | ONE, TWO, THREE |
| two separated lines, /Rotate 0/90/180/270 | same | TOP LINE (100,700), BOTTOM LINE (100,300) | TOP, BOTTOM |
| CropBox + rotation | Crop 50 500 400 750, /Rotate 0/90/180/270 | CROPIN1 (100,700), CROPIN2 (100,600), CROPOUT (100,400), CROPRIGHT (450,700) | CROPIN1, CROPIN2 |
| rotation grid (16 combinations) | A4, /Rotate 0/90/180/270 | FIRST/SECOND/THIRD LINE drawn with text direction 0/90/180/270 | FIRST, SECOND, THIRD |
| single glyph W at the edge | Media 100 100 500 900 | W (14 pt, ~13.2 pt wide) at x=86/87/499/500 or baseline y=88/92, plus Z (200,500) | W kept only if its box overlaps the page |

Every configuration was constructible reliably (non-zero MediaBox origin,
offset CropBox, inherited CropBox, oversize CropBox, all four rotations, boxes
combined with rotation). Not constructed: pages with `/UserUnit`, boxes with
inverted corner order, non-integer or very large boxes, and PDFs from real
producers or with embedded fonts.

### Verified API behavior and coordinate conventions

- **pypdfium2 page boxes** (`get_mediabox`, `get_cropbox`, `get_bbox`) are in
  PDF user space (origin bottom-left, y up, points), **unrotated**, and use
  absolute coordinates even when the MediaBox origin is not (0, 0).
  `get_bbox()` is the MediaBox intersected with the CropBox; it is correct when
  the CropBox is inherited from the page tree and when the CropBox is larger
  than the MediaBox (clamped to the MediaBox). `get_cropbox()` is **not**
  reliable for that: it falls back to the MediaBox when the CropBox is
  inherited and returns an oversize CropBox unclamped (pypdfium2 documents the
  non-inheritance as a PDFium quirk). `get_size()` is the rotated display size
  (width and height swap for 90 and 270); `get_rotation()` returns `/Rotate`.
- **Character boxes** (`get_charbox`) are absolute user-space boxes in the
  same space as `get_bbox()`, independent of `/Rotate` and of the MediaBox
  origin.
- **`get_text_bounded()`** with no arguments uses `page.get_bbox()` as bounds
  (pypdfium2 source and test: the default equals `get_text_bounded(*get_bbox())`
  in every tested rotation). The CropBox therefore needs **no transformation**
  before it is passed to `get_text_bounded()`, provided `get_bbox()` is used.
- **PyMuPDF:** `Page.mediabox` and `Page.cropbox` are y-flipped against the
  MediaBox top (`y_fitz = mediabox.y1 - y_pdf`; checked for an offset CropBox
  and an offset MediaBox origin). `Page.rect` is the rotated visible size
  anchored at (0, 0), equal in size to pypdfium2's `get_size()`. Rotation
  matrices were seen for `/Rotate 90`: `rotation_matrix` (0, 1, -1, 0, 842, 0)
  and `derotation_matrix` (0, -1, 1, 0, 0, 842) (**Observed**).
- **PyMuPDF flags (Verified, these fixtures):** the default `get_text()` flags
  are `TEXT_PRESERVE_LIGATURES | TEXT_PRESERVE_WHITESPACE | TEXT_MEDIABOX_CLIP`.
  Removing `TEXT_MEDIABOX_CLIP` did not change the output on the off-page
  fixture, so on this version the flag is not an observable control for
  off-page text.
- **Cleanup:** document, page and text page are closed after an exception
  raised inside geometry or bounded extraction on a cropped, rotated page
  (a `ctypes.ArgumentError` from `get_text_bounded`).

### Range versus bounded extraction

All rows **Verified** (exact strings are asserted; `\r\n` is PDFium's line
break, `\n` is PyMuPDF's).

| Fixture | `get_text_range()` | `get_text_bounded()` | PyMuPDF default |
| --- | --- | --- | --- |
| baseline | `ALPHA\r\nBRAVO\r\nCHARLIE` | same | `ALPHA\nBRAVO\nCHARLIE\n` |
| all-inside-cropbox | same | same | same |
| outside-cropbox-inside-mediabox | all three | `ALPHA\r\nBRAVO` | `ALPHA\nBRAVO\n` |
| outside-mediabox | `ALPHA RIGHTOFF\r\nBELOWOFF\r\nLEFTOFF\r\nABOVEOFF` | `ALPHA ` | `ALPHA\n` |
| offset-cropbox | all five labels | `INCROP1\r\nINCROP2` | `INCROP1\nINCROP2\n` |
| offset-mediabox | all four labels | `MBIN1\r\nMBIN2\r\nT` | `MBIN1\nMBIN2\nT\n` |
| offset-mediabox-and-cropbox | all four labels | `MBIN1\r\nMBIN2` | `MBIN1\nMBIN2\n` |

- `get_text_range()` ignores the page area and the CropBox entirely; PyMuPDF
  and `get_text_bounded()` both exclude text outside them. Cause: clipping
  (character boxes versus the page box), not coordinates, rotation or ordering.
- `get_text_bounded()` is not a drop-in replacement for range extraction. In
  addition to the differences recorded in Phase 2.5 (raw U+0002 hyphen marker,
  NUL-mapped glyphs, clipping), this phase found: it leaves a trailing space
  when the clipped text was on the same line (`ALPHA `), and for text drawn
  vertically in user space (text rotation 90 or 270 in the rotation grid) it
  drops the last line break and glues the final two lines (for example
  `SECOND LINETHIRD LINE`), which `get_text_range()` does not do (**Verified**).
- Line breaks and spaces around clipped text: dropping characters alone leaves
  `ALPHA \r\n\r\n\r\n` for the outside-mediabox fixture (**Verified**), while
  PyMuPDF returns `ALPHA\n`. A filter needs line-aware cleanup.
- Distinct text objects on one baseline: PDFium joins them with a space
  (`keep more gone`), PyMuPDF puts each on its own line (**Observed**,
  not a clipping difference).

### CropBox, MediaBox and off-page text

- **Verified:** text outside the CropBox but inside the MediaBox, text outside
  the MediaBox on all four sides, an offset CropBox, a non-zero MediaBox
  origin, and an oversize or inherited CropBox are all returned by
  `get_text_range()` and excluded by both `get_text_bounded()` and PyMuPDF.
- **Partial glyphs (Verified, `W` at 14 pt, left/right/bottom edges only):**
  both pypdfium2 bounded extraction and PyMuPDF keep a glyph whose box overlaps
  the page by as little as ~0.1 pt and drop it when the box lies entirely
  outside (left edge: box right edge 99.1 dropped, 100.1 kept; right edge: box
  left edge 499.2 kept, 500.2 dropped; bottom edge: box top 98 dropped, 102
  kept). This equals "character box intersects the page box". The top edge, an
  exact tie and glyphs wider than the page were not tested.
- A crop-excluded line that carries a hyphen flag is still returned by range
  extraction and by the Phase 2.6 adapter (see below).

### Rotation (0, 90, 180, 270)

- **Geometry is unaffected (Verified):** character boxes are identical for all
  four rotations, and the page boxes are reported in the same unrotated space;
  only `get_size()` swaps for 90 and 270.
- **Extraction order is affected (Verified):** for three horizontal lines the
  pypdfium2 text is `ONE, TWO, THREE` for `/Rotate` 0, 180 and 270 and
  `THREE, TWO, ONE` for `/Rotate` 90, in both range and bounded form, while
  the content stream is `ONE, TWO, THREE` and PyMuPDF default stays
  `ONE, TWO, THREE` in every rotation (`sort=True` also kept TOP before BOTTOM
  for the separated lines). Text objects are in stream order and the character
  indices of the reversed text run THREE, TWO, ONE (**Observed**). Two widely
  separated lines are reversed the same way (`BOTTOM LINE\r\nTOP LINE`), so this
  is not about line spacing.
- **Rotation grid (Verified, 16 combinations of text direction x `/Rotate`):**
  pypdfium2 reverses the line order in exactly four combinations, the ones whose
  *displayed* text flows downward, i.e. (text direction, `/Rotate`) in
  `{(0,90), (90,180), (180,270), (270,0)}`. All upright-on-screen pages
  (text direction equal to `/Rotate`) are in stream order, and so are the other
  eight. PyMuPDF default is `FIRST, SECOND, THIRD` in all 16. The displayed
  direction was derived with PyMuPDF `rotation_matrix` applied to line `dir`.
  The cause inside PDFium is **Unresolved**; the data are consistent with
  PDFium ordering lines by displayed position, but that is not established.
- The discrepancy therefore affects extraction order only, not geometry
  reporting. Reversing the whole string would be wrong: characters inside a
  line stay in order, same-baseline objects are joined by a space, and the
  other 12 combinations are already correct. No heuristic was added. Mixed
  direction text and text deliberately stored in a non-standard stream order
  were not tested.
- **CropBox + rotation (Verified):** the visible region, `get_bbox()` and
  bounded extraction behave identically for all four rotations (CROPOUT and
  CROPRIGHT are excluded); only the `/Rotate 90` order differs
  (`CROPIN2\r\nCROPIN1 ` bounded).

### Interaction with Phase 2.6 hyphen restoration

The Phase 2.6 adapter is unchanged and still active (**Verified** guard test:
`inter-\nnational`).

| Case | `get_text_range()` | `FPDFText_IsHyphen` | Pypdfium2 backend | PyMuPDF |
| --- | --- | --- | --- | --- |
| plain two lines | `inter<U+FFFE>national` | char 5 flagged, unicode U+0002 | `inter-\nnational` | `inter-\nnational\n` |
| later object `x` on the same baseline, then `national` | `inter<U+FFFE>x\r\nnational` | char 5 flagged | `inter-\nx\r\nnational` | `inter-\nx\nnational\n` |
| `well-` + adjacent `known` on one baseline | `well-known` | not flagged | `well-known` | `well-known\n` |
| `/Rotate 180` or `270` | marker present | flagged | `inter-\nnational` | `inter-\nnational\n` |
| `/Rotate 90` | `national\r\ninter-` | **not flagged** | `national\r\ninter-` | `inter-\nnational\n` |
| CropBox excluding the hyphen line | `inter<U+FFFE>national` | flagged | `inter-\nnational` (cropped-out text still returned) | `national\n` |

- **Same-baseline case:** the restored break goes between `inter-` and `x`, and
  PyMuPDF also puts the separate text object `x` on its own line, so the line
  structure agrees apart from `\r\n` versus `\n`. An adjacent continuation
  (`well-` + `known`, gap 0) is not flagged, so no break is inserted
  (**Verified**); in a probe none of 12 gaps from 0 to 100 pt was flagged
  (**Observed**). The PDFium rule that sets the flag remains **Unresolved**: in
  these fixtures the flag appeared only when a later-line object followed. This
  phase does not assert that the flag proves an author-intended line break. It
  is a risk requiring a separate decision whether a text object that merely
  continues a word could ever be flagged.
- **Rotation changes the flag:** under `/Rotate 90` PDFium sets no hyphen flag
  at all, so the correction does nothing and the line order is reversed; for
  180 and 270 the assumptions of Phase 2.6 hold unchanged.
- **CropBox does not change the flag:** the marker and its flag are computed
  over the whole page, so the adapter restores hyphens in cropped-out text too.
  A future filter must run before or together with the restoration so that
  hidden text is not returned.
- **Combined behavior (feasibility sketch, Verified):** applying the char-box
  filter below together with the Phase 2.6 rule matched PyMuPDF's line list for
  a CropBox that keeps both lines (`inter-`, `national`), crops away the next
  line (`inter-`) and crops away the hyphen line (`national`).

### Feasibility of CropBox / off-page filtering

1. **Visible region:** `page.get_bbox()` is reliable in every tested
   configuration (offset CropBox, offset MediaBox origin, inherited and
   oversize CropBox, all four rotations). Do not use `get_cropbox()` or
   `get_mediabox()` for this.
2. **Does bounded extraction respect the page area?** Yes, in every tested
   configuration, but it is unsuitable as the production path (see the
   differences above).
3. **Coordinate transform for CropBox -> bounded bounds:** none needed; the
   page box, the character boxes and the bounded rectangle share the same
   unrotated absolute user space.
4. **Non-zero MediaBox origin:** no change; boxes are absolute.
5. **Rotation:** does not change the coordinate space of the relevant APIs;
   it only changes the text order.
6. **Rectangle versus character intersection:** a single rectangle is enough to
   *decide* visibility, but it must be applied per character (the page string
   cannot be cut by a rectangle), and the surrounding spaces and line breaks
   need cleanup.
7. **Glyph partially inside:** kept when its box overlaps (see above).
8. **Spaces and line breaks:** see the cleanup need above.

### Proposed approach for a later phase (not implemented)

**Proposed**, validated only as a test-local sketch
(`_visible_lines_by_char_intersection`, not production code):

1. Keep `get_text_range()` as the text source (not `get_text_bounded()`).
2. For each returned UTF-16 position map to a char index with
   `FPDFText_GetCharIndexFromTextIndex` (as Phase 2.6 does), and keep the
   character when `get_charbox` overlaps `page.get_bbox()` (strict overlap).
3. Treat PDFium's generated CR and LF as line delimiters, restore flagged
   hyphen markers as `-` plus a line break, right-trim a line that lost
   characters and drop it if nothing visible is left; keep unmodified lines
   exactly as PDFium returned them.
4. Do not reverse or reorder anything for rotation in the same step.

The sketch reproduced PyMuPDF's line list for all seven visibility fixtures,
CropBox + `/Rotate` 0, 180 and 270, and the three hyphen/crop combinations
(13 cases), and returns `CROPIN2, CROPIN1` for `/Rotate 90` where PyMuPDF
returns `CROPIN1, CROPIN2` (the order difference is independent of clipping).
Assumptions: whole-page `get_text_range()`; `get_bbox()` succeeds; char boxes
are valid for visible characters; page text is horizontal in user space.
Risks: per-character FFI calls (cost not measured); a glyph exactly on the
boundary; characters with no char index; whitespace-only lines; which line
terminator the final text should use (Phase 2.6 restores `\n`, PDFium otherwise
emits `\r\n`); behavior on embedded/CID fonts, vertical text, real producers and
`/UserUnit` was not tested.

### Unresolved

- The PDFium rule that sets `FPDFText_IsHyphen` (including the same-baseline
  case) and why no flag is set under `/Rotate 90`.
- Why PDFium reverses lines when the displayed text flows downward, and how it
  behaves with mixed-direction or multi-column rotated text.
- Behavior for glyphs exactly on a boundary, the top edge, and boxes with
  inverted corners.
- Genuine U+FFFE and NUL-mapped glyphs (unchanged from Phase 2.5/2.6).
- Everything outside the synthetic fixtures: embedded and CID fonts, scanned or
  OCR layers, real-producer files, `/UserUnit`.

### Tests

`tests/utils/test_pdf_text_geometry.py` grew from 26 to 105 tests (+79); no
existing test was removed or weakened:

| Class | New tests | Pins |
| --- | --- | --- |
| `TestPageBoxes` | 14 | box conventions, y-flip, absolute char boxes, oversize and inherited CropBox, default bounded bounds |
| `TestVisibleTextByEngine` | 14 | the visibility table, partial-glyph edges, PyMuPDF clip flag |
| `TestRotationOrder` | 28 | per-rotation order, boxes unchanged, separated lines, 16-combination grid, CropBox + rotation |
| `TestFilterPrototypeFeasibility` | 15 | the test-local char-intersection sketch against PyMuPDF lines, rotate-90 limit, naive-drop artifacts |
| `TestPhase26HyphenInteraction` | 7 | the hyphen guard, same-baseline, adjacent, rotations, CropBox |
| `TestPhase27ResourceCleanup` | 1 | handles closed after a bounded-extraction error |

### Execution

Command:

```
PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_pdf_text_geometry.py tests/utils/test_pdf_text_fidelity.py tests/utils/test_document_extractor.py
```

Run with the Phase 2.0 venv interpreter (`python -m pytest`): exit 0,
240 passed, 0 skipped, 0 failed, 21 warnings (22 in a second run with
`-o addopts= -rw`, used only to itemize them). All warnings are
`PytestWarning: (rm_rf)` about stale `%TEMP%\pytest-of-<user>\garbage-*`
directories that Windows could not remove; the repository's `addopts` contains
`--disable-warnings`, which is why `-q` hides them. The Phase 2.6 run of the
same files had 161 tests; this phase adds 79.

### Recommendation

Implement the char-intersection filter with Phase 2.6 hyphen restoration in one
adapter pass as a separate, explicit phase (CropBox/off-page only), using
`page.get_bbox()` and the acceptance tests above as the starting contract. Keep
the `/Rotate 90` line-order difference out of that phase: it affects only pages
whose displayed text flows downward, needs its own decision (and probably
text-object or per-line evidence beyond this audit), and no whole-string
reversal should be used. This phase does not claim complete geometry
compatibility or production readiness for pypdfium2.

## Phase 2.8 - Visible-page filtering and line cleanup

Phase 2.8 is the first phase since 2.6 that changes production code:
`Pypdfium2TextBackend` (only; `PyMuPDFTextBackend`, `get_pdf_text_backend()`
and its PyMuPDF default are unchanged) now returns the text of the visible page
box instead of everything PDFium finds, cleans up what removal leaves behind,
keeps the Phase 2.6 hyphen restoration and returns LF line endings.  Nothing is
claimed beyond the synthetic fixtures below.  "Verified" means asserted by a
test in this repository; "observed" means seen on one fixture or probe;
"untested" means not examined.

### Environment

Unchanged from Phase 2.7: Python 3.14.3, pypdfium2 5.14.0 (PDFium 156.0.8076.0),
PyMuPDF 2.0 (MuPDF 1.28.5), pytest 9.1.1, Phase 2.0 venv.  Nothing was
installed or downloaded; `develop/` was not touched.

### Coordinate contract, re-checked before implementing

Probed again on the installed versions (a scratchpad probe, then pinned in
`TestPhase28*` and the Phase 2.7 `TestPageBoxes`):

| Fact | Result |
| --- | --- |
| Effective visible box | `page.get_bbox()` = MediaBox intersected with CropBox. Inherited CropBox: `get_bbox()` `(50, 550, 400, 750)` while `get_cropbox()` returned the MediaBox. Oversize CropBox `(-50, -50, 800, 900)`: `get_bbox()` clamped to `(0, 0, 595, 842)`, `get_cropbox()` unclamped. Offset MediaBox `(100, 100, 500, 900)`: `get_bbox()` `(100, 100, 500, 900)`. So `get_cropbox()` is never used. |
| Character boxes | Absolute unrotated user space. The first character's box on the `CROP_LINES` page is `(100.7, 699.846, 109.562, 710.192)` for `/Rotate` 0, 180 and 270; for `/Rotate` 90 the first character is a different one (the lines are reversed) with box `(100.7, 399.846, ...)`. `get_bbox()` is `(50, 500, 400, 750)` for all four rotations; only `get_size()` swaps (350x250 vs 250x350). So no rotation transform is needed. |
| Generated characters | A generated CR/LF has a zero-size box at the line end (`(118.676, 700, 118.676, 700)`); a real space has a box with almost no height (`(118.676, 700.0, 122.568, 700.014)`); a generated space between two text objects is a zero-size box. |
| CropBox that misses the MediaBox | `get_bbox()` returns `(0, 0, 0, 0)` on the one fixture tried (CropBox `(700, 900, 800, 1000)` on a 595x842 page); PyMuPDF returns `""` there. |

### Boundary rule

Probed with a `W` (box about 12.9 x 10 pt) swept across each edge of the page
box `(100, 100, 500, 900)`, comparing the PDFium character box with PyMuPDF's
default `get_text()` (overlap = positive overlap with the page box, contain =
box fully inside the page box):

| Edge | Box edge vs page edge | Overlap | Contain | PyMuPDF keeps |
| --- | --- | --- | --- | --- |
| left | right edge 99.962 (x=86.9) | no | no | no |
| left | right edge 100.062 (x=87) | yes | no | yes |
| left | box fully inside (x=100) | yes | yes | yes |
| bottom | top 99.024 (y=89) | no | no | no |
| bottom | top 100.024 (y=90) | yes | no | yes |
| top | bottom 899.0 (y=899) | yes | no | yes |
| top | bottom 900.0 (y=900, the box only touches the edge) | no | no | no |
| right | box left 499.768 (x=499.6) | yes | yes | yes |
| right | box left 499.868 (x=499.7) | yes | yes | **no** |
| right | box left 500.068 (x=499.9) | no | no | no |

**Rule adopted: a character is kept when its PDFium box overlaps the page box
by a positive amount** (`right > left_edge and left < right_edge and top >
bottom_edge and bottom < top_edge`).  Touching an edge is outside; a zero-size
box is kept only when its point lies strictly inside; swapped corners are
normalized; a non-finite or unreadable box makes the page fall back (below).

Evidence and discrepancies:

* Strict containment is **not** what PyMuPDF's default extraction does on
  these fixtures: glyphs that straddle the left or bottom edge (contain = no)
  are kept by PyMuPDF.  A containment rule would drop them (mutation-checked:
  replacing the rule by containment makes the boundary tests fail).
* The PyMuPDF documentation describes clipped inclusion by containment.  That
  wording concerns the `clip=` argument.  `get_text(clip=...)` was probed too
  and also did not behave as plain containment (it kept `W` at x=499.9 to
  500.3 although its box lies entirely right of the clip rectangle), so the
  documentation wording was not used as a contract; the adapter mirrors the
  default extraction, which is what the owner asked for.
* On the **right** edge PyMuPDF dropped the glyph from x=499.7 although the
  PDFium box still overlaps the page by about 0.13 pt (observed on this
  fixture only; consistent with PyMuPDF using tighter glyph bounds, but the
  MuPDF source was not inspected).  The adapter follows the PDFium box, so it
  keeps a glyph PyMuPDF drops in a ~0.2 pt band at the right edge; pinned in
  `test_right_edge_differs_from_pymupdf_by_about_a_fifth_of_a_point`.  The
  other edges agree to within the 0.1 pt step of the sweep.
* The Phase 2.7 sketch used the same rule; this phase re-derived it from the
  numbers above rather than from the sketch.

### Implementation (`deeptutor/utils/pdf_text.py`)

`_extract_page_text(raw, page, text_page)` replaces the single
`_restore_line_end_hyphens(...)` call:

1. `text = text_page.get_text_range()` (unmodified PDFium text; an empty text
   returns `""`).
2. `_visible_page_text(...)` makes **one pass over the original text** and
   collects `(char, visible)` cells per line, so character selection,
   generated-break handling and hyphen detection all use the original
   positions.  Line assembly and cleanup happen only after the pass.
3. If it returns `None` (see fallbacks) the page text is
   `_restore_line_end_hyphens(...)` of the unfiltered text, i.e. the Phase 2.6
   result.
4. `_normalize_line_endings` runs last.

**Index mapping.**  For every code point of `text` the UTF-16 position
(astral code points advance it by two) is translated with
`FPDFText_GetCharIndexFromTextIndex`; the result must be in
`[0, count_chars())` and `FPDFText_GetTextIndexFromCharIndex` must return the
same position.  The mapping is never a `zip` of the string and the boxes, so
excluded characters (genuine U+FFFE, NUL-mapped glyphs that PDFium drops from
the text) shift nothing.  Verified on the Persian fixture (160 positions, none
unmapped or without round trip) and on plain, ligature, astral, combining,
genuine-U+FFFE, NUL-mapped and hyphen text.  On every fixture tried the
expansion `3 -> U+FB03` arrived as separate PDFium characters, so no
shared-box expansion was observed; if one existed it would fail the round trip
and fall back.

**Visibility per character.**  Generated CR/LF are structural (below), a
*generated space* (a separator PDFium inserts between text objects) is
structural too and is cleaned up with its neighbours, and everything else is
visible iff `_box_overlaps` says so.  Real spaces have a box and are decided
by it, so zero-height boxes cost no text (tested).

**Line cleanup.**  A line is a run of cells between PDFium's generated breaks
(a generated CR+LF is one break; a lone generated CR or LF is one break) and
between a restored hyphen and its continuation.  For each line:

| Situation | Result |
| --- | --- |
| nothing on the line was removed | unchanged, blanks included |
| a line that was empty in the source | stays an empty line |
| every cell removed | the line and its break disappear (no blank line is left) |
| removed text at the start or end | only blanks touching the removed text are trimmed (`" \t"`) |
| removed text in the middle, blanks on both sides | the right-hand blanks are dropped (`"A X B"` -> `"A B"`, `"A  X  B"` -> `"A  B"`); with blanks on one side only nothing is dropped |
| other blanks on the line | untouched (`"A  B X"` -> `"A  B"`, `" A X"` -> `" A"`) |

The page ends without a trailing newline, as before: filtering does not add
one (PyMuPDF ends every line with `\n`, so every comparison below is
`adapter + "\n" == PyMuPDF`).  A break the source text ended with is kept.
A single separating blank is never removed, so words are not joined.

**Line endings.**  After the pass, `\r\n` becomes `\n` and any remaining `\r`
becomes `\n`.  Before, a page mixed `\r\n` (PDFium) with `\n` (restored
hyphens).  Normalization runs on the final string only, so it cannot hide a
mapping or ordering error (the fallback path is normalized too).

**Fallback to the unfiltered text** (page-level, logged at debug level, never
`get_text_bounded()`): any text position that does not map to exactly one
character; a character index outside the page; a non-generated character whose
box cannot be read or is not finite; a page box that cannot be read, is not
finite, or is empty or inverted.  Tested with fakes for each cause and with a
real page whose `get_charbox` raises.  Other exceptions still propagate as
`PdfTextExtractionError` with every handle closed.

### Hyphen interaction

| Case | Result |
| --- | --- |
| visible flagged hyphen | `inter-\nnational` (Phase 2.6 unchanged) |
| flagged hyphen glyph outside the page, text around it inside | not emitted; the break stays: `inter\nnational` (synthetic, not seen in real fixtures) |
| hyphen line cropped out | `national`: the hyphen goes with its line (PyMuPDF `national\n`) |
| next line cropped out | `inter-` (PyMuPDF `inter-\n`) |
| marker ends the text | `inter-`, no invented break |
| same-baseline object after a flagged hyphen (known PDFium flag risk) | unchanged: `inter-\nx\nnational`, equal in line structure to PyMuPDF; with that object cropped, `inter-\nnational` |
| unflagged hyphen, adjacent same-baseline continuation | `well-known`; `well-` when the crop ends between them; no break either way |
| NUL-mapped U+FFFE next to a flagged hyphen, three crops | the NUL glyph stays U+FFFE, only the flagged marker becomes `-` |
| flag set but code point not U+0002 | left alone |
| genuine U+FFFE (excluded by PDFium) | still dropped, as documented in Phase 2.5; its excluded index shifts neither the repair nor the filter |
| `/Rotate 90` | PDFium sets no hyphen flag there, so nothing is restored: `national\ninter-` (unchanged limitation) |

The Phase 2.7 note "the CropBox does not change the flag, so the adapter still
returned cropped-out hyphenated text" no longer holds for the adapter: the
cropped-out `inter-` is filtered before restoration (the PDFium flag itself is
still unaffected by the CropBox).

### Results on the Phase 2.7 fixtures

Every row below equals PyMuPDF's default text (plus its final `\n`) and has no
`\r` (`PHASE28_CASES`, 21 cases): `baseline`, `all-inside-cropbox`,
`outside-cropbox-inside-mediabox`, `inherited-cropbox`, `outside-mediabox`
(`"ALPHA"`), `oversized-cropbox`, `offset-cropbox`, `offset-mediabox`
(`"MBIN1\nMBIN2\nT"`, the glyph straddling the left edge is kept),
`offset-mediabox-and-cropbox`, hidden text on both sides of one line, CropBox
with `/Rotate` 0, 180 and 270, a left edge that cuts a line of real spaces
(`"CCC DDD"`), a fully visible line with a space, and seven hyphen/crop
combinations.

Before and after (same fixtures):

| Fixture | Before (Phase 2.7 adapter) | After | PyMuPDF |
| --- | --- | --- | --- |
| `OFF_MEDIABOX_LINES` | `ALPHA RIGHTOFF\r\nBELOWOFF\r\nLEFTOFF\r\nABOVEOFF` | `ALPHA` | `ALPHA\n` |
| the same, hidden words simply removed | `ALPHA \r\n\r\n\r\n` | (not produced) | - |
| `BASE_LINES`, CropBox `(50, 550, 400, 750)` | `ALPHA\r\nBRAVO\r\nCHARLIE` | `ALPHA\nBRAVO` | `ALPHA\nBRAVO\n` |
| hyphen lines, CropBox `(50, 660, 400, 690)` | `inter-\nnational` | `national` | `national\n` |
| Persian fixture (nothing hidden) | range text with `\r\n` | same text with `\n` | presentation forms (a difference that predates this phase) |

Known differences that remain (observed, not repaired): PDFium joins separate
text objects on one baseline into one line (`ALPHA BETA` vs PyMuPDF's two
lines; `keep more` vs `keep` / `more`); a real trailing space that touches
removed text is trimmed (`ALPHA` vs PyMuPDF `ALPHA `; on the left side
PyMuPDF trimmed the real space too); ligatures are expanded; PDFium drops a
genuine U+FFFE; the page ends without a newline; a CropBox that misses the
MediaBox returns the unfiltered text where PyMuPDF returns nothing.

### Rotation

The filter uses the unrotated page box and unrotated character boxes, never
reorders and never reverses anything.  Verified: the same words are visible on
`/Rotate` 0, 90, 180 and 270 for the CropBox and offset-box fixtures; a fully
visible page equals `get_text_range()` with `\r\n` -> `\n` for all 16
(text direction x `/Rotate`) combinations, so the filter is order-neutral.
`/Rotate 90` still shows the Phase 2.5-2.7 limitation: for `CROP_LINES` the
adapter returns `CROPIN2\nCROPIN1` (PDFium's reversed order, filtered) while
PyMuPDF returns `CROPIN1\nCROPIN2\n`.  This is a known, unresolved ordering
limitation, not a compatibility feature; the cause inside PDFium is still
unknown.

### Existing tests that had to change

These asserted the old contract; the owner decisions (LF only, filtered text)
change it, so their expectations were updated; none was skipped or deleted:

| Test | Change |
| --- | --- |
| `fidelity::TestPersianFixtureIndexContract::test_range_and_bounded_agree_and_backend_returns_that_text` | backend text is the range text with `\r\n` -> `\n`, no `\r` |
| `fidelity::TestLineEndHyphenRestoration::test_marker_followed_by_other_text_on_the_same_baseline_follows_pdfiums_line_decision` | `inter-\nx\nnational` (was `\r\n` before `national`) |
| `fidelity::...::test_other_dash_and_minus_code_points_are_not_converted` (3 params) | `\n` instead of `\r\n` |
| `fidelity::...::test_persian_fixture_output_is_unchanged` | same text, LF |
| `fidelity::TestRangeVersusBoundedContract::test_range_includes_clipped_text_that_bounded_and_pymupdf_exclude` (3 params) | renamed `..._and_the_backend_exclude`: the hidden word is still in the range text but no longer in the adapter text, which now equals PyMuPDF's lines |
| `geometry::TestPhase26HyphenInteraction::test_flag_is_set_for_a_later_object_on_the_same_baseline` | LF |
| `geometry::...::test_rotate_90_reverses_the_lines_and_pdfium_sets_no_hyphen_flag` | `national\ninter-` |
| `geometry::...::test_cropbox_does_not_change_the_flag_so_the_adapter_still_restores_cropped_out_text` | renamed `..._but_the_adapter_no_longer_returns_cropped_out_text`; the flag is still asserted, the adapter now returns `national` |

### New tests

`test_pdf_text_geometry.py` 105 -> 242 (+137), `test_pdf_text_fidelity.py`
69 -> 77 (+8):

| Class | Tests | Pins |
| --- | --- | --- |
| `TestPhase28VisibleFiltering` | 37 | the 21 fixture rows against explicit strings and PyMuPDF, empty pages, same-baseline objects, the trailing-space difference, 8 boundary cases, containment vs overlap, the right-edge difference, the cropbox-misses-mediabox fallback, per-page filtering |
| `TestPhase28Rotation` | 25 | same text visible on all rotations, `/Rotate 90` order unchanged, 16-combination no-op, offset boxes on every rotation |
| `TestPhase28LineCleanup` | 23 | the cleanup table with fakes (blank lines, lone CR/LF, edge and interior blanks, generated separators, tiny boxes, LF only) |
| `TestPhase28BoxRule` | 25 | touching, straddling, zero-size, swapped, non-finite and unreadable boxes; degenerate page boxes |
| `TestPhase28Fallback` | 11 | seven fallback causes, no bounded extraction, hyphens still restored, a real page whose box call fails |
| `TestPhase28HyphenFiltering` | 12 | the hyphen table above |
| `TestPhase28ResourceSafety` | 4 | handles closed after success, after a mid-filter failure (two call sites) and after the fallback |
| `fidelity::TestPhase28MappingUnderFiltering` | 8 | astral, expansion, excluded and NUL-mapped U+FFFE, flagged hyphen vs NUL glyph under three crops, multi-page |

Mutation checks (temporary, not kept): forcing the fallback fails 64 of the new
tests; replacing the overlap rule by containment fails the boundary tests.

### Execution

```
PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_pdf_text_geometry.py tests/utils/test_pdf_text_fidelity.py tests/utils/test_document_extractor.py
```

Run with the Phase 2.0 venv interpreter (`python -m pytest`): exit 0,
385 passed, 0 skipped, 0 failed (16 + 242 + 77 + 50), 31 warnings.  An
itemized run with `-o addopts= -rw` showed 32, all
`PytestWarning: (rm_rf)` about stale `%TEMP%\pytest-of-<user>\garbage-*`
directories (the count grew from 21 to 31 over this phase's runs as more stale
directories accumulated); the repository's `addopts` contains
`--disable-warnings`, so `-q` hides them.  The geometry and fidelity files run
alone: 319 passed.  `ruff` is not installed in the venv, so lint was not run;
three over-long lines were wrapped by hand.

### Performance (exploratory; no threshold, no general claim)

Scratchpad script `bench28.py` (not in the repository).  The old path is
`_restore_line_end_hyphens(get_text_range())` plus `\r\n` -> `\n`; the new path
is `_extract_page_text`; both open the document, loop over the pages and close
everything.  3 warm-up runs, 15 repetitions, median (min-max); fixtures are
PyMuPDF-generated pages of 8-pt Latin text, one machine:

| Fixture | Characters | Old median | New median | Ratio | Same text |
| --- | --- | --- | --- | --- | --- |
| 2 pages x 6 lines | 715 | 1.49 ms (1.41-2.30) | 7.22 ms (6.23-12.63) | 4.9x | yes |
| 100 pages x 60 lines, nothing hidden | 352,300 | 269 ms (222-361) | 2,710 ms (2,659-3,010) | 10.1x | yes |
| the same, lower half of every page cropped | 352,300 | 218 ms (210-248) | 2,727 ms (2,641-3,048) | 12.5x | no (hidden half removed) |
| 1 page x 70 dense lines, half cropped | 4,099 | 3.38 ms (3.10-3.85) | 31.3 ms (28.4-38.4) | 9.3x | no |

On these fixtures the filtered path costs about 7.7 microseconds per character
against about 0.8 before.  A profile of one page attributes about 4.8 of its
6.2 microseconds per character to four PDFium calls (the two index
translations, `IsGenerated` and `get_charbox`: 0.9, 0.9, 0.9 and 2.2); the
rest is the Python loop.  This is the measured cost of the per-character
guarantee, not a general benchmark: no real documents, other machines or font
mixes were timed.  A page-level check that all text is inside the page box
(for example from `FPDFText_GetRect`) could skip the loop for fully visible
pages, but its soundness was not established here, so it was not added.  The
production default remains PyMuPDF.

### Known limitations and untested scenarios

* `/Rotate 90`: PDFium's reversed line order (and the missing hyphen flag) is
  passed through.  Not repaired.
* Synthetic fixtures only: Helvetica 14 pt (8 pt in the timing script).  Not
  tested: embedded, CID, vertical, bidirectional-mixed or Type 3 fonts,
  real-producer files, `/UserUnit`, annotations, OCR layers, invisible
  (render mode 3) text, clipping-path content.
* Boundary: positive overlap with PDFium's character box; the ~0.2 pt band on
  the right edge differs from PyMuPDF; edges were swept for the `W` glyph only.
* A shared box for an expansion was not observed; genuine U+FFFE and
  NUL-mapped glyphs were exercised as described above.
* The whitespace policy is a choice: blanks touching removed text are trimmed,
  including a real trailing space that PyMuPDF keeps.
* Ambiguous page boxes (empty or inverted `get_bbox()`) fall back to the
  unfiltered text, which can include text PyMuPDF would hide.
* The same-baseline flag risk (`FPDFText_IsHyphen` set although a later object
  shares the baseline) remains documented, not fixed.
* Performance: see above; one machine, synthetic text.

The pypdfium2 backend is still an optional adapter, not the production
default, and these results do not establish production readiness or complete
CropBox or geometry compatibility.

## Phase 2.9 - Hardening and optimizing the visible-page filter

Phase 2.9 changes `Pypdfium2TextBackend` only (`deeptutor/utils/pdf_text.py`);
`PyMuPDFTextBackend`, `get_pdf_text_backend()` and its PyMuPDF default,
`document_extractor.py`, dependencies and deployment files are unchanged.
"Verified" means asserted by a test in this repository; "observed" means seen
on a fixture or probe; "inferred" is reasoning without a test; "unresolved" is
open.  All evidence is synthetic.  Nothing here claims PyMuPDF equivalence or
production readiness.

### What changed in production

| Change | Why |
| --- | --- |
| An empty visible region returns `""` | Phase 2.8 returned the unfiltered text there, which leaked everything the CropBox hid |
| Geometry or mapping that cannot be trusted raises `PdfTextExtractionError` | Phase 2.8 silently fell back to unfiltered text |
| A page that has text ends in `\n` | The convention PyMuPDF follows; empty pages stay `""` |
| The `_all_text_inside` bounded-text check (called a "proof" here; Phase 3.0: experimentally supported evidence, not a proof) skips the per-character loop on fully visible pages | 12x slower became 1.0x on those pages |
| The per-character loop reads boxes with the raw call and asks `IsGenerated` only for CR, LF and space | 25-36% faster on pages with hidden text, identical output by construction |
| Phase 2.8's `logging` use and `_page_bounds`/`_box_overlaps` helpers are gone | replaced by `_visible_region` and the inlined rule |

### Environment

Python 3.14.3, pypdfium2 5.14.0 (PDFium 156.0.8076.0), PyMuPDF 2.0 (MuPDF
1.28.5), pytest 9.1.1, Windows 11 (10.0.22621), the Phase 2.0 venv.  Nothing
was installed or downloaded; `develop/` was not touched.

### 1. Empty versus invalid page geometry

`_visible_region(page)` has three outcomes.  Probed on fixtures built by
`_page_box_pdf` and compared with PyMuPDF's default extraction:

| Page boxes | PDFium `get_bbox()` | PyMuPDF text | Adapter (Phase 2.9) |
| --- | --- | --- | --- |
| CropBox `(700, 900, 800, 1000)` disjoint from MediaBox | `(0, 0, 0, 0)` | `""` | `""` |
| CropBox touching the MediaBox edge `(595, 0, 700, 842)` | `(595, 0, 595, 842)` | `""` | `""` |
| offset MediaBox plus a disjoint CropBox | `(0, 0, 0, 0)` | `""` | `""` |
| CropBox `(100, 100, 100, 100)`, `(100, 0, 100, 842)`, `(0, 100, 595, 100)` | the full MediaBox (PDFium ignores a CropBox of no area) | `""` | `""` (found through `get_cropbox(fallback_ok=False)`) |
| MediaBox `(0, 0, 0, 0)`, `(0, 0, 0, 842)`, `(595, 842, 0, 0)` | Letter `(0, 0, 612, 792)` or the normalized box | the text | the text |
| CropBox with swapped corners `(400, 750, 50, 500)`, a huge CropBox | normalized or clamped | the text | the text |
| `get_bbox()` raises, or returns NaN, infinity or an inverted box | - | - | `PdfTextExtractionError` ("page box is unavailable" or "malformed") |

* **Empty region** (verified on the rows above): a valid CropBox that does not
  meet the MediaBox yields an exactly empty box, and a CropBox of no area is
  detected separately, because PDFium would otherwise show the MediaBox.  The
  page is `""` and its text is not even read.  That a CropBox of no area means
  "empty" is an inference: PyMuPDF agreed on all three fixtures, but it also
  reports an odd 612x792 page rectangle for them, so it may be treating the
  page as broken rather than as empty.
* **Repaired boxes**: PDFium and PyMuPDF both repair a degenerate or inverted
  MediaBox to Letter or normalize swapped corners; both show the text, so the
  adapter does too.
* **Unreadable or malformed**: no safe filter exists, so the page raises the
  existing `PdfTextExtractionError` ("...failed to extract text from PDF page N
  (the visible page box is unavailable ...)").  No new exception type, no change
  to `PdfTextResult` or `PdfTextPage`.  A real page whose `get_bbox` raises is
  tested: the error names the page and every handle is closed.
* **Consequence for callers**: `document_extractor._extract_pdf` catches
  `PdfTextExtractionError` and falls back to pypdf, which does not filter hidden
  text.  So a failing page still ends up exposing text, but through another,
  explicit and logged extractor, not as this adapter's output.  It matters
  only if the pypdfium2 backend is selected; the default is PyMuPDF.
* **Mapping and box failures** (a text position that does not map to exactly
  one character, an unreadable or non-finite character box) now raise in the
  same way instead of returning unfiltered text.  Verified with fakes for five
  causes and with a real page whose `FPDFText_GetCharBox` fails.
* **Not detected / untested**: an inherited CropBox of no area (`get_cropbox`
  does not inherit), `/UserUnit`, real producers that write such boxes.

### 2. The right-edge boundary investigation

Method: for each of 4 edges, 7 glyphs (`W M i l A T .`) and 4 font sizes (8,
14, 24 and 48), bisect the glyph position (18 steps, a resolution of about
0.00015 pt) until PyMuPDF's default `get_text()` stops returning the glyph, then
read PDFium's tight box at that position.  `s` is the signed distance between
the PDFium box edge facing the page edge and the page edge itself; `s = 0`
would mean the same rule.

| Size 14 | left | right | bottom | top |
| --- | --- | --- | --- | --- |
| W | +0.056 | -0.140 | -0.182 | 0.000 |
| A | +0.210 | -0.238 | -0.182 | 0.000 |
| i | +0.056 | 0.000 | -0.182 | 0.000 |
| M | -0.056 | -0.014 | -0.182 | 0.000 |
| . | 0.000 | +0.056 | -0.056 | 0.000 |

Size 48 scales the same values by about 3.4 (`A`: +0.720 left, -0.816 right,
-0.624 bottom; the bisection did not bracket `W` on the left there).  Observed:

* The offsets are proportional to the font size (checked at 8, 14, 24 and 48;
  between 0 and 0.017 x size) and glyph dependent in sign, so they are not
  floating-point noise (the values are far above float32 resolution at these
  coordinates) and not specific to `W` or to the right edge: the left and
  bottom edges differ in the same way.  Phase 2.8's statement "the other edges
  agree to within the 0.1 pt step" was too strong: its bottom and top sweeps
  used 1 pt steps.  Only the top edge agrees (`s` = 0 for every glyph).
* A positive `s` on the left edge, or a negative `s` on the right or bottom
  edge, means PyMuPDF drops a glyph whose PDFium box still overlaps the page;
  a negative left or positive right value means it keeps a glyph whose box lies
  outside by that amount.  The differences go both ways.
* PDFium's loose box (`get_charbox(loose=True)`) is much worse: 2.5-3 pt off
  vertically and up to 1.2 pt off horizontally at 14 pt.  The tight box stays.
* `TEXT_MEDIABOX_CLIP` has no effect on any of these fixtures (Phase 2.7), and
  `get_text(clip=...)` is not plain containment either (Phase 2.8).  The MuPDF
  source was not inspected; "PyMuPDF uses outline-based glyph bounds" is an
  inference that fits the proportionality, not a finding.

**Policy (unchanged):** a character is kept when its PDFium tight box overlaps
the page box by a positive amount.  No tolerance is added: a constant would be
wrong for other sizes and glyphs, and the top edge needs none.  The remaining
discrepancy is documented and bounded by tests (the flip point differs from the
PDFium box by at most 2% of the font size for `W` and `A` at 14 pt on all four
edges; exactly zero on top; linear in the font size for `A` at 8 and 24 pt).

**PDFium's own inclusion rule equals the adapter's.**  `get_text_bounded` over
the page box includes a glyph exactly when its box overlaps the page box:
43,308 positions (3 sizes, 9 glyphs, 4 edges, 400-step sweeps) produced zero
disagreements in either direction; a smaller version (3 glyphs, 4 edges, 41
positions each) is in the tests.  That is what makes the fast path in section 4
sound.

### 3. The trailing newline

Evidence read: `PdfTextBackend.extract_text` promises "one text entry per
physical page" and says nothing about newlines; the only production caller,
`document_extractor._extract_pdf`, formats `--- Page N ---\n{page.text}` and
joins pages with `\n\n` (plus `\n` before image markers), so downstream text
differs between backends by exactly the final newline;
`attachment_parsing._pdf_image_locations` uses `splitlines()` and `strip()` and
tolerates either; no test depended on the absence of a final newline except the
ones this phase updated.  PyMuPDF's complete page strings, compared with the
adapter's (verified; explicit strings in `TestPhase29FinalNewline`):

| Fixture | PyMuPDF = adapter now |
| --- | --- |
| empty page, everything hidden, empty visible region | `""` |
| `ALPHA` | `ALPHA\n` |
| two lines; trailing spaces kept; last visible line cropped away | `ALPHA\nBRAVO\n`, `ALPHA \nBRAVO \n`, `ALPHA\nBRAVO\n` |
| hyphen at the end of the page; restored hyphen; next line cropped | `inter-\n`, `inter-\nnational\n`, `inter-\n` |
| same-baseline continuation; off-page text | `inter-\nx\nnational\n`, `ALPHA\n` |

**Decision:** after normalization, a page whose text is not empty ends in
exactly one `\n` (nothing is added when it already does, for example a source
that ended in a break; nothing is added to `""`).  This reverses Phase 2.8's
"no trailing newline" choice, which was an assumption, not evidence.  Verified:
a three-page document (hidden-only, two lines, empty) equals PyMuPDF page by
page, and `extract_text_from_bytes` yields the same document text with either
backend on a fixture.  Differences that are not about the final newline remain
(verified): PDFium collapses runs of spaces (`"   "` gives `" \n"` where PyMuPDF
gives `"   \n"`), drops a space-only line, and joins same-baseline objects.

### 4. Optimization

Profile before the change (one 3,765-character page, microseconds per
character): `GetCharIndexFromTextIndex` 0.93, `GetTextIndexFromCharIndex` 0.86,
`IsGenerated` 0.85, `get_charbox` wrapper 2.23, the loop around them about
1.4; total 6.2.

**Kept (each with its invariant):**

1. **Bounded-text check** (`_all_text_inside`; "proof" in the Phase 2.9 text and
   in the code comments; the Phase 3.0 audit found counter-examples for blank
   glyphs, so read it as experimentally supported evidence only).
   Claimed invariant: PDFium's bounded
   text of the page box equals the full range text, with the hyphen marker
   substituted, only if no character box lies outside the box, because bounded
   text is built from the same characters by dropping those whose box does not
   overlap the rectangle.  The text is never taken from the bounded result.
   Evidence: the 43,308-position agreement above; equality of
   `bounded.replace("\x02", "￾")` with the range text on every
   fully visible fixture; refusal (the per-character path runs) whenever
   anything differs, which verified cases show happens for hidden text, a
   genuine `U+0002`, a NUL-mapped glyph and vertical text, whose bounded text
   loses its last break.  Differential tests: identical output with and without
   the proof on all 21 fixtures, on the Persian fixture, and on 60 seeded
   random pages (random text positions, CropBoxes, MediaBoxes and rotations;
   both paths exercised), each also compared with an independent Phase 2.8
   oracle written in the tests.  Residual assumption: bounded text never adds a
   character that range text lacks.  Not provable here; no counter-example in
   the matrix.
2. **`IsGenerated` only for CR, LF and space.**  Invariant: before, any other
   character was judged by its box regardless of that flag, so not asking is
   behavior-identical by construction.
3. **Raw `FPDFText_GetCharBox`** instead of the wrapper: the wrapper calls the
   same function; the new code reads the four doubles and rejects non-finite
   boxes.  Cells are `str | None` instead of tuples; checked against the oracle.

**Rejected:** skipping the index translations when `count_chars()` equals the
text length (needs the unproved fact that the mapping is increasing and
injective); a union-of-`GetRect` fast path or object bounds (soundness not
established, and the failure mode is leaking hidden text); using bounded text
to decide which characters were dropped (ambiguous alignment); anything that
trusts the page box instead of the characters.  Text drawn outside a valid page
box is exactly what the fixtures contain.

### 5. Benchmark

Scratchpad script (not in the repository), end to end through each module's
`extract_text`, the same synthetic workloads as Phase 2.8 (8-pt Latin text
from PyMuPDF, one machine, no other load control).  "Range" is the pre-filter
path (`_restore_line_end_hyphens` over `get_text_range`, LF), "2.8" is a copy of
the Phase 2.8 module kept outside the repository, "2.9" is this phase.  Median
of N repetitions after warm-up; the 2.8 and 2.9 texts were compared on every
page (2.9 equals 2.8 plus the final newline).

| Fixture | Chars | Runs (warm-up / reps) | Range | 2.8 | 2.9 | 2.9 / range | 2.9 / 2.8 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2 pages x 6 lines | 715 | 3 / 15 | 1.6 ms | 7.3 ms | 1.6 ms | 1.0x | 0.22 |
| 100 pages x 60 lines, nothing hidden | 352,300 | 2 / 9 | 247 ms | 2,954 ms | 249 ms | 1.0x | 0.08 |
| 100 pages, lower half cropped | 352,300 | 2 / 9 | 235 ms | 3,117 ms | 1,991 ms | 8.5x | 0.64 |
| 1 page x 70 dense lines, half cropped | 4,099 | 3 / 15 | 4.6 ms | 40.7 ms | 30.4 ms | 6.6x | 0.75 |
| 100 pages, 5 of 6 lines off-page | 352,300 | 2 / 9 | 249 ms | 3,555 ms | 2,454 ms | 9.9x | 0.69 |

Interpretation: pages whose text is fully visible, the common case, now cost
the same as the unfiltered path.  Pages with hidden text improved by 25-36% but
still cost 6.6-9.9 times the unfiltered path, because every character needs
four PDFium calls; that is the price of the per-character guarantee.  This is
not a general benchmark: no real documents, other machines or font mixes, and
the min-max ranges are wide in the 100-page fixtures (for example 1,899-2,102
ms for the cropped one).

### 6. Regression results

* **Geometry** (verified): the 21-case fixture matrix equals PyMuPDF's lines
  plus the final newline; offset MediaBox and CropBox, inherited and oversized
  CropBox, text off all four sides, `/Rotate` 0-270 with a CropBox; eight
  boundary positions; zero-size, touching, swapped and non-finite boxes.
* **Whitespace** (verified): 17 cleanup cases (blank lines kept, emptied lines
  removed, lone CR/LF, edge and interior blanks, generated separators, tiny
  boxes) through fakes, plus real left-edge and trailing-space fixtures.
* **Hyphen** (verified, each with and without the proof): visible flagged
  hyphen; flagged hyphen outside the page; same-baseline continuation;
  unflagged hyphen; trailing hyphen without a following line; NUL-mapped
  U+FFFE; genuine U+FFFE; astral text and a ligature before the marker; soft
  hyphen; hyphen next to cropped-out content; hyphen on `/Rotate 90`.  No
  hyphen behavior changed; a flagged hyphen that is hidden is never emitted.
* **Rotation** (verified; unresolved): the filter preserves PDFium's order on
  all 16 combinations of text direction and `/Rotate` and on the cropped
  fixtures.  `/Rotate 90` still returns `CROPIN2\nCROPIN1` where PyMuPDF
  returns `CROPIN1\nCROPIN2\n`, and PDFium sets no hyphen flag there
  (`national\ninter-\n`).  Not fixed, by decision.
* **Resource safety** (verified): handles are closed after success, after a
  mid-filter failure at three call sites, after an unreadable page box, an
  unreadable character box and a failing bounded proof.
* **Mutation checks** (temporary): a proof that always says yes fails 139
  tests; removing the final newline 236; an empty region that leaks 12;
  returning the unfiltered text on unmappable pages 10.

### Tests

Geometry 242 -> 342 (+100), fidelity 77 -> 93 (+16); total 501 (16 + 342 + 93
+ 50).  Phase 2.8 tests that asserted a fallback were rewritten for the new
contract (`TestPhase28Fallback` became `TestPhase29UnreliableMapping`, 11 -> 8;
`TestPhase28BoxRule` now runs through a one-character page, 25 -> 20).  Most
existing expectations are compared without their final newline through the
helpers `_backend_text` and `_filtered`, which assert that newline on every
call; direct page-text assertions got the `\n` explicitly.  New classes:
`TestPhase29PageRegion` 23, `TestPhase29UnreliableMapping` 8,
`TestPhase29FastPath` 35, `TestPhase29BoundedMatchesTheOverlapRule` 12,
`TestPhase29RightEdgeVersusPyMuPDF` 9, `TestPhase29FinalNewline` 24 and, in the
fidelity file, `TestPhase29HyphenAndMappingRegression` 16.

### Execution

```
PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_pdf_text_geometry.py tests/utils/test_pdf_text_fidelity.py tests/utils/test_document_extractor.py
```

Run with the Phase 2.0 venv interpreter (`python -m pytest`): exit 0, 501
passed, 0 skipped, 0 failed, 39 warnings.  An itemized run (`-o addopts= -rw`)
showed 40, all `PytestWarning: (rm_rf)` for stale
`%TEMP%\pytest-of-<user>\garbage-*` directories Windows could not remove (the
count keeps growing across runs: 21 in Phase 2.7, 31 in Phase 2.8); the
repository's `addopts` has `--disable-warnings`, which hides them under `-q`.
The geometry and fidelity files alone: 435 passed.  `ruff` is not installed in
the venv, so lint was not run.

### Corrections to Phase 2.8

* "Falls back to the unfiltered text" (unmappable page, unreadable box, empty or
  invalid page box) is replaced by section 1.
* "The page ends without a trailing newline" is replaced by section 3.
* "The other edges agree to within the 0.1 pt step of the sweep" is replaced by
  section 2.
* The Phase 2.8 timing (4.9x-12.5x) is replaced by section 5 for the same
  fixtures.

### Remaining limitations and untested scenarios

* `/Rotate 90` order and its missing hyphen flag: unresolved.
* The cost of the per-character path on pages with hidden text (6.6-9.9x).
* The check assumes bounded text never adds characters; unproved (Phase 3.0
  found sub-rectangle cases where it does, and blank-glyph cases where equal
  text hid a dropped blank); not
  contradicted.
* Untested: real-world PDFs, embedded, CID and vertical fonts, bidirectional
  mixes, OCR text layers, invisible text, `/UserUnit`, inherited zero-area
  CropBoxes, annotations, forms, very large pages.
* PyMuPDF differences that remain: same-baseline objects joined, runs of spaces
  collapsed, space-only lines dropped, expanded ligatures, a dropped genuine
  U+FFFE, a trimmed real space next to hidden text, and the glyph-dependent
  edge offsets of up to 1.7% of the font size.
* Failure policy: a page that cannot be filtered makes the pypdfium2 backend
  raise; the caller then uses pypdf.

The pypdfium2 backend remains an optional adapter and the production default
is PyMuPDF.  Recommended next phase: measure the per-character path on real
documents and decide whether to accept it or to spend effort on a proven
line-level shortcut; resolve or explicitly accept `/Rotate 90` separately.


## Phase 3.0 - Real-document validation and performance audit of the visible-page filter

Phase 3.0 is an audit.  No production code changed (`deeptutor/utils/pdf_text.py`
is byte-identical to Phase 2.9; `get_pdf_text_backend()` still returns
`PyMuPDFTextBackend`).  The only repository changes are this section, three
wording corrections in the Phase 2.9 section, and two tests in
`tests/utils/test_pdf_text_geometry.py` (class `TestPhase30AuditFindings`).
All measurement scripts live in the session scratchpad, not in the repository.

**Result in one paragraph.**  The real-document part of the audit is BLOCKED:
the repository contains no authorized real-world PDF.  On the synthetic and
repository-owned corpus, the bounded-text fast path gave the same output as the
per-character path on every natural page (143 of 143), and the 6.6-9.9x
slowdown reported in Phase 2.9 is arithmetically correct; it reproduced as
about 7-8x on the two 100-page workloads in this noisier environment.  The
audit also found two things Phase 2.9 did not know: (1) space glyphs have
sliver-sized character boxes, so the fast path and the per-character path can
disagree about blanks, and the per-character path can join two words (`aa bb`
becomes `aabb`) when a page edge crosses a baseline; (2) the pypdf fallback
branch of `document_extractor._extract_pdf` currently crashes with
`UnboundLocalError`, which hides a disclosure risk that would appear the moment
it is fixed.  Neither was fixed here.

### 1. Environment and method

Python 3.14.3, pypdfium2 5.14.0 (PDFium 156.0.8076.0), PyMuPDF 2.0 (MuPDF
1.28.5), pytest 9.1.1, Windows 11 (10.0.22621), Phase 2.0 venv.  HEAD
`a31d82624c27d75f4e771d4fcb78dce16470b383` (`v1.6.15`); `git status --short
--untracked-files=all` had the same 38 lines before the phase, nothing was
staged.  Nothing was installed, downloaded or searched outside the repository;
`develop/` was not read or listed.

### 2. Corpus and provenance

| Document | Class | Pages | Bytes | Page size | Rotation | Boxes | Fonts | Filtering relevant |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `tests/fixtures/lightrag_bridge/original.pdf` | Repository-owned test fixture; generated by `generate_original_pdf.py` with synthetic text, Apache-2.0 per the fixture README | 1 | 4,749 | 612 x 792 | 0 | own MediaBox, no CropBox | Helvetica, Helvetica-Bold, Times-Italic (Type1, not embedded) | no (nothing hidden) |
| `tests/fixtures/lightrag_bridge/mineru-v2-current/..._origin.pdf` | Repository-owned test fixture; the copy of the source PDF recorded by the MinerU capture (provenance JSON in the same folder) | 1 | 4,264 | 612 x 792 | 0 | own MediaBox, no CropBox | same three Type1 fonts | no |
| `tests/fixtures/pdf_text/persian_mixed.pdf` | Repository-owned test fixture generated locally in an earlier phase (see "Fixture provenance" above) | 1 | 82,247 | 595.32 x 841.92 | 0 | own MediaBox and CropBox | one embedded Type0 CIDFont | no |
| 25 hand-built PDFs (PyMuPDF) | Synthetic test documents | 1-100 | 0.9 KB - 3.6 MB | 595 x 842 | 0/90/180/270 | offset origins, own and inherited MediaBox/CropBox, zero-area, disjoint | Helvetica; embedded Type0 "Droid Sans Fallback" (PyMuPDF built-in) | yes |
| 80 seeded random pages (seed 3030) | Synthetic test documents | 80 x 1 | small | 4 sizes | random | random CropBox and rotation | Helvetica | yes |

No PDF of unknown provenance was used.  The lightrag fixtures contain only
synthetic text; the Persian fixture is synthetic text rendered with an embedded
font.  None is a real-world document, so **no result below is real-world
validation**.

### 3. Real-document validation: BLOCKED

Blocked because the repository has no tracked or documented real-world PDF with
known authorized use (three PDFs exist in total, all listed above).  No
filesystem-wide search was done and nothing was downloaded.  To unblock it the
owner must supply, or explicitly approve, PDFs that are authorized for this
use, preferably redacted or generated from non-confidential text, not personal
or confidential, and described by provenance in the form of the table above.  A
useful minimum set: one multi-page text document with justified columns and
line-end hyphens; one with embedded subset TrueType and CID fonts including a
right-to-left or CJK script; one with a CropBox smaller than its MediaBox or
content outside the page; one scanned page with an OCR text layer; one with
`/Rotate 90`; and one with a non-zero MediaBox origin.

### 4. Fast-path audit

**Method (scratchpad script `audit30.py`).**  For each page of the corpus, at
the effective page rectangle and at up to 40 derived rectangles (page box
inset or outset on each side by 0, up to 3 pt, or up to 60% of the page), read
the exact `get_text_range()`, the exact `get_text_bounded(rect)`, the
per-character filter and the real `_extract_page_text`.  An independent oracle
walks `FPDFText_GetCharBox` for every non-generated character and counts those
whose box does not overlap the rectangle, so "bounded text equals range text
but a character is outside" (a leak) is detectable.  Strings were compared
exactly; the only normalisation is the documented LF and single trailing
newline for page output, and the documented `U+0002` to `U+FFFE` substitution
for the bounded hyphen marker.  The 100-page documents were sampled (6 pages
each).

**Result at the real page rectangle** (143 pages with text and a non-empty
region, plus 2 pages with an empty region):

| Check | Result |
| --- | --- |
| Pages whose output was compared | 143 (42 took the fast path, 101 the per-character path) |
| `extract_text` output equals the per-character filter output | 143 of 143 |
| Fast-path pages whose output equals the unfiltered output | 42 of 42 |
| Per-character filter's "something is hidden" verdict equals the independent oracle's | 143 of 143 |
| Fast-path eligible but oracle finds a hidden character (leak) | 0 |
| Per-character path taken although nothing was hidden (conservative miss) | 0 |
| Per-character filter raised | 0 |
| Empty region with non-empty output | 0 of 2 |

**Result over 5,251 rectangle trials:**

| Check | Count |
| --- | --- |
| Bounded text equals range text | 737 |
| ... and the oracle finds nothing outside | 735 |
| ... but the oracle finds a character outside (**leak**) | **2** |
| Bounded text differs from range text | 4,514 (all with at least one character outside) |
| Bounded text is **not** a subsequence of range text | **367** |

**Findings.**

1. *Observed, synthetic corpus:* at the page rectangle the equivalence held on
   every audited page.  This is observed evidence, not a proof.
2. *Verified counter-example (blank glyphs):* both sweep leaks involve a
   `U+0020` glyph whose tight character box is a sliver about 0.01 pt high.
   PDFium's bounded text keeps such a glyph where the adapter's overlap rule
   drops it.  Every non-generated space glyph in every repository fixture and in
   the embedded CID font has a box at most 0.018 pt high (the Persian
   fixture's are zero-size), so this is the normal shape of a space, not an
   oddity of one font.
3. *Verified, targeted probe* (`probe30b.py`, synthetic `aa bb cc dd`, CropBox
   bottom edge swept from 297.0 to 303.0 pt in 0.05 pt steps across a 12 pt
   baseline): the fast path returned `aa bb cc dd` on all 121 pages, the
   per-character path returned `aabbccdd` on 60 of them, PyMuPDF returned
   `aa bb cc dd` on all 121.  A trailing space beside the right edge (130
   positions): the fast path kept it on 85 where PyMuPDF dropped it.  So the
   Phase 2.9 statement that output is identical with and without the check holds
   only for the fixtures it was tested on, and the "words are never joined"
   statement in the `_visible_line` docstring is false for this geometry.
4. *Verified:* bounded text is not always a subsequence of range text (367
   trials).  It happens where text objects overlap or interleave and where a
   hyphen marker is present (207 of 247 cases in a second probe), because PDFium
   splits and orders lines differently for a sub-rectangle.  In every observed
   case the strings then differed, so the fast path was refused; no case was
   observed where such a rearrangement produced an equal string.
5. *Not found:* any case where a non-blank character was kept by the fast path
   and dropped by the filter.  The new test
   `test_the_fast_path_never_adds_or_removes_anything_but_whitespace` pins that
   weaker invariant on the baseline sweep.

**Conditions: represented or not** (pages counted by the audit script):

| Condition | Represented? |
| --- | --- |
| Embedded font | yes: 3 pages (Persian fixture, 2 PyMuPDF CID pages) |
| CID (Type0) font | yes: same 3 pages; CJK/Hangul on 2, right-to-left script on 1 |
| Mixed text and non-ASCII Unicode | yes: 60 pages with non-ASCII text |
| Non-zero MediaBox or CropBox origin | yes: 64 pages |
| Inherited MediaBox / CropBox | yes: 4 / 4 pages in 2 documents |
| Page rotation | yes: 44 pages (90, 180, 270) |
| Hidden or clipped content | yes: 101 pages |
| No hidden content | yes: 42 pages |
| Empty visible intersection | yes: 2 pages (own zero-area CropBox, disjoint CropBox) |
| Line-end hyphens flagged by PDFium | yes: 57 pages; bounded text showed `U+0002` on 39 |
| Genuine `U+FFFE`, NUL-mapped glyphs | **no** (only the fakes in the Phase 2.8/2.9 tests) |
| Astral characters, ligature code points in extracted text | **no** (the CID fixture's extracted text contained none) |
| Vertical writing, vertical fonts | **no** |
| OCR text layer, invisible text render mode | **no** |
| `/UserUnit`, very large pages | **no** |
| Real-world documents | **no** (BLOCKED) |

### 5. Performance

**Methodology.**  Scratchpad `bench30.py`, one process, the same PDF bytes for
every path.  Four paths per workload: *range* (PDFium `get_text_range()` plus
the Phase 2.6 hyphen restore, the unfiltered path), *current* (the shipped
`Pypdfium2TextBackend.extract_text`), *forced* (the same backend with the
fast-path check disabled, so every page runs the per-character filter) and
*PyMuPDF* (production default, for scale).  Each repetition runs all four paths
once in rotating order, so machine drift hits them alike; medians over the
repetitions after the warm-up, with the page route counted in an untimed pass.
Output equality was checked on every workload.  "Chars" is the length of the
LF-normalised unfiltered text; the Phase 2.9 table counted `count_chars()`
instead (352,300 there against 346,500 here for the same 100-page fixtures; the
difference is the carriage returns).  The machine was not otherwise controlled:
other Python processes were running, and the unfiltered 100-page range path took
407 ms, 561 ms and 648 ms in three runs against 247 ms in Phase 2.9.  Compare
the ratios, not the absolute milliseconds.

| Workload (class) | Pages | Bytes | Chars | Pages: fast / per-char | Warm-up / reps | Range (ms) | Current | Forced | PyMuPDF | Current / range | Forced / range | Current equals forced | Current equals range |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| small 2 pages (synthetic) | 2 | 3,520 | 707 | 2 / 0 | 10 / 100 | 2.12 | 2.42 | 7.01 | 2.38 | 1.14x | 3.30x | yes | yes |
| `original.pdf` (repo fixture) | 1 | 4,749 | 193 | 1 / 0 | 10 / 300 | 3.62 | 3.68 | 5.11 | 4.42 | 1.02x | 1.41x | yes | yes |
| `persian_mixed.pdf` (repo fixture) | 1 | 82,247 | 158 | 1 / 0 | 10 / 300 | 2.39 | 2.36 | 3.55 | 2.91 | 0.99x | 1.48x | yes | yes |
| embedded CID font, visible (synthetic) | 1 | 3,569,385 | 79 | 1 / 0 | 5 / 40 | 25.18 | 25.00 | 25.14 | 5.28 | 0.99x | 1.00x | yes | yes |
| embedded CID font, off-page + crop (synthetic) | 1 | 3,569,549 | 107 | 0 / 1 | 5 / 40 | 18.18 | 19.58 | 19.30 | 3.91 | 1.08x | 1.06x | yes | no (hidden text removed) |
| hyphens, lower half cropped (synthetic) | 1 | 1,676 | 114 | 0 / 1 | 10 / 200 | 1.40 | 1.98 | 1.97 | 1.66 | 1.42x | 1.41x | yes | no (by design) |
| hidden mix (synthetic) | 1 | 1,444 | 78 | 0 / 1 | 10 / 300 | 1.51 | 2.02 | 2.03 | 1.78 | 1.34x | 1.35x | yes | no (by design) |
| 1 page, 70 lines, half cropped (synthetic) | 1 | 16,187 | 4,031 | 0 / 1 | 5 / 60 | 5.83 | 33.52 | 33.93 | 4.50 | 5.75x | 5.82x | yes | no (by design) |
| 20 pages visible (synthetic) | 20 | 273,287 | 69,300 | 20 / 0 | 3 / 21 | 74.80 | 81.60 | 569.62 | 59.06 | 1.09x | 7.62x | yes | yes |
| 100 pages visible (synthetic) | 100 | 1,373,312 | 346,500 | 100 / 0 | 3 / 15 | 406.54 | 492.01 | 3,055.12 | 285.45 | 1.21x | 7.51x | yes | yes |
| 100 pages, lower half cropped (synthetic) | 100 | 1,375,612 | 346,500 | 0 / 100 | 3 / 15 | 336.49 | 2,648.04 | 2,568.80 | 212.65 | 7.87x | 7.63x | yes | no (by design) |
| 100 pages, 5 of 6 lines off-page (synthetic) | 100 | 1,375,578 | 346,500 | 0 / 100 | 3 / 15 | 324.57 | 2,579.81 | 2,737.83 | 173.47 | 7.95x | 8.44x | yes | no (by design) |

Repeats of the four large workloads (current / range): 100 pages visible 1.21x,
1.02x, 1.11x; lower half cropped 7.87x, 8.00x, 7.50x; five of six lines off-page
7.95x, 7.39x, 6.84x; the single 70-line page 5.75x, 6.03x and 12.62x (the last
run had a 514 ms outlier and is not representative).  Wherever a page had hidden
text, *current* and *forced* were within about 10% of each other (32% in the
noisy run), so the per-character path is the whole extra cost there.  On the
20- and 100-page visible documents the fast path cut the forced-path time by 84
to 86%.

Historical Phase 2.9 results, unchanged: 2 pages 1.6 / 7.3 / 1.6 ms (range /
2.8 / 2.9); 100 pages visible 247 / 2,954 / 249; 100 pages lower half cropped
235 / 3,117 / 1,991; 1 page 70 lines cropped 4.6 / 40.7 / 30.4; 100 pages five
of six lines off-page 249 / 3,555 / 2,454.  They are synthetic, single-machine
numbers and are not real-document results.

*Observed, synthetic and repository-owned fixtures only:* the fast path costs
about 0 to 20% over the unfiltered path; the per-character path costs about 5.8
to 8.4 times the unfiltered path on the three larger hidden-text workloads (1.1
to 1.4x on single tiny pages, where fixed costs dominate).  Against PyMuPDF
(scale only), the shipped pypdfium2 path ranged from 0.8x (faster) on the two
tiny repository fixtures through 1.4 to 1.7x slower on the 20- and 100-page
visible documents, to 4.7 to 5.0x slower on the 3.5 MB embedded-font page, and
7 to 15x slower on the three larger workloads where hidden text forces the
per-character path (1.1 to 1.2x on the single tiny pages).

### 6. Profiling (unchanged implementation)

Scratchpad `prof30.py` and `prof30b.py`, standard-library `time` and `cProfile`
only.

**Stage timing, median of 7 runs of the whole extraction work:**

| Stage | 100 pages visible | 100 pages lower half cropped | 1 page, 70 lines, cropped |
| --- | --- | --- | --- |
| `get_textpage` (PDFium text layout) | 307 ms, 54.1% | 306 ms, 7.5% | 3.3 ms, 7.3% |
| `get_page` | 183 ms, 32.2% | 191 ms, 4.7% | 3.4 ms, 7.4% |
| bounded-text check | 32.8 ms, 5.8% | 29.1 ms, 0.7% | 0.29 ms, 0.6% |
| `get_text_range` | 7.8 ms, 1.4% | 7.5 ms, 0.2% | 0.07 ms, 0.2% |
| `_visible_region` | 5.2 ms, 0.9% | 6.4 ms, 0.2% | 0.06 ms, 0.1% |
| open / close document and pages | 24.5 ms, 4.3% | 33.7 ms, 0.8% | 0.7 ms, 1.5% |
| hyphen restore (fast path) | 0.26 ms | not run | not run |
| per-character filter incl. line cleanup | not run | 3,494 ms, 85.7% | 37.4 ms, 81.4% |
| `_finish_page_text` | 1.9 ms | 0.8 ms | 0.01 ms |

On fully visible pages the cost is PDFium's own page load and text layout; the
check adds about 6%.  On pages with hidden text the per-character filter is 82
to 86% of the total.

**Where the per-character time goes** (one page, 3,523 text positions, isolated
per-call timing with the empty-loop cost removed): `GetCharIndexFromTextIndex`
2.08 us, `GetTextIndexFromCharIndex` 2.01 us, `IsGenerated` 1.68 us (598 calls),
`GetCharBox` 3.17 us (2,925 calls); together 7.0 us per position, 24.7 ms.  The
whole filter measured 33.7 ms (9.6 us per position), so Python loop logic,
argument marshalling and line assembly are the remaining 26.7%.  The 70-line
page gave the same picture (6.8 of 9.0 us, 25.2% residual); on the tiny CID page
fixed costs dominate (4.0 of 9.5 us, 58% residual).  `cProfile` agrees (profile
overhead inflates the Python parts): `_filter_to_visible` own time 5.10 s of
6.31 s; 1,106,001 calls to the pypdfium2 `_as_parameter_` property (0.25 s);
340,500 `math.isfinite` calls (0.12 s); `_visible_line` 6,000 calls (0.03 s).
The 135x seen when comparing the filter with `get_text_range` + bounded text +
hyphen restore on one page excludes loading the page; the end-to-end figure is
the 5.8 to 8.4x above.

**Candidates, none implemented and none validated:**

1. Pass the raw text-page handle to the four ctypes calls instead of the wrapper
   (avoids one Python property call per ctypes call).  Measured on the same
   page and calls: 34.5 ms to 30.8 ms, 10.6% of the four-call loop, identical
   returned values.  Not an order-of-magnitude gain.
2. Fewer calls per character (for example skipping the
   `GetTextIndexFromCharIndex` round trip when positions are provably
   identical): the Phase 2.9 reason for rejecting it still stands, and it would
   remove at most about 2 of 9.6 us.
3. A line-level or page-level shortcut for pages that are partly hidden: needs a
   proven invariant; the blank-glyph finding shows how an unproven one fails.
4. Anything that reads the page box instead of the characters: rejected in
   Phase 2.9 for leaking risk.

Per-character PDFium calls dominate the filtered path (73% by isolated timing),
but the saving from verified micro-changes is roughly 10 to 25%, not the factor
of 7 to 8 that separates it from the fast path.

### 7. Phase 2.9 ratio audit and wording corrections

Recomputed from the Phase 2.9 table, which is the authoritative record:

| Fixture | Range | 2.8 | 2.9 | 2.9 / range | 2.8 / range | 2.8 / 2.9 | Time saved vs 2.8 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2 pages | 1.6 ms | 7.3 | 1.6 | 1.00x | 4.56x | 4.56x | 78.1% |
| 100 pages, nothing hidden | 247 | 2,954 | 249 | 1.01x | 11.96x | 11.86x | 91.6% |
| 100 pages, lower half cropped | 235 | 3,117 | 1,991 | 8.47x | 13.26x | 1.57x | 36.1% |
| 1 page x 70 lines, half cropped | 4.6 | 40.7 | 30.4 | 6.61x | 8.85x | 1.34x | 25.3% |
| 100 pages, 5 of 6 lines off-page | 249 | 3,555 | 2,454 | 9.86x | 14.28x | 1.45x | 31.0% |

* **The "6.6-9.9x" statement is correct.**  Three workloads contain hidden text:
  8.47x, 6.61x and 9.86x.  The 8.5-9.9x range is what the two 100-page workloads
  give alone; the 6.6x comes from the 70-line page, which the Phase 2.9
  summary table in the hand-off message left out.  No measured value was
  changed.
* "Pages with hidden text improved by 25-36%" is also correct (25.3%, 31.0%,
  36.1%), and the "2.9 / 2.8" column of the Phase 2.9 table (0.22, 0.08, 0.64,
  0.75, 0.69) matches the division above.
* **Wording corrected, results untouched.**  The Phase 2.9 text calls the
  bounded-text equality a "proof".  What exists is experimentally supported
  evidence: 43,308 glyph-position comparisons plus this audit's 143 natural
  pages and 5,251 rectangle trials, with a verified counter-example (section 4)
  that concerns blank glyphs.  Three places in the Phase 2.9 section were edited
  to say so (the summary table row, the heading of optimization item 1, and the
  limitations bullet).  The code (the `_all_text_inside` docstring, the word
  "proof" in comments and test names) was deliberately not changed in this
  phase.

### 8. Empty and invalid geometry; fallback safety

*Verified by the existing regression tests and by this audit's probes:*

* A valid empty visible region (CropBox disjoint from, or only touching, the
  MediaBox; own CropBox with no area) returns `""` and does not read the text.
  PyMuPDF and the adapter both returned `""` on the own zero-area and the
  disjoint fixtures.
* An unreadable page box, a non-finite or inverted box, an unmappable text
  position and an unreadable character box raise `PdfTextExtractionError`; text
  is never returned unfiltered on a guess.  These cases cannot be expressed in a
  PDF that PDFium opens, so they are covered by the fakes in the Phase 2.8/2.9
  tests (`TestPhase29PageRegion` 23, `TestPhase29UnreliableMapping` 8,
  `TestPhase28ResourceSafety` 5), all passing in this run.
* The text page, page and document are closed on success and on each forced
  failure path (same tests).

*New finding, observed:* a zero-area CropBox inherited from the `/Pages` node
is treated differently from the same CropBox set on the page.  On the page it
gives `""` in both engines.  Inherited, the adapter returns the page text
(PDFium shows the MediaBox) while PyMuPDF returns `""`, because
`get_cropbox(fallback_ok=False)` reports nothing for an inherited box.
Non-zero inherited MediaBox and CropBox behaved correctly in the audit.  This
needs an owner decision; nothing was changed.

*Fallback safety, observed:* `document_extractor._extract_pdf` catches
`PdfTextExtractionError` (and any other exception) from the selected backend,
logs a warning and falls back to pypdf, which has no visible-page filter.
Verified directly: pypdf returns the off-page words of the hidden-text fixture,
and 3,464 characters against the adapter's 2,071 for a half-cropped page.  So
for a future configuration that selects Pypdfium2, a geometry failure would
reintroduce unfiltered text.  This is a **risk requiring a separate decision**
(for example failing closed instead of falling back).  It is not new to
Pypdfium2: the same fallback sits behind the PyMuPDF default.

*New defect, verified, outside this phase's scope:* the fallback branch does not
currently work.  The working-tree `_extract_pdf` assigns `PdfReader` and
`_PypdfNotDecryptedError` without the `global PdfReader,
_PypdfNotDecryptedError` statement that HEAD has (the Phase 1.4 pilot edit
removed it together with the PyMuPDF code), so the fallback raises
`UnboundLocalError: cannot access local variable 'PdfReader'` instead of
reading with pypdf.  No test covers the PDF fallback.  Today this fails closed
(no text is disclosed, but the extraction fails with an unexpected exception
type); fixing it without deciding the fallback policy would make the disclosure
above live.  The fix and the policy should be decided together.

### 9. Rotation

`/Rotate 90` line order and its missing hyphen flag remain unresolved and out of
scope.  The audit contained 44 rotated pages: on every one the per-character
filter's hidden-or-not verdict matched the independent oracle and the output
order is PDFium's own (nothing in the filter reorders).  No reversal or
reading-order logic was added, and no number above depends on rotated pages.

### 10. Tests

Two tests were added to `tests/utils/test_pdf_text_geometry.py`
(`TestPhase30AuditFindings`), deterministic, built in memory, no personal
content:

* `test_the_fast_path_never_adds_or_removes_anything_but_whitespace` (passes):
  61 pages with a CropBox edge sweeping across a baseline; the fast path and the
  forced per-character path agree once blanks are ignored.
* `test_words_stay_apart_when_only_their_space_glyph_is_outside_the_page_box`
  (`xfail(strict=True)`): the same sweep with off-page text forcing the
  per-character path; asserts that words are not joined.  It fails today, as
  recorded (checked with `--runxfail`: `assert not True`), and becomes a failure
  when the defect is fixed, which forces removal of the marker.  An xfail is
  neither a skip nor a pass.

Command and result:

```
PYTHONDONTWRITEBYTECODE=1 pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_pdf_text_geometry.py tests/utils/test_pdf_text_fidelity.py tests/utils/test_document_extractor.py
```

Run with the Phase 2.0 venv interpreter (`python -m pytest`): exit 0, 502 passed,
1 xfailed, 0 skipped, 0 failed, 47 warnings (49 in a repeat with `-rw`), every
one `PytestWarning: (rm_rf)` about stale temporary pytest directories; the count
grows with each run on this machine.  An earlier draft of the first test failed
on its own non-vacuity guard and was corrected before the final run.  `ruff` is
not installed in the venv; lint was not run.

### 11. Verified, observed, inferred, blocked and untested

* **Verified (reproducible here):** the section 4 counts; the baseline sweep
  probe; the sliver height of space-glyph boxes in all fixtures; the stage and
  per-call timings; the ratio arithmetic; the empty-region and error contract
  through the tests; the pypdf output on the hidden-text fixture; the
  `UnboundLocalError`; the inherited zero-area CropBox divergence.
* **Observed, fixture-specific:** all performance numbers; the 7 to 8x
  per-character cost; the 0 to 20% fast-path cost; equality on 143 natural pages.
* **Inference:** that real documents with a crop through a text line would show
  the word-joining defect; that the fast-path equality probably holds for
  ordinary fully visible pages of other fonts; that a raw-handle change would
  keep its roughly 10%.
* **Blocked:** every real-document test.
* **Untested:** genuine `U+FFFE` and NUL-mapped glyphs in a real PDF, astral and
  ligature text through a real PDF, vertical text, OCR layers, invisible text,
  `/UserUnit`, large pages, annotations and forms, non-blank zero-size glyphs
  (combining marks, joiners), other PDFium versions.

### 12. Recommendation

Do not optimize the filtered path further yet.  The measured ceiling for safe
micro-changes is about 10 to 25% on a 7 to 8x slowdown, the real cost on real
documents is unknown, and an unproven shortcut would repeat the blank-glyph
mistake.  Next, in this order and each as its own phase: (1) decide the policy
for blank glyphs (judge a space by its neighbours or by a loose box, keep
PyMuPDF parity as the acceptance test, remove the strict xfail) and the
inherited zero-area CropBox rule; (2) decide the fallback policy for a selected
Pypdfium2 backend and fix the missing `global` statement in `_extract_pdf`
together with a fallback test; (3) supply approved real PDFs and repeat sections
4 and 5 on them; (4) handle `/Rotate 90` with an explicit specification.

## Phase 3.1 - Repair of the PDF extraction fallback; fail-closed failure semantics

Status: implemented in `deeptutor/utils/document_extractor.py`, covered by 11
new tests in `tests/utils/test_document_extractor.py`.  `deeptutor/utils/pdf_text.py`,
both adapters, `get_pdf_text_backend()` (still `PyMuPDFTextBackend`) and every
dependency declaration are unchanged.

Observed behavior, implemented policy and untested assumptions are labelled as
such below.  Nothing here claims that PDF extraction is safe for all documents.

### 1. The defect (observed)

`_extract_pdf` ended with a pypdf fallback that assigned `PdfReader` and
`_PypdfNotDecryptedError`.  HEAD declared them with
`global fitz, PdfReader, _PypdfNotDecryptedError`.  The Phase 1.4 pilot edit
rewrote the top of the function and dropped that line.  Python decides scope per
function at compile time: any assignment to a name that is not declared `global`
makes the name local for the whole function.  The fallback therefore read
`PdfReader` (the `if PdfReader is _NOT_LOADED:` test) before its own assignment
and raised `UnboundLocalError: cannot access local variable 'PdfReader'`.

Execution path (reproduced): the selected backend raises (any exception other
than `CorruptDocumentError`) -> `result = None` -> the code reaches
`if PdfReader is _NOT_LOADED:` -> `UnboundLocalError`.  The error was not caught
(it is raised outside the `try`), so callers received a raw `UnboundLocalError`
instead of `CorruptDocumentError`.  No existing test reached this branch.

Restoring only the `global` line would have turned that crash into a silent
disclosure path: pypdf `extract_text()` returns every text object in the content
stream, including text outside the visible page box (Phase 3.0 measured 3,464
characters from pypdf against 2,071 from the adapter on a half-cropped page).
`PyMuPDFTextBackend` (`page.get_text()`) and `Pypdfium2TextBackend` return only
the visible part.  A fallback to pypdf therefore changes what the caller receives.

### 2. Policy (implemented)

Decision, following the owner's rules for this phase: **no fallback is retained**.

| Primary-backend outcome | Result now |
| --- | --- |
| Success | Unchanged: `--- Page N ---` blocks, image markers, summary note. |
| `CorruptDocumentError` (encrypted, password-protected) | Propagated unchanged: same object, same message. |
| `PdfTextExtractionError` (unreadable file, unavailable or malformed page box, unreliable character mapping) | `CorruptDocumentError("<file>: failed to read PDF (<detail>)")`, original error as `__cause__`. |
| Any other `Exception` from the backend | Same `CorruptDocumentError`, original as `__cause__`. |

Rationale: the retained-fallback test was "can the fallback be shown to meet the
same visible-page contract?".  pypdf cannot.  Its output depends on the content
stream, not on the page box, so no failure condition can be identified in which
its text is known to be visible text only.  Any conditional fallback would have
to prove that the document has no hidden or off-page text, which is exactly what
the failing backend could not establish.  Building a visibility-aware pypdf
reader is a new extractor and is out of scope.

The exception type is the public contract that already existed: a PDF that
could not be read ended as `CorruptDocumentError("... failed to read PDF ...")`
at HEAD as well, so callers of `extract_text_from_bytes` (the isolated worker,
document records, the co-writer converter, the IMA media path) see the type they
already handle.  Encryption is not relabelled: the encrypted path still carries
`"... is encrypted and cannot be read"`.

Logging: one `WARNING` with the filename and the exception class name only.  The
previous message interpolated the exception text and announced a fallback.  No
page text is logged.  The `CorruptDocumentError` message keeps the backend's
detail string (`failed to read PDF (<detail>)`) exactly as HEAD did; it comes
from the PDF library, not from page text.

### 3. Code changes

- `_extract_pdf`: the `PdfTextExtractionError` and generic `except` branches that
  set `result = None` are replaced by one `except Exception` that raises
  `CorruptDocumentError(...) from exc`.  The pypdf block (lazy import, `None`
  check, reader loop, encryption mapping) is deleted.  With it gone there is no
  assignment to `PdfReader` inside the function, so the scope question no longer
  exists; a `global` line would have been dead code.
- Removed the module globals `PdfReader` and `_PypdfNotDecryptedError`
  (`fitz`, `DocxDocument`, `load_workbook`, `PptxPresentation` are untouched).
  Nothing in the repository referenced them; a test asserts they are gone.
- The success path is the previous code, dedented one level.  A diff against the
  pre-edit file shows only the failure handling changed.
- `pypdf` stays in the dependency files unchanged: other modules use it (MinerU
  slicing and normalization).
- The file keeps its CRLF line endings.

### 4. Tests (`tests/utils/test_document_extractor.py::TestExtractPdfFailsClosed`)

All tests call `extract_text_from_bytes`.  The fixture is a synthetic in-memory
PDF whose CropBox covers the top half: `VISIBLESENTINEL` inside, `OFFPAGESENTINEL`
below.  Backends are substituted only to force a deterministic failure.

| Test | Expected observable result |
| --- | --- |
| `test_premise_pypdf_returns_the_off_page_text` | Plain pypdf returns both sentinels (the premise of the leak). |
| `test_default_backend_returns_only_visible_text` | Default backend: visible sentinel present, off-page absent. |
| `test_pypdfium2_backend_returns_only_visible_text` | Selected Pypdfium2: same. |
| `test_backend_failure_raises_corrupt_and_never_reads_with_pypdf` (3 params: `PdfTextExtractionError`, `RuntimeError`, `ValueError`) | Exactly `CorruptDocumentError` (never `UnboundLocalError`), `__cause__` is the original, filename kept, no sentinel in the message, zero `pypdf.PdfReader` constructions. |
| `test_real_pypdfium2_geometry_failure_leaks_nothing_and_closes_the_document` | Real `Pypdfium2TextBackend`, real page-box failure injected at `_visible_region`: `CorruptDocumentError` caused by `PdfTextExtractionError`, `PdfDocument.close` called, zero pypdf reads, no sentinel in the message or in the captured log. |
| `test_default_backend_open_failure_raises_corrupt_and_never_reads_with_pypdf` | `fitz.open` failing inside the real default backend: `CorruptDocumentError`, zero pypdf reads. |
| `test_encrypted_error_from_the_backend_is_propagated_unchanged` | The same exception object is re-raised; message not relabelled; zero pypdf reads. |
| `test_encrypted_pdf_through_pypdfium2_keeps_the_encrypted_message` | AES-256 PDF through Pypdfium2: `CorruptDocumentError` matching "encrypted and cannot be read". |
| `test_the_module_no_longer_carries_the_pypdf_fallback_state` | `PdfReader` and `_PypdfNotDecryptedError` are not module attributes. |

No existing test was changed, weakened, deleted or marked xfail.  The existing
`TestExtractPdf` (minimal PDF, page order, encrypted PDF) and
`TestFailureModes.test_pdf_magic_mismatch` still pass unchanged.

Mutation evidence (scratch copies, restored afterwards; the file was verified
byte-identical to the fixed version):

- Against the pre-fix file, 6 of the new tests fail; five of them with
  `UnboundLocalError: cannot access local variable 'PdfReader'`.
- With the fix replaced by "return plain pypdf text on any backend failure", 5
  of the new tests fail (the three parametrized failure tests, the real-Pypdfium2
  test and the default-backend open-failure test).  A sentinel-only assertion
  would not have caught that, which is why the tests also count pypdf reader
  constructions.

### 5. Effect on document classes

| Class | Before (working tree) | Now |
| --- | --- | --- |
| Encrypted, no empty password | `CorruptDocumentError` ("encrypted") | Same. |
| Not a PDF (bad magic) | `CorruptDocumentError` from `_check_magic` | Same. |
| Backend cannot open or parse the PDF | Raw `UnboundLocalError` | `CorruptDocumentError` ("failed to read PDF"). |
| Pypdfium2 selected, page box or character mapping unusable | Raw `UnboundLocalError` | `CorruptDocumentError`, no text returned. |
| Valid PDF, success | Unchanged | Unchanged. |

HEAD itself differed: any PyMuPDF failure fell back to pypdf, which could
extract text from some files PyMuPDF rejected (and from hidden regions).  That
behavior is intentionally not restored.

### 6. Compatibility trade-offs

- A PDF that the selected backend cannot read, but that pypdf could read, is now
  rejected with `CorruptDocumentError`.  Previously (HEAD) it would have been
  extracted.  The size of this group on real files is unknown (untested; no
  authorized real PDFs, see the Phase 3.0 section 3).  Such files can be
  recovered by re-saving them with a PDF tool.
- Failure is now visible to the user as an unreadable file rather than text that
  might contain hidden content.  This is the owner's stated preference.
- The log line no longer includes the backend exception text.

### 7. Verified, observed, inferred, untested

- Verified by tests: the `UnboundLocalError` is gone; unfiltered pypdf text is not
  returned after a backend failure in the synthetic off-page case; encrypted
  errors keep their meaning; the Pypdfium2 document handle is closed on the
  failure path; success output is unchanged.
- Observed: pypdf returns the off-page sentinel on the same bytes; PyMuPDF and
  Pypdfium2 do not.
- Inferred: with no pypdf call anywhere in `_extract_pdf`, no backend failure can
  surface pypdf text.  This rests on a code reading plus the zero-call assertions
  in the tests, not on a proof.
- Untested: real-world PDFs; files PyMuPDF cannot open but pypdf can; behavior
  under memory exhaustion or timeouts in the isolated worker; the other PDF
  readers outside `_extract_pdf` (`deeptutor/reading/extract.py` has its own
  `_extract_pdf`, which was not reviewed in this phase).
- A synthetic sentinel test does not establish safety for all PDF structures.

### 8. Execution

Interpreter: `C:/Users/h.behtooei/AppData/Local/Temp/opencode/deeptutor-phase2-venv` (Python 3.14.3).

```
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_pdf_text_geometry.py tests/utils/test_pdf_text_fidelity.py tests/utils/test_document_extractor.py
```

Result: exit 0, 513 passed, 1 xfailed (the strict Phase 3.0 blank-glyph xfail,
still failing for its original reason), 0 failed, 0 skipped, 0 xpassed.  Phase 3.0
was 502 passed; the difference is the 11 new tests.  `tests/utils/test_document_extractor.py`
alone: 61 passed.  Warnings: 53 (54 when the `--disable-warnings` addopt is
overridden for diagnosis), all `PytestWarning: (rm_rf)` about stale pytest
temporary directories; none comes from this change.  `ruff` is not installed, so
no lint was run.

### 9. Deferred

Unchanged from Phase 3.0 and not addressed here: the blank-glyph policy at page
boundaries (strict xfail), the inherited zero-area CropBox divergence, `/Rotate
90` ordering, real-document validation, per-character filter cost, and the
default backend switch.  Not claimed: production readiness, real-world
compatibility, or safety of any other PDF path in the repository.

### 10. Recommendation

Next phase: the blank-glyph policy and the inherited zero-area CropBox rule
(Phase 3.0 recommendation 1), with PyMuPDF parity as the acceptance test.  Before
selecting Pypdfium2 as the default, review `deeptutor/reading/extract.py` and the
other PDF readers for the same hidden-text exposure.

## Phase 3.2 - PDF reader surface audit and vertical-text scope decision

Status: audit only.  No production code, test, dependency or deployment file was
changed; this section is the only repository change.  Evidence labels used below:
**Verified (code)** = read in the tracked source; **Verified (probe)** = measured
with a scratchpad script on synthetic in-memory PDFs; **Inferred**; **Risk**;
**Untested**.  Nothing here claims application-wide PDF safety.

### 1. Method and limits

- Scope: `git grep` over tracked `deeptutor/`, `deeptutor_cli/` and `scripts/` for
  PyMuPDF/`fitz`, pypdfium2, `pypdf`, `pdfplumber`, `pdfminer`, PyPDF2 and the
  optional parser engines, then a read of every call site that touches PDF bytes.
  `develop/` was not read or listed.  Untracked files (`pdf_text.py`) are the
  Phase 1.4 to 3.1 work already known.
- Probes (scratchpad, not in the repository): `probe32.py` (which reader returns which
  kind of text) and `probe32b.py` (what the KB loader does after a fail-closed
  parse).  Both use synthetic PDFs only.
- Installed in the test environment: PyMuPDF, pypdfium2, pypdf, pymupdf4llm,
  pdfplumber, pdfminer, PyPDF2.  **Not installed:** liteparse, docling, markitdown,
  MinerU, Tika client.  Those engines could only be read, not executed.

### 2. Inventory of PDF-reading paths

"Adapter" means `get_pdf_text_backend()` (default `PyMuPDFTextBackend`).  Only the
first group uses it.

**A. Through the common adapter (`document_extractor._extract_pdf`)**

| Path | Callers | Notes |
| --- | --- | --- |
| `extract_text_from_bytes` / `_path` / `_path_isolated` | chat attachments (`extract_documents_from_records`), KB file-preview text (`knowledge.py` file-preview-text), topic grounding (`topic_generation._ground_file_source`), artifact preview text (`artifact_attachments`), IMA media (`ima/media.py`), co-writer converter, `runtime/worker_tasks.py` | Visible-page text only (page box, see section 3).  Phase 3.1: any failure raises `CorruptDocumentError`; no second parser.  Also calls `extract_pdf_images` (images only, PyMuPDF, errors swallowed there). |
| `TextOnlyParser` (parse engine `text_only`, the **default** engine) | `get_parse_service().parse` for chat PDFs (`attachment_parsing`) and KB indexing (`LlamaIndexDocumentLoader`) | Runs the previous row in an isolated worker, writes Markdown.  Worker errors become `ParserError` (the exception class is lost, see section 4). |

**B. Direct PyMuPDF text readers that bypass the adapter**

| Path | Call | Page handling | Errors |
| --- | --- | --- | --- |
| `reading/extract.py::_extract_pdf` (immersive reading ingest) | `page.get_text()` | PyMuPDF default clipping to the page; no sort | `ReadingError("failed to read PDF (...)")`; encrypted -> `ReadingError`; no fallback. |
| `services/rag/source_pages.py::build_pdf_documents` (KB page documents) | `page.get_text(sort=True)` as the native text; parser block text preferred when a parser supplies located blocks | PyMuPDF clipping; sorted | `pymupdf.FileDataError`/`OSError` -> `SourcePageError` (document skipped); encrypted -> `SourcePageError`. |
| `learning/lesson_evidence.py::_enrich_pages` | `get_text(sort=True)` on the retrieved page | same | `RuntimeError`/`ValueError` -> `LessonUnavailable`. |
| `services/research/primitives.py::read_pdf` (arXiv PDFs downloaded from the network) | `page.get_text()` | same; 4,000 chars per page, 36,000 total | open failure -> `ResearchError`; other `fitz` errors are not mapped. |
| `services/rag/source_visuals.py` (page images, figure discovery) | renders `sheet.rect`; `get_text("text", clip=clip)` for the crop, `get_text()` for context and figure-reference search | explicit clip to the page rect | `ValueError` with a generic message. |

**C. PDF libraries used for something other than reading text**

| Path | Use |
| --- | --- |
| `utils/document_images.py::extract_pdf_images` | embedded raster images; all errors swallowed (empty result). |
| `reading/export.py`, `reading/page_render.py` | write annotations; render a page and count drawings.  No text. |
| `services/parsing/engines/mineru/normalization.py` | inspects pages with PyMuPDF (`get_text().strip()` only as an emptiness test, skips rotated and CropBox pages) and, for tiny scans, scales pages with `pypdf` into a temporary upload copy.  No text is returned. |
| `services/parsing/engines/mineru/cloud.py` | `pypdf.PdfReader` for page count and slicing.  No text. |
| `services/office_preview.py` | LibreOffice produces a PDF; only `%PDF-` and size are checked. |
| `file_routing.py`, `document_validator.py`, `visual_coverage.py`, `pageindex/pipeline.py`, `exercise_lookup.py` | extension routing, size limits, bookkeeping, or reads of already-parsed output.  No PDF reading. |

**D. Optional configured parser engines** (Settings, Document Parsing; the default is
`text_only`): MinerU (cloud and local), Docling, MarkItDown, LiteParse, Tika,
PyMuPDF4LLM.  They own extraction for chat PDFs and KB indexing when selected.
Their page-box handling is outside this repository's code; only PyMuPDF4LLM could
be run here (section 3).

**E. Agent-side guidance:** `deeptutor/skills/builtin/pdf/SKILL.md` tells the agent to
extract text with `pdfplumber` or `pypdf` (and mentions `fitz`).  This is model-written
code run through the `exec` tool, not product extraction, but it is reachable whenever
`exec` and the skill are mounted for a turn.

**Verified (code):** no tracked product code calls `pypdf` `extract_text()` any more;
`pypdf` remains only for page counts, slicing and scaling (rows above).  No tracked code
uses `pdfplumber`, `pdfminer` or PyPDF2.

### 3. Hidden-text and fallback findings

**What "visible" means in practice (Verified, probe).**  One synthetic page with eight
sentinels, read by each reader (`probe32.py`).  Result for the page with a CropBox
covering the top half (OFFCROP lies below it, OFFMEDIA outside the MediaBox):

| Reader | Text found |
| --- | --- |
| PyMuPDF `get_text()`, `get_text(sort=True)`, `get_text(clip=page.rect)` | VISIBLE, INVISIBLE, WHITE, COVERED, TINY |
| `PyMuPDFTextBackend` | same |
| `Pypdfium2TextBackend` | same |
| PyMuPDF4LLM `to_markdown` | VISIBLE, COVERED |
| `pypdf extract_text` (the removed fallback) | all eight, including OFFCROP and OFFMEDIA |
| `pdfplumber extract_text` (the builtin skill's tool) | all eight |

INVISIBLE is render mode 3 (the normal OCR text layer), WHITE is a white fill on a
white page, COVERED sits under a white rectangle, TINY is 0.5 pt, CLIPPED is inside a
1x1 pt clipping path.  Without a CropBox, OFFCROP is inside the MediaBox and every
primary reader returns it, as expected.  Findings:

1. **F1 (Verified, probe).**  The visibility contract of every primary reader (adapter
   and direct PyMuPDF paths alike) is the **page box only**.  White, covered and tiny
   text is returned by all of them; render-mode-3 text is returned because it is how OCR
   layers work.  A document can therefore carry text that a human never sees and that
   reaches the model (chat attachment, KB, research PDF).  Whether to extend "visible"
   beyond the page box is an open product decision, not a regression.
2. **F2 (Verified, probe).**  PyMuPDF4LLM, the one optional engine that could run,
   dropped INVISIBLE, WHITE and TINY text but kept COVERED, and printed a "RapidOCR is
   missing" notice.  On a scanned PDF with an OCR text layer it would therefore return
   nothing without a separate OCR engine (the loader's OCR fallback, F4, exists for
   this).  Synthetic page only.
3. **F3 (Verified, probe).**  Without a CropBox the Pypdfium2 adapter returned CLIPPED
   text that PyMuPDF did not.  It is a reader difference unrelated to page boxes; the
   adapter is not the default.
4. **F4 (Verified, code and probe): a secondary parser runs after a fail-closed parse.**
   `LlamaIndexDocumentLoader._parse_document` returns `("", [], "")` when the active engine
   raises `ParserError`.  `TextOnlyParser.parse` converts every worker failure, including
   the Phase 3.1 fail-closed `CorruptDocumentError` and encrypted PDFs, into
   `ParserError`.  `load()` then treats an empty PDF result as a scanned PDF and calls
   `_parse_document(..., LiteParse)`.  `probe32b.py` showed the engine calls `[None,
   'liteparse']` and a document built from the fallback engine's text.  This bypasses the
   Phase 3.1 policy whenever LiteParse is installed (it is optional and was not
   installed here), so whether it exposes off-page text is **Untested**: LiteParse's
   page-box behavior is unknown.  The same path logs "the active document-parsing engine
   could not handle it ... Change the engine in Settings", which misdescribes an
   encrypted or unreadable file.  This path pre-dates Phase 3.1.
5. **F5 (Verified, code).**  Phase 3.1 protects only callers of `document_extractor`.
   Reading ingest, KB page documents, lesson evidence, research and source visuals open
   PDFs with PyMuPDF themselves, so (a) switching `get_pdf_text_backend()` to Pypdfium2
   would change none of them, (b) the same page can reach different features with
   different text (adapter text is unsorted; `build_pdf_documents` and lesson evidence
   use `sort=True`), and (c) for the default engine the KB page text comes from native
   PyMuPDF while the adapter still runs first, so a fail-closed adapter would block
   indexing of a PDF that native PyMuPDF could read.  This matters before Pypdfium2
   becomes the default.
6. **F6 (Verified, code).**  In chat, the configured engine's output replaces the native
   text whenever it succeeds (`attachment_parsing`); native text is used only when the
   configured engine fails.  That is by design, but it means the visible-page contract of
   MinerU, Docling, MarkItDown, LiteParse and Tika is whatever those engines do.
   **Untested** here.  With the default engine the PDF is also extracted twice per chat
   turn (once in process, once in the worker).
7. **F7 (Risk).**  `research.read_pdf` feeds text from PDFs fetched from the network into
   an LLM context, and F1 shows white or tiny text is returned.  Hidden-text prompt
   injection is plausible; this phase did not test a model's reaction.
8. **F8 (Verified, code).**  No other path catches an extraction error and returns partial
   or stale text: `reading`, `source_pages`, `lesson_evidence` and `research` raise their
   own errors; `extract_pdf_images` swallows image errors but returns no text.
9. **F9 (Risk).**  CropBox inheritance and blank glyphs (Phase 3.0 findings) concern the
   Pypdfium2 adapter only; the direct PyMuPDF paths follow PyMuPDF's own page-box rules,
   which were measured here only on the CropBox case above.

### 4. Exception semantics

After Phase 3.1 every adapter failure is `CorruptDocumentError` with the original as
`__cause__`.  How callers use it:

| Caller | What happens | Visible result |
| --- | --- | --- |
| Chat attachments, `extract_documents_from_records` | `DocumentExtractionError` caught; subclasses are not distinguished | text `[File: X - could not be read: <message>]` goes to the model context; `extracted_chars` 0. |
| Chat PDF, `parse_chat_pdf_attachments` | the default engine runs the adapter again in a worker | `ParserError` text only; native fallback text exists only if the first step succeeded. |
| KB file-preview text | `DocumentExtractionError` -> HTTP 422 | `detail` is the exception message, including "failed to read PDF (...)". |
| Topic grounding | any `Exception` -> source marked unavailable, `logger.exception` | user sees "unavailable"; the log holds the message. |
| Artifact preview | `DocumentExtractionError` -> `logger.debug`, skipped | none. |
| IMA media | `extract_text` does not catch; its caller records `content_unavailable` failures | docstring says `""` when unreadable, the code does not do that (not traced further). |
| `TextOnlyParser` (KB indexing) | `IsolatedWorkerError` -> `ParserError("text-only extraction failed ...")` | exception class lost; see F4. |
| Reading, lesson evidence, research | their own `ReadingError`, `LessonUnavailable`, `ResearchError` | independent messages; reading also relabels any failure as "failed to read PDF". |

**Confusions (Verified, code):** an encrypted file, a malformed file, a page-box or
character-mapping failure and any unexpected internal error all become
`CorruptDocumentError`, so the user-facing text is the only discriminator, and the
message also carries internal detail ("failed to extract text from PDF page 3 (...)").
A worker crash (`IsolatedWorkerCrashed`) is re-raised by the isolated wrapper as a
different class, so callers that catch only `DocumentExtractionError` and `OSError`
(for example the KB preview route) do not classify it as a corrupt file; that is
sensible but undocumented.

**Narrow future decisions (not made here):** keep `CorruptDocumentError` for
compatibility but add a machine-readable reason (`encrypted`, `unreadable`,
`visibility_unverified`, `internal`); preserve the class through `TextOnlyParser`; make
the KB loader skip its OCR fallback for encrypted and fail-closed results.  Logging
should carry the class name, filename and page number only, never page text.

### 5. Test coverage and gaps (no test was added or changed)

Existing coverage that matters here: `test_document_extractor.py` (adapter path through
the public entry point, 61 tests including Phase 3.1 fail-closed); the three
`test_pdf_text_*` files (geometry, fidelity, adapter parity; CropBox with rotation;
rotation grid); `tests/services/session/test_attachment_parsing.py` (native fallback
when the configured parser fails); `tests/services/rag/test_llamaindex_document_loader.py`
(scanned-PDF OCR fallback); `tests/services/rag/test_mastery_source_pages.py`,
`tests/reading/*`, `tests/services/research/test_primitives.py` (the direct readers on
ordinary pages).  None of the tests outside the adapter files uses an off-page, CropBox
or rotated page (a search for `set_cropbox`/CropBox found only the MinerU normalization
test and the document-extractor tests).

| Gap | Recommended test (path, expected outcome, reason) |
| --- | --- |
| Loader fallback after fail-closed (F4) | `tests/services/rag/test_llamaindex_document_loader.py`: `TextOnlyParser` raising for an encrypted or fail-closed PDF must not call the LiteParse fallback; expected: no engine call with `liteparse`, document recorded as failed.  Pins the Phase 3.1 policy through the loader. |
| Direct readers and page box (F5) | `tests/reading/test_reading_pdf_media.py`, `test_mastery_source_pages.py`, `test_primitives.py`: the CropBox sentinel PDF from `test_document_extractor.py`; expected: visible sentinel present, off-page absent in `extract_material`, `build_pdf_documents`, `_enrich_pages`, `read_pdf`.  Needed so a later change to these readers cannot regress silently. |
| Cross-path consistency | one parametrized test over the adapter and the direct readers on one fixture; expected: same visible/off-page sentinel result.  Makes the "all readers agree" claim testable. |
| Error classification | `test_document_extractor.py` and the KB preview route test: encrypted vs unreadable vs fail-closed produce distinguishable outcomes (once a reason exists); today only the message differs. |
| Rotation versus vertical | a `/Rotate 90` page, a text block rotated by a matrix on a `/Rotate 0` page, and a `/Rotate 90` page with an explicit text rotation, through each reader; expected: visible text set equal, line order recorded as a characterization (strict xfail for the known `/Rotate 90` order). |
| Formula-like layout | a fixture with a fraction, superscript, root and a matrix drawn at explicit positions; expected: characterization of what each reader returns (the existing tests only cover ASCII strings `E = m c^2` and `i=1`).  Do not assert semantic correctness. |
| Hidden-text policy (F1) | after the product decision: white/tiny/covered sentinel cases with the chosen expectation. |

The 513 passing focused tests cover the adapter and the document extractor; they say
nothing about the direct readers, the parser engines or the loader.

### 6. Scope decisions

**Vertical writing mode (`wmode=1`): out of scope for the current MVP.**  The target
document languages are Persian (`fa-IR`), Austrian German (`de-AT`) and English, all
written in horizontal lines (Persian right to left, which is a bidirectional-order
concern, not vertical writing).  Repository evidence: no tracked source, test or document
handles vertical writing mode (a search for `wmode`, "writing mode", `Identity-V` and
related terms found nothing outside this migration document, where it is listed as
untested); no workflow requires it.  The repository does ship reply languages `zh`,
`zh-tw`, `ja` and `ko` (`deeptutor/core/response_languages.py`).  That is a reply-language
list inherited from upstream, not evidence of vertical-layout input, so it does not change
the decision, but it is the place to look if the product scope widens.  If such a PDF
arrives, the readers return whatever order PDFium or PyMuPDF produce; no reading-order
support is claimed.  Not implemented: any `wmode=1` ordering.  Reconsidered if East Asian
vertical documents become a required input.

**Rotated pages and rotated text: in scope for PDF robustness; `/Rotate 90` ordering
stays unresolved.**  These are different problems and must not be merged with vertical
writing:

| Phenomenon | What it is | Status (evidence) |
| --- | --- | --- |
| Page `/Rotate 90` | the page's display rotation; coordinates stay in unrotated space | Pypdfium2 returns lines bottom-to-top (`THREE, TWO, ONE`) where PyMuPDF keeps top-to-bottom, and PDFium sets no hyphen flag; Verified in earlier phases with characterization tests; **open**. |
| `/Rotate 180`, `/Rotate 270` | same, other angles | order matches PyMuPDF (Verified, earlier phases). |
| Text block rotated by a text matrix | a normal page with 90 or 270 degree text | covered by the 16-combination rotation grid in `test_pdf_text_geometry.py`; only `/Rotate 90` differs. |
| Vertical writing mode (`wmode=1`) | the font lays the line out vertically | out of scope; **untested**. |
| Fraction or stacked equation | two-dimensional arrangement of horizontal text | separate concern (below). |
| Vertical labels in a chart | rotated or stacked short text | not tested; treat as rotated text, not vertical writing. |

The vertical-writing decision does not close or downgrade the `/Rotate 90` defect.
Rotated pages are plausible in the target use (landscape tables and slides exported in
landscape); frequency in real documents is unknown because no approved real PDFs exist.

**Mathematical layout: needs a separate evaluation on real educational content.**
Fractions, superscripts and subscripts, roots, matrices and aligned equations, limits on
sums and integrals, and formulas inside Persian, German or English prose are problems of
two-dimensional arrangement and semantic reconstruction.  They arise on `/Rotate 0` pages
with horizontal fonts and have nothing to do with vertical writing mode.  Verified (code
and docs): the only formula tests are ASCII strings in the existing fixtures;
MinerU's `enable_formula` (default true) is the repository's only formula-aware path and
it is optional; with the default `text_only` engine formula structure is whatever linear
order the PDF reader returns; `exercise_lookup` joins equations from parsed blocks, so it
depends on the parser's block structure.  Not built: a formula parser or reordering.
A dedicated follow-up should start from real course material (including RTL/LTR mixing),
measure each reader and engine, and only then decide.

### 7. Prioritized next phases

1. **Fallback and error consistency.**  Stop the KB loader from running its OCR fallback
   after an encrypted or fail-closed result; preserve the exception class through
   `TextOnlyParser`; add the loader tests from section 5.  Highest priority: it is the
   one confirmed path that can reach a second parser after Phase 3.1.
2. **Hidden-text policy decision (F1) and reader unification.**  Decide whether white,
   tiny and covered text counts as hidden; then route the direct PyMuPDF readers through
   one shared visible-page helper so that the backend switch and the policy apply to all
   of them.  Prerequisite for making Pypdfium2 the default.
3. **Phase 3.0 carry-overs:** blank-glyph policy and the inherited zero-area CropBox rule.
4. **Approved real documents** (Persian, German, English, with rotated and landscape
   pages), then repeat the audit and benchmarks on them.
5. **`/Rotate 90` ordering** with an explicit specification.
6. **Mathematical layout evaluation** on real course content.
7. **Vertical writing** only if the product scope expands.

### 8. Execution

Interpreter `C:/Users/h.behtooei/AppData/Local/Temp/opencode/deeptutor-phase2-venv`
(Python 3.14.3).

```
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_pdf_text_geometry.py tests/utils/test_pdf_text_fidelity.py tests/utils/test_document_extractor.py
```

Result: exit 0, 513 passed, 1 xfailed (the strict Phase 3.0 blank-glyph xfail), 0
failed, 0 skipped, 0 xpassed.  Warnings: 55 (56 when the `--disable-warnings` addopt is
overridden for diagnosis), all `PytestWarning: (rm_rf)` for stale `garbage-*`
directories under `%TEMP%\pytest-of-<user>`; none comes from this audit.

### 9. Verified, inferred, risk, untested

- **Verified (code):** the inventory, which paths use the adapter, the error mappings,
  F4 to F6, F8.  **Verified (probe, synthetic):** F1 to F3, the loader sequence in F4.
- **Inferred:** that the KB indexing failure in F5(c) blocks a PDF that PyMuPDF alone could
  read (from reading `_parse_document` and `build_pdf_documents`; not run end to end).
- **Risk:** F7 prompt injection through hidden text; the extra extraction pass on chat
  PDFs; the misleading loader log.
- **Untested:** LiteParse, Docling, MarkItDown, MinerU and Tika page-box behavior; real
  documents; vertical writing; formula layout; a model's behavior with injected hidden
  text; IMA failure handling end to end.

## Phase 3.3 - Failure classification through the KB loader; no OCR fallback after a terminal PDF failure

Status: implemented and covered by 23 new loader-boundary tests.  Labels: **Verified**
(measured or read in code), **Stub** (a stand-in was used and is named),
**Untested**, **Outstanding**.  Nothing here claims application-wide PDF safety.

### 1. The defect found in Phase 3.2 (Verified)

Entry point: `LlamaIndexDocumentLoader.load` (`deeptutor/services/rag/pipelines/llamaindex/document_loader.py`).
Flow before this phase:

1. `load` calls `_parse_document(file_path)` for every parser-backed file.
2. `_parse_document` asks the active engine to parse.  The default engine,
   `TextOnlyParser`, runs `document_extractor` in an isolated worker.  When the worker
   raises (including the Phase 3.1 fail-closed `CorruptDocumentError`, an encrypted PDF,
   a malformed PDF, a crash or a timeout), `TextOnlyParser.parse` wraps the failure in a
   plain `ParserError("text-only extraction failed ...")`.  The exception class, the
   filename attribute and any reason were discarded.
3. `_parse_document` catches every `ParserError`, logs "the active document-parsing
   engine could not handle it ... Change the engine in Settings" and returns
   `("", [], "")`.
4. `load` computes `scanned_pdf_needs_ocr = suffix == ".pdf" and not text.strip() and
   parse_engine != "liteparse"`.  An empty string from a failure is indistinguishable
   from an empty successful parse, so the loader called
   `_parse_document(path, None, "liteparse")`.

So any terminal PDF failure ended in an automatic LiteParse attempt (observed in Phase
3.2 with a stub: engine calls `[None, 'liteparse']`).  LiteParse's page-box behavior
was and remains unverified, so the Phase 3.1 policy could be bypassed whenever
LiteParse is installed.

### 2. Implemented behavior

**A structured reason travels with the error; message text is never parsed.**

| Layer | Change |
| --- | --- |
| `PdfTextExtractionError` (`pdf_text.py`) | new keyword `reason`: `unreadable` (file could not be opened or parsed), `geometry` (page box, visibility filter or character mapping), default `internal`.  Raise sites set it; the per-page wrapper keeps the inner reason.  The encrypted `CorruptDocumentError` is raised with `reason="encrypted"`.  Messages are unchanged.  This is the only change to `pdf_text.py`; it was needed because geometry and unreadable failures are otherwise distinguishable only by message text. |
| `DocumentExtractionError` (`document_extractor.py`) | new optional `reason` (default `""`).  `_extract_pdf` copies the backend's reason onto the `CorruptDocumentError` it raises (`internal` when the exception has none); the PDF bad-header error is `unreadable`.  `extract_text_from_path_isolated` restores the reason from the worker's attributes. |
| Worker envelope (`runtime/worker_process.py`) | the failure envelope carries the exception's string `reason` next to the existing `filename` attribute.  No traceback object or document content is added. |
| `ParserError` (`services/parsing/types.py`) | new keyword `reason` (default `""`: an ordinary parser failure).  New `TERMINAL_EXTRACTION_REASONS` = `encrypted`, `unreadable`, `geometry`, `too_large`, `timeout`, `internal` and `is_terminal_extraction_failure(exc)`. |
| `TextOnlyParser` | for a **PDF** source, maps the failure to a reason: `EmptyDocumentError` and `UnsupportedDocumentError` -> `""`; `DocumentTooLargeError` -> `too_large`; a worker timeout -> `timeout`; otherwise the worker's reason when it is a known code, else `internal` (this includes crashes and unexpected exceptions).  Non-PDF sources and plain `OSError` keep `""`, as before. |
| `ParseService.parse` | the indexing journal records `exc.reason` when present, else the old `failure_code(exc)`. |
| KB loader | `_parse_document` re-raises a `ParserError` with a terminal reason when the active engine produced it (it logs only the file name and the reason code, not the message); `load` catches it, drops any partial page documents, records the failure reason and moves on to the next file.  Every other `ParserError`, and every error from the explicit LiteParse call, is swallowed exactly as before. |

**Outcomes now:**

| Case | Result |
| --- | --- |
| A. PDF parsed, text present | indexed through the normal path, zero fallback calls (test). |
| B. Parse succeeded, no usable text (worker `EmptyDocumentError`, or an engine returning empty markdown) | unchanged: OCR fallback is still attempted (tests, plus the pre-existing scanned-PDF tests). |
| C. Terminal native failure: encrypted, malformed or bad header (`unreadable`), geometry/visibility, unexpected backend exception, worker crash, worker timeout, over the size limit | no fallback; the document is skipped and reported failed with its reason; other files in the batch are still indexed (test). |
| D. Ordinary failure of an optional engine (`ParserError` with no reason) | unchanged, including the automatic LiteParse attempt (test).  Selection semantics were not touched. |

`pypdf` is not involved anywhere in this path and was not reintroduced.  The default
backend, both adapters, dependency declarations and the direct readers are unchanged.

### 3. Tests (`tests/services/rag/test_llamaindex_pdf_failure_dispatch.py`, 23 tests)

All drive the real `LlamaIndexDocumentLoader.load` (or `_parse_document` for reason
checks) with the real `ParseService` and `TextOnlyParser` on synthetic in-memory PDFs.

- **Stubs, named.**  The LiteParse call is always a stub (`_spy_on_dispatch` records every
  `_parse_document` call and answers the `liteparse` call with a marker text).  The
  real LiteParse was **not installed and not run**.  Where a patched PDF backend must
  apply, `_in_process_worker` runs the worker's own `_execute`/`_unwrap` and a pickle
  round trip in the test process (real envelope code, no subprocess).  The empty-parse,
  crash and timeout cases stub `run_in_isolated_process_sync`; the ordinary-failure case
  stubs the parse service.
- **Real subprocess worker:** encrypted PDF, malformed PDF, reason codes for encrypted,
  malformed and bad-header files, and `extract_text_from_path_isolated`.

| Required case | Test and expected result |
| --- | --- |
| 1 text PDF | `test_a_text_pdf_is_indexed_without_any_fallback`: engines `[None]`; visible sentinel indexed, off-page and fallback text absent. |
| 2 text-empty, OCR-eligible | `test_a_parse_that_found_no_text_still_uses_the_ocr_fallback`: engines `[None, "liteparse"]`, the stub's text indexed.  Also `test_an_ordinary_parser_failure_without_a_reason_keeps_the_ocr_fallback`. |
| 3 encrypted | `test_encrypted_pdf_through_a_real_worker_subprocess`: engines `[None]`, no documents, log carries `(encrypted)`. |
| 4 geometry | `test_geometry_failure_does_not_fall_back_and_leaks_nothing` (real `Pypdfium2TextBackend`, page-box failure injected): engines `[None]`, no documents, `(geometry)` logged, no sentinel text in any log record. |
| 5 malformed | `test_malformed_pdf_through_a_real_worker_subprocess`: engines `[None]`, no documents. |
| 6 unexpected exception | `test_an_unexpected_backend_exception_is_internal_and_does_not_fall_back`, `test_a_worker_crash_on_a_pdf_does_not_fall_back`, `test_a_worker_timeout_on_a_pdf_does_not_fall_back`: no fallback, no empty "success". |
| 7 call count | every terminal test asserts the engine list is exactly `[None]`. |
| 8 reason preserved | `test_reason_codes_cross_a_real_worker_subprocess` (`encrypted`, `unreadable` x2), `test_the_geometry_reason_crosses_the_worker_envelope`, `test_text_only_parser_maps_worker_failures_to_stable_reasons` (7 mappings), `test_a_non_pdf_failure_stays_an_ordinary_parser_failure`. |
| 9 worker boundary | the subprocess tests above and `test_the_isolated_extract_helper_keeps_the_reason` (`CorruptDocumentError.reason == "encrypted"`, filename kept). |
| 10 logging safety | the geometry test checks that neither sentinel nor the fallback text appears in captured logs (all levels); the loader logs the reason code and file name only. |
| sentinel | geometry test: off-page and visible sentinels absent from documents and logs, fallback not called. |

Mutation evidence (scratch copies, restored and byte-compared afterwards):

- Loader restored to "every `ParserError` is swallowed": **10 of the 22 original tests
  fail** (all terminal cases and every reason check that goes through the loader).
- `TextOnlyParser` giving no reason: **15 of those 22 fail**.
- Timeout not classified: the timeout test fails (1 of 23).

### 4. Execution (actual results)

Interpreter: `C:/Users/h.behtooei/AppData/Local/Temp/opencode/deeptutor-phase2-venv` (Python 3.14.3).

```
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_pdf_text_geometry.py tests/utils/test_pdf_text_fidelity.py tests/utils/test_document_extractor.py
```

Exit 0: 513 passed, 1 xfailed (strict Phase 3.0 blank-glyph xfail), 0 failed, 0 skipped,
0 xpassed.  68 warnings.

```
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/services/rag/test_llamaindex_pdf_failure_dispatch.py
```

Exit 0: 23 passed.  Focused group (`test_llamaindex_pdf_failure_dispatch.py`,
`test_llamaindex_document_loader.py`, `tests/services/parsing`,
`tests/runtime/test_isolated_worker.py`, `tests/services/session/test_attachment_parsing.py`,
`tests/knowledge`, with `test_linked_folder_sync.py` ignored): exit 1, **384 passed, 2 failed**.
Both failures are independent of this change (the files are untouched, the causes were
read from the output):

- `tests/services/parsing/test_cache.py::test_load_ir_absolutizes_relative_img_paths`
  asserts a POSIX path (`/abs/already.png`) and gets `C:\abs\already.png` on Windows.
- `tests/knowledge/test_indexing_run.py::test_readiness_is_local_and_cancel_requires_writable_owned_task`
  and the collection of `tests/knowledge/test_linked_folder_sync.py` need
  `data/user/settings/main.yaml`, which does not exist in this checkout.

Warnings: all `PytestWarning: (rm_rf)` for stale `garbage-*` directories under
`%TEMP%\pytest-of-<user>`.  `ruff` is not installed, so no lint ran.

### 5. User-facing and contract changes

- A terminal PDF failure used to log "could not handle it ... change the engine" and then
  run OCR; it now logs "native PDF extraction failed (<reason>); no OCR or parser fallback
  is attempted".  The reason is one of the codes above; the message text is not logged.
- The indexing journal reason for these documents is now the code (`encrypted`,
  `unreadable`, `geometry`, `internal`, `too_large`, `timeout`) instead of
  `runtime_failure`.  The web view prints the reason string as-is.  No HTTP shape changed.
- An over-limit PDF (`DocumentTooLargeError`) and a timed-out extraction no longer reach
  OCR either.
- Public exceptions keep their classes; `reason` is an added optional attribute.

### 6. Observed, not changed

- With the default engine a valid PDF with no text layer yields markdown that still
  contains the `--- Page N ---` headers (a blank page gives `--- Page 1 ---`), so it is
  never "empty" and never reaches the OCR fallback.  The fallback is therefore reached by
  engines that return empty markdown and, before this phase, by failures.  Whether
  `text_only` should report scanned pages differently is a separate decision.
- The `CorruptDocumentError` message nests "failed to read PDF (... failed to read PDF
  (...))".  Cosmetic; unchanged.

### 7. Remaining risks and outstanding work

- **Untested:** the real LiteParse and every other optional engine; real-world PDFs;
  the journal reason end to end (code reading only: `ParseService.parse` and the loader
  write it; no test asserts the stored value).
- **Outstanding (unchanged by design):** the direct PyMuPDF readers (reading ingest, KB
  page documents, lesson evidence, research, source visuals) still bypass the adapter and
  its fail-closed policy; case D still falls back to LiteParse after an ordinary engine
  failure (for example MinerU not ready); hidden-text policy beyond the page box; the
  Phase 3.0 blank-glyph and inherited CropBox items; `/Rotate 90`.

## Phase 3.4 - Automatic OCR fallback only after a successful parse that found no usable text

Status: implemented and covered by loader-boundary tests.  Labels: **Verified**
(measured or read in code), **Stub** (a stand-in was used and is named), **Inferred**,
**Unresolved**.  Nothing here claims application-wide PDF safety or that scanned-document
detection is correct in general.

### 1. The problem (Verified)

The loader decided "scanned PDF, run OCR" with `suffix == ".pdf" and not text.strip()`
(`LlamaIndexDocumentLoader.load`).  Two things made that test wrong:

1. **Failures looked like empty results.**  `_parse_document` turned every `ParserError`
   from the active engine into `("", [], "")`.  Phase 3.3 re-raised only the terminal
   native reasons; an ordinary failure (an optional engine that is not ready, an
   `EmptyDocumentError`) was still indistinguishable from "parsed, no text" and reached
   LiteParse.
2. **A text-less PDF is not empty text.**  `_extract_pdf` writes `--- Page N ---` before
   every page, so a blank or image-only PDF parsed by the default `text_only` engine is
   still a non-empty string (measured on the real extractor: one blank page gives
   `'--- Page 1 ---\n'`, three give `'--- Page 1 ---\n\n\n--- Page 2 ---\n\n\n--- Page 3 ---\n'`).
   `not text.strip()` was therefore false and a PDF with no text layer was never
   OCR-eligible through the default engine.

### 2. The rule

OCR fallback is attempted only when **all** of these hold:

- the file is a `.pdf` and the active engine's parse **succeeded** (returned a
  `ParsedDocument`);
- that parse found no usable text (below);
- the engine that parsed it is not already LiteParse (unchanged condition).

Any `ParserError` from the active engine on a PDF, with or without a reason code,
propagates out of `_parse_document`; `load` records the document as failed in the
indexing journal (`exc.reason`, else `failure_code(exc)`, the same value `ParseService`
writes), drops partial page documents and continues with the next file.  No OCR or
parser fallback is attempted.  The explicit LiteParse call keeps its old behavior
(its own failure is logged and the document is skipped).

**Usable text** (`has_substantive_pdf_text`, `deeptutor/utils/document_extractor.py`,
next to the code that writes the markers):

- the text is split on `\r\n`, `\r` or `\n` (no other line break is recognised);
- a line is ignored only if it is blank (whitespace only) or **exactly**
  `--- Page <digits> ---`, the format written by `_extract_pdf` (a test pins the pattern
  to the real extractor output);
- anything else counts, however short: `0`, `7`, `E=mc2`, `---`, `--- Page 1 --- extra`,
  `--- page 1 ---`, a marker with leading spaces;
- the text is never modified: the page markers stay in the indexed text.

The loader applies this check only when the parsing engine is `text_only`.  Another
engine's output is judged by `text.strip()` as before (a test shows a `--- Page 1 ---`
line from a stubbed `mineru` result is ordinary text).

### 3. How each outcome is distinguished (Verified by code reading and tests)

| Outcome | How the code sees it | Result |
| --- | --- | --- |
| Success with usable text | `ParsedDocument`, `has_substantive_pdf_text` true | indexed, no fallback |
| Success, no usable text | `ParsedDocument` from `text_only` with only markers/whitespace, or an engine with empty markdown | OCR-eligible; fallback runs once |
| `EmptyDocumentError` | raised by `extract_text_from_bytes` for a **zero-byte file** and for a **PDF with no pages** (the page list is empty, so the text is empty); never for a PDF with at least one page, because of the markers | failure, no fallback (Phase 3.3 let it fall back) |
| Terminal native failure | `ParserError` with `reason` in `TERMINAL_EXTRACTION_REASONS` | failure, no fallback, reason kept |
| Other parser failure | `ParserError` with no reason | failure, no fallback (Phase 3.3 let it fall back), reason from `failure_code` |
| Worker crash / timeout | `ParserError` with reason `internal` / `timeout` | failure, no fallback |
| Non-PDF or unsupported | non-PDF failure is swallowed as before; unsupported files never reach a parser | no OCR |

No new reason code, state or serialization field was needed.  `ParserError`,
`ParseService`, `TextOnlyParser` and the worker envelope are unchanged in this phase:
the existing split between "returned a document" and "raised" already separates success
from failure; the loader was the only place that collapsed it.

### 4. Files

- `deeptutor/utils/document_extractor.py`: `has_substantive_pdf_text` (CRLF preserved).
- `deeptutor/services/rag/pipelines/llamaindex/document_loader.py`: `_pdf_parse_found_text`,
  eligibility test, `_parse_document` re-raises every active-engine `ParserError` on a
  PDF, `load` records `exc.reason or failure_code(exc)`.
- `tests/services/rag/test_llamaindex_pdf_failure_dispatch.py`: 39 tests (23 before).
- `tests/utils/test_document_extractor.py`: `TestHasSubstantivePdfText`, 28 tests.

### 5. Tests (Verified unless marked Stub)

Real: `LlamaIndexDocumentLoader.load`, `ParseService`, `TextOnlyParser`, the real
extractor and PDF backend, the worker envelope.  A real subprocess worker is used for
the zero-byte PDF, the corrupt `.docx`, the encrypted and malformed PDFs.  **Stub:**
LiteParse is never run (installed nowhere in this environment); `_spy_on_dispatch`
answers the `liteparse` call with a marker text or with `""`.  The in-process worker
runs the real envelope code without a subprocess.  The "optional engine not ready" cases
use a stub parse service that raises `ParserError`.

- Two Phase 3.3 tests encoded the old policy and were **rewritten, not removed**:
  `test_a_parse_that_found_no_text_still_uses_the_ocr_fallback` (worker
  `EmptyDocumentError` expected a fallback) became
  `test_an_empty_document_error_is_a_failure_not_a_no_text_result`;
  `test_an_ordinary_parser_failure_without_a_reason_keeps_the_ocr_fallback` became
  `test_an_ordinary_parser_failure_without_a_reason_does_not_fall_back`.  Both now assert
  engines `[None]`.  Every other Phase 3.3 test and every existing loader test is
  unchanged and passes.
- Eligible, fallback runs once (engines `[None, "liteparse"]`): blank PDFs of 1 and 3 pages
  through the real text-only parse.  If the fallback then finds nothing the document is
  skipped, not indexed as page markers.
- Not eligible (engines `[None]`): text `0`, `7`, `E=mc2`, `---`; a stubbed `mineru` result of
  `--- Page 1 ---`; zero-byte PDF; PDF with no pages; an `EmptyDocumentError` from the
  worker; an ordinary reason-less `ParserError`; a failed LiteParse (not retried); encrypted,
  malformed, geometry, unexpected exception, crash, timeout (Phase 3.3 tests); a corrupt
  `.docx`; an unsupported `.xyz` (engines `[]`).
- Logs contain neither the visible nor the off-page sentinel (ordinary-failure and
  geometry tests).
- The indexing journal stores `geometry` for a geometry failure and `runtime_failure`
  for a reason-less engine failure (first end-to-end journal check; this was untested in 3.3).
- Mutation checks (scratch copies, restored and byte-compared): restoring
  `not text.strip()` fails 3 tests; swallowing non-terminal PDF failures again fails 6;
  applying marker-ignoring to every engine fails 1.

### 6. Execution (actual results)

Interpreter: `C:/Users/h.behtooei/AppData/Local/Temp/opencode/deeptutor-phase2-venv` (Python 3.14.3).

```
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_pdf_text_geometry.py tests/utils/test_pdf_text_fidelity.py tests/utils/test_document_extractor.py
```

Exit 0: 541 passed, 1 xfailed (strict Phase 3.0 blank-glyph), 0 failed, 0 skipped.

```
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/services/rag/test_llamaindex_pdf_failure_dispatch.py tests/services/rag/test_llamaindex_document_loader.py tests/services/parsing tests/runtime/test_isolated_worker.py tests/services/session/test_attachment_parsing.py tests/knowledge --ignore=tests/knowledge/test_linked_folder_sync.py
```

Exit 1: 400 passed, 2 failed.  Dispatch file alone: 39 passed.  The two failures are the
ones reported in Phase 3.3 and still occur; their files are untouched and the cause is in
the output:

- `tests/services/parsing/test_cache.py::test_load_ir_absolutizes_relative_img_paths`:
  `C:\abs\already.png` vs the expected `/abs/already.png` (Windows path expectation).
- `tests/knowledge/test_indexing_run.py::test_readiness_is_local_and_cancel_requires_writable_owned_task`
  and the collection of `tests/knowledge/test_linked_folder_sync.py`:
  `Configuration file not found: main.yaml (expected under ...\data\user\settings)`.

Warnings: `PytestWarning: (rm_rf)` only (stale pytest temp directories).  No linter ran
(`ruff` is not installed).

### 7. User-facing and contract changes

- A PDF that the active engine fails on (including an optional engine such as MinerU that
  is not ready, and an empty or page-less PDF) is no longer sent to LiteParse.  It is
  skipped and journaled as failed; the log line is "... could not handle it (...). No OCR or
  parser fallback is attempted; change the engine in Settings -> Document Parsing."  A
  user who relied on that implicit rescue must switch the engine or fix it.
- A blank or text-less PDF parsed by the default `text_only` engine is now OCR-eligible.
  With LiteParse its OCR text is indexed.  Without LiteParse it is skipped instead of being
  indexed as bare `--- Page N ---` text (Inferred: the loader's closing loop then marks it
  "No usable document content"; the skip itself is tested, the journal entry is not).
- The existing log wording for a skipped eligible document ("Skipped scanned PDF ...")
  is unchanged; it does not mean the file was shown to be scanned (see 8).
- Exception classes and the reason codes of Phase 3.3 are unchanged.

### 8. Limits (what this phase does not establish)

- **Verified limit, open decision:** a page that is only a picture is parsed by `text_only`
  as `--- Page N ---` followed by a generated image marker line `[图片 N: image-NN.png]`
  (measured).  Only page markers are ignored, so such a PDF counts as having text, is
  **not** OCR-eligible and is indexed as marker text.  This is the common shape of a real
  scan, so the OCR path through `text_only` is reached today only by blank, vector-only
  or no-image PDFs.  Ignoring the exact image-marker format as well would be a small
  extension; it was not done because the owner limited the rule to page markers.
  `test_known_limit_image_marker_lines_still_count_as_text` pins the current behavior.
- "No usable text" cannot tell a scan, a blank page, vector-only drawings, or a text layer
  that failed without raising.  Nothing here classifies image content.
- A document whose only text is a line equal to a page marker is treated as text-less
  (harmless: it only becomes OCR-eligible).
- `EmptyDocumentError` is not mapped to a distinct reason; the journal stores
  `runtime_failure` for it.
- LiteParse and the other optional engines were not run.  The real LiteParse output was
  never exercised, so what OCR returns for an eligible file is Unresolved.
- Unchanged and Unresolved: the direct PyMuPDF readers (reading ingest, KB page documents,
  lesson evidence, research, source visuals) bypass the adapter and its fail-closed policy;
  hidden text beyond the page box (white, tiny, covered text); `/Rotate 90`; vertical
  writing; formulas; the Phase 3.0 blank-glyph and CropBox items; real-world PDFs.
- No pypdf fallback, no new setting, no change to `get_pdf_text_backend()`, the adapters or
  dependency declarations.

## Phase 3.5 - Image-only PDFs reach OCR; blank PDFs do not

Status: implemented and covered by loader-boundary tests.  Labels: **Verified**
(measured or read in code), **Stub** (a stand-in was used and is named), **Inferred**,
**Unresolved**.  Nothing here claims reliable scanned-PDF OCR, real LiteParse
compatibility or commercial readiness.

### 1. What Phase 3.4 got wrong (Verified)

Phase 3.4 ignored only `--- Page N ---` lines.  For a page that is only a picture the
text-only engine also writes an image marker, so such a PDF counted as having text and
never reached OCR, while a PDF with neither text nor images became OCR-eligible and was
logged as "Skipped scanned PDF".  Both were backwards for the purpose of the fallback.

### 2. What the extractor actually generates (Verified, source and measured output)

`_extract_pdf` (`deeptutor/utils/document_extractor.py`) builds each page as
`--- Page N ---` + the page text, appends image markers, and appends one note line.

- **Image marker:** `[图片 {index}: {name}]` (`build_marker`), where `name` is
  `image-NN.<ext>` (`NN` zero-padded, ext one of `.png .jpg .jpeg .gif .webp .bmp`) and
  `index` is the trailing number of `name`.  It is written once per page the image appears
  on after the page text, so an image reused on two pages is marked twice.
- **When a marker exists:** only for an image that was extracted *and admitted*
  (`extract_pdf_images`): at least 64 px per side, a supported raster format, 1,200 bytes
  to 4 MiB after fitting to 1,600 px, at most 12 images and 12 MiB per document.
- **Note line:** when at least one image was admitted and others were left out, one line
  `[<parts>]` is appended after the last page, parts joined with a full-width comma:
  `N 张矢量图(EMF/WMF)未提取`, `N 张不支持的图片格式未提取`,
  `N 张图片超出数量/大小上限未提取`, `N 张超出单页上限未提取`.  Measured: a 14-page scan
  gives markers 1-12 and `[2 张图片超出数量/大小上限未提取]`.
- **No marker at all:** an image over the size budget is skipped without a marker (measured:
  a 6.7 MB page picture gives only `--- Page 1 ---`), so image-only does not always show
  in the text.
- **Authored text can be identical.** Text typed into a PDF as `[图片 1: image-01.png]` is
  extracted to exactly the same line (measured).  The text alone cannot prove an image
  exists.

### 3. The independent image evidence (Verified)

Only the markdown file crosses the text-only worker boundary; the extractor's image result
does not.  No public schema was changed.  Instead the loader asks a worker, **only when
needed** (below), a new fixed task `deeptutor.runtime.worker_tasks:inspect_pdf_images`:
it re-runs the extractor's own image step (`extract_pdf_images`, same default budget, so
same result) and returns primitives, `{"lines": [...], "images": int}`:

- `lines`: the exact generated lines for that file: one `build_marker` line per extracted
  image plus the `summary_note()` line when `_extract_pdf` would add it;
- `images`: extracted images plus those skipped by a budget or format rule.

### 4. The rule (text-only engine)

Let *content lines* be the non-blank lines that are not exactly `--- Page N ---`
(`pdf_content_lines`; CR, LF and CRLF all split lines; the text is never modified).

| Situation | Decision |
| --- | --- |
| Any content line does not start with `[` and end with `]` | **text**: normal path, no worker call, no OCR |
| Only bracketed lines (or none): the worker reports `images >= 1` and every content line is in `lines` | **image-only**: OCR-eligible; the fallback runs once |
| Only bracketed lines, but some line is not in `lines` (e.g. authored text) | **text**: normal path |
| No content lines and `images == 0` | **blank**: no OCR, not called scanned; skipped |
| The worker call fails (crash, timeout, error) | never image-only: bracketed lines stay **text**; no lines means **blank** (skipped); no OCR |

Bracket shape is only a pre-filter that decides whether to ask; the decision is exact set
membership against what the extractor generates for that file, never a pattern match.
A **mixed** text-and-image PDF has content lines that are not generated, so it takes the
normal path and is **not** OCR'd.  Other engines keep the Phase 3.4 rule (`text.strip()`
empty means OCR-eligible), because an empty result from them says nothing about images;
the existing test for an engine returning empty markdown without assets pins that.

### 5. Status and reporting

- Skipped blank PDF: log `Skipped X: the PDF has no extractable text and no embedded
  images; OCR was not attempted.`  Journal: `failed`, reason `invalid_output` (existing
  vocabulary), detail `PDF has no extractable text and no embedded images.`  A page-marker
  string is no longer indexed as a document.
- Image-only PDF whose OCR returns nothing (one attempt): log `Skipped image-only PDF: X. It
  has N embedded image(s) and no extractable text, and no usable local OCR fallback was
  available...`; journal `failed`, `invalid_output`, detail `Image-only PDF: automatic OCR
  produced no text.`  A LiteParse failure is still logged by its own line, `Automatic OCR
  fallback failed for X with the liteparse engine: ...`.
- Other engines' "no text" results: the "Skipped scanned PDF" wording stays only when the
  engine extracted images; with none it reads `Skipped PDF with no extractable text`.
- Logs and journal strings contain the file name and counts, never extracted text.  No
  schema or migration was needed.
- Failures (terminal reasons, ordinary parser errors, `EmptyDocumentError`, crash, timeout)
  are unchanged from Phases 3.3/3.4: raised, journaled, zero fallback calls.

### 6. Tests (Verified unless marked Stub)

`tests/services/rag/test_llamaindex_pdf_failure_dispatch.py`: 54 tests (39 before);
`tests/utils/test_document_extractor.py`: 29 `TestHasSubstantivePdfText` tests (28 before).
Real: the loader, `ParseService`, `TextOnlyParser`, the extractor, both workers (real
subprocesses for the single-page scan, the zero-byte PDF, the corrupt `.docx`, the
encrypted and malformed PDFs and the inspection result).  **Stub:** LiteParse is never run;
`_spy_on_dispatch` answers its call with a marker text or `""`.  The in-process worker
runs the real envelope code without a subprocess.

- Image-only, 1 and 3 pages, real extractor markers (the test first asserts the real
  extractor produced `[图片 1: image-01.png]`): engines `[None, "liteparse"]`.
- 14-page scan with the generated note: image-only.  Single over-budget picture (no marker
  at all): image-only.
- OCR finds nothing: one attempt only, skipped, journal detail as above.
- Blank, 1 and 3 pages: engines `[None]`, no document, `scanned` absent from the log, journal
  `invalid_output`.
- Authored marker-like text, no image: indexed as text, engines `[None]`.  Authored
  `image-02` line beside a real image-01: text.
- Mixed text and image: indexed with its markers, engines `[None]`.
- `0`, `7`, `E=mc2`, `---`, `[1]`: text, engines `[None]`.
- Evidence unavailable: scan still indexed as before (no OCR), blank skipped.
- A PDF already parsed by LiteParse is never sent to it again.
- Phase 3.3/3.4 failure tests unchanged and passing.  Three Phase 3.4 tests encoded the
  old policy and were replaced by the tests above:
  `test_a_blank_pdf_is_eligible_and_the_fallback_runs_once`,
  `test_an_eligible_pdf_whose_ocr_finds_nothing_...` and
  `test_known_limit_image_marker_lines_still_count_as_text`.
- Mutation checks (scratch copies, restored and byte-compared): image lines treated as
  text fails 6 tests; blank PDF made eligible fails 2; trusting marker-looking lines fails
  1; swallowing ordinary PDF failures again fails 6.

### 7. Execution (actual results)

Interpreter: `C:/Users/h.behtooei/AppData/Local/Temp/opencode/deeptutor-phase2-venv` (Python 3.14.3).

```
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_pdf_text_geometry.py tests/utils/test_pdf_text_fidelity.py tests/utils/test_document_extractor.py
```

Exit 0: 542 passed, 1 xfailed (strict Phase 3.0 blank-glyph), 0 failed, 0 skipped.

```
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/services/rag/test_llamaindex_pdf_failure_dispatch.py tests/services/rag/test_llamaindex_document_loader.py tests/services/parsing tests/runtime/test_isolated_worker.py tests/services/session/test_attachment_parsing.py tests/knowledge --ignore=tests/knowledge/test_linked_folder_sync.py
```

Exit 1: 415 passed, 2 failed (same two as Phases 3.3/3.4: the Windows path expectation in
`test_cache.py::test_load_ir_absolutizes_relative_img_paths`, and the missing
`data/user/settings/main.yaml` in `test_indexing_run.py::test_readiness_is_local_and_cancel_requires_writable_owned_task`;
`test_linked_folder_sync.py` stays ignored for the same file).  Dispatch file alone: 54 passed.
Other tests that import the loader (`test_image_caption_cache`, `test_image_description_selection`,
`test_embedding_binding`, `test_llamaindex_image_description`, `test_visual_assets`, `tests/tools/test_mineru.py`):
121 passed, 6 failed, all six in `test_embedding_binding.py` with `Configuration file not found:
main.yaml`, an environment prerequisite, unrelated to this change.  Warnings:
`PytestWarning: (rm_rf)` only.  `ruff` is not installed.

### 8. Commercial and OCR-safety notes

- OCR dispatch is bounded: at most one fallback attempt per PDF, never retried, never
  recursive; a failure or empty result stops there.
- Nothing in this phase sends a PDF, image or text to an external service, and no cloud OCR
  was added.  LiteParse is described in the loader as a local OCR engine with no model
  download (Inferred from that code comment; not exercised).
- The volume of OCR work can be read from existing safe data: the image-only log line
  (file name, image count) and the journal `invalid_output` entries.  No metering,
  quota or billing was added.
- Any optional external OCR provider needs its own data-flow, privacy, licensing and cost
  review before commercial use; none is approved by this phase.

### 9. Limits (Unresolved unless stated)

- **Mixed documents:** a PDF with some text and some scanned pages is indexed from its
  native text only; image-only pages inside it are not OCR'd.  Selective per-page OCR
  (and merging OCR text) is future work.
- Image evidence means "the file contains images", not "the images are page scans": a PDF
  that is only a logo, or whose only picture is a decoration, is OCR-eligible; a PDF of
  vector drawings with no raster image is treated as blank and skipped.  Images under 64 px or
  1,200 bytes do not count.
- `extract_pdf_images` returns an empty result when it fails internally, so an inspection
  error inside it reads as "no images" (blank).  The worker-call failure path is handled
  separately (never OCR).
- Candidates cost one extra worker run (blank, image-only and all-bracketed PDFs only).
- A document whose every content line equals a line the extractor would generate for a
  real image in that file is read as image-only even if a person typed those lines.
- LiteParse and the other optional engines were not run: only the dispatch decision and
  result handling are verified.  Real-world PDFs, the direct PyMuPDF readers, hidden text
  beyond the page box, `/Rotate 90`, vertical writing and formulas are unchanged.
- No pypdf fallback, no new setting, no change to `get_pdf_text_backend()`, the adapters or
  dependency declarations.

## Phase 3.6 - Shared text-access boundary: first direct-reader pilot (research PDFs)

Status: one reader migrated.  **The application does not have a unified PDF text policy
after this phase**: every other direct reader below still bypasses the boundary, and the
migrated reader still imports PyMuPDF for page count and rendering.  Labels: **Verified**
(read in code or run), **Test-only** (an observation made in a test, not a contract),
**Assumption**, **Blocked/Deferred**.  Nothing here claims commercial readiness.

### 1. The boundary used (Verified)

No new abstraction.  The existing `deeptutor/utils/pdf_text.py` contract was enough
for the pilot and was **not modified**: `get_pdf_text_backend()` returns a `PdfTextBackend`
whose `extract_text(data, filename=) -> PdfTextResult` gives one `PdfTextPage` per physical
page (1-based, text as the engine returns it, content order, no sorting).  Errors follow the
existing contract: `CorruptDocumentError(reason="encrypted")`, `PdfTextExtractionError`
(`unreadable`, `geometry`, `internal`) or another exception.  The default is still
`PyMuPDFTextBackend`; `Pypdfium2TextBackend` is unchanged and selectable by tests.
Raw engine documents or pages never leave the adapters.

What the contract does **not** offer (and the pilot did not need): coordinate-sorted text,
clipping to a region, page selection, a page-count query, rendering, images, outline or
metadata.  No `sort=True` flag was added: PDFium's order has not been shown equivalent to
PyMuPDF's sort, so claiming it would be wrong.

### 2. Reader inventory (Verified, re-read this phase)

| Reader | What it does | Text mode | Output contract callers rely on | Engine / licence exposure |
| --- | --- | --- | --- | --- |
| `services/research/primitives.py::read_pdf` | page text of arXiv PDFs for research evidence, plus page renders for figures | default order | dict of `pages[{page,text,text_truncated}]`, `text_status`, `partial`, figure fields; 4,000 chars per page, 36,000 per call, `ResearchError` | **pilot**; PyMuPDF still used for page count and `get_pixmap` |
| `reading/extract.py::_extract_pdf` | immersive-reading ingest: one text unit per page, outline, title, image markers | default order | text offsets are stored per character by reader annotations; manifest records `extractor="pymupdf"` and `reading/refresh.py` selects on it; outline/title come from the same document | PyMuPDF; high commercial exposure (product feature) |
| `services/rag/source_pages.py::build_pdf_documents` | KB page documents and citation evidence; prefers parser block text, native text otherwise | `get_text(sort=True)` | page locators and `page_status` for retrieval and citations; `SourcePageError` skips the document | PyMuPDF, runs in the loader process on uploaded PDFs |
| `learning/lesson_evidence.py::_enrich_pages` | native text of one retrieved page for lessons | `get_text(sort=True)` | one page string; `LessonUnavailable` on failure | PyMuPDF |
| `services/rag/source_visuals.py` | page image crops and figure discovery | `get_text("text", clip=...)` and `get_text()` | text tied to a clip rectangle; rendering | PyMuPDF; rendering and coordinates, not a text-only task |
| `services/parsing/engines/mineru/normalization.py` | emptiness test for tiny-scan normalisation (`get_text().strip()`) | default | a boolean decision, no text returned | PyMuPDF, optional MinerU path |
| `reading/export.py`, `reading/page_render.py` | write annotations; render pages | none | not text readers | PyMuPDF |
| `utils/document_images.py::extract_pdf_images` | embedded raster images | none | used by the text-only path and reading ingest | PyMuPDF |
| `services/parsing/engines/pymupdf4llm/*` | optional parser engine | engine-owned | Markdown for KB/chat when selected | PyMuPDF4LLM (optional) |
| `utils/document_extractor.py::_extract_pdf` | the one reader that already used the boundary (chat, KB text-only, previews) | adapter | fail-closed, visible-page text | the selected backend |

### 3. Why `read_pdf` is the pilot

- **Narrow, text-only contract.** It returns page strings in a small dict; nothing persists
  offsets into them, so a text difference cannot detach stored annotations.
- **Same call.** It used PyMuPDF's default `get_text()`, exactly what `PyMuPDFTextBackend`
  returns, so the default engine yields identical output (Test-only: parity tests compare
  against a direct `page.get_text()`).
- **Untrusted input.** The PDFs come from the network and their text goes to a model, so
  the visible-page and error policy matter most here.
- **Existing tests** (`tests/services/research/test_primitives.py`) cover the entry point.

Why not the others: `reading/extract.py` anchors stored annotation offsets to the text and
shares one document with outline/title/manifest (a text change needs a re-extraction plan);
`source_pages.py` and `lesson_evidence.py` need coordinate-sorted text, which the contract
does not provide; `source_visuals.py` is rendering plus clipped text; `mineru` is an
optional-engine emptiness test.

### 4. What changed in `read_pdf` (Verified)

Files: `deeptutor/services/research/primitives.py` and the new
`tests/services/research/test_read_pdf_shared_boundary.py`.  `pdf_text.py`, the adapters,
`get_pdf_text_backend()`, the OCR/loader code and all dependency files are unchanged.

Before: opened the PDF with `fitz`, called `page.get_text()` per page for caption search and
for the returned rows, rendered figure pages with `get_pixmap`.

After: PyMuPDF is still opened for the page count, the 500-page limit, page access and
rendering.  All page text comes from one `get_pdf_text_backend().extract_text(...)` call
(`_pdf_page_texts`), made after the page selection is validated, or earlier when figure
discovery needs captions (still exactly one call).  Output keys, page numbering, request
order with de-duplication, truncation and budgets are unchanged.

Error policy (the only behavior change):

- an **encrypted** PDF now raises `ResearchError("Primary PDF is encrypted; ...")`; before it
  raised PyMuPDF's bare `ValueError("document closed or encrypted")` (measured), which
  `ResearchError` callers did not handle;
- a backend failure of any kind, or a page count that disagrees with the document, raises
  `ResearchError("Primary PDF is unreadable or damaged; ...")` with the original as
  `__cause__`; no library message, no page text and no log line is produced;
- there is no fallback to another parser (a test forbids `pypdf`).

Cost (Assumption, not measured): text is extracted for every page (at most 500) even when
at most 20 pages are requested, and the document is parsed by PyMuPDF for count/rendering
and again by the backend for text.  A future capability to extract selected pages would
remove the first cost.

### 5. Tests (Verified)

`tests/services/research/test_read_pdf_shared_boundary.py`, 22 tests, in-memory PDFs only:
single page; multi-page numbering, order, selection and de-duplication; textless page;
`0`, `7`, `E=mc2 (1)`, `a < b & c > d`, `---`, `[1]`; truncation and the 36,000-character
budget; caption-based figure discovery through the boundary (one backend call);
CropBox sentinel with the default backend **and** the `Pypdfium2TextBackend` (visible text
present, off-page text absent); damaged and truncated PDFs; encrypted PDF; backend failure
(controlled, no leaked text in the message or logs, `pypdf` forbidden); page-count mismatch;
the PyMuPDF document is closed when the backend fails; the reader works with `Page.get_text`
disabled (so it cannot be calling PyMuPDF text itself); invalid selections never reach the
backend.  The fake backends are stand-ins; the real adapters run in the CropBox and
parity tests.

Mutation checks (scratch copies, restored and byte-compared): the original direct-PyMuPDF
`read_pdf` fails 8 of the 22; a backend failure turned into empty pages fails 3.

### 6. Execution

Interpreter: `C:/Users/h.behtooei/AppData/Local/Temp/opencode/deeptutor-phase2-venv` (Python 3.14.3).

```
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/utils/test_pdf_text_backends.py tests/utils/test_pdf_text_geometry.py tests/utils/test_pdf_text_fidelity.py tests/utils/test_document_extractor.py
```

Exit 0: 542 passed, 1 xfailed (strict Phase 3.0 blank-glyph), 0 failed, 0 skipped.

```
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/services/research
```

Exit 0: 51 passed (29 existing, 22 new).

```
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/services/research tests/services/rag/test_llamaindex_pdf_failure_dispatch.py tests/services/rag/test_llamaindex_document_loader.py tests/services/parsing tests/runtime/test_isolated_worker.py tests/services/session/test_attachment_parsing.py tests/knowledge --ignore=tests/knowledge/test_linked_folder_sync.py
```

Exit 1: 466 passed, 2 failed.  Both are the failures of Phases 3.3 to 3.5, in files this phase
did not touch: `test_cache.py::test_load_ir_absolutizes_relative_img_paths` (Windows path
expectation) and `test_indexing_run.py::test_readiness_is_local_and_cancel_requires_writable_owned_task`
(`data/user/settings/main.yaml` missing; `test_linked_folder_sync.py` stays ignored for the
same reason).  Warnings: `PytestWarning: (rm_rf)` only.  `ruff` is not installed.  The
reader was tested at `read_pdf`; I did not add a `ResearchClient.read_paper` end-to-end test.

### 7. Remaining direct readers and the order recommended

1. **`source_pages.py` and `lesson_evidence.py`, together.**  Highest security and commercial
   exposure (uploaded PDFs feed the retrieval index and citations) and one shared contract
   (sorted page text).  **Blocked** on a decision: either add a validated sorted-text
   capability to the boundary, or accept content-stream order and re-validate the page-evidence
   tests.  Needs real-document ordering checks on both engines first.
2. **`reading/extract.py`.**  Product feature, high exposure, but the text anchors stored
   annotations: needs a refresh/re-extraction plan, a decision on the `extractor="pymupdf"`
   manifest value that `reading/refresh.py` selects on, and an outline/title source.
3. **`source_visuals.py`.**  Rendering and clipped text; needs a region-text capability and a
   render backend; migrate last.
4. **`mineru/normalization.py`**: optional engine, low exposure.
5. Not text readers but still PyMuPDF: `reading/export.py`, `reading/page_render.py`,
   `document_images.py`, the PyMuPDF4LLM engine, and the page count/rendering part of
   `read_pdf` itself.

### 8. Known limits and costs

- The boundary is not complete while the readers above bypass it; PyMuPDF remains a runtime
  dependency of the application, including inside the migrated function.
- Not solved and not claimed: invisible, white, tiny or covered text; OCR text layers; formula
  reconstruction; `/Rotate 90` reading order (PDFium order is passed through); vertical
  writing; CropBox edge cases; real-world PDFs (all tests are synthetic).
- **Image-inspection worker (Phase 3.5):** one extra isolated worker run per candidate PDF
  (blank, image-only or all-bracketed text), re-running image extraction.  Not optimised in
  this phase; record it as a commercial performance item for a separately tested change.
- OCR eligibility, the Phase 3.3 to 3.5 failure policy and LiteParse handling are unchanged;
  LiteParse remains untested.

### 9. Commercial and licensing gates (Assumptions to confirm; this is not legal advice)

- PyMuPDF and MuPDF are distributed by Artifex under AGPL or a commercial licence, and the
  PyMuPDF4LLM add-on is related.  **Assumption:** a proprietary hosted service needs a
  suitable Artifex commercial licence or must avoid them at runtime.  Keeping the source and
  adapters in this repository does not grant that permission.
- Gate 1: a written decision (owner and counsel) on whether the proprietary runtime may import
  PyMuPDF/PyMuPDF4LLM, with the licence evidence kept in the repository's licensing record.
- Gate 2: if not cleared, every reader in section 7 and the non-text uses (rendering,
  images, annotations, MinerU normalisation) need a PyMuPDF-free path, or those features are
  disabled or isolated for the hosted product.
- Gate 3: validate `Pypdfium2TextBackend` on real documents (ordering, hyphens, `/Rotate 90`,
  math, CropBox) before it becomes the default; the default is **unchanged**.
- Gate 4: review the licence and data flow of pypdfium2/PDFium and of any optional OCR
  engine (LiteParse or an external provider) for privacy, cost and redistribution.
- Gate 5: a dependency and licence inventory step in release, so an unreviewed PDF library
  cannot enter the runtime.
- Nothing in this phase adds a dependency, font, PDF, OCR asset or network call, and nothing
  here declares PyMuPDF commercially cleared.

## Phase 3.7 - Sorted-text contract feasibility and Research-reader cost audit

Status: audit and contract design only. **No production code, dependency, default or
adapter was changed.** Two test files were added or extended (section 12). Labels used
below: **Verified** (read in code, or measured/observed on the installed engines),
**Synthetic** (observed on a generated fixture; says nothing about real documents),
**Inferred** (reasoned from the above, not measured), **Untested**. Nothing here claims
that a general reading-order algorithm exists, that pypdfium2 can replace PyMuPDF in the
sorted readers, or that any path is production-ready or commercially cleared.

Environment (Verified): Python 3.14.3, Windows 11, 12 logical CPUs; PyMuPDF dist `2.0`
(MuPDF 1.28.5); pypdfium2 5.14.0 (PDFium 156.0.8076.0); pypdf 6.21.1; llama-index-core
0.14.25. `pyproject.toml` declares `PyMuPDF>=1.26.0` and `pypdfium2>=5.14.0,<5.15.0`.

Path correction: the Phase 3.7 request names `deeptutor/reading/lesson_evidence.py`; the
file is `deeptutor/learning/lesson_evidence.py`. `deeptutor/reading/` has no such file.

### 1. What `get_text(sort=True)` is in the installed PyMuPDF (Verified, source read)

`Page.get_text("text", sort=True)` is routed to `pymupdf.utils.get_sorted_text`. It is not
the older "sort blocks by (bottom, left)" step (that code still exists in
`TextPage.extractText(sort=True)` but `Page.get_text` does not use it for `"text"`). The
installed algorithm:

1. take the page's **words** (`get_text_words(sort=True)`: words ordered by bottom edge,
   then left edge; consecutive words whose top **or** bottom edge differs by at most 3 pt
   are treated as one line and re-ordered left to right);
2. group words into lines with the same 3 pt rule; inside a line sort by left edge;
3. rebuild each line: the gap to the previous word becomes a **run of spaces** (about
   one space per character of word width), so the layout is simulated horizontally;
4. sort lines by bottom edge; the vertical gap between lines becomes `1 + min(5, gap in
   line heights)` newlines, i.e. **blank lines**;
5. the result has **no trailing newline**.

Consequences (all Verified on the fixtures in section 3):

- it is a word-level layout reconstruction, not a permutation of the default text;
- two columns that share baselines are merged **into the same output line**;
- word order inside a line is **left-to-right on the page**, which is visual order and is
  therefore the reverse of the logical order for right-to-left text;
- whitespace is rebuilt: authored space runs collapse, gaps become spaces and blank lines.

**Version dependence (Inferred / Untested):** the project floor is `PyMuPDF>=1.26.0`. Only
the installed version was exercised. When `Page.get_text(sort=True)` began to use
`get_sorted_text` was not established and no other PyMuPDF version was installed, so "sorted"
means "what the installed version does", not a stable, documented contract.

### 2. Caller contracts (Verified, code read)

| Reader | Where it runs | Call | Granularity | Downstream use |
| --- | --- | --- | --- | --- |
| `build_pdf_documents` (`services/rag/source_pages.py:141`) | indexing of knowledge-base PDFs (uploaded by users) via `document_loader.py:337`, and `legacy_page_index` | `pymupdf.open(path)`, `page.get_text(sort=True).strip()` for **every page** | one string per physical page | becomes `Document.text` (or the fallback when no located IR exists), is chunked by `SentenceSplitter(512, 50)`, stored in the docstore; `page_status` is `searchable` or `needs_ocr` from the stripped string; `page_index` is 0-based |
| `_enrich_pages` (`learning/lesson_evidence.py:123`) | lesson preparation, KB PDFs resolved by digest | `pymupdf.open(path)`, `pdf[page_index].get_text(sort=True).strip()` for **one page per candidate**, up to 12 candidates, **no page cap** | one page | `parsed in native` decides the branch; `native.find(parsed)` positions an 8,000-char window; otherwise parsed OCR/IR text plus `native[:remaining]` is concatenated; text is JSON-dumped to the model |
| `read_pdf` (`services/research/primitives.py`) | network-fetched arXiv PDFs, `asyncio.to_thread` | shared boundary (Phase 3.6) | page text for selected pages | model evidence, 4,000 chars per page, 36,000 total, at most 20 pages, at most 500 pages |
| `get_pdf_text_backend()` users | text-only parse path (`document_extractor.py:414`) and `read_pdf` | `extract_text(data, filename=...)` | all pages, default order | markdown for the index, research evidence |

Findings that matter for the contract:

- **Order and whitespace are both part of the contract.** Neither sorted reader stores
  offsets, but both feed whitespace-sensitive logic: chunk boundaries in the splitter, the
  exact substring test `parsed in native`, and the 8,000-character window arithmetic.
  `_selection_excerpt` first tries `quote in text` and only then a whitespace- and
  Unicode-normalized comparison, so quote checks tolerate whitespace changes but
  `parsed in native` does not.
- **The two readers must produce the same page text.** The chunk `parsed` was cut from the
  `build_pdf_documents` text; `_enrich_pages` looks for it in its own extraction. If only one
  reader changes, `parsed in native` becomes false for every page and the OCR-merge branch
  runs: the result is `parsed + "\n" + native[:remaining-1]`, i.e. the page text appears twice
  and the 8,000-character window is no longer centred on the hit. Demonstrated by
  `TestSortedReadersShareOneTextDefinition` (Verified).
- **Index identity.** `legacy_page_index` keys its sidecar directory on the literal
  `native-pdf-page-v1` (when no parse-cache hit exists). That string is not tied to the text
  definition, so a change of text definition would reuse stale sidecars unless the string
  changes. `validate_evidence` does not compare `parser_signature`.
- **Error contracts differ from the boundary's.** `CorruptDocumentError` derives from
  `DocumentExtractionError(Exception)`, **not** `RuntimeError`/`ValueError`. `_enrich_pages`
  catches `SourcePageError`, `RuntimeError`, `ValueError`, so an encrypted-PDF error from the
  boundary would escape it. `PdfTextExtractionError` is a `RuntimeError` and would be caught.
  The loader maps only `(pymupdf.FileDataError, OSError)` around `build_pdf_documents`, so a
  boundary error would also escape there. `build_pdf_documents` itself raises `SourcePageError`
  for `pdf.needs_pass`.
- `source_pages` keeps PyMuPDF for non-text work in the same function (`get_label`,
  `get_images`, `get_drawings`, `page_count`); `lesson_evidence` resolves and authorizes the
  file first (`resolve_source`) and then opens it by path.
- Neither sorted reader uses the common adapter, directly or indirectly. The text-only parse
  path and `read_pdf` do, in default (content-stream) order.

### 3. Fixture corpus and the basis of each expected order (Synthetic)

All PDFs are generated in memory with PyMuPDF `insert_text` at known coordinates (A4,
595 x 842, y measured from the top), except F6, the existing Persian fixture. "Expected" is
always the **known visual layout**, stated independently of any engine; it is not the order
one backend happens to return.

| ID | Page | Content stream order | Expected (visual layout) |
| --- | --- | --- | --- |
| F1 | single column | natural | Heading (y 80), paragraph lines (y 120, 136, 180), top to bottom |
| F2 | two columns, x 72 and 320 | shuffled: R-heading, R-line-two, L-heading, L-line-two, R-line-one, L-line-one | left column top to bottom, then right column top to bottom |
| F3 | F2 plus a full-width title (y 60) | title first, then shuffled | title, left column, right column |
| F4 | single column, 4 blocks at y 100/200/300/400 | C, A, D, B | A, B, C, D |
| F5 | identifier and formula-like text | natural | `Order ID: ABC-123-XYZ`, `E=mc2 and a<b, x_1+x_2` (text fidelity only; no claim about stacked or two-dimensional notation) |
| F6 | existing `persian_mixed.pdf`, four lines | logical (documented in Phase 2.1) | four lines top to bottom; **logical** word order inside each line (right-to-left on the page) |
| F7 | three lines, `/Rotate 90` (also 0/180/270) | natural | LINE ONE, LINE TWO, LINE THREE (unrotated top to bottom) |
| F8 | paragraph at y 420, heading at y 80 | paragraph first | heading, paragraph |
| F9 | short text `0`, `7`, `---`, `[1]`, `a  b   c`, `.` | natural | same strings, same order |
| F10 | CropBox y 0..400; text at y 100, 300, 700 | natural | the two visible lines; the y-700 line is off the page |

Not claimed: F6 is a single-column page. It tests within-line direction and mixed
Latin/number segments only; **no Persian multi-column or Persian block-order fixture was
built**, because the available PyMuPDF `insert_text` path cannot represent Persian reliably
(Phase 2.1) and no fonts may be added.

### 4. Observed order on the same bytes (Verified on the fixtures; Synthetic)

"default" is PyMuPDF `get_text()` (identical to the PyMuPDF adapter, checked), "sort" is
`get_text(sort=True)`, "pdfium" is the `Pypdfium2TextBackend` output (raw `get_text_range`
agrees up to the adapter's own normalizations). Blank lines are omitted below.

| ID | default / PyMuPDF adapter | sort=True | pdfium adapter | matches expected |
| --- | --- | --- | --- | --- |
| F1 | expected | expected | expected | all three |
| F2 | R-head, R-two, L-head, L-two, R-one, L-one | `LEFT HEADING` + a run of spaces + `RIGHT HEADING`; then `Left ... one.` + spaces + `Right ... one.`; then the two "two" lines the same way | R-head, R-two, L-head, L-two, `Left paragraph line one. Right paragraph line one.` | **none** |
| F3 | title, then as F2 | title, then merged rows as F2 | title, then as F2 (pdfium) | **none** |
| F4 | C, A, D, B | A, B, C, D | C, A, D, B | **sort only** |
| F5 | expected | expected | expected | all three |
| F6 | see section 5 | see section 5 | see section 5 | see section 5 |
| F7 (`/Rotate 90`) | ONE, TWO, THREE | ONE, TWO, THREE | **THREE, TWO, ONE** | default, sort |
| F7 (0/180/270) | expected | expected | expected | all three |
| F8 | paragraph, heading | heading, paragraph | paragraph, heading | **sort only** |
| F9 | `a  b   c` kept | `a b  c`; blank lines between lines; no trailing newline | `a b c` | none identical (see A) |
| F10 | two visible lines | two visible lines | two visible lines | all three |

Diagnostic only (not a proposal): PDFium character boxes (`get_charbox`), clustered by
vertical centre within 4 pt and sorted by x, give F4 and F8 in the expected order, give F2/F3
the same merged rows as `sort=True`, and **include the off-page line in F10**. Geometry is
therefore not a safe source of text unless the visibility filter is applied first.

### 5. Evaluation by criterion (not collapsed into a score)

**A. Text-content fidelity (Verified, Synthetic).** On F1-F5 and F7-F10 the multiset of
non-whitespace characters is identical for default, sort and pdfium. `sort=True` is *not* a
pure reordering: the exact text differs from default even on F1 (blank lines, no trailing
newline), and `a  b   c` becomes `a b  c` (sort) or `a b c` (pdfium). Authored identifiers,
numbers, punctuation and the ASCII formula survive in all three. On F6 the multisets differ
between PyMuPDF and pdfium (PyMuPDF yields the presentation form U+FEFC for the first word;
Phase 2.1), and `sort=True` additionally fragments that word.

**B. Visual block order (Verified, Synthetic).** Only `sort=True` recovers vertical order
when the stream is shuffled (F4, F8). No method produces column-major order (F2, F3):
`sort=True` merges columns into shared lines, and PDFium also merges same-baseline fragments
in some lines (`Left ... one. Right ... one.`). A full-width title above the columns (F3) is
placed first by every method, but the columns beneath it are not separated.

**C. Logical Unicode sequence (Verified on F6).** Documented fold only (whitespace and ZWNJ
removed, U+064A folded to U+06CC; no NFKC, no reversal): none of the three equals the authored
text, because of the presentation form and, for pdfium, the leading period. Line 1 tokens:

- default: `سﻼم دنيا. این یک آزمون متن فارسی است.` (logical word order);
- pdfium: `.سلام دنيا. این یک آزمون متن فارسی است` (logical word order, trailing period moved
  to the front of the line; line 2's mixed segment is re-ordered as in Phase 2.1);
- sort=True: `است فارسی متن آزمون یک این .دنيا مﻼ س.` (**visual left-to-right word order, the
  reverse of the logical word order**, and the first word split into pieces).

So on this page the sorted reader the product uses today returns Persian words in reverse
logical order, while the default and the PDFium adapter keep logical word order. Pinned by
`test_known_limit_sort_true_returns_persian_words_in_visual_not_logical_order`. Whether
that is acceptable for retrieval, quoting and citation of Persian sources is an **owner
decision**; this phase does not take it, and "equal to `sort=True`" is not obviously the right
target for right-to-left text.

**D. Page rotation (Verified, Synthetic).** F7 for `/Rotate` 0/90/180/270: default and sort
keep top-to-bottom order in all four; the PDFium adapter reverses the lines only at 90
(`THREE, TWO, ONE`). A two-line check with both stream orders (TOP at y 100, BOTTOM at y 600)
shows what PDFium does: at 0 and 180 it follows the stream; at **90 it returns BOTTOM first
whichever line is first in the stream; at 270 it returns TOP first whichever is first in the
stream**. `sort=True` returned TOP, BOTTOM at all four rotations (checked with the bottom-first stream). Phase
2.5 showed PDFium's character boxes and `get_bbox()` do not change with `/Rotate`, and that the
reversal depends on the pair (text direction, page rotation): the ordering change comes from
PDFium's own line ordering, not from the content stream, not from the character geometry, and
not from the adapter. Its internal cause is still unknown, and `/Rotate 90` ordering remains
unresolved.

**E. Hidden or off-page text (Verified, Synthetic).** `sort=True`, the PyMuPDF adapter and the
PDFium adapter all exclude the off-page line on F10; raw `get_text_range` and a geometry
diagnostic that does not filter would include it. A sorted capability must therefore be
built on the already-filtered text (or filter first), never on raw geometry.

### 6. Proposed shared sorted-text contract (design only, not implemented)

Goal: let `source_pages` and `lesson_evidence` call the boundary **without any adapter
silently claiming an order only PyMuPDF has been shown to produce**.

```
class PdfTextOrder(str, Enum):
    CONTENT_STREAM = "content_stream"   # what both adapters return today
    VISUAL_LINES = "visual_lines"       # candidate name; semantics below

extract_text(data, *, filename="", pages=None, order=PdfTextOrder.CONTENT_STREAM) -> PdfTextResult
PdfTextResult(pages=..., total_pages=int, order=PdfTextOrder)      # additive fields
backend.supported_orders: frozenset[PdfTextOrder]
```

- **Explicit mode, not a boolean.** `order` is an enum; the default keeps today's behavior,
  so existing callers and test doubles (which call `extract_text(data, filename=...)`) are
  unchanged.
- **A caller that needs sorted output says so, and fails closed.** Requesting an order the
  backend does not support raises `PdfTextExtractionError(reason="unsupported_order")`. There
  is no "best effort" path, and the result reports the order actually delivered (always the
  requested one, otherwise an error). A degraded-capability flag was considered and left out:
  no caller needs best-effort sorted text, and it would reintroduce the silent-claim risk.
- **Page selection (needed by `lesson_evidence`, section 8).** `pages` is an optional,
  keyword-only sequence of physical 1-based page numbers, default `None` (all pages).
  Returned `PdfTextPage.page_number` stays the physical number, in ascending order, one entry
  per requested page. Because `PdfTextResult.page_count` is `len(pages)`, a selected result
  needs the new `total_pages` (the Phase 3.6 guard `result.page_count != expected_pages` must
  then compare `total_pages`). Out-of-range pages are an error (`ValueError`-style, before any
  extraction), never an empty page. This does **not** change the existing public contract: both
  new parameters and the new field are additive with defaults.
- **No raw engine objects.** The result stays text per page.
- **Normalization stated, not implied.** LF line endings; pages end according to the mode's own
  rule (callers that strip, such as both sorted readers, are unaffected). No NFKC, no reversal,
  no whitespace collapsing beyond what a mode defines.
- **Errors consistent with the adapters.** `CorruptDocumentError(reason="encrypted")`,
  `PdfTextExtractionError(reason in unreadable | geometry | internal | unsupported_order)`.
  Callers must map these explicitly (section 9, AC6).
- **Visible-page filtering is a precondition of every mode**, not an option (test F10).

Minimum properties an adapter must demonstrate before it may list `VISUAL_LINES` in
`supported_orders`:

| # | Property | Evidence required |
| --- | --- | --- |
| P1 | deterministic: identical bytes, identical text | repeat-run test |
| P2 | independent of content-stream order | F4 and F8 produce the expected vertical order |
| P3 | same visible-page filtering as the default mode | F10 |
| P4 | physical 1-based numbering, one entry per requested page | page-selection tests |
| P5 | same non-whitespace characters as the default mode | multiset test on F1-F5, F7-F10 |
| P6 | LF endings; documented whitespace policy | exact strings on F9 |
| P7 | **explicit within-line direction policy** (left-to-right by x as PyMuPDF does today, or engine logical order) | F6 token-order test; owner decision |
| P8 | columns: no claim. A mode that interleaves columns must say so | F2/F3 pinned as a known limit |
| P9 | page rotation: only the rotations that pass F7 may be claimed (`/Rotate 90` currently fails for PDFium) | F7 at 0/90/180/270 |
| P10 | same error classes as the default mode | existing error tests |

Explicitly **not** part of the contract: column-aware reading order, formula or
two-dimensional notation (fractions, roots, matrices, scripts), vertical writing, tables,
headers and footers, byte-for-byte equality with PyMuPDF output.

### 7. Can pypdfium2 satisfy the contract today? (Verified gaps; Inferred effort)

**No, not without a new layout-analysis step.** Verified gaps, on the installed 5.14.0:

1. it returns content-stream order (F4, F8 fail P2); there is no sort option;
2. PDFium text ranges are not word-segmented; pypdfium2 exposes no word list, so lines would
   have to be rebuilt from character boxes (`get_charbox`) after the visibility filter;
3. its own line merging joins same-baseline fragments across columns, so reordering *its
   lines* cannot undo the merge; the clustering has to start from characters;
4. within-line direction (P7) must be decided for right-to-left runs; a simple x-sort would
   reproduce PyMuPDF's visual order and reverse Persian logical order (F6), while keeping
   PDFium's order keeps logical order but then differs from today's sorted output;
5. `/Rotate 90` and `/Rotate 270` change PDFium's line order (P9), and character boxes are
   unrotated user-space boxes, so a display-space transform would be needed;
6. whitespace cannot be made byte-equal to PyMuPDF's space-run layout (P6), so a
   pdfium-backed index and a PyMuPDF-backed enrichment could never share one text definition.

Minimum future work (not designed here): (a) character-level line clustering by vertical
overlap on visibility-filtered text; (b) an owner-approved direction policy for RTL and mixed
runs, validated on a Persian corpus larger than one single-column page; (c) a whitespace
policy; (d) display-space handling for `/Rotate`; (e) validation on real documents: two-column
papers, textbooks, tables, scanned pages with an OCR text layer, tagged PDFs. Until then the
PDFium adapter must **not** list `VISUAL_LINES`.

### 8. Research-reader benchmark (Phase 3.6 `read_pdf`)

**Method (Verified).** Reference = `git show HEAD:deeptutor/services/research/primitives.py`
saved to the scratchpad and imported as a separate module; the production file was not touched.
The reference extracts text only for selected pages (twice per returned page) and for all pages
only during caption discovery. Both functions were called on the same in-memory PDFs generated
with `insert_textbox` (8 pt, deterministic word cycle, optional `Figure N:` captions). Warm-up 2,
7 repetitions, median of `time.perf_counter`, milliseconds, single process, single machine,
no concurrency. Outputs were compared as dicts and image bytes. Scripts and raw output are in
the session scratchpad (`bench37_read_pdf.py`, `bench37_out.txt`); they are not part of the repo.

| Case | Input | Pages / requested / returned | HEAD (ms) | Migrated, PyMuPDF backend (ms, ratio) | Migrated, pypdfium2 backend (ms, ratio) |
| --- | --- | --- | --- | --- | --- |
| C1 | 1.6 KB | 2 / default / 2 | 2.1 | 1.9 (0.91x) | 2.4 (1.12x) |
| C2 | 79 KB | 100 / 3 / 3 | 7.3 | 111.7 (15.2x) | 158.5 (21.6x) |
| C3 | 158 KB | 200 / 1 / 1 | 4.0 | 255.2 (64.2x) | 395.5 (99.6x) |
| C4 | 395 KB | 500 (cap) / 1 / 1 | 10.8 | 879.2 (81.3x) | 871.4 (80.5x) |
| C5 | 158 KB | 200 / default / 20 (9 truncated, 36,000 chars) | 45.9 | 206.6 (4.5x) | 299.8 (6.5x) |
| C6 | 38 KB | 40 x 5,000 chars / 20 / 20 (all truncated, 36,000 chars) | 97.4 | 116.5 (1.2x) | 116.6 (1.2x) |
| C7 | 158 KB | 200 / figures=True / 8, 2 renders | 309.7 | 370.9 (1.2x) | 383.9 (1.2x) |

- **Output equality (Verified):** in every case the migrated result with the PyMuPDF backend
  equals the pre-migration result exactly (page rows, truncation flags, 4,000-character page
  limit, 36,000-character budget, rendered pages and PNG bytes); with the pypdfium2 backend the
  page rows are equal (ASCII fixtures only).
- **Components, C3:** `fitz.open` + `page_count` 0.6 ms; full-document PyMuPDF backend 295.7 ms;
  full-document pypdfium2 backend 368.0 ms. The extra cost is the text extraction of pages that
  are not returned, not the second parse.
- **Run-to-run spread** is large on this machine (C4 migrated: 673 to 1,340 ms); read the ratios
  as orders of magnitude.

**Interpretation.**

- *Verified:* when a few pages of a long PDF are requested, the migrated reader is 15x to 99x
  slower than the pre-migration reader, because it extracts all pages (up to 500) in one call;
  when the request covers a large part of the document, or for a 2-page PDF, the difference is
  0.9x to 1.2x (C5 4.5x).
- *Verified:* the absolute worst case at the 500-page cap is about 0.9 s on this machine (about
  1.1 ms per 3,000-character page), run in a worker thread.
- *Inferred, not measured:* a typical 15-40 page research paper therefore costs tens of
  milliseconds in total; that is small next to the network fetch and the model call that
  surround it. The cost is real and avoidable, **not a blocker**, and not a reason to change
  production now.
- The reader parses the PDF twice (PyMuPDF for page count, the cap and rendering; the backend
  for text). Text extraction and rendering are sequential in the same call; neither needs the
  other's document handle, so they could have independent lifetimes, but today the handle is
  also used for the page-count guard.
- **Can the boundary express page selection without changing its public contract?** Yes: an
  additive `pages` argument and `total_pages` field (section 6). Not implemented here.
- Page-scoped extraction is justified for `read_pdf` only by the C2-C4 cases, which are
  measured; it is justified much more strongly for `lesson_evidence` (next).

**Cost shape of the two sorted readers if they used the boundary without page selection
(Verified, Synthetic; `bench37_sorted_readers.py`)**, 3,000 characters per page, 12 candidate
pages, warm-up 1, 5 repetitions, median ms:

| Pages | `_enrich_pages` today (open per candidate, one page, `sort=True`) | one page, default `get_text` | via boundary, no page selection, PyMuPDF backend | via boundary, no page selection, pypdfium2 backend |
| --- | --- | --- | --- | --- |
| 500 | 347 | 82 | 6,534 | 8,409 |
| 1,000 | 384 | 114 | 12,906 | 17,013 |

| Pages | `build_pdf_documents` today (every page `sort=True`) | every page default `get_text` | via boundary, PyMuPDF backend (default order) | via boundary, pypdfium2 backend |
| --- | --- | --- | --- | --- |
| 500 | 12,149 | 500 | 491 | 691 |
| 1,000 | 24,477 | 991 | 988 | 1,368 |

- **`lesson_evidence` needs page selection**: without it a lesson preparation on a 500-1,000
  page book would cost 6.5 to 17 s of extraction instead of about 0.35 s (18x to 44x), and it
  has no 500-page cap.
- `sort=True` itself is expensive: about 24 ms per page versus about 1 ms for default text
  (the algorithm runs in Python over words). Any engine that produced equivalent text without
  it would also be faster at index time; this is a measured *opportunity*, not a reason to
  skip the semantic work above.

### 9. Acceptance criteria for migrating `source_pages` and `lesson_evidence`

The two readers have **different needs** (whole document and `needs_pass`/labels/images in
`source_pages`; one page, no cap, authorization first, a different error vocabulary in
`lesson_evidence`) but **one text definition**. Criteria for the implementation phase:

- **AC1 Page numbering.** `page_index` stays 0-based in `SourceRef` and metadata; the boundary
  is 1-based; a test at the first and last page; result page count must equal the document's
  (`total_pages`) or the page is refused.
- **AC2 One definition.** For the same bytes and page, the text indexed by `build_pdf_documents`
  and the text read by `_enrich_pages` are the same string; `enriched.count(chunk) == 1` for an
  indexed chunk (test `TestSortedReadersShareOneTextDefinition` must keep passing, with its
  monkeypatching moved to the boundary).
- **AC3 Sorted semantics.** The PyMuPDF adapter's `VISUAL_LINES` returns text byte-identical to
  today's `get_text(sort=True)` on the whole fixture corpus (F1-F10) for the pinned installed
  version; a version check or test must fail loudly if a newer PyMuPDF changes it. The PDFium
  adapter either raises `unsupported_order` or passes P1-P10.
- **AC4 Empty and placeholder pages.** `page_status` (`searchable` / `needs_ocr`) and the
  `[Unsearchable PDF page N]` placeholder are unchanged for blank and whitespace-only pages.
- **AC5 Visible-page filtering** (F10) holds in the sorted mode for every adapter that claims it.
- **AC6 Errors.** Encrypted: `SourcePageError("Password protected PDFs cannot supply teaching
  evidence.")` in `source_pages`; `LessonUnavailable` in `lesson_evidence`. Because
  `CorruptDocumentError` is not a `RuntimeError`/`ValueError`, both mappings and the loader's
  `except (FileDataError, OSError)` must be extended explicitly and tested. No pypdf fallback,
  no page text or engine message in logs or user-facing errors.
- **AC7 Empty versus unavailable.** A page without text and a page index outside the document
  remain different outcomes (`needs_ocr` versus "page unavailable").
- **AC8 Offsets and windows.** `parsed in native`, `native.find(parsed)` and the 8,000-character
  window behave as today; the two existing tests that monkeypatch `pymupdf.Page.get_text`
  (`test_page_enrichment_never_discards_the_hit_near_end_of_a_long_page`,
  `test_page_enrichment_retains_long_ocr_text_when_native_text_differs`) are rewritten at the
  boundary, not deleted; `_selection_excerpt` unchanged.
- **AC9 Stability and index identity.** Identical bytes give identical text on repeated calls;
  the string `native-pdf-page-v1` changes **if and only if** the text definition changes, and a
  sidecar built under one definition is never reused under another.
- **AC10 Performance.** `lesson_evidence` uses page selection (section 8); `source_pages` indexing
  is not slower than today.
- **AC11 No mixed engines.** Index time and enrichment time use the same engine and order; a
  mismatch is a refusal or a rebuild, not a silent branch change.
- **AC12 Unicode.** The owner-chosen RTL policy (P7) is pinned by the Persian fixture; no
  normalization or reversal inside an adapter.
- **AC13 Dependencies.** `source_pages` may still import PyMuPDF for labels, images and drawings;
  that residual dependency is listed, not hidden.

**Together or separately?** Together, in one change, once the prerequisites exist: AC2 and AC9
tie them to one text definition, and migrating one alone changes the branch taken by the other
(demonstrated). They still need different boundary features (`pages=` for `lesson_evidence`), so
the boundary extension comes first and is shared.

### 10. Recommended order

1. **Phase 3.8 (small, measured, low risk):** add `pages=` and `total_pages` to the boundary
   (additive, both adapters) and use them in `read_pdf`, removing the 15x-99x relative cost
   measured above. No new order mode, no semantic change.
2. **Owner decision on right-to-left sorted text (P7)**, using F6: keep PyMuPDF's visual
   word order, or define the sorted contract as vertical line order with the engine's logical
   order inside each line. Also decide whether a pinned PyMuPDF version is acceptable (section 1).
3. **Boundary `order` mode** with PyMuPDF delegating to today's `get_text(sort=True)` and
   PDFium raising `unsupported_order`; migrate `source_pages` and `lesson_evidence` together
   (AC1-AC13). With the PyMuPDF adapter delegating, text is unchanged and no index rebuild is
   needed; if the default is ever switched to pypdfium2 the sorted readers then fail closed
   instead of silently changing semantics. This centralizes access; it does **not** remove
   PyMuPDF from the sorted path.
4. **Separate evaluation** of a PDFium layout capability on real documents (section 7).
5. Remaining direct readers as listed in Phase 3.6 (`reading/extract.py`, `source_visuals.py`,
   `mineru/normalization.py`).

### 11. Scope kept (unchanged decisions)

True vertical writing remains outside the MVP. Persian right-to-left layout is a reading-order
and direction-policy question (P7), not vertical writing. Page rotation and rotated text stay in
scope; `/Rotate 90` ordering in the PDFium adapter is **unresolved**. Mathematical layout is a
separate evaluation: F5 shows only that ASCII `E=mc2` and `a<b, x_1+x_2` survive as characters; it
says nothing about fractions, roots, matrices, superscripts or subscripts, which need visual or
structured extraction. No formula parser or vertical-writing support was added.

### 12. Tests and execution (Verified)

Added `tests/utils/test_pdf_sorted_text_contract.py` (18 tests):

- `TestKnownVisualOrderSeparatesTheMethods` - a control page where all methods agree; F4 and F8
  where only `sort=True` recovers the known order; F2 pinned as a known limit.
- `TestSortTrueIsNotAPureReordering` - same non-whitespace characters, different whitespace,
  blank lines and trailing newline.
- `TestPersianAndRotationLimits` - Persian word order (visual versus logical) and the
  `/Rotate` 0/90/180/270 grid including `sort=True`.
- `TestVisiblePageFilteringHoldsForEveryMethod` - F10.
- `TestTheBoundaryDoesNotClaimSortedOutput` - `extract_text` has no sort or order parameter and
  both adapters return content-stream order (mutation check: making the PyMuPDF adapter sort
  silently fails 3 tests).
- `TestSortedReadersShareOneTextDefinition` - the containment coupling and the OCR-merge branch.

Extended `tests/services/research/test_read_pdf_shared_boundary.py` with
`TestSelectionAndPageCapLimitsArePreserved` (9 tests: more than 20 pages, including 21 before
de-duplication, exactly 20, invalid values, the 500-page cap). Each case was first checked to
behave identically on the pre-migration `read_pdf` from git HEAD.

Commands (Python 3.14.3 venv, `PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q`):

- required four files (`test_pdf_text_backends`, `_geometry`, `_fidelity`, `test_document_extractor`):
  exit 0, 542 passed, 1 xfailed (the strict Phase 3.0 blank-glyph expectation), 0 failed, 0 skipped;
- `tests/services/research`: exit 0, 60 passed (51 before this phase);
- the two new or modified files: exit 0, 49 passed;
- existing readers' tests (`tests/services/rag/test_mastery_source_pages.py`,
  `tests/agents/chat/test_mastery_source_request_boundary.py` and the four
  `tests/capabilities/test_mastery_*` files that import them): exit 0, 148 passed;
- the Phase 3.6 broader group (research, loader dispatch and loader, parsing, isolated worker,
  attachment parsing, `tests/knowledge` without `test_linked_folder_sync.py`): exit 1, 475 passed,
  2 failed - the same two as before in untouched files: the Windows path expectation in
  `tests/services/parsing/test_cache.py::test_load_ir_absolutizes_relative_img_paths` and the missing
  `data/user/settings/main.yaml` in
  `tests/knowledge/test_indexing_run.py::test_readiness_is_local_and_cancel_requires_writable_owned_task`;
- union of the required files, the new file, research and the reader tests with warnings shown
  (`-o addopts=""`): exit 0, 768 passed, 1 xfailed; all 109 warnings are `PytestWarning: (rm_rf)`.

Not run: the other files that import the loader and need `main.yaml` (unchanged blockage).

### 13. Remaining risks and limits

- **Synthetic fixtures only.** No real-world PDF was used: no two-column papers, textbooks,
  tables, forms, tagged PDFs, scanned pages with an OCR layer, or documents with unusual fonts.
  Every observation above may differ on real documents.
- Only the installed engine versions were exercised (PyMuPDF 2.0 / MuPDF 1.28.5, pypdfium2
  5.14.0); the declared PyMuPDF floor 1.26.0 was not tested.
- Single machine, single process, uniform synthetic text; timings are indicative.
- No column-aware reading order exists in either engine; `sort=True` interleaves columns.
- `/Rotate 90` (and 270) ordering in the PDFium adapter, right-to-left sorted order, hidden /
  white / tiny / covered text, ligatures, and formulas remain unresolved.
- Phase 3.5 limits (mixed text-and-scan documents are not OCR'd; LiteParse untested) are unchanged.
- **Commercial.** Both sorted readers, `source_visuals.py`, rendering and the text-only image
  step still import PyMuPDF/MuPDF directly, and the sorted path is the one with the highest
  exposure (user-uploaded PDFs in knowledge bases). PyMuPDF/MuPDF are offered under AGPL or a
  commercial Artifex licence; keeping the code in the repository does not grant permission to
  deploy it in a proprietary hosted service, and the PDFium adapter cannot replace the sorted
  readers until section 7 is done. This is an assumption to confirm with counsel, not legal
  advice, and nothing here declares PyMuPDF cleared.
- Not changed in this phase: `get_pdf_text_backend()` and the PyMuPDF default, both adapters,
  OCR rules, dependency declarations, the loader, `source_pages.py`, `lesson_evidence.py`,
  `primitives.py`, and `develop/` (not inspected).

## Phase 3.8 - Page-scoped text extraction in the shared boundary; Research reader

Status: implemented, tested and measured. Production changes: `deeptutor/utils/pdf_text.py`
(additive page selection) and `deeptutor/services/research/primitives.py` (`read_pdf`). **No
sorted-text mode, no reading-order logic, no `/Rotate 90` handling, no change to
`get_pdf_text_backend()` or the PyMuPDF default, no change to either adapter's text, to
`source_pages.py`, `lesson_evidence.py`, dependencies or deployment configuration.** Labels:
**Verified** (code read, or covered by a passing test), **Benchmark** (measured on synthetic
PDFs, one machine), **Assumption**, **Unresolved**. Nothing here claims a general performance
improvement, sorted-text compatibility, or commercial readiness.

Environment: Python 3.14.3, Windows 11, 12 logical CPUs; PyMuPDF dist `2.0` (MuPDF 1.28.5);
pypdfium2 5.14.0 (PDFium 156.0.8076.0).

### 1. What `read_pdf` accepted and returned before this phase (Verified, code read)

Callers: `ResearchClient.read_paper` (`asyncio.to_thread`), reached from the research tool's
`read`, `figures` and code-audit actions (`tools/research_tools.py`); tests call `read_pdf`
directly.

| Question | Behavior (unchanged) |
| --- | --- |
| Representation | `pages: list[int] \| None`, **original 1-based** page numbers, at every interface (tool argument, `read_paper`, `read_pdf`, result rows) |
| Validation in `read_paper` | must be a list of at most 20 positive `int`s (`bool` refused); not checked against the document |
| Validation in `read_pdf` | after the page count is known: more than 20 entries (counted **before** de-duplication), a non-`int`, a `bool`, `< 1` or `> total` raise `ResearchError("Choose at most 20 valid one-based source pages.")` |
| `pages=None` | default selection: caption pages (at most 20) when `figures` is true, otherwise pages 1..min(total, 20) |
| `pages=[]` | **same as `None`** (`pages or default`): an empty list means "default pages", not "no pages" |
| Duplicates | removed, keeping the first occurrence (`dict.fromkeys`) |
| Order | **request order**, not document order |
| Numbering | original page numbers; nothing is renumbered |
| Page cap | document-level: `total > 500` raises "Research PDF exceeds 500 pages..." before the selection is examined; zero pages raises "Primary PDF has no source pages." |
| Truncation and budget | applied per returned row, in row order, after de-duplication: `text[:min(4000, budget)]`, budget starts at 36,000; `text_truncated` compares the full page text with the cut text |
| Rendering | when `figures`, the first two selected pages (in row order) whose PNG is at most 5 MiB |
| Caption search | only when `figures` is true **and** `pages is None`: every page's text is searched with `^\s*(Figure\|Fig\.?\|图)\s*N[:：.]` |
| `partial` | no non-blank row, or fewer rows than the document's pages, or any truncated row |

What each operation needs:

| Operation | Needs |
| --- | --- |
| page count, 500-page cap, zero-page check, `total_pages`, `partial` | the page count only |
| selection validation | the page count only |
| caption discovery | **text of every page** (document-wide; cannot be reduced without changing which figure pages are found) |
| returned rows, truncation, budget | text of the selected pages only |
| rendering | PyMuPDF page geometry and pixels of the first two selected pages |

Text passes by implementation, from the code and confirmed by call counts (section 4): the
pre-migration reader called `Page.get_text()` **twice per returned page** (text, then the length for
`text_truncated`) and once per page during caption discovery; the Phase 3.6/3.7 reader extracted
**every page once** through the boundary; the Phase 3.8 reader extracts the returned pages once, and
every page only for caption discovery.

### 2. The shared contract (Verified)

```
PdfTextBackend.extract_text(data, *, filename="", pages: Sequence[int] | None = None) -> PdfTextResult
PdfTextResult(pages: tuple[PdfTextPage, ...], total_pages: int | None = None)   # None -> len(pages)
PdfPageSelectionError(ValueError)
```

- `pages=None` - every page in document order (unchanged behavior and text, including the Phase
  2.6 hyphen restoration and the Phase 2.8/2.9 visible-page filtering and LF policy).
- `pages=[...]` - original 1-based page numbers. The result holds exactly those pages, **once
  each, in first-request order** (duplicates dropped), each with its original `page_number`.
  This is the order `read_pdf` already used; it supersedes the "ascending order" in the Phase 3.7
  sketch, because a caller that already de-duplicates in request order needs no re-mapping.
- `pages=[]` / `()` - nothing is extracted and `total_pages` is still reported. Unlike
  `read_pdf`, the boundary treats an empty selection as "no pages".
- `total_pages` - the document's page count, independent of how many pages were extracted.
  `PdfTextResult.page_count` remains `len(pages)` (the pages carried); a result built without
  `total_pages` reports `len(pages)`, which is exact for a full extraction, so existing
  constructors and test doubles keep working. A `total_pages` below `len(pages)` is refused.
- Invalid selections raise `PdfPageSelectionError` (a `ValueError`): a non-sequence, a `str` or
  `bytes`, an entry that is not an `int`, a `bool`, `< 1`, or `> total_pages`. Messages contain page
  numbers only. **Precedence:** shape errors (type, `< 1`) are raised before the document is
  opened; "beyond the document" needs the page count, so a damaged document reports its own
  error first. Selection errors are not wrapped into `PdfTextExtractionError` by either adapter.
- Document errors are unchanged: `CorruptDocumentError(reason="encrypted")` whatever is selected
  (including an empty selection), `PdfTextExtractionError` for unreadable or truncated files.
- Cleanup: both adapters close the document on success and on any failure, including a failure
  on a later selected page (tested with recorded handles).
- No raw PyMuPDF or pypdfium2 objects are exposed. No order mode, `sort`, `visual_lines`,
  clipping selector or setting was added; a Phase 3.7 test pins that `extract_text` has exactly
  the parameters `self, data, filename, pages`.

Construction sites inspected before changing the result type (Verified): only the two adapters in
`pdf_text.py` build `PdfTextResult`; the other `extract_text` implementations are test doubles. The
doubles used by `document_extractor` and the loader tests do not accept `pages`; those callers never
pass it. Phase 3.6 doubles in the Research tests were updated (section 6).

Protocol compatibility note (Assumption, not exercised): a third-party backend that lacks the `pages`
parameter would raise `TypeError` when called with it, which `read_pdf` reports as an unreadable
primary PDF. There is no such backend in the repository.

Known adapter difference (Verified): PDFium cannot load a document with zero pages, so
`Pypdfium2TextBackend` raises `PdfTextExtractionError` for it, whereas `PyMuPDFTextBackend` returns
`total_pages=0`. Through `read_pdf` that is "no source pages" on the default engine and "unreadable"
with the pypdfium2 adapter. Page selection does not change this.

Adapter parity evidence (Verified): `tests/utils/test_pdf_text_page_selection.py` (67 tests, every
behavior below parametrized over both adapters): all pages; one, several and out-of-order pages;
duplicates; empty selection with `total_pages`; 11 invalid-selection forms; shape-first precedence;
each page alone equals that page of the full extraction (so hyphen restoration and visible-page
filtering are unchanged per page); the default call equals `pages=None` and `range(1, n+1)`; PyMuPDF
default text is still `Page.get_text()`; cropped page with an off-page sentinel; blank page returned,
not skipped; encrypted, malformed and truncated documents for `None`, `[1]` and `[]`; cleanup with a
failure injected on the second selected page; both adapters agree on numbering and `total_pages`.
This is parity of **selection semantics**, not of text: the adapters still differ in text and order
(Phase 3.7), and no test here compares their ordering.

### 3. How `read_pdf` uses it (Verified)

1. Ask the boundary for the page count alone (`pages=()`), or for every page when caption discovery
   is needed (`figures` and `pages is None`, one call, which also returns the count).
2. Apply the unchanged checks: zero pages, the 500-page cap, caption discovery on the full text, the
   default or explicit selection, and the 20-page and range validation, in the same order as before.
3. Unless step 1 already returned all text, ask for exactly the returned pages (de-duplicated, request
   order) and verify the reply: same page count as step 1 and exactly the requested page numbers, else
   `ResearchError` "unreadable".
4. Build rows, truncation and the 36,000-character budget exactly as before, from the returned text.
5. Only when `figures` is true, open the PDF with PyMuPDF, check it has the boundary's page count and
   render the first two selected pages (at most 5 MiB each).

Consequences:

- **PyMuPDF is still required for rendering.** With `figures=False` no PyMuPDF document is opened by
  the reader (test), but the default engine behind the boundary is still PyMuPDF. The Research reader
  is **not** PyMuPDF-free.
- **New dependency on `PdfTextResult.total_pages`:** the reader takes its page count, the 500-page
  cap, `total_pages` and `partial` from it, and, with figures, requires PyMuPDF's count to equal it.
- The backend parses the PDF twice for a text-only read (count, then selected pages); the count-only
  call costs 0.04-0.4 ms (section 5). With figures there is one more open for rendering.
- Errors: unchanged messages for damaged, encrypted, zero-page (default engine), over-cap and invalid
  selections. A failure in either boundary call raises; no partial, empty or unfiltered result is
  returned (tests). Error precedence for a document that PyMuPDF opens but the boundary rejects (or
  the reverse) can differ from the pre-migration reader; the outcome is still an error.
- Document-wide work that remains: caption discovery reads every page, exactly as before; the
  page-scoped call does not hide or move that cost.

### 4. Output parity with the pre-migration reader (Verified)

`tests/services/research/test_read_pdf_shared_boundary.py` (70 tests) contains a local copy of the
pre-migration algorithm as an oracle and compares the full result dict and the PNG bytes for both
adapters on a captioned six-page fixture: default, `[]`, `[3,1,3]`, the last page, caption discovery,
explicit pages with figures, a page without a caption with figures, and six pages with figures (two
renders only); plus a 12 x 5,000-character case (nine 4,000-character rows, then empty rows, all
truncated), result keys and types, zero-page documents, and the unchanged limits from Phase 3.7
(20 pages, `[1]*21`, invalid values, 500/501 pages). Also verified: rendered pages are the first two of
the request order; caption discovery still extracts all pages; explicit pages with figures skip the
caption search and extract only the returned pages; the boundary is asked exactly for the count and then
the returned pages; a misreporting backend (missing, duplicated or wrong page) or a page count that
changes between the two calls is refused; text-only reads open no PyMuPDF document.

Actual pages extracted, counted from the engine (Benchmark; distinct pages whose text was extracted,
with the number of extraction calls in parentheses):

| Case | HEAD (pre-migration) | Phase 3.6/3.7 | Phase 3.8 |
| --- | --- | --- | --- |
| 2 pages, all returned | 2 (4) | 2 (2) | 2 (2) |
| 100 pages, request 3 | 3 (6) | 100 (100) | **3 (3)** |
| 200 pages, request 1 | 1 (2) | 200 (200) | **1 (1)** |
| 500 pages, request 1 | 1 (2) | 500 (500) | **1 (1)** |
| 200 pages, default 20 | 20 (40) | 200 (200) | **20 (20)** |
| 40 pages x 5,000 chars, request 20 | 20 (40) | 40 (40) | **20 (20)** |
| 200 pages, figures, caption search | 200 (216) | 200 (200) | 200 (200) (document-wide, unchanged) |
| 200 pages, figures, explicit `[10, 150]` | 2 (4) | 200 (200) | **2 (2)** |

The same counts hold with the pypdfium2 adapter (checked on the boundary results).

### 5. Benchmark (Benchmark; synthetic, single machine)

Method: the same in-memory bytes (`insert_textbox`, 8 pt, deterministic words; captions every 25
pages in the figure cases) through (a) `git show HEAD:...primitives.py` (pre-migration), (b) the
Phase 3.6/3.7 `read_pdf` saved before this phase, (c) the Phase 3.8 `read_pdf`, each with the
PyMuPDF backend and, for (b) and (c), the pypdfium2 backend. 2 warm-up runs, 7 repetitions, median
`perf_counter`, milliseconds, one process. Output equality was checked on every case (dict and PNG
bytes). Scripts and raw output live in the session scratchpad, not in the repository.

| Case | Input | HEAD | Phase 3.6/3.7 | Phase 3.8 | 3.8 / 3.6 | Phase 3.6 pdfium | Phase 3.8 pdfium |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2 pages, all | 1.6 KB | 2.3 | 2.0 | 2.0 | 1.00 | 2.2 | 1.8 |
| 100 pages, request 3 | 79 KB | 8.1 | 110.6 | **5.8** | 0.05 | 146.0 | 6.2 |
| 200 pages, request 1 | 158 KB | 3.5 | 190.6 | **2.5** | 0.01 | 257.8 | 3.2 |
| 500 pages, request 1 | 395 KB | 4.1 | 461.6 | **3.5** | 0.01 | 722.0 | 5.4 |
| 200 pages, default 20 | 158 KB | 41.5 | 221.2 | **20.7** | 0.09 | 250.5 | 27.1 |
| 40 x 5,000 chars, request 20 | 38 KB | 55.2 | 60.5 | **28.3** | 0.47 | 79.7 | 43.4 |
| 200 pages, figures, caption search | 158 KB | 289.9 | 267.8 | 266.5 | 1.00 | 348.7 | 361.8 |
| 200 pages, figures, `[10, 150]` | 158 KB | 91.3 | 285.6 | **91.4** | 0.32 | 329.9 | 88.5 |

Outputs: identical in all eight cases for the PyMuPDF backend (including `text_truncated`, the
4,000/36,000 limits, caption results `[25, 50]`, rendered pages and PNG bytes); with the pypdfium2
backend the page rows and images were equal on these ASCII single-column fixtures.

Reading the numbers:

- **Against Phase 3.6/3.7 the page-scoped reader is about 2x to 130x faster** when fewer pages are
  returned than the document has, and unchanged where all pages are needed (caption search: 266.5 vs
  267.8 ms). This is the regression reported in Phase 3.7; the count-only probe is a minor cost.
- **Against the pre-migration reader, with the PyMuPDF backend, the new reader was equal or faster in
  every case** (0.5x to 1.0x of HEAD). That is **not** a claim of a general improvement: the
  pre-migration reader called `get_text()` twice per returned page and the new one extracts once. With
  the pypdfium2 backend the new reader was 0.65x to 1.31x of HEAD (1.31x for the 500-page request and
  1.25x for the caption search), because that engine is slower per page than PyMuPDF.
- The caption-search case is unchanged by design: every page's text is still extracted.
- Absolute timings are not comparable with Phase 3.7's table: the same Phase 3.6 code took 462 ms
  here and 879 ms there for the 500-page case (run-to-run spread on this machine is large). Use
  ratios from one run, not absolute figures across runs.
- Regression tests carry no timing thresholds.
- Count-only probe (`pages=()`, median ms): PyMuPDF 0.21 / 0.28 / 0.35 and pypdfium2 0.04 / 0.13 /
  0.38 for 2 / 100 / 500 pages.

Resource lifetime (Benchmark, Python heap only; `tracemalloc` peak in a separate pass; native library
memory was **not** measured): 500 pages, request 1: Phase 3.6 1,532 KiB, Phase 3.8 11 KiB (HEAD 14 KiB);
200 pages, request 1: 617 KiB vs 11 KiB; caption search on 200 pages: 967 KiB (3.6) vs 972 KiB (3.8)
vs 400 KiB (HEAD, which discarded each page's text while scanning). So the page-scoped API reduces
processing time **and** the text the reader holds in memory when only some pages are needed; it does not
change how long the PDF bytes or a document handle live, and the document-wide caption case still holds
all page texts.

### 6. Changes to existing tests (deliberate, listed)

- `tests/utils/test_pdf_sorted_text_contract.py`: the signature test now expects the parameters
  `self, data, filename, pages` and still asserts there is no `sort`, `order`, `reading_order` or
  `layout` parameter.
- `tests/services/research/test_read_pdf_shared_boundary.py` (Phase 3.6 tests): the test doubles accept
  `pages=` and record each request; the "document closed on backend failure" test became "the rendering
  document is closed when the pages disagree" (text-only reads no longer open PyMuPDF); the page-count
  mismatch test uses `figures=True` (the only path that opens PyMuPDF); "reads one boundary call"
  became "the boundary is asked for the count and then exactly the returned pages"; "invalid selections
  reach no text extraction" asserts that only the count was requested. No assertion about returned
  content, limits or errors was weakened.

### 7. Execution (Verified)

Interpreter: the Phase 2.0 venv (Python 3.14.3); `PYTHONDONTWRITEBYTECODE=1 python -m pytest -p
no:cacheprovider -q`.

- before any change (focused union): exit 0, 768 passed, 1 xfailed;
- required four files (`test_pdf_text_backends`, `_geometry`, `_fidelity`, `test_document_extractor`):
  exit 0, 542 passed, 1 xfailed (the strict Phase 3.0 blank-glyph expectation), 0 failed, 0 skipped;
- `tests/services/research`: exit 0, 99 passed; `tests/utils/test_pdf_text_page_selection.py`: 67;
  `tests/utils/test_pdf_sorted_text_contract.py`: 18;
- focused union (the four files, the page-selection and sorted-contract files, research, and the existing
  tests of `source_pages.py` and `lesson_evidence.py`: `tests/services/rag/test_mastery_source_pages.py`,
  `tests/agents/chat/test_mastery_source_request_boundary.py` and four `tests/capabilities/test_mastery_*`
  files), warnings shown with `-o addopts=""`: exit 0, 874 passed, 1 xfailed; all 131 warnings are
  `PytestWarning: (rm_rf)`;
- the Phase 3.6 broader group (research, loader dispatch and loader, parsing, isolated worker, attachment
  parsing, `tests/knowledge` without `test_linked_folder_sync.py`): exit 1, 514 passed, 2 failed, both
  recurring in untouched files: the Windows path expectation in
  `tests/services/parsing/test_cache.py::test_load_ir_absolutizes_relative_img_paths` and the missing
  `data/user/settings/main.yaml` in
  `tests/knowledge/test_indexing_run.py::test_readiness_is_local_and_cancel_requires_writable_owned_task`.

Mutation checks (scratch plugins, memory only): adapters ignoring `pages` fail 65 tests; no
de-duplication 20; document-order instead of request order 9; renumbered pages 17; `total_pages` equal to
the selected count 29; in `read_pdf`: extracting all pages always fails 18, never extracting all pages
for caption discovery 8, sorting the selection 7, a 40,000 budget 3, a 5,000 page limit 3, dropping the
page-count consistency check 1, rendering more than two pages 4 (after adding the six-page case).
Not run: other loader-importing tests that need `main.yaml` (unchanged blockage).

### 8. Unsupported, unchanged and unresolved

- **Sorted text:** `source_pages.py` and `lesson_evidence.py` still call `get_text(sort=True)` directly and
  were not touched; `pages=` would help `lesson_evidence` (Phase 3.7 measured 6.5-17 s per preparation
  without page selection on 500-1,000 page books) but does not give pypdfium2 the sorted order, and no
  order mode exists. Page selection is **not** evidence of text-order compatibility between adapters.
- Persian and mixed-direction ordering, `/Rotate 90` (and 270) line order in the PDFium adapter, vertical
  writing and mathematical layout are unchanged and unresolved. Selected-page extraction does not
  solve any of them.
- Only synthetic PDFs were used; no real-world document was validated, and the pypdfium2 comparison
  covers ASCII single-column pages only.
- The boundary has no per-page error isolation (one failing selected page fails the call), no
  limit on selection size (the 20-page limit stays in `read_pdf`), no negative or range syntax.
- A zero-page PDF is an error with the pypdfium2 adapter (above).
- Timings are indicative: one machine, uniform text, large run-to-run spread.

### 9. Commercial implications (Assumption; not legal advice)

Page selection reduces unnecessary work (and the text held in memory) in one reader. It does **not** remove
PyMuPDF: `read_pdf` still needs it for rendering, the default engine behind the boundary is still PyMuPDF,
and the sorted readers, `source_visuals.py`, `reading/extract.py` and the text-only image step still import
it directly. PyMuPDF/MuPDF are offered under AGPL or a commercial Artifex licence; keeping the code in
the repository does not grant permission to deploy it in a proprietary hosted service, and nothing in this
phase clears it. No raw PDF text was added to any log, no network call, service, dependency, parser or
OCR integration was added, and no billing, quota or tenant logic was implemented.

### 10. Recommended next step

The measured Research regression is closed. The remaining gap is the sorted-text contract, and it is a
decision before it is code: choose the right-to-left within-line policy for sorted text (Phase 3.7, P7, using
the Persian fixture) and whether pinning the PyMuPDF version is acceptable. After that, a boundary order
mode in which the PyMuPDF adapter delegates to today's `get_text(sort=True)` and the PDFium adapter refuses
(`unsupported_order`), and a single change migrating `source_pages.py` and `lesson_evidence.py` together
(using `pages=` for the latter), as described in Phase 3.7 sections 9 and 10. Real-document validation of
pypdfium2 remains open and independent.

## Phase 3.9 - Explicit text-order contract; both sorted readers migrated together

Status: implemented, tested and measured. Production changes: `deeptutor/utils/pdf_text.py`
(additive `order` option), `deeptutor/services/rag/source_pages.py` and
`deeptutor/learning/lesson_evidence.py` (their native-page-text reads). **No new reading-order
algorithm, no RTL/bidi logic, no `/Rotate 90` or vertical-writing handling, no change to
`get_pdf_text_backend()` (still `PyMuPDFTextBackend`), to either adapter's default text, to
dependencies, packaging or deployment configuration, and no pypdf or other silent fallback.**
Labels: **Verified** (code read, or covered by a passing test), **Benchmark** (measured on
synthetic PDFs, one machine), **Assumption**, **Unresolved**. Nothing here claims correct reading
order for any document or language, general performance improvement, or commercial readiness; every
PDF used is synthetic (generated in memory, plus the existing Persian fixture).

Environment: Python 3.14.3, Windows 11; PyMuPDF dist `2.0` (MuPDF 1.28.5); pypdfium2 5.14.0 (PDFium
156.0.8076.0).

### 1. What the two readers read, and what stays on PyMuPDF (Verified, code read)

| Reader | Text call before | What it needs | Stays on direct PyMuPDF |
| --- | --- | --- | --- |
| `source_pages.build_pdf_documents` (index time) | `page.get_text(sort=True).strip()` for **every** page, used only where the parser located no text on that page (`located.strip() or native`) | native text of the pages without parser text | `pymupdf.open(path)`, the password check (`needs_pass`), `page_count`, `page.get_label()`, `page.get_images()`, `page.get_drawings()` |
| `lesson_evidence._enrich_pages` (lesson time, up to 12 candidates) | `pdf[page_index].get_text(sort=True).strip()` for the candidate's one page | native text of one page, then `parsed in native` | nothing: it no longer opens the file itself |

Not touched (still direct PyMuPDF, out of scope for this phase): page rendering
(`source_pages.render_source_page` -> `source_visuals.page_image`), the clip and figure-reference
text reads in `source_visuals.py`, `services/parsing/engines/mineru/normalization.py`,
`reading/extract.py`, and the Research reader's rendering (`primitives._render_source_pages`).

Why the two must change together (Verified, with a test): `_enrich_pages` finds an indexed chunk with
`parsed in native`. The chunk comes from the text `build_pdf_documents` indexed, so both must use
the same definition of "native page text". If only the lesson reader read the content stream, the
chunk would no longer be found on a page whose stream order differs from its sorted order, the
OCR-merge branch would run, and the page text would be appended after the chunk (the same words twice,
in two orders). `test_indexing_and_enrichment_text_stay_identical_only_while_both_use_it` reproduces
exactly that by swapping the reader on one side.

### 2. The order contract (Verified)

```
class PdfTextOrder(str, Enum):  CONTENT_STREAM = "content_stream"   # default
                                LAYOUT_SORTED  = "layout_sorted"
PdfTextBackend.extract_text(data, *, filename="", pages=None, order=PdfTextOrder.CONTENT_STREAM)
PdfTextOrderError(ValueError)                       # unknown order value
PdfTextExtractionError(reason="unsupported_order")  # known order the backend cannot provide
```

| Question | Behavior |
| --- | --- |
| Default | `CONTENT_STREAM`: each adapter's own text, **byte-for-byte the Phase 3.8 behavior** (PyMuPDF: `Page.get_text()`; pypdfium2: the existing PDFium text with filtering and hyphen restoration) |
| Accepted values | the enum member or its exact lower-case string value |
| Unknown value (`"sorted"`, `"LAYOUT_SORTED"`, `""`, `None`, `1`, `b"layout_sorted"`, ...) | `PdfTextOrderError`; never degrades to the default; the message lists the known orders and does not echo more than 40 characters of the value |
| Check order | order first, then the shape of `pages`, then (pypdfium2 only) the unsupported order, then the document is opened; so an invalid order or selection shape wins over an encrypted or damaged file |
| `LAYOUT_SORTED` through PyMuPDF | `Page.get_text(sort=True)` for each selected page, `or ""`; equal to the direct call on the same bytes and pages for every page of the matrix |
| `LAYOUT_SORTED` through pypdfium2 | `PdfTextExtractionError(reason="unsupported_order")` for every selection (all pages, a page, an empty selection, a page beyond the document), **before the document is opened**; no content-stream text, no PyMuPDF fallback |
| Independent of order | page selection, `total_pages`, original 1-based numbering, request order, duplicate handling, empty selection, `PdfPageSelectionError`, `CorruptDocumentError(reason="encrypted")`, `PdfTextExtractionError(reason="unreadable")`, closing of every document and page handle |

What `LAYOUT_SORTED` is **not**: it is the name of one engine call, not a promise of visual or
linguistic reading order. In the installed PyMuPDF it is a word-level layout rebuild (3 pt line
tolerance, left-to-right inside a line, space runs for gaps, blank lines for vertical gaps, no
trailing newline; Phase 3.7 section 1). It reverses the logical word order of right-to-left lines,
merges columns into shared lines, and is version dependent (the declared floor is `pymupdf>=1.26.0`;
other versions were not tested). The result does not record which order produced it.

### 3. The migration (Verified)

`source_pages.native_page_texts(path, page_numbers) -> dict[int, str]` is the one shared definition:
`path.read_bytes()`, one boundary call with `pages=` the requested pages and
`order=PdfTextOrder.LAYOUT_SORTED`, `.strip()` of each page, and a refusal (`PdfTextExtractionError`)
if the backend returns anything other than exactly the requested pages. An empty request returns `{}`
without reading anything. Both modules call this function (a test asserts it is the same object and
that neither module calls `get_text` in code).

* `build_pdf_documents`: still opens the file with PyMuPDF for the password check, labels, images and
  drawings. It now asks for native text **only for the pages the parser did not locate** (one call;
  none at all when every page is located). A `CorruptDocumentError` from the boundary becomes the same
  `SourcePageError("Password protected PDFs cannot supply teaching evidence.")` the `needs_pass`
  check raises.
* `_enrich_pages`: one boundary call per candidate for exactly its page (`pages=[page_index + 1]`)
  instead of opening the file and reading it with PyMuPDF. The error mapping is unchanged.

Error mapping in `_enrich_pages` (compared with the legacy code in the tests):

| Condition | Result (legacy and migrated) |
| --- | --- |
| resolver refuses (`SourcePageError`) | `LessonUnavailable(<same message>)` |
| page beyond the document | `LessonUnavailable("The retrieved physical page is unavailable.")` (now detected by `PdfPageSelectionError`) |
| damaged, password-protected or vanished file; page read failure | `LessonUnavailable("The retrieved PDF page could not be read.")` (now also `CorruptDocumentError` and `OSError`) |
| backend that cannot provide `LAYOUT_SORTED` | `LessonUnavailable("... could not be read.")`; the candidate text is left untouched, never enriched with unsorted text |

**Deliberate differences from the legacy readers (all listed, none silent):**

1. `build_pdf_documents` no longer extracts native text for pages the parser located; the legacy code
   extracted it and discarded it. Output is identical. A text-extraction failure on such a page used
   to raise and no longer does.
2. A page-level text failure now raises `PdfTextExtractionError(reason="unreadable")` (a `RuntimeError`)
   instead of PyMuPDF's raw exception. `document_loader` still catches only
   `(pymupdf.FileDataError, OSError)` around `build_pdf_documents`, exactly as before, so such a failure
   still propagates and is never turned into empty text.
3. Both readers now read the whole file into memory (`read_bytes`) to hand it to the boundary;
   `pymupdf.open(path)` did not. `_enrich_pages` does it once per candidate (at most 12).
4. Neither reader can use a backend that does not provide `LAYOUT_SORTED`: with the pypdfium2 adapter
   as the default both would fail loudly (tested). Switching the default stays a separate decision.

### 4. Tests (Verified)

| File | Tests | What it pins |
| --- | --- | --- |
| `tests/utils/test_pdf_text_order.py` (new) | 91 | the order API and defaults; unknown values; omitted order equals `CONTENT_STREAM` equals Phase 3.8 for both adapters; PyMuPDF `LAYOUT_SORTED` equals direct `get_text(sort=True)` for all 11 matrix pages; selection, `total_pages`, empty and invalid selections under both orders; pypdfium2 refusal (all selections, before opening, over encrypted and damaged input, no fallback); terminal errors and handle release; the observed matrix behaviors |
| `tests/services/rag/test_sorted_readers_shared_boundary.py` (new) | 80 | legacy-oracle parity of `build_pdf_documents` and `_enrich_pages`; pages actually extracted; error propagation; why the readers migrate together |
| `tests/utils/test_pdf_sorted_text_contract.py` (changed) | 18 | one assertion changed deliberately: the signature test now expects `["self", "data", "filename", "pages", "order"]` and default `content_stream`, and still forbids `sort`, `reading_order` and `layout` |

Oracles: `_legacy_build_pdf_documents` and `_legacy_enrich_pages` are copies of the two functions at
`v1.6.15`; a throwaway AST comparison against `git show HEAD:` confirmed that, apart from docstrings,
local imports and the `lessons.` prefix, their bodies are identical. The migrated functions and the
oracles run on the same bytes.

Fixture matrix (observed on the installed engines; descriptions, not endorsements):

| Page | `CONTENT_STREAM` (PyMuPDF) | `LAYOUT_SORTED` (PyMuPDF) |
| --- | --- | --- |
| single column | the three lines | same lines (blank lines after a larger heading, no trailing newline) |
| shuffled stream (C, A, D, B) | C, A, D, B | A, B, C, D (visual top to bottom) |
| detached heading written last | paragraph, heading | heading, paragraph |
| two columns, shuffled | stream order | **columns merged**: `LEFT HEADING   RIGHT HEADING` on one line |
| title plus two columns | title in stream position | title first, then merged columns |
| Persian/English fixture | logical word order | **reversed word order within lines** (known limit); same characters; `ABC-123` survives |
| ligatures (U+FB01, U+FB02) | preserved | preserved |
| line-end hyphen | `inter-` / `national trade` | same |
| blank page | empty | empty |
| `/Rotate 90`, `/Rotate 270` | upright, top to bottom | upright, top to bottom |

Reader parity (PyMuPDF backend, same bytes): `build_pdf_documents` equals the legacy function (text,
ids, every metadata field, excluded-key lists) for 12 combinations of parser blocks (none, empty, one
page, mixed, all located, captions plus unlocated blocks plus a block beyond the document) and
engines; `_enrich_pages` equals the legacy function for every one of 9 pages (single column, shuffled,
detached heading, two columns, Persian, blank, hyphen, `/Rotate 90`, a 200-line page) times four kinds
of retrieved text, for all indexed chunks of a `SentenceSplitter` run, for several candidates in order,
and for the long-page window. No indexed chunk found in its page text is duplicated by the enrichment.

Mutation checks (production code patched in memory, never saved): 13 of 13 caught.

| Mutation | Failing tests |
| --- | --- |
| both readers use content-stream text | 43 |
| only the lesson reader uses content-stream text | 29 |
| only the index reader uses content-stream text | 20 |
| the index reader extracts every page | 5 |
| the shared helper stops stripping | 2 |
| pypdfium2 answers `LAYOUT_SORTED` with content-stream text | 14 |
| PyMuPDF ignores `order` | 47 |
| unknown order falls back to the default | 24 |
| every call returns sorted text | 25 |
| `_enrich_pages` does not map the encrypted refusal | 1 |
| `_enrich_pages` does not map `OSError` | 1 |
| `_enrich_pages` maps a page-range error generically | 2 |
| the index reader does not map the encrypted refusal | 1 |

### 5. Execution (Verified)

All commands were `PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q <files>`
in the venv `deeptutor-phase2-venv`.

| # | Group | Files | Exit | Result |
| --- | --- | --- | --- | --- |
| 1 | shared backend tests | `tests/utils/test_pdf_text_backends.py` | 0 | 16 passed, 79 warnings |
| 2 | geometry and fidelity | `tests/utils/test_pdf_text_geometry.py`, `tests/utils/test_pdf_text_fidelity.py` | 0 | 436 passed, 1 xfailed, 81 warnings |
| 3 | Phase 3.8 page selection | `tests/utils/test_pdf_text_page_selection.py` | 0 | 67 passed, 77 warnings |
| 4 | sorted contract and order | `tests/utils/test_pdf_sorted_text_contract.py`, `tests/utils/test_pdf_text_order.py` | 0 | 109 passed, 93 warnings |
| 5 | `source_pages` (existing and new) | `tests/services/rag/test_mastery_source_pages.py`, `tests/services/rag/test_sorted_readers_shared_boundary.py` | 0 | 167 passed, 158 warnings |
| 6 | `lesson_evidence`, mastery and learning | `tests/agents/chat/test_mastery_source_request_boundary.py`, `tests/capabilities/test_mastery_{demand_preparation,group_source_bridge,semantic_assessment,source_assistance}.py`, `tests/tools/test_mastery_source_presentation.py`, `deeptutor/learning/tests` | 0 | 718 passed, 158 warnings |
| 7a | RAG loader, dispatch, ingestion, storage | `tests/services/rag/test_llamaindex_{document_loader,pdf_failure_dispatch,ingestion,storage_layout}.py` | 0 | 86 passed, 163 warnings |
| 7b | RAG visual grounding | `tests/services/rag/test_llamaindex_image_description.py`, `test_source_visual_grounding.py`, `test_visual_assets.py` | 1 | 1 failed, 41 passed, 164 warnings |
| 7c | Research reader | `tests/services/research` | 0 | 99 passed, 79 warnings |
| 7d | document extractor and images | `tests/utils/test_document_extractor.py`, `tests/utils/test_document_images.py` | 0 | 108 passed, 87 warnings |
| 8 | **union** of the Phase 3.8 and 3.9 tests | every file of items 1-4, `tests/services/research`, `tests/utils/test_document_extractor.py`, `test_mastery_source_pages.py`, `test_sorted_readers_shared_boundary.py`, `test_llamaindex_document_loader.py` and `test_llamaindex_pdf_failure_dispatch.py` (run with `-o addopts="" -rw` to show warnings) | 0 | 1057 passed, 1 xfailed, 166 warnings |
| 9 | known failures rechecked | `tests/services/parsing/test_cache.py`, `tests/knowledge/test_indexing_run.py` | 1 | 2 failed, 21 passed, 96 warnings |
| F1 | final confirmation after the last edit (import order) | `test_mastery_source_pages.py`, `test_sorted_readers_shared_boundary.py`, `test_llamaindex_document_loader.py`, `test_mastery_source_request_boundary.py` | 0 | 193 passed, 170 warnings |
| F2 | final confirmation after the last edit | `test_pdf_text_order.py`, `test_pdf_sorted_text_contract.py`, `test_pdf_text_page_selection.py`, `test_pdf_text_backends.py` | 0 | 192 passed, 172 warnings |

Reading the table:

* **Every warning** in the union run (166) is `PytestWarning: (rm_rf)` (a Windows temporary-directory
  clean-up message from pytest); none comes from the changed code. The other groups report only warning
  counts.
* **Known failures, rechecked and unchanged** (group 9): `tests/services/parsing/test_cache.py::
  test_load_ir_absolutizes_relative_img_paths` still fails because the expected path is POSIX
  (`/abs/already.png` against `C:bslready.png`), and `tests/knowledge/test_indexing_run.py::
  test_readiness_is_local_and_cancel_requires_writable_owned_task` still fails with `Configuration file
  not found: main.yaml`. Neither file imports the changed modules.
* **Group 7b failure**: `test_source_visual_grounding.py::
  test_coverage_and_page_http_routes_retain_source_guard_and_hash` fails with the same
  `Configuration file not found: main.yaml` (`data/user/settings/main.yaml` does not exist in this
  checkout). It is an environment blocker, left unresolved; no replacement configuration was invented.
  The other 41 tests of the group passed.
* **Runs that were not completed**: a run of all of `tests/capabilities` and a run of all of
  `tests/services/rag` were started and stopped by me before finishing (the capability tests take
  several seconds each; the broad RAG run was replaced by the scoped groups above). The failures that
  the broad RAG run had printed before it was stopped were rechecked in isolation and are all the
  `main.yaml` blocker: `test_embedding_binding.py` (6), `test_lightrag_roles.py` (3). Other RAG files
  (graphrag, ima, kiwix, lightrag pipelines, ...) were not part of the final groups.
* **Not run**: tests that import the loader and need `main.yaml` (see above), `test_linked_folder_sync.py`
  and similar, as in earlier phases.

### 6. Pages extracted (Verified by test; Benchmark for time)

| Operation | Legacy | Phase 3.9 |
| --- | --- | --- |
| index, no parser text | every page, once | every page, once |
| index, parser located k of n pages | every page, once | the n-k pages without parser text, once |
| index, every page located | every page, once | none |
| lesson enrichment, per candidate | one page | one page |

**Benchmark (small, synthetic, one machine; not a performance claim).** Same generated bytes through the
legacy functions (the verbatim oracles) and the migrated ones; 2 warm-ups, 7 repetitions, median ms (min..max);
text-heavy pages (about 2,500 characters each); another test process was running at the same time, so
absolute numbers are noisy and only the within-run ratios mean anything.

| Case | Legacy | Phase 3.9 | New / legacy | Output |
| --- | --- | --- | --- | --- |
| `build_pdf_documents`, 50 pages, parser located 0% | 1577 (1362..2551) | 1427 (1327..1519) | 0.90 | same text |
| `build_pdf_documents`, 50 pages, parser located 90% | 1698 (1460..2470) | 201 (190..215) | 0.12 | same text |
| `build_pdf_documents`, 300 pages, parser located 0% | 7511 (7369..8501) | 8244 (8170..8665) | **1.10** | same text |
| `build_pdf_documents`, 300 pages, parser located 90% | 8190 (7269..12671) | 1056 (1023..1096) | 0.13 | same text |
| `_enrich_pages`, 12 candidates, 50-page PDF | 344 (314..353) | 306 (294..347) | 0.89 | same output |
| `_enrich_pages`, 12 candidates, 500-page PDF | 434 (410..445) | 411 (377..457) | 0.95 | same output |

What this shows, and does not: the large difference comes only from **not extracting text the parser
already supplied** (about 8x less work when 90% of the pages are located). When nothing is located the
two are the same within noise at 50 pages and about 10% **slower** at 300 pages (the minimum values do
not overlap), which is plausibly the extra open of the document from bytes plus `read_bytes`; this was not
profiled. `_enrich_pages` is the same within noise. `get_text(sort=True)` itself, roughly 25 ms per text-heavy
page in these runs, dominates everything else. Native memory was not measured, and no real document was
used.

### 7. Known limitations and unresolved items

* **Right-to-left text**: `LAYOUT_SORTED` returns Persian/Arabic lines in visual left-to-right order
  (logical word order reversed). The readers migrated unchanged, so the index and the lessons still
  carry that order. Choosing a within-line policy is an owner decision (Phase 3.7 P7); nothing here
  claims RTL correctness.
* **Columns**: sorted text interleaves columns; no method available reads column by column.
* **Rotation**: PyMuPDF `LAYOUT_SORTED` was upright on `/Rotate 90` and `/Rotate 270` in the
  fixtures; the pypdfium2 adapter's line order at `/Rotate 90` (bottom-first) is still unresolved but
  is unreachable for sorted text because the adapter refuses it. Vertical writing and mathematical
  layout were not examined.
* **Zero-page PDFs**: unchanged since Phase 3.8. The PyMuPDF adapter returns `total_pages=0`, PDFium
  cannot load such a file and raises `unreadable`. By code reading, `build_pdf_documents` never
  reaches the boundary for a zero-page file (no page needs text); `_enrich_pages` and the adapters on a
  zero-page file were not exercised by this phase's tests.
* **No per-page error isolation**: one unreadable page fails the whole boundary call.
* **Synthetic evidence only**: no real-world PDF, scanned or OCR-merged document was read. The OCR-merge
  branch was exercised only with synthetic strings.
* **Version dependence**: the sorted text depends on PyMuPDF's `get_sorted_text`; the floor
  `>=1.26.0` was not exercised, and no version pin was added (dependency files unchanged).
* **Scope**: other direct PyMuPDF text readers remain (`source_visuals`, MinerU normalization,
  `reading/extract.py`). Page selection from Phase 3.8 is used where the readers need fewer pages;
  caption discovery in the Research reader still needs every page.

### 8. Commercial implications (Assumption; not legal advice)

The production default is still PyMuPDF, and PyMuPDF remains required for rendering, labels, images,
drawings, the password check and all other direct readers. Routing the two sorted readers through the
boundary makes a future engine swap possible for their text, but `LAYOUT_SORTED` exists only in the
PyMuPDF adapter, so it does not remove or reduce the dependency. Licensing review and version pinning
remain unresolved questions for the owner; this phase assumes neither answer.

### 9. Recommended next step

1. Owner decision on the within-line policy for right-to-left text and on pinning PyMuPDF, using the
   Persian fixture evidence above.
2. Real-document validation of `LAYOUT_SORTED` output and of pypdfium2 against a document set the owner
   provides (scanned, multi-column, right-to-left, rotated), before any change of default.
3. Only then consider a sorted-text implementation for a second engine, or migrating the remaining
   direct readers.

## Phase 3.10 - Sorted-reader I/O and failure-contract hardening

Status: implemented, tested. Production changes: `deeptutor/learning/lesson_evidence.py`
(`_enrich_pages` now batches by file) and documentation-only edits to `deeptutor/services/rag/source_pages.py`
(docstring and one comment). **No change to `deeptutor/utils/pdf_text.py`, to `get_pdf_text_backend()` (still
`PyMuPDFTextBackend`), to either adapter's text, to the order contract, to dependencies or packaging, and no
pypdf or other silent fallback.** Labels: **Verified** (code read, or a passing test), **Observed** (run once
on the installed engines), **Assumption**, **Unresolved**. Every PDF used is synthetic (generated in memory,
plus the existing Persian fixture); nothing here claims real-world PDF compatibility, correct reading order,
or any speed or memory improvement.

Environment (differs from Phase 3.9): Python 3.12.0, Windows 10 Home; PyMuPDF dist `2.0` (MuPDF 1.28.5);
**pypdfium2 5.12.1, which is below the declared range `>=5.14.0,<5.15.0`** (Phase 3.9 ran 5.14.0), so every
pypdfium2 observation below is from 5.12.1. No pytest existed in the environment; with the owner's approval a
copy of pytest 9.1.1 and pytest-asyncio 1.4.0 was installed with `pip --target` into a scratch folder outside
the repository and appended to `sys.path` last by a small runner script (site-packages still wins). The Python
environment and every dependency declaration were left untouched.

### 1. Call graph and what still uses PyMuPDF directly (Verified, code read)

| Function | Callers | Boundary use |
| --- | --- | --- |
| `source_pages.native_page_texts(path, pages)` | `build_pdf_documents`, `lesson_evidence._enrich_pages` (the only two) | one `read_bytes`, one `extract_text(pages=..., order=LAYOUT_SORTED)` |
| `source_pages.build_pdf_documents` | `legacy_page_index` (same module) and `document_loader` (`pdf_documents[...] =`, after the parse) | one `native_page_texts` call for the pages the parser did not locate; none if all are located |
| `lesson_evidence._enrich_pages` | the lesson-evidence retrieval step, through `asyncio.to_thread(_enrich_pages, _balanced_candidates(groups))` | see section 3 |

Still direct PyMuPDF, by design (unchanged): in `build_pdf_documents` the `pymupdf.open(path)`, `needs_pass`,
`page_count`, `page.get_label()`, `page.get_images()` and `page.get_drawings()`; page rendering
(`render_source_page` -> `source_visuals.page_image`); `source_visuals.py` clip and figure text;
`reading/*`; MinerU normalization; `document_images.py`; the Research reader's rendering. None of them were
touched. `lesson_evidence` no longer imports `pymupdf`.

### 2. Repeated reads and opens: found, and fixed in `_enrich_pages` (Verified, by counters)

Phase 3.9 asked the boundary for one page per candidate. Per candidate that is one `source_digest` pass
(the authorization in `resolve_source`, a streamed read of the whole file), one `Path.read_bytes` (the whole
file in memory) and one backend document opened from bytes. `_balanced_candidates` allows up to 12 candidates
and removes repeated `(kb, document, page)` triples, so several candidates on the same PDF with different
pages is the normal case. The v1.6.15 reader had the same per-candidate digest pass and a path-based
`pymupdf.open` per candidate (no whole-file bytes in Python).

Counters (calls, not timings), seven candidates on seven different pages of one nine-page PDF
(`tests/services/rag/test_sorted_readers_io_and_failure_contract.py`):

| Implementation | digest passes | `read_bytes` | documents opened from bytes | `pymupdf.open(path)` | boundary requests |
| --- | --- | --- | --- | --- | --- |
| v1.6.15 (legacy oracle) | 7 | 0 | 0 | 7 | 0 |
| Phase 3.9 (per-candidate copy kept in the test) | 7 | 7 | 7 | 0 | 7 |
| Phase 3.10 | **1** | **1** | **1** | 0 | **1** |

The change: `_enrich_pages` (1) authorizes each distinct `(kb_ref, document_key, source_digest)` once, in
candidate order, and collects the distinct 1-based pages wanted from each file; (2) makes one
`native_page_texts` request per file for exactly those pages (page-scoped: no whole-document text); (3) merges
the page texts into the candidates in candidate order with the unchanged merge code. Nothing is cached beyond
the call: a test changes the file between calls and shows the old digest being refused and a ref for the new
bytes getting the new text, and a mutation that caches page texts by path is caught. Pages are requested in
first-seen order with duplicates removed; a repeated page (not produced by `_balanced_candidates`, but
accepted by the function) is requested once and both candidates are enriched from it. Two knowledge-base refs
that reach one file are authorized twice (two identities) but the file is read once. Several files give one
request each, in first-seen order, and results are mapped back to the right candidate and page.

Remaining, not changed: `build_pdf_documents` still costs one digest pass, one `pymupdf.open(path)` and,
when any page is unlocated, one `read_bytes` plus one backend open (two opens of the file in total; the
boundary takes bytes, not a path, and changing that is the path-based backend redesign this phase excludes).
The digest is verified before the bytes are read, so a file replaced in between is read as it is then (as
in legacy, where the check and the open were also separate); the bytes read are not re-hashed. Native memory
and time were not measured.

### 3. The error contract (Verified)

Which pages reach the boundary:

* **`build_pdf_documents`**: exactly the pages for which the parser located no non-blank text
  (`not "\n\n".join(blocks of that page).strip()`). A located page is never extracted.
* **`_enrich_pages`**: exactly the distinct pages of its candidates.

Contract:

1. **A requested page that cannot be read is terminal.** The boundary raises
   `PdfTextExtractionError(reason="unreadable")` with the engine's own exception as `__cause__`;
   `native_page_texts` passes it through unchanged. The request is all-or-nothing: pages read before the failing
   page are discarded, a failing page is never returned as empty text, and no `PdfTextResult` is built.
   `build_pdf_documents` lets it propagate (a `RuntimeError`, not an `OSError`, `FileDataError` or
   `SourcePageError`, so the loader does not turn it into an isolated skip, exactly as the legacy `RuntimeError`).
   `_enrich_pages` raises `LessonUnavailable("The retrieved PDF page could not be read.")` chained to the
   boundary error.
2. **A page excluded because the parser located it is outside the page-scoped contract: its native text is not
   needed, so it is not read and a failure on it is not detected.** This is a deliberate difference from
   v1.6.15, which extracted every page and discarded the text of located pages, so a failure on such a page
   aborted indexing. It cannot be preserved without extracting that page again, which is what Phase 3.9 removed
   (Phase 3.9 measured about 8x less work with 90 % of pages located); a full-document read as a default
   workaround was therefore not reintroduced. The resulting documents are identical to the legacy ones for every
   page that was readable (tested with the oracle). A test pins both sides: a failing located page is never
   requested and indexing succeeds with the parser text, while the legacy oracle raises on the same input; a
   failing requested page still raises, also when a located page would fail too.
3. **Batching changes two secondary details of `_enrich_pages`, both intentional.** (a) It fails before it
   merges anything, so no candidate is modified when the call raises; the legacy loop had already enriched the
   candidates before the failing one (the caller discards the list on `LessonUnavailable` either way; the
   Phase 3.9 test that pinned the partial mutation now pins the stricter behavior and still shows the legacy
   mutation). (b) When several candidates would fail, authorization failures are reported first, then read
   failures file by file in first-seen order, rather than strictly candidate by candidate.
4. Mapping in `_enrich_pages` (type, `__cause__` and message are all asserted): resolver refusal ->
   `LessonUnavailable(<same message>)`; `PdfPageSelectionError` (a page beyond the document, one such page fails
   the whole request for that file) -> "The retrieved physical page is unavailable."; `CorruptDocumentError`,
   `PdfTextExtractionError` (including `unsupported_order`), `OSError` and any other `RuntimeError` or
   `ValueError` -> "The retrieved PDF page could not be read." `OSError` is now chained directly (Phase 3.9
   wrapped it in a `RuntimeError` first).
5. Unchanged: `CONTENT_STREAM` is the default; PyMuPDF implements `LAYOUT_SORTED` with `get_text(sort=True)`;
   pypdfium2 refuses it with `reason="unsupported_order"` before opening anything; unknown orders and invalid
   selections raise `PdfTextOrderError` / `PdfPageSelectionError`; no engine fallback.

A real page-level extraction failure could not be produced from corrupted synthetic files: for six kinds of
damage (garbled content stream, missing `/Contents`, dangling font, wrong `/Type`, truncated tail, unknown
filter) PyMuPDF either repaired the file or returned empty text for the damaged page without an error
(Observed). That silent empty text is the engine's behavior and is outside this contract; the tests simulate
the failure at the `get_text` / page-extraction call, as the Phase 3.8 resource tests do.

### 4. Zero-page, malformed, encrypted and out-of-range input (Verified on the installed engines)

| Input | PyMuPDF adapter | pypdfium2 adapter (5.12.1) |
| --- | --- | --- |
| zero-page PDF, all pages / `[]` / either order | `PdfTextResult(pages=(), total_pages=0)` | `PdfTextExtractionError(reason="unreadable")`, cause = PDFium's error ("Failed to load document") |
| zero-page PDF, `pages=[1]` | `PdfPageSelectionError` ("outside the document's 0 pages") | `unreadable` (the document cannot be loaded) |
| zero-page PDF, `LAYOUT_SORTED` | empty result | `unsupported_order` (checked first, no cause) |
| empty, bad header, zero bytes, plain text | `unreadable`, cause = the engine exception | `unreadable`, cause = PDFium's error |
| user-password PDF, any selection | `CorruptDocumentError(reason="encrypted")` | same |
| owner-only password PDF | text returned | text returned |
| page beyond the document (alone, first, last, or among valid ones) | `PdfPageSelectionError` before any page is read; no result built | same (for `CONTENT_STREAM`; `LAYOUT_SORTED` is refused first) |
| error on the 2nd of several selected pages | `unreadable`, `__cause__` is the engine exception itself, the 1st page's text is discarded, the 3rd page is never read, the document is closed (also for `LAYOUT_SORTED`) | engine exception -> `internal`; an inner `PdfTextExtractionError` keeps its reason (`geometry`); `__cause__` is the original; every document, page and text-page handle is closed |

The two adapters therefore still differ on a zero-page PDF (an empty success against a terminal "unreadable");
this is pinned so a change in either engine shows up. The declared pypdfium2 range was not re-run.

**New observation (not changed): the PyMuPDF adapter does not check that what it opened is a PDF.** HTML bytes
passed with `filetype="pdf"` are opened by MuPDF as an HTML document and come back as a one-page "PDF"
(`PdfTextResult(pages=(PdfTextPage(1, "not a pdf\n"),), total_pages=1)`); pypdfium2 refuses the same bytes.
The legacy `pymupdf.open(path)` behaves the same way, enrichment is identical to legacy for such a file, and
indexing fails the same way before and after (in the untouched `page.get_label()` call, which asserts on a
non-PDF document). An `is_pdf` check would change what the adapter accepts for every caller and is left to an
owner decision.

Readers: `build_pdf_documents` on a zero-page PDF never reaches the boundary (no page needs text) and equals the
legacy output (`[]`, or one `unlocated` document when the parser has whole-document markdown), also with a
backend that cannot sort; `_enrich_pages` raises `LessonUnavailable("The retrieved physical page is
unavailable.")` (cause `PdfPageSelectionError`), the legacy message, and with a backend that cannot sort it
stops with "could not be read" (cause `unsupported_order`). A damaged file gives the legacy message with the
`unreadable` boundary error and the engine exception chained; an encrypted file is refused before the boundary
in indexing and as "could not be read" with `CorruptDocumentError` as cause in enrichment.

### 5. Tests (Verified)

| File | Tests | What it pins |
| --- | --- | --- |
| `tests/services/rag/test_sorted_readers_io_and_failure_contract.py` (new) | 39 | read/open counters for 1, several, interleaved, repeated and multi-knowledge-base candidates and for indexing; before/after counts against the two kept oracles; no caching; requested-page and excluded-page failures; exception type, reason, cause chain and no partial merge; zero-page, malformed and encrypted input through both readers; parity with the legacy output |
| `tests/utils/test_pdf_text_failure_contract.py` (new) | 91 | both adapters: zero-page, malformed, truncated, encrypted, out-of-range selections, a later-page failure after an earlier success, reason and cause translation, no `PdfTextResult` on failure, handle release |
| `tests/services/rag/test_sorted_readers_shared_boundary.py` (changed) | 81 (+1) | the per-candidate request assertion now pins one batched request; the partial-mutation assertion now pins "nothing merged" next to the legacy mutation. No assertion was weakened: both now assert a stricter or equally strict property, and the legacy oracles are untouched |

Oracles: `_legacy_build_pdf_documents` and `_legacy_enrich_pages` (v1.6.15, verbatim) are reused for parity, so the
new implementation is never compared with itself; `_phase39_enrich_pages` is kept only to count the previous I/O.

Mutation checks (production code patched in memory, never saved): 9 of 9 caught.

| Mutation | Failing tests |
| --- | --- |
| one request per candidate again | 14 |
| a read failure becomes empty text | 19 |
| indexing extracts every page again | 7 |
| page texts cached across calls | 1 |
| PyMuPDF adapter turns a failure into an empty result | 33 |
| pypdfium2 adapter loses the inner `geometry` reason | 1 |
| the lesson reader drops the exception chain | 11 |
| candidates enriched one at a time (partial mutation) | 13 |
| a page-range error reported as unreadable | 6 |

(The cache mutation was first *not* caught: the earlier version of that test was refused by the digest check
before any cache mattered. The test was rewritten to use a changed file with a matching digest, and then catches it.)

### 6. Execution (Verified)

Commands were `PYTHONDONTWRITEBYTECODE=1 python <scratch>/run_pytest.py -p no:cacheprovider -q <files>`
(the runner only appends the scratch pytest copy to `sys.path` and calls `pytest.main`; it needs a
`__main__` guard because one learning test uses `spawn` multiprocessing). Repository `addopts` apply
(`--disable-warnings`, so counts are shown but not the warnings); the union used the same options without
`--disable-warnings` and with `-rw`.

| # | Group | Files | Exit | Result |
| --- | --- | --- | --- | --- |
| 1 | shared backend | `tests/utils/test_pdf_text_backends.py` | 0 | 16 passed |
| 2 | geometry and fidelity | `test_pdf_text_geometry.py`, `test_pdf_text_fidelity.py` | 0 | 436 passed, 1 xfailed |
| 3 | Phase 3.8 page selection | `test_pdf_text_page_selection.py` | 0 | 67 passed |
| 4 | sorted contract and order | `test_pdf_sorted_text_contract.py`, `test_pdf_text_order.py` | 0 | 109 passed |
| 5 | `source_pages` | `test_mastery_source_pages.py`, `test_sorted_readers_shared_boundary.py` | 0 | 168 passed |
| 6 | `lesson_evidence`, mastery, learning | `tests/agents/chat/test_mastery_source_request_boundary.py`, `tests/capabilities/test_mastery_{demand_preparation,group_source_bridge,semantic_assessment,source_assistance}.py`, `tests/tools/test_mastery_source_presentation.py`, `deeptutor/learning/tests` | 1 | 717 passed, 1 failed (see below) |
| 7 | new Phase 3.10 tests | `test_pdf_text_failure_contract.py`, `test_sorted_readers_io_and_failure_contract.py` | 0 | 130 passed |
| 8a | RAG loader, dispatch, ingestion, storage | `tests/services/rag/test_llamaindex_{document_loader,pdf_failure_dispatch,ingestion,storage_layout}.py` | 0 | 86 passed |
| 8b | RAG visual grounding | `test_llamaindex_image_description.py`, `test_source_visual_grounding.py`, `test_visual_assets.py` | 1 | 41 passed, 1 failed |
| 8c | Research reader | `tests/services/research` | 0 | 99 passed, 1 warning (`fitz` `FutureWarning`) |
| 8d | extractor and images | `test_document_extractor.py`, `test_document_images.py` | 0 | 108 passed |
| 9 | known failures rechecked | `tests/services/parsing/test_cache.py`, `tests/knowledge/test_indexing_run.py` | 1 | 21 passed, 2 failed |
| 9b | `main.yaml` failures rechecked | `test_embedding_binding.py`, `test_lightrag_roles.py` | 1 | 71 passed, 9 failed, 2 skipped |
| U | **union** of the Phase 3.8-3.10 tests | groups 1-4 files, `test_pdf_text_failure_contract.py`, `tests/services/research`, `test_document_extractor.py`, `test_mastery_source_pages.py`, both `test_sorted_readers_*.py`, `test_llamaindex_document_loader.py`, `test_llamaindex_pdf_failure_dispatch.py` | 0 | 1188 passed, 1 xfailed, no warnings shown |

Failures, each checked in this run:

* **12 failures unchanged from Phase 3.9 and unrelated to the changed code**: `test_cache.py::
  test_load_ir_absolutizes_relative_img_paths` (the expected path is POSIX, got `C:\abs\already.png`);
  `test_indexing_run.py::test_readiness_is_local_and_cancel_requires_writable_owned_task`, `test_source_visual_grounding.py::
  test_coverage_and_page_http_routes_retain_source_guard_and_hash`, six in `test_embedding_binding.py` and three in
  `test_lightrag_roles.py`, all `FileNotFoundError: Configuration file not found: main.yaml` (expected under
  `data/user/settings`). No substitute configuration was created.
* **One failure not recorded in Phase 3.9**: `deeptutor/learning/tests/test_assessment.py::
  test_old_submission_retry_cannot_overwrite_newer_answer` (`'3' == '4'`). It fails deterministically in isolation
  and also on an unmodified `git archive HEAD` export in a scratch folder, so it does not come from this phase.
  Its cause was not investigated (it concerns the assessment store, not PDFs; Phase 3.9 ran on another machine,
  Python and OS). It remains unresolved here.
* **Not completed**: nothing was cut short in the final runs. A first run of group 6 hung for about fifty
  minutes on `test_v2_migration.py::test_process_concurrent_initialization_creates_one_archive`; the cause was my
  runner script (without a `__main__` guard each `spawn` child started pytest again), not the repository. I
  stopped it, fixed the runner and re-ran the whole group, which finished. Broad runs of all of `tests/capabilities`
  or all of `tests/services/rag` were not made; other RAG files (graphrag, ima, kiwix, lightrag pipelines) were
  not part of these groups.

### 7. Known limitations and unresolved items

* **No real-world PDF validation**: scanned, multi-column, right-to-left, rotated, very large or
  producer-damaged documents were not read. Everything above is synthetic.
* **Right-to-left, columns, rotation, mathematics**: unchanged from Phase 3.9; `LAYOUT_SORTED` still reverses
  right-to-left word order and merges columns. Nothing here claims correctness.
* **Excluded-page failures are undetected by design** (section 3); if the owner wants legacy strictness back it
  costs extracting every page at index time.
* **No per-page error isolation**: one unreadable requested page fails the whole file request, now also for
  all candidates of that file in `_enrich_pages`.
* **The PyMuPDF adapter accepts non-PDF content MuPDF can open** (section 4); an owner decision.
* **pypdfium2** was observed on 5.12.1, outside the declared range; zero-page behavior on 5.14.x was not checked.
* **Version dependence**: `get_text(sort=True)` depends on the PyMuPDF version; no pin was added.

### 8. Commercial implications (Assumption; not legal advice)

The production default is still PyMuPDF and it remains required for rendering, labels, images, drawings, the
password check and the other direct readers; `LAYOUT_SORTED` exists only in its adapter. This phase reduces
repeated reads in one reader and removes no PyMuPDF dependency. Licensing review and version pinning
(PyMuPDF and pypdfium2) are unresolved questions for the owner; nothing here assumes an answer.

### 9. Recommended next step

1. Owner decisions: the excluded-page failure semantics (section 3), an `is_pdf` check in the PyMuPDF adapter, the
   within-line policy for right-to-left text, and pinning.
2. Real-document validation on a set the owner provides before any change of default.
3. Investigate the `test_assessment.py` failure separately; it is not a PDF issue.

## Phase 3.11 - PDF input validation at the shared boundary; supported-engine verification

Status: implemented, tested. One production change: `PyMuPDFTextBackend.extract_text` (in
`deeptutor/utils/pdf_text.py`) now refuses a document that MuPDF opened but did not parse as a PDF
(`Document.is_pdf` is false), as `PdfTextExtractionError(reason="unreadable")`; the module and protocol
docstrings state the policy. **No change to the PDFium adapter, `get_pdf_text_backend()` (still
`PyMuPDFTextBackend`), the order contract, page selection, batching, the error taxonomy (no new reason
code), dependencies, Docker or compose files, and no fallback from one engine to the other.** Labels:
**Verified** (a passing test or a run), **Observed**, **Assumption**, **Unresolved**. Every input is
constructed in memory; nothing here establishes real-world PDF compatibility.

Repository: `D:\Project\DeepTutor-Product` (this machine), HEAD `a31d82624c27d75f4e771d4fcb78dce16470b383`,
tag `v1.6.15`, branch `main`; the worktree at the start was exactly the end of Phase 3.10.

### 1. Environments, and the supported pypdfium2 (Verified)

| | Python | PyMuPDF (MuPDF) | pypdfium2 | Used for |
| --- | --- | --- | --- | --- |
| system | 3.12.0 | 2.0 (1.28.5) | **5.12.1** (below the declared range) | previous phases; one comparison run below |
| isolated venv (outside the repository, `--system-site-packages`) | 3.12.0 | 2.0 (1.28.5), from the system site-packages | **5.14.0**, installed with `pip install pypdfium2==5.14.0` into the venv only | every result marked "5.14.0" |

5.14.0 is the only release of the declared range `>=5.14.0,<5.15.0` that the package index offered
(`pip index versions`). Inside the venv the imported module path is the venv's own
`...\venv514\Lib\site-packages\pypdfium2` and the version is 5.14.0; the system interpreter still imports
5.12.1 (re-checked at the end), so the older package was not imported by accident. pytest 9.1.1 and
pytest-asyncio 1.4.0 were installed in the same venv (the system environment still has no pytest). No
dependency declaration, Docker or compose file, or system package was changed. The input probe below gave
**identical results for 5.12.1 and 5.14.0** for every case.

### 2. The HTML-as-PDF finding and what was probed (Observed, both engines)

`fitz.open(stream=data, filetype="pdf")` treats `filetype` as a hint. MuPDF opened these as one-page
documents with `is_pdf == False`, and the adapter returned their text as page text: HTML (`HTML5`), XHTML,
SVG, FictionBook, a zip of images (comic book) and a real PNG (an image, empty text). PDFium parses PDF
only and refused all of them. The legacy readers' `pymupdf.open(path)` behaves like MuPDF here.

| Input | PyMuPDF adapter before this phase | PDFium adapter (5.12.1 = 5.14.0) | PyMuPDF adapter now |
| --- | --- | --- | --- |
| valid PDF, 1 and 3 pages | text | text | unchanged |
| user-password PDF | `CorruptDocumentError[encrypted]` | `CorruptDocumentError[encrypted]` (cause PDFium error) | unchanged |
| owner-only-password PDF | text | text | unchanged |
| `%PDF-1.7` + garbage; header only; bare `%PDF-`; truncated at 300 bytes | `unreadable` (cause `FileDataError`) | `unreadable` (cause `PdfiumError`) | unchanged |
| **HTML (with and without doctype), XHTML, SVG, FictionBook, comic-book zip, PNG** | **text returned as a one-page "PDF"** | `unreadable` | **`unreadable`, no cause** |
| plain text, JSON, random 4 KiB, 64 zero bytes, PostScript header, empty bytes | `unreadable` (causes `FileDataError` / `EmptyFileError`) | `unreadable` | unchanged |
| file name `x.pdf`, `x.html`, `x.txt` or empty, same HTML bytes | same text | `unreadable` | `unreadable` for every name |
| incremental update (`saveIncr`); 100 B, 5,000 B or 2,048 NULs after `%%EOF` | text (including the added text) | same | unchanged |
| UTF-8 BOM, or 1 to 1,024 bytes, before the header | text | text | unchanged |
| **1,025 or 4,096 bytes before the header; no header at all; lowercase `%pdf-`** | text (MuPDF repairs) | `unreadable` | unchanged (text) |
| HTML, then a valid PDF | text of the PDF | text of the PDF | unchanged |
| zeroed run inside the file body | one page, **empty text, no error** | `internal` | unchanged |

The result is **not** decided by the file name. A damaged PDF and non-PDF data are told apart by the engine
itself: damaged data fails to open (the engine exception is chained), non-PDF data is either refused by
PDFium or opened by MuPDF with `is_pdf` false.

### 3. The policy, and why not a header rule (Verified)

**Rule**: an adapter returns text only for bytes its engine parsed as a PDF document; otherwise
`PdfTextExtractionError(reason="unreadable")`, the same terminal reason as a damaged PDF. Encrypted PDFs are
PDFs and keep `CorruptDocumentError(reason="encrypted")` (the PyMuPDF check runs before the password test,
and an encrypted PDF has `is_pdf` true). Order and selection checks still run first, so an unknown order or a
malformed selection beats a bad document, and a non-PDF with an empty selection or a page beyond the
document is refused rather than reported as a selection problem.

Why the engine's verdict and not `data.startswith(b"%PDF-")` or a bounded search for the header:

* The probe shows MuPDF reads PDFs that have no header, a lowercase header, or more than 1,024 bytes of
  leading data. A prefix rule would turn those from "the default engine reads them" into an error, and the
  PDFium adapter already refuses them without any rule. It adds nothing the engine verdict does not already
  give for HTML, SVG and the other formats, because every non-PDF MuPDF opened has `is_pdf` false.
* In a mutation run a prefix rule in front of both adapters failed 74 of the new tests (BOM, leading data,
  repaired PDFs); a rule on the file name failed 4.
* Existing callers are already stricter than any boundary rule: `document_extractor._check_magic` requires
  `%PDF-` at byte 0 for a `.pdf` name (`reason="unreadable"`), and `ResearchClient.read_paper` requires it
  before `read_pdf`. No caller was found that relies on non-PDF input being accepted; the knowledge-base
  readers (`source_pages`, `lesson_evidence`) had no check besides the engine.
* **No new reason code**: `TERMINAL_EXTRACTION_REASONS` (`services/parsing/types.py`) is a closed set
  (`encrypted`, `unreadable`, `geometry`, `too_large`, `timeout`, `internal`); a code outside it is an
  ordinary parser failure instead of a terminal extraction failure, which would change how the KB loader
  dispatches those documents (Phases 3.3 to 3.5). `unreadable` is also what `_check_magic` already uses for a
  bad header. A mutation that renamed the reason failed 73 tests.

Compatibility: bytes MuPDF opens as another format used to give a "PDF" text result; they now give a terminal
error from the PyMuPDF adapter. For HTML bytes saved as `.pdf` in a knowledge base that means
`_enrich_pages` raises `LessonUnavailable("The retrieved PDF page could not be read.")` (cause the boundary
error, nothing merged) where Phase 3.10 and the legacy reader enriched the candidate with the HTML text, and
`build_pdf_documents` raises `PdfTextExtractionError` (a `RuntimeError`, not turned into an isolated skip by the
loader, like any native-text failure) where the legacy reader raised `AssertionError` from `page.get_label()`.
Two Phase 3.10 tests that pinned the old behavior were changed on purpose (see section 6); the legacy oracles
are unchanged and still show the old behavior.

### 4. What the rule covers, and what it does not (Verified by test)

Covered (cross the shared boundary): both adapters; `document_extractor._extract_pdf` (the boundary error
becomes `CorruptDocumentError(reason="unreadable")` with the boundary error chained, behind the existing
`_check_magic`); `ResearchClient.read_paper` / `read_pdf` (`ResearchError("Primary PDF is unreadable or damaged...")`, no
library message, no content, for every selection and with `figures=True`); `source_pages.native_page_texts`
and through it `build_pdf_documents` (when a page needs native text) and `lesson_evidence._enrich_pages`.

**Not covered, remaining risk**: every direct PyMuPDF call still opens HTML and the other formats as a
document: in `build_pdf_documents` the `pymupdf.open(path)`, `needs_pass`, `get_label()`, `get_images()` and
`get_drawings()` (with every page located by the parser nothing reaches the boundary, so the direct
`get_label()` still asserts, as in legacy; pinned by a test), `source_visuals.py`, `reading/*`,
`services/parsing/engines/mineru/normalization.py`, `utils/document_images.py`, and the `fitz.open` in
`research/primitives._render_source_pages`. This phase does not secure them.

Unchanged and re-verified: `CONTENT_STREAM` default; PyMuPDF `LAYOUT_SORTED` equals `get_text(sort=True)`;
PDFium `unsupported_order` before anything is opened; unknown orders and invalid selections fail first;
`total_pages`, 1-based numbering, request order, duplicates and the empty selection; no partial result on any
failure (no `PdfTextResult` is built); the rejected PyMuPDF document is closed; neither engine is asked when
the other refuses; Phase 3.10 batching and error contract.

### 5. Tests (Verified)

| File | Tests | What it pins |
| --- | --- | --- |
| `tests/utils/test_pdf_text_input_validation.py` (new) | 252 | the non-PDF matrix on both adapters for four file names and every selection; engine verdict, no cause and no content in the message; cleanup; no engine substitution; default backend; valid PDFs (3 pages, selection, order, incremental update, trailing bytes, BOM and leading data up to 1,024 bytes, HTML before a PDF); the repairable-PDF differences between the engines; encrypted, owner-only, damaged-body and corrupted-body classification; `document_extractor` callers |
| `tests/services/research/test_read_pdf_input_validation.py` (new) | 5 | `read_pdf` with HTML for every selection and `figures` |
| `tests/services/rag/test_sorted_readers_io_and_failure_contract.py` (changed) | 42 | the Phase 3.10 HTML parity test replaced by a deliberate-difference test with the legacy oracle; a located-pages test showing the direct call still asserts; `native_page_texts` refusal; the direct call sites still open HTML |
| `tests/utils/test_pdf_text_failure_contract.py` (changed) | 91 | the Phase 3.10 limitation test inverted: both adapters now refuse the HTML |

Mutation checks (production code patched in memory, never saved): 6 of 6 caught.

| Mutation | Failing tests |
| --- | --- |
| the PyMuPDF check removed | 82 |
| a `%PDF-` prefix rule in front of both adapters | 74 |
| a file-name rule | 4 |
| encrypted PDFs reported as non-PDF | 15 |
| an empty selection bypasses the check | 19 |
| a new reason code for non-PDF | 73 |

### 6. Execution (Verified)

All runs: sequential, foreground, one pytest process at a time, venv with pypdfium2 5.14.0, from the
repository root, `PYTHONDONTWRITEBYTECODE=1 <venv>\Scripts\python.exe -m pytest -p no:cacheprovider -q <files>`
(no custom runner, no multiprocessing wrapper). Repository `addopts` apply (`--disable-warnings`); the union
used the same options without `--disable-warnings` and with `-rw`.

| # | Group | Files | Exit | Result |
| --- | --- | --- | --- | --- |
| a | new input validation | `test_pdf_text_input_validation.py` | 0 | 252 passed |
| b | backends | `test_pdf_text_backends.py` | 0 | 16 passed |
| c | selection, sorted contract, order, failure contract | `test_pdf_text_page_selection.py`, `test_pdf_sorted_text_contract.py`, `test_pdf_text_order.py`, `test_pdf_text_failure_contract.py` | 0 | 267 passed |
| d | geometry and fidelity | `test_pdf_text_geometry.py`, `test_pdf_text_fidelity.py` | 0 | 436 passed, 1 xfailed |
| e1 | Research reader | `tests/services/research` | 0 | 104 passed, 1 warning (`fitz` `FutureWarning`) |
| e2 | extractor and images | `test_document_extractor.py`, `test_document_images.py` | 0 | 108 passed |
| e3 | `source_pages` readers | `test_mastery_source_pages.py`, `test_sorted_readers_shared_boundary.py`, `test_sorted_readers_io_and_failure_contract.py` | 0 | 210 passed |
| e4 | RAG loader, dispatch, ingestion, storage | `tests/services/rag/test_llamaindex_{document_loader,pdf_failure_dispatch,ingestion,storage_layout}.py` | 0 | 86 passed |
| f | lesson evidence, mastery, learning | the Phase 3.10 group 6 files | 1 | 717 passed, 1 failed (below) |
| U | **union** of the Phase 3.8 to 3.11 tests | groups a to d, `tests/services/research`, `test_document_extractor.py`, `test_mastery_source_pages.py`, both `test_sorted_readers_*.py`, `test_llamaindex_document_loader.py`, `test_llamaindex_pdf_failure_dispatch.py` | 0 | **1448 passed, 1 xfailed, no warnings shown** |
| S | comparison on pypdfium2 **5.12.1** (system) | `test_pdf_text_input_validation.py`, `test_pdf_text_backends.py`, `test_pdf_text_page_selection.py`, `test_pdf_text_order.py`, `test_pdf_text_failure_contract.py`, `test_read_pdf_input_validation.py` | 0 | 522 passed |

Failures rechecked in this run (same 5.14.0 venv), all unchanged, none caused by this phase:

* `tests/services/parsing/test_cache.py::test_load_ir_absolutizes_relative_img_paths`: expected POSIX path,
  got `C:\abs\already.png`.
* `tests/knowledge/test_indexing_run.py::test_readiness_is_local_and_cancel_requires_writable_owned_task`,
  `test_source_visual_grounding.py::test_coverage_and_page_http_routes_retain_source_guard_and_hash`, six in
  `test_embedding_binding.py` and three in `test_lightrag_roles.py` (and two skips there): each
  `FileNotFoundError: Configuration file not found: main.yaml` under `data/user/settings`. No substitute
  configuration was created.
* `deeptutor/learning/tests/test_assessment.py::test_old_submission_retry_cannot_overwrite_newer_answer`
  (`'3' == '4'`): fails deterministically alone; in Phase 3.10 it also failed on an unmodified `git archive HEAD`
  export. Its cause was not investigated and it is unresolved.

Not run: broad `tests/capabilities` and `tests/services/rag` sweeps; other RAG files (graphrag, ima, kiwix,
lightrag pipelines). Nothing was stopped or timed out in this phase.

### 7. Limitations and unresolved items

* **Constructed inputs only**: no scanned, producer-specific, linearized, hybrid-reference, very large or
  otherwise real-world PDF was read; "repairable" PDFs were made by deleting or prefixing bytes. Incremental
  updates were built with one `saveIncr`.
* **Engine differences on repairable or partly damaged PDFs remain** (section 2): no header, lowercase header
  and more than 1,024 bytes of leading data are read by PyMuPDF and refused by PDFium; a zeroed run in the body
  gives PyMuPDF an empty page without error and PDFium an `internal` error. Neither was changed; the first
  group matters only if the default engine changes.
* **Direct PyMuPDF call sites are not secured** (section 4).
* **Zero-page PDF**: unchanged; PyMuPDF returns an empty result, PDFium refuses the document (same on 5.14.0).
* **Right-to-left, columns, rotation, mathematics**: unchanged from Phase 3.9; nothing claimed.
* **Version dependence**: `Document.is_pdf` is a PyMuPDF property; if a future version removed it the adapter
  would raise `AttributeError`, wrapped as `unreadable` (fails closed), not accept the input.

### 8. Commercial implications (Assumption; not legal advice)

The default is still PyMuPDF and the new check uses PyMuPDF, so this phase removes no PyMuPDF dependency.
PyMuPDF is declared `>=1.26.0` and the environment has distribution 2.0; pypdfium2 is declared
`>=5.14.0,<5.15.0` and the system environment has 5.12.1. Licensing review and version pinning for both
remain unresolved questions for the owner; nothing here assumes an answer.

### 9. Recommended next step

1. Owner decision on whether the direct `pymupdf.open` sites that read user files (indexing, rendering,
   `reading/*`) should refuse non-PDF documents too, and on the excluded-page semantics from Phase 3.10.
2. Real-document validation, and a decision on the repairable-PDF differences, before any change of default.
3. Align the installed pypdfium2 with the declared range wherever the PDFium adapter is exercised.

## Phase 3.12 - Direct PyMuPDF input-contract audit and targeted enforcement

Status: implemented, tested. Production changes: a PDF-type check on the already-opened document in six
direct readers (below) and nothing else. **No change to `deeptutor/utils/pdf_text.py` or the shared
boundary, to `get_pdf_text_backend()` (still `PyMuPDFTextBackend`), the order contract, page selection,
Phase 3.10 batching or its error contract, OCR eligibility, indexing, dependencies, Docker or compose
files; no wrapper around `pymupdf.open`, no global guard, no cache, no fallback between engines.** Labels:
**Verified** (a passing test or a run), **Observed**, **Unresolved**. Every input is constructed in memory;
nothing here establishes real-world PDF compatibility.

Repository `D:\Project\DeepTutor-Product`, HEAD `a31d82624c27d75f4e771d4fcb78dce16470b383`, tag `v1.6.15`,
branch `main`; the worktree at the start was exactly the end of Phase 3.11. Environment: the isolated
venv from Phase 3.11 (outside the repository, `--system-site-packages`) was still usable: Python 3.12.0,
PyMuPDF 2.0 (MuPDF 1.28.5), **pypdfium2 5.14.0** imported from the venv's own path, pytest 9.1.1.

### 1. The mechanism (Verified)

`Document.is_pdf` of the document the reader has already opened: false means MuPDF parsed the bytes as
HTML, SVG, FictionBook, a zip comic book, an image, and so on (Phase 3.11 section 2). It is checked right
after the open, before any PDF-only call, so it reads no page text, opens nothing twice and does not depend
on the file name or on a `%PDF-` prefix. Encrypted PDFs are PDFs and reach their own check afterwards.
Each reader raises the error type it already uses for "this original cannot be used":

| Reader | Error for a non-PDF |
| --- | --- |
| `build_pdf_documents` | `SourcePageError("The original file is not a PDF document and cannot supply teaching evidence.")` |
| `source_visuals.page_image` | `ValueError("The source is not a PDF document. Open the original document.")` |
| `source_visuals.retrieve_visual` (figure discovery) | `VisualEvidence(..., error="page_unavailable")` |
| `reading.extract._extract_pdf` | `ReadingError("<name>: the file is not a PDF document")` |
| `reading.export._export_pdf` | `ReadingError("<name>: the stored original is not a PDF document")` |
| `reading.page_render` (2 functions) | `None` / `False` (their contract: every failure is "no render") |
| MinerU `_plan` | `[]`: nothing to normalize, the source is uploaded as it is (same as for an encrypted file) |

### 2. Direct-reader contract inventory (Verified by reading the code, its callers and tests, and by a probe)

A = PDF-only, B = multi-format, C = ambiguous. "Before" is the behavior observed on HTML, SVG, a tiny PNG or a
three-page zip opened under a `.pdf` name.

| # | Path | Input and caller check | Class | Before | After |
| --- | --- | --- | --- | --- | --- |
| 1 | `source_pages.build_pdf_documents` | `.pdf` file in a KB `raw/` after a parse; the loader dispatches by suffix | A (labels, images, drawings, page catalog) | the text boundary refused it only when a page needed native text (3.11); with every page located, `get_label()` raised `AssertionError` | `SourcePageError` for zero, some or all pages located; no text read; the loader isolates it per document (`invalid_source`) |
| 2 | `source_visuals.page_image` (also behind `render_source_page`) | `.pdf` suffix gate, size and hash gates | A ("source page" inspection) | **rendered** the HTML, PNG (and SVG) as a `source_page` record | `ValueError`; callers already map it (`page_unavailable`, `SourcePageError`) |
| 3 | `source_visuals.retrieve_visual`, exact-reference discovery | `.pdf` suffix gate | A | scanned the non-PDF's text and could report pages or an "ambiguous page" for a document that has none | `page_unavailable` with the type message |
| 4 | `reading.extract._extract_pdf` | dispatch by `.pdf` suffix in `extract_material` (ingest and refresh) | A (stores a raw PDF view, PDF outline, `render_mode="pdf"`) | HTML was stored as a PDF material; a PNG failed with a misleading "no readable text" | `ReadingError`; nothing is stored (no raw view) |
| 5 | `reading.export._export_pdf` | stored raw original | A (`application/pdf`, PDF annotations) | every annotation raised and was skipped, then `tobytes` returned a real `%PDF` of the page without any note: a successful "annotated PDF" with none of the annotations | `ReadingError`; only reachable for an original stored before ingestion checked the type |
| 6 | `reading.page_render.page_render_record`, `page_has_render` | stored raw original, best effort | A | HTML and PNG have no drawings, so no render; a vector SVG would pass the drawing gate and be rendered as a PDF page | `None` / `False` |
| 7 | MinerU `normalization._plan` | `.pdf` suffix, cloud, opt-in | pipeline B (MinerU takes other formats), planner PDF-only | HTML, SVG, zip: `[]`; **a tiny PNG named `.pdf` crashed the interpreter** (access violation in `page.xref`, process exit 139) | `[]` and a pass-through; the crash is gone (checked in a child process, and the unguarded code was re-run there to confirm it still crashes) |
| 8 | `document_images.extract_pdf_images` | bytes from `_extract_pdf` (after the text boundary), `reading.extract` (after the guard in #4), the worker's `inspect_pdf_images` (a stored PDF), the chat attachment path (after the text pass) | A by its docstring; best effort | an empty result for HTML and PNG (Observed) | unchanged: no harm, and every caller already has a guarantee |
| 9 | `research.primitives._render_source_pages` | only from `read_pdf`, after `_pdf_page_texts` asked the shared boundary about the same bytes | A | unreachable with a non-PDF since Phase 3.11 | unchanged; a test pins it (`figures=True`) |
| 10 | parser engines, e.g. `pymupdf4llm` (`PYMUPDF4LLM_1_28_2_FORMATS`) | parser dispatch | B | multi-format by design | not touched, not audited further |
| 11 | `ReadingStore.ingest_units(render_mode, raw_data)` | trusted importers (web pages, transcripts); no PyMuPDF call; no caller passing `render_mode="pdf"` was found | C | n/a | unchanged; the decision needed is whether a `"pdf"` render mode should ever accept unverified `raw_data` |
| 12 | `reading.export._export_pdf` with no annotations | returns the stored bytes as `application/pdf` without opening them | C | n/a | unchanged; it has no PyMuPDF call, and ingestion (#4) now prevents a non-PDF from being stored |

Legitimate non-PDF support is untouched: the reading engine's `.html`, `.md`, `.epub`, `.pptx` and text
routes (an `.html` file still extracts with its own extractor), MinerU's upload of whatever it is given, the
parser engines' multi-format lists, and image-file handling.

### 3. The `build_pdf_documents` gap (Verified)

Before: a non-PDF whose pages the parser had all located never reached the boundary, so the failure was an
`AssertionError` from `page.get_label()`; with a page unlocated it was Phase 3.11's `PdfTextExtractionError`
(a `RuntimeError`, not isolated by the loader). Now the outcome is the same for every case: the opened
document is checked first, `SourcePageError` is raised (which `document_loader` already isolates for the
other "original cannot supply evidence" failures, with `reason="invalid_source"`), and no text is read to
get there (tests count the boundary requests and `get_label` calls: zero). The Phase 3.10 page-scoped
extraction, batching and the requested-versus-excluded-page contract are unchanged. For HTML, SVG, a PNG and
a three-page zip, named `.pdf`, `.html` or `.bin`, with no, some or all pages located, the result is the
same; a real PDF gives the legacy oracle's documents for any file name (`.pdf`, `.dat`, `.png`) and any
located subset. Encrypted PDFs still give "Password protected...", a damaged one still `FileDataError`, a
zero-page one `[]`.

Two Phase 3.11 tests that pinned the old exceptions for this function were updated on purpose (the
`PdfTextExtractionError` for an unlocated page, and the `AssertionError` for a located one); both still run
the legacy oracle and now pin the new behavior.

### 4. Tests (Verified)

`tests/services/test_direct_pdf_readers_input_contract.py` (new, 77 tests): the matrix above for each
changed path with valid single- and multi-page PDFs, a zero-page PDF, an encrypted PDF, a damaged PDF, HTML
bytes named `.pdf` and `.html`, SVG, a PNG, a zip book, and a name that disagrees with the content; the
unchanged non-PDF routes; the pass-through and crash check for MinerU (child process, so a regression is a
failed assertion, not a dead test run); and the pinned unchanged paths (#8, #9). Mutation checks (production
function patched in memory, never saved): 7 of 7 guards caught (`build_pdf_documents` 36 tests, `page_image`
5, discovery 1, `_extract_pdf` 5, `_export_pdf` 3, `page_render_record` 1, `page_has_render` 1); the MinerU
guard was checked by re-running the unguarded planner in a child process (exit 139).

### 5. Execution (Verified)

All runs sequential and in the foreground, one pytest process at a time, in the venv above, from the repository
root: `PYTHONDONTWRITEBYTECODE=1 <venv>\Scripts\python.exe -m pytest -p no:cacheprovider -q <files>`. Repository
`addopts` apply (`--disable-warnings`); the union used the same options without it and with `-rw`.

| # | Group | Files | Exit | Result |
| --- | --- | --- | --- | --- |
| a | new direct-reader tests | `tests/services/test_direct_pdf_readers_input_contract.py` | 0 | 77 passed |
| b | boundary, input validation | `test_pdf_text_input_validation.py`, `test_pdf_text_backends.py`, `tests/services/research/test_read_pdf_input_validation.py` | 0 | 273 passed |
| c | selection, order, failure contract | `test_pdf_text_page_selection.py`, `test_pdf_sorted_text_contract.py`, `test_pdf_text_order.py`, `test_pdf_text_failure_contract.py` | 0 | 267 passed |
| d | geometry and fidelity | `test_pdf_text_geometry.py`, `test_pdf_text_fidelity.py` | 0 | 436 passed, 1 xfailed |
| e | `source_pages` and RAG readers | `test_mastery_source_pages.py`, `test_sorted_readers_shared_boundary.py`, `test_sorted_readers_io_and_failure_contract.py`, `test_llamaindex_{document_loader,pdf_failure_dispatch,ingestion,storage_layout}.py` | 1 | 295 passed, 1 failed (below) |
| e2 | storage layout alone | `test_llamaindex_storage_layout.py` | 0 | 10 passed |
| f | reading (changed readers) | `tests/reading/test_{engine,reading_page_render,reading_pdf_media,router}.py` | 1 | 134 passed, 1 failed (below) |
| g | MinerU normalization | `tests/services/parsing/test_mineru_normalization.py` | 0 | 20 passed |
| h | Research, document images, extractor | `tests/services/research`, `test_document_images.py`, `test_document_extractor.py` | 0 | 212 passed, 1 warning (`fitz` `FutureWarning`) |
| i | `source_visuals` | `test_source_visual_grounding.py`, `test_visual_assets.py` | 1 | 32 passed, 1 failed (below) |
| U | **union** of all changed paths | groups a to d, `tests/services/research`, `test_document_extractor.py`, `test_document_images.py`, `test_mastery_source_pages.py`, both `test_sorted_readers_*.py`, loader and dispatch tests, `test_mineru_normalization.py`, `test_engine.py`, `test_reading_page_render.py`, `test_reading_pdf_media.py` | 0 | **1650 passed, 1 xfailed, no warnings shown** |

Failures, each checked in this run:

* **Not caused by this phase, confirmed on an unmodified `git archive HEAD` export in a scratch folder**
  (the same two tests fail there with the same errors): `test_llamaindex_storage_layout.py::
  test_incremental_add_migrates_matching_legacy_index_to_flat_version` fails only when `test_mastery_source_pages.py`
  ran before it in the same process (a test-order interaction: it loads another test's `version-1` directory);
  alone it passes (10 passed). `tests/reading/test_router.py::test_epub_contract_exposes_source_refs_original_and_position`
  gets `application/epub` where `application/epub+zip` is expected (this machine's `mimetypes` registry).
* **Unchanged from earlier phases**: `test_source_visual_grounding.py::test_coverage_and_page_http_routes_retain_source_guard_and_hash`,
  `test_indexing_run.py::test_readiness_is_local_and_cancel_requires_writable_owned_task`, six in `test_embedding_binding.py` and
  three in `test_lightrag_roles.py` (each `FileNotFoundError: Configuration file not found: main.yaml` under
  `data/user/settings`; no substitute was created); `test_cache.py::test_load_ir_absolutizes_relative_img_paths` (POSIX path
  expected, `C:\abs\already.png` returned); `test_assessment.py::test_old_submission_retry_cannot_overwrite_newer_answer`
  (`'3' == '4'`, cause not investigated, also failing on the Phase 3.10 HEAD export).
* **Not run**: the learning/mastery group and broad `tests/capabilities` and `tests/services/rag` sweeps (nothing
  in them calls the changed readers except through the groups above). Nothing was stopped or timed out.

### 6. Limitations and unresolved items

* **Constructed inputs only**: no real-world, producer-specific, scanned or very large PDF, and no real
  user upload, was read; the check is the engine's `is_pdf` verdict on in-memory HTML, SVG, PNG and zip bytes.
* **Remaining direct PyMuPDF call sites that were not changed**: `document_images.extract_pdf_images` (#8) and
  the Research renderer (#9), covered by their callers (section 2); the MinerU pipeline and parser engines (#10)
  by design; `pymupdf.open(path)` in `build_pdf_documents` is the opening that is now checked. The `.pdf` suffix
  gates in `source_visuals` and the reading dispatcher remain the first test: a PDF named `.dat` is not read by
  those paths (`build_pdf_documents` does not look at the name).
* **Open decisions**: whether `ingest_units` should ever accept unverified bytes for a `"pdf"` render mode (#11);
  whether the no-annotation PDF export (#12) should confirm the type of what it returns; whether materials
  stored before the ingestion check (a non-PDF kept as a "PDF") should be re-validated or purged.
* **Behavior changes visible to users**: HTML, SVG or image files uploaded to the reading engine under a `.pdf`
  name are refused instead of stored; a KB file with such content is skipped as `invalid_source` instead of
  failing later; page inspection of such a file is refused; an annotated-PDF export of a previously stored
  non-PDF is an error instead of an annotation-free PDF.
* **Version dependence**: `Document.is_pdf` is a PyMuPDF property; a version without it would raise
  `AttributeError` inside the readers' existing error handling (a failure, not an acceptance), except in
  `page_render` and the MinerU planner, which would degrade to "no render" and "no change".

### 7. Commercial implications (Assumption; not legal advice)

The default stays PyMuPDF and every guard here uses PyMuPDF, so this phase removes no dependency on it.
PyMuPDF (declared `>=1.26.0`, installed distribution 2.0) and pypdfium2 (declared `>=5.14.0,<5.15.0`,
verified on 5.14.0) licensing and version pinning remain unresolved questions for the owner; nothing here
assumes an answer.

## Phase 3.13 - PDF render-mode invariant and legacy material safety

Status: implemented, tested. Production changes: one verifier (`verify_pdf_original`) and four call sites in
the reading engine (below). **No change to `deeptutor/utils/pdf_text.py` or the shared boundary, to
`get_pdf_text_backend()` (still `PyMuPDFTextBackend`), the order contract, page selection, Phase 3.10
batching, OCR eligibility, indexing, any schema, dependencies, Docker or compose files; no wrapper around
`pymupdf.open`, no global guard, no cache, no fallback between engines, no migration, quarantine or
deletion of stored material.** Labels: **Verified** (a passing test or a run), **Observed**,
**Unresolved**. Every input is constructed in memory; nothing here establishes real-world PDF
compatibility.

Repository `D:\Project\DeepTutor-Product`, HEAD `a31d82624c27d75f4e771d4fcb78dce16470b383`, tag `v1.6.15`,
branch `main`; the worktree at the start was exactly the end of Phase 3.12. Environment: the isolated venv
from Phase 3.11 (outside the repository) was still usable: Python 3.12.0, PyMuPDF 2.0 (MuPDF 1.28.5),
**pypdfium2 5.14.0** imported from the venv's own path, pytest 9.1.1. The reading engine uses PyMuPDF
directly, so this phase never calls pypdfium2.

### 1. Owner decisions and what they mean here

- **Decision A (strict PDF render mode).** An operation that declares its input to be a PDF and will open,
  view or export it as one must have the actual document verified first. A file name, a `mime` string, the
  declared render mode and a `%PDF-` prefix are not evidence. Other formats keep their own routes.
- **Decision B (legacy material).** Existing stored material is never purged, rewritten, reclassified or
  migrated. It is re-checked at each PDF-specific use; if it fails, that operation is refused and the
  stored files stay exactly as they are.

### 2. What the inspection found (Verified by reading the code and by a probe)

| Question | Answer |
| --- | --- |
| Where is `render_mode` assigned? | `extract_material` -> `Extraction.render_mode` (only `_extract_pdf` sets `"pdf"`); `ingest_units(render_mode=...)` from its caller; `ReadingCatalogStore.upsert_material`. `ReadingStore._load_manifest` lets a catalog row **override** the manifest's mode, and `has_raw_view` is derived as `render_mode == "pdf"`. |
| Where do the bytes come from? | `ingest`: the uploaded file (`read_bytes`). `ingest_units`: the caller's `raw_data`, or, with `carry_source=True`, the original already under `raw/`. |
| What does `ingest_units` do with them? | **Storage only.** It writes them to `raw/<name>` inside a staging directory and records `has_raw_view=True` for `"pdf"`. It never opens them. The PDF interpretation happens later: the viewer route, annotated export, page render, refresh. |
| Which operations need PDF semantics? | The raw viewer routes (`/raw`, `/render`, `application/pdf`), `export_material(fmt="pdf")`, `page_render_record` / `page_has_render`, `refresh_document` (re-extraction), `_extract_pdf`. |
| Do consumers validate the content type? | After Phase 3.12: `_extract_pdf`, the annotated branch of `_export_pdf` and the page-render pair check `is_pdf` on the document they open. **Not checked**: the no-annotation PDF export, the viewer routes, a duplicate upload, and `ingest_units` itself. |
| Is the format recorded? | The manifest and the catalog record `render_mode`, `has_raw_view`, `mime` and `filename`, all labels. No content verdict is recorded anywhere. |
| A record that says PDF over HTML, SVG, an image, random bytes? | **Observed before the change:** `ingest_units` accepted all of them (probe); the no-annotation export returned the bytes labelled `application/pdf` (the HTML, SVG, PNG and random payloads came back as "successful" exports). **Read from the code, not run before the change:** the viewer route serves the stored file with the record's `mime` (`application/pdf` for a record made from a `.pdf` name). |
| Can invalid content be represented without a schema? | Only by failing the operation. There is no validity column, status or marker, and none was added. |
| Do multi-format routes reach `ingest_units`? | Yes: web pages (`render_mode="text"`), YouTube/Bilibili transcripts and uploaded media (`"video"` / `"audio"`). They are distinguished by `render_mode`; none passes `"pdf"` today (**Observed**: no production caller does; the API does not expose it either). Local `.md`, `.html`, `.epub`, `.pptx`, `.docx` go through `ingest`, which routes by suffix. |

### 3. `ingest_units`: input contract before and after

| Input | Before | After |
| --- | --- | --- |
| `render_mode="pdf"`, real PDF `raw_data`, any file name | stored, raw view recorded | same (content decides, not the name: `.html`, `.bin`, no extension and `PAPER.PDF` all pass) |
| `"pdf"` with HTML, SVG, an image | stored as a PDF | `ReadingError("<name>: the file is not a PDF document")`; nothing staged or written |
| `"pdf"` with random bytes, header-only, header plus garbage | stored as a PDF | `ReadingError("<name>: failed to read PDF (...)")`, cause chained |
| `"pdf"` with empty `raw_data` | `ReadingError("pdf materials require playable source bytes")` | unchanged, before any open |
| `"pdf"`, encrypted PDF needing a password | stored | `ReadingError("<name> is encrypted and cannot be read")`, the text `ingest` gives the same file |
| `"pdf"` with `carry_source=True` and no `raw_data` | the carried original was trusted | the carried original is checked (path open); legacy HTML is refused, stored files untouched |
| `"pdf"`, junk before the header, truncated PDF | stored | accepted: the engine's verdict decides, not a `%PDF-` prefix test, and it is the call `ingest` makes (Verified) |
| `"text"`, `"video"`, `"audio"` | any bytes | unchanged; no open at all (counted). `"epub"` takes the same branch and is not separately tested |

### 4. The validation point (Verified)

`deeptutor.reading.extract.verify_pdf_original(source, name, *, subject, require_readable)`. It opens the
data **once** (`pymupdf.open(stream=...)` for bytes, `pymupdf.open(path)` for a path), reads
`Document.is_pdf`, optionally applies the encrypted-needs-a-password classification `_extract_pdf` uses,
and **touches no page** (a test makes `load_page` / `__getitem__` raise; the 3.12 PNG crash is a page-level
fault). It is the first and only open at each call site, because none of them holds an opened document
beforehand, so no check repeats work a boundary already guaranteed:

| Call site | Why here | Opens |
| --- | --- | --- |
| `ReadingStore.ingest_units`, when `render_mode == "pdf"`, before the lock and the staging directory | the narrowest point after the cheap argument checks; a refusal leaves no trace | 1 from memory (carried original: 1 from the path) |
| `ReadingStore.ingest`, early return for an already-stored material uploaded under a `.pdf` name | a duplicate upload of a legacy non-PDF was otherwise answered with the stored record as a success | 1 from memory; **a first upload adds none** (its extraction already checked) |
| `export._export_pdf`, branch with no annotations | the bytes are returned labelled `application/pdf` | 1 from memory; with annotations the existing check on the document being annotated is the only open |
| `/materials/{id}/raw` and `/render`, when the record's mode is `pdf` | the response says `application/pdf` and a PDF viewer will open it | 1 per request (about 1 ms for 3000 pages, Observed); nothing is cached |

`ingest_units` keeps the default `require_readable=True`, so it classifies a password-protected PDF exactly as
`ingest` does; the sites that handle an original that is already stored pass `False`, because an encrypted
PDF is still a PDF and those paths behaved that way before.
The text-extraction boundary, `PdfTextOrder`, page selection and `_enrich_pages` batching are not involved.

### 5. Multi-format routes (Verified)

`test_supported_multi_format_routes_never_reach_the_pdf_handler` ingests Markdown, HTML, an EPUB and a PPTX
with `_extract_pdf` replaced by a function that fails if called, and with the store's verifier counted:
each lands in its own handler (`text`, `text`, `epub`, `text`; none with a raw PDF view), and the verifier
is not called. `render_mode="video"` / `"audio"` with arbitrary bytes and a text-only `ingest_units` are
still accepted and open nothing. A refused `"pdf"` call leaves no text-mode or other-engine record behind
(no silent re-route). **Observed, not changed:** `ingest` routes by the declared suffix, so real PDF bytes
named `.txt` or `.html` become a text material (garbage text, no raw view) and never reach a PDF handler;
a test pins that this is the current behavior. It is the inverse of what this phase closes and stays out of
scope.

### 6. Legacy stored material (Verified with fixtures; mocked at the file level, never a real store)

Legacy records are written the way a historical ingest left them (manifest with `render_mode="pdf"`,
`has_raw_view=true`, the bytes under `raw/`), not through the checked entry points.

| Consumer | HTML, SVG, PNG record | Valid stored PDF |
| --- | --- | --- |
| `export_material(fmt="pdf")` and `"auto"`, with or without marks | `ReadingError("<name>: the stored original is not a PDF document")`; `auto` does not fall back to Markdown | unchanged bytes (no marks) or real annotations |
| `export_material(fmt="markdown")` | works (a Markdown export is not a PDF operation) | works |
| `page_render_record` / `page_has_render` | `None` / `False` (3.12) | unchanged |
| `refresh_document` | `ReadingError`, nothing written (extraction runs before staging) | unchanged |
| viewer `/raw` and `/render` | HTTP 400 with the message, JSON body | 200 `application/pdf`, ranges 206; a valid PDF stored under `scan.bin` is served too |
| duplicate upload under a `.pdf` name | `ReadingError`; the record is not reclassified | returns the stored material |
| `ingest_units` with `carry_source` | refused | works |

After every refusal the whole store directory (file names and SHA-256 of every file) is identical to the
snapshot taken before it (`_tree` comparison). Text and media materials are not checked as PDFs (counted: no
open, 404 for text-only). Because no schema holds a verdict, a legacy record **stays a "PDF" record**; only
the operations are refused.

### 7. Read-only inventory

- **Real store: none produced.** `data/user` exists but the default reading location beneath it
  (`workspace/reading`, and its catalog file) was not present (two existence checks, no listing); no other
  user store was enumerated or opened. A production
  data inventory therefore **remains outstanding**; nothing here says how many real materials are affected.
- **Mechanism verified on a fixture store** (`list_materials()` and `raw_path()` only, one open per
  original, class counts printed, no names or contents): for 7 fixture materials the result was
  2 PDF-mode originals that are PDFs (one named `scan.bin`), 3 PDF-mode originals in another format (HTML,
  SVG, PNG), 1 unreadable, 1 text, 1 video; the store tree was identical before and after. Whether to ship
  such a command is an owner decision (section 10).
- **No stored material was deleted, rewritten, relocated or reclassified** by this phase's code or by any run.

### 8. Tests

New file `tests/reading/test_pdf_render_mode_invariant.py`, 68 tests: valid 1- and 3-page PDFs; real PDFs
under five names; HTML, SVG, PNG under three names; random, header-only and header-plus-garbage; empty;
encrypted (message equal to `ingest`'s); junk before the header and a truncated PDF (accepted); one open from
memory; no page loaded; a refused replacement leaves an existing material untouched; carried originals;
text and media modes open nothing; no downgrade; existing error messages kept; `ingest` of HTML named
`.pdf`; four multi-format routes; first-upload adds no check; duplicate upload opens once; legacy duplicate
refused; real PDF under a text name; export with and without marks (valid and legacy, `auto`, Markdown);
single-open export; page render; refresh; `/raw` and `/render` (refused, served, ranges, other name, one
open per request and no cache, text and media untouched); the text-backend registry is never consulted.

Mutation check (guard disabled in memory, the new file run): verifier type check 26 failures; encrypted
classification 1; `ingest_units` guard 21; carried-original branch 4; duplicate-upload guard 2;
no-annotation export 4; viewer route 7 (7 of 7 caught).

Regression: the Phase 3.8-3.12 files were run unchanged (`tests/utils/test_pdf_*.py`, the direct-reader
contract, the sorted readers, the failure-dispatch and loader tests, MinerU normalization including its crash
regression). The PyMuPDF default, `CONTENT_STREAM` default, `get_text(sort=True)`, the pypdfium2
`unsupported_order` rejection, page-scoped extraction, `_enrich_pages` batching, terminal requested-page
failures and the excluded-page rule are all asserted there.

Commands use `PYTHONDONTWRITEBYTECODE=1 <venv>\Scripts\python.exe -m pytest -p no:cacheprovider -q <files>`,
sequentially, in the foreground; nothing was stopped or timed out.

| Group | Files | Exit | Result |
| --- | --- | --- | --- |
| new | `tests/reading/test_pdf_render_mode_invariant.py` | 0 | 68 passed |
| reading | `tests/reading`, `tests/api/routers/test_reading_progress.py`, `tests/multi_user/test_learning_reading_turns.py` | 1 | 551 passed, 2 failed, 1 skipped, 1 warning |
| PDF boundary and direct readers | `tests/utils/test_pdf_*.py`, `tests/services/test_direct_pdf_readers_input_contract.py`, `tests/services/research/test_read_pdf_*.py` | 0 | 1123 passed, 1 xfailed |
| RAG readers | sorted-readers (2 files), `test_llamaindex_pdf_failure_dispatch.py`, `test_llamaindex_document_loader.py`, `test_mastery_source_pages.py` | 0 | 283 passed |
| MinerU, extractor, research | `test_mineru_normalization.py`, `tests/utils/test_document_extractor.py`, `test_document_images.py`, `tests/services/research` | 0 | 232 passed, 1 warning |
| source visuals | `test_llamaindex_image_description.py`, `test_source_visual_grounding.py`, `test_visual_assets.py` | 1 | 41 passed, 1 failed |
| union (changed paths) | the new file, `test_engine`, `test_router`, `test_reading_page_render`, `test_reading_pdf_media`, `test_ingestion`, all PDF-boundary, reader and research files above | 1 | 1687 passed, 1 xfailed, 1 failed |

(The repo's pytest configuration passes `--disable-warnings`, so a warning is seen only as a count; the one
known earlier is a `fitz` `FutureWarning`.) **Not run:** the learning and mastery groups, and broad RAG or
capability sweeps (not changed by this phase).

### 9. Failures that remain, with evidence (all reproduced; none introduced here)

| Test | Cause | Evidence |
| --- | --- | --- |
| `test_router.py::test_epub_contract_exposes_source_refs_original_and_position` | `ReadingStore._guess_mime` uses the host `mimetypes` registry. Python 3.12.0 has no built-in `.epub` entry; on this Windows host the registry says `application/epub`, while the application's own contract lists `application/epub+zip` (`document_validator`, the EPUB container check). So the viewer's `Content-Type` for an EPUB depends on the machine. | fails identically on a `git archive HEAD` export; the `/raw` header, not PDF code. **Not modified.** |
| `test_llamaindex_storage_layout.py::test_incremental_add_migrates_matching_legacy_index_to_flat_version` | order interaction: after `test_mastery_source_pages.py::test_successful_explicit_preparation_supersedes_same_turn_failure` ran in the same process, the layout test loads `.../kb/version-1` instead of the legacy storage directory. That one test alone is enough to trigger it (bisected). | alone: 10 passed; the combined order fails on the pristine export too; the leak is in an existing test, not in this phase's files. **Not modified.** |
| `test_extension_router.py::test_async_reading_action_can_be_retried_after_timeout[True]` | timing: the handler timeout is 0.01 s and the retry after the first timeout also gets 503 | not seen in earlier phases (they ran fewer reading files); reproduced alone, and it fails on the pristine export too; not PDF code. **Not modified.** |
| `test_source_visual_grounding.py::test_coverage_and_page_http_routes_retain_source_guard_and_hash`, and the 9 failures of `test_embedding_binding.py` + `test_lightrag_roles.py` | `main.yaml` is absent from `data/user/settings`; no substitute was created | unchanged since 3.12 |
| `test_cache.py::test_load_ir_absolutizes_relative_img_paths`, `test_indexing_run.py::test_readiness_is_local_and_cancel_requires_writable_owned_task`, `learning/tests/test_assessment.py::test_old_submission_retry_cannot_overwrite_newer_answer` | not investigated beyond 3.12's note that the first is a POSIX-path assertion | all three also fail on the pristine export |

### 10. Limits and what is still open

- **A duplicate PDF upload now costs one extra open** (no stored verdict can be used without a schema); a
  first upload adds none.
- **The viewer route opens the file on every request**, including each ranged request (about 1 ms for the
  3000-page fixture; the cost for a damaged file that MuPDF has to repair was not measured). No cache was
  added.
- **The viewer check is by the engine's verdict.** PDF bytes the client viewer would show but MuPDF refuses
  are refused too; the reverse (a PDF MuPDF opens but pdf.js cannot) is outside this phase.
- `ingest` still routes by suffix (section 5), and `_extract_pdf` keeps its own, separate type check from
  Phase 3.12 (it already holds the opened document, so it does not call the verifier).
- **Unresolved, owner:** (a) a read-only inventory command for real stores, and a policy for what to do with
  mismatched records once found (this phase only refuses; no quarantine exists); (b) whether `ingest`
  should refuse PDF bytes under a non-PDF suffix; (c) whether the EPUB `Content-Type` should be pinned
  instead of read from the host registry.
- **Direct PyMuPDF paths outside this phase, unchanged:** `extract_pdf_images`, the Research renderer, the
  parser engines (multi-format), MinerU's upload; Phase 3.12 section 2 lists them. Its rows 11 and 12 are
  resolved here (row 11: `ingest_units` now validates `"pdf"`; row 12: the no-annotation export now checks).
- **Commercial licensing and version pinning of PyMuPDF / MuPDF and pypdfium2 remain unresolved**; nothing
  in this phase decides them.

PyMuPDF remains the default text backend; dependency declarations, Docker and compose files are unchanged;
no automatic fallback was added; nothing was staged, committed or pushed.

## Phase 3.14 - Read-only stored-material inventory and mismatch classification

Status: implemented and tested against fixtures; **no real store was inventoried** (section 8). New files:
`deeptutor/reading/inventory.py` (the scanner), `scripts/reading_inventory.py` (the command) and
`tests/reading/test_store_inventory.py`. **Nothing existing was changed in this phase**: no edit to
`ReadingStore`, the catalog, `extract.py`, `export.py`, the router or `pdf_text.py`; no schema, no
validation-state field, no cache, no migration, no remediation of any kind; `get_pdf_text_backend()` is
still `PyMuPDFTextBackend`; no dependency, Docker or compose change; no fallback between engines.
Labels: **Verified** (a passing test or a run), **Observed**, **Unresolved**. Every input is synthetic.

Repository `D:\Project\DeepTutor-Product`, HEAD `a31d82624c27d75f4e771d4fcb78dce16470b383`, tag `v1.6.15`,
branch `main`; the worktree at the start was exactly the end of Phase 3.13. Environment: the isolated venv
from Phase 3.11 (Python 3.12.0, PyMuPDF 2.0 / MuPDF 1.28.5, pypdfium2 5.14.0 imported from the venv, pytest
9.1.1). The inventory itself uses PyMuPDF only, the engine the reading layer uses.

### 1. The command

```
<venv>\Scripts\python.exe scripts/reading_inventory.py --store-root DIR [--format text|json|jsonl] [--output FILE]
```

`--store-root` is **required** (argparse exits 2 without it) and has no default; nothing is searched for.
`DIR` is the folder holding the material directories and `_catalog.sqlite3`. `--format text` (default) prints a
summary and the records needing attention; `json` is one document (`schema`, `summary`, `verification`,
`entries`, `skipped`, `errors`); `jsonl` is one object per entry and skipped item, then a summary object.
`--output FILE` writes the report to a **new** file instead of standard output. Exit status: 0 completed;
1 completed but part of the store could not be read (listed under errors); 2 invalid invocation (no root,
missing or non-directory root, a root inside `.git` or `develop`, a refused destination). Mismatches do not
change the exit status; they are findings. The command states in its own output that the report is its only
side effect.

### 2. Storage model and read-only access (Verified by reading the code, and by tests)

| Aspect | What the application does | What the inventory does |
| --- | --- | --- |
| Material record | one directory per content id (`^[0-9a-f]{8,64}$`) with `manifest.json`, `units/`, `raw/`, ...; plus a SQLite catalog `_catalog.sqlite3` whose `reading_materials` rows (`material_id`, `content_id`, `filename`, `mime`, `render_mode`, `source_kind`, ...) **override** the manifest's filename, mime and render mode (`ReadingStore._load_manifest`) | one record per catalog row, and one per directory with no row; the catalog's values win, as in the application; a manifest/catalog mode disagreement is an overlapping finding |
| Original bytes | the first regular file under `raw/` (`_find_raw`); none for text-only materials | the same file; only `manifest.json` and `raw/` of a material directory are ever opened |
| Duplicate uploads | content-addressed: several catalog rows may point at one directory | each record is classified; the shared original is hashed and opened **once** per run (a per-run local table, not a cache) and flagged `content_shared_by_several_records` |
| Missing or unreadable | non-text mode with no original gives no `raw/` file; remote sources (web, YouTube, Bilibili) never have one | `missing_file`, or skipped as `remote_source_no_original` / `no_original_stored` |
| Multi-format | `render_mode` is one of `text`, `pdf`, `epub`, `video`, `audio`; `.docx`, `.pptx`, `.html`, `.md` uploads are **text** materials whose original is not stored | only `epub`, `video`, `audio` (and a text record that does retain an original) can reach `multi_format_consistent` |

Why not the application services: `ReadingCatalogStore.__init__` creates the directory, creates tables and
runs migrations, and `ReadingStore` reads the catalog through a read-write connection, so neither is safe to
point at a store you do not want touched. The inventory therefore has its own reader (**Verified**):

- the catalog is opened with `file:...?mode=ro` plus `PRAGMA query_only`; it is never created (a store with
  no catalog is not given one) and a damaged catalog is reported as an inventory error while the manifests
  are still used; only `material_id`, `content_id`, `filename`, `mime`, `render_mode`, `source_kind` are
  selected (no title, URL or error text);
- only the immediate children of the root are listed; `.git`, `develop` and every other directory are
  listed as skipped and **never entered**; staging/backup directories, stray files and every symlink or
  junction are skipped (`symlink_not_followed`); a root that is, or lies inside, `.git` or `develop` is
  refused; a `raw/` that resolves outside the store is not entered; a `raw/` holding only links gives
  `unreadable_or_malformed` / `link_not_followed`;
- each original is hashed in 1 MiB chunks (a 48 MiB file peaked under 8 MiB of Python allocation) and
  opened once with `pymupdf.open(path)` in a `with` block, so the document is closed on success and on a
  fault; no page is loaded and no text is extracted;
- engine error messages are **not** kept (they contain absolute paths); only the exception type is.

### 3. Taxonomy and the evidence each class needs

Exactly one primary class per classified record. The first ten are the proposed labels; the eleventh was
added because "positively another non-PDF format than recorded" fits none of them and must not read as
consistent.

| Class | Needs | Count in the fixture |
| --- | --- | --- |
| `consistent_pdf` | recorded mode `pdf`, the engine verdict is PDF, extension `.pdf` | 3 |
| `expected_pdf_but_non_pdf` | recorded mode `pdf` and a **positive** identification of something else: the engine opened it as a non-PDF document (HTML, SVG, image), or a zip/media structure identified it | 4 |
| `pdf_content_metadata_mismatch` | engine verdict PDF, recorded mode not `pdf` | 2 |
| `pdf_content_extension_mismatch` | engine verdict PDF, mode `pdf`, extension not `.pdf` (`.bin`, none, `.html`) | 1 |
| `metadata_extension_mismatch` | content not established, a non-PDF recorded mode and an extension of another family | 1 |
| `encrypted_pdf` | engine verdict PDF and a blank password refused (the extractor's own rule) | 1 |
| `unreadable_or_malformed` | an empty file, an access or I/O error, a link not followed, an engine fault, or a **PDF-mode** record the engine cannot open and nothing identifies | 4 |
| `missing_file` | a non-text, non-remote record with no original (no `raw/` file, or no directory) | 2 |
| `unknown` | content unidentified for a non-PDF record, a record with no manifest or catalog row, or a generic zip | 2 |
| `multi_format_consistent` | an `epub` record that is an EPUB, a `video`/`audio` record with an audio/video container signature, or a text record that kept an original which is not a PDF | 3 |
| `non_pdf_format_mismatch` (added) | identified non-PDF content of a different family than recorded (an `epub` record over HTML) | 1 |

Rules that keep the labels honest (all **Verified**): a failed PDF parse never becomes a non-PDF verdict
(random bytes, header-only, plain text and an empty file under PDF metadata are `unreadable_or_malformed`
and have no content family); an engine fault part-way through reading the verdict is "could not classify"
(a first version recorded the document as opened before reading `is_pdf`, so a fault classified it as
non-PDF; the closing test caught that and it is fixed); a non-PDF record whose bytes match nothing is
`unknown`, never invalid; an encrypted PDF stays `encrypted_pdf` whatever the metadata says; the PDF verdict
agrees with the Phase 3.13 verifier on every fixture payload (a parity test).

### 4. Evidence, output and what is not reported

Each entry has: `material_id`, `content_id`, a relative locator `<content_id>/raw/<name>`, the recorded
render mode, recorded mime and observed extension, `size_bytes`, `sha256`, `classification`, `evidence`
(method `pymupdf_document_open` / `container_structure` / `magic_signature` / `none`, content family, the
engine's is-PDF verdict and format string, the engine error type, a signature name) and
`overlapping_findings`. Overlapping findings (extension or mime disagreeing with the recorded format, shared
content, identical bytes in several directories, a catalog/manifest mode difference, a `%PDF-` header the
engine could not open, a `raw/` with several files or links, no record) are counted in their own table
and are **not** part of the primary counts, so nothing is counted twice. The report never contains file
bytes, extracted text, titles, source URLs, error text, the absolute store path (only its last folder name)
or absolute paths (the tests assert that the secret page text, the store path and engine messages do not appear; titles, URLs and error text are never selected). Skipped items carry a reason: `unrelated_directory_not_entered`,
`unrelated_file`, `transient_staging_directory`, `symlink_not_followed`, `no_original_stored`,
`remote_source_no_original`.

Fixture run (the synthetic store of the tests, 24 classified, 6 skipped, 21 original files read, 0 inventory
errors) printed the summary in the table of section 3; the overlapping findings were
`content_shared_by_several_records` 2, `extension_disagrees_with_recorded_format` 3,
`identical_bytes_in_several_directories` 5, `mime_disagrees_with_recorded_format` 1,
`no_manifest_or_catalog_record` 1, `pdf_header_present_but_engine_could_not_open` 1.

### 5. Limits of the detection

- The PDF verdict is MuPDF's, as in Phases 3.11-3.13: a repairable file with leading bytes is a PDF, and a
  file MuPDF repairs may still be a poor PDF. The inventory does not read pages.
- A signature (MP4 `ftyp`, Matroska, Ogg, FLAC, RIFF, MP3) names a container family, not a decodable
  stream, and **audio and video are not told apart**; an EPUB is recognised by its `mimetype` entry or
  `META-INF/container.xml`.
- A format MuPDF cannot open and that matches no signature (plain text, a damaged document, many media
  variants) stays unidentified: `unreadable_or_malformed` for a PDF record, `unknown` otherwise.
- MuPDF opens some formats only by file name (an EPUB under a `.pdf` name fails to open); the zip structure
  check covers that case, and the evidence names the method used.
- A zip with a very large directory is read by the standard library's central-directory parse; not measured.
- Synthetic fixtures do not establish how real stored files behave.

### 6. Non-destructive policy (documentation only; nothing here enforces or applies it)

| Finding | Policy |
| --- | --- |
| `expected_pdf_but_non_pdf` | flag; do not use for a PDF-specific export, render or processing unless the caller revalidates it (Phase 3.13 already does at each such use); keep bytes and metadata; no delete or reclassification |
| `pdf_content_metadata_mismatch`, `pdf_content_extension_mismatch` | flag; do not change metadata, rename, or route it as a PDF; routing is unchanged; **record for an owner-approved routing decision** |
| `encrypted_pdf`, `unreadable_or_malformed`, `unknown`, `metadata_extension_mismatch` | keep the distinction between encryption, corruption, access failure and insufficient evidence; never call them non-PDF unless the content check proved it; no repair |
| `missing_file` | report only; whether to repair the record is a separate decision |
| `multi_format_consistent`, and text-only or remote records | keep; no PDF-only rule applies |
| any | no purge, rename, repair, metadata update, quarantine or bulk reclassification in this phase |

### 7. Tests (65 in `tests/reading/test_store_inventory.py`)

Classification of all 23 fixture records (a parametrized test each: valid PDF; valid PDF as `.bin`; PDF
recorded as text and as epub; HTML, SVG, PNG and an EPUB recorded as PDF; HTML recorded as HTML; EPUB and
MP4 consistent; HTML recorded as EPUB; encrypted; random bytes, header-only, plain text and empty bytes as
PDF; metadata/extension disagreement; unknown; missing original; catalog row without a directory;
manifest-only and orphan records) and the exact summary counts; overlapping findings kept apart; unreadable
and unknown never non-PDF; positive-identification evidence; PDF with misleading metadata; catalog
overriding manifest; encrypted; parity with the Phase 3.13 verifier; one open per shared original. Scope:
skipped reasons; `.git` and `develop` neither listed nor opened (the listing calls are recorded); a root
inside either refused; symlinks, links in `raw/` and Windows junctions not followed; no default root, a
missing root fails before any listing and is not created, a file is not a root; the directory pattern equals
the store's. Non-mutation: file names, layout, sizes, SHA-256 and mtimes of the whole fixture store, the
catalog's schema, rows and `user_version`, and the parent folder are identical before and after (for text,
JSON and JSON Lines output); the catalog connection is `mode=ro`; a store with no catalog is not given
one; a damaged catalog is reported and untouched; an empty store gives an empty report. Safe reading: every
document closed after success and after a fault (and the file can be deleted afterwards); an access failure
is `access_denied`, not non-PDF; a 48 MiB original hashed in chunks with bounded memory; no page loaded; no
text, absolute path or engine message in any output. Output: the command needs `--store-root`; standard
output works and creates no file; JSON and JSON Lines parse; a missing root exits 2 without being created;
`--output` writes a new file outside the store and cannot write into it (direct, nested, `..`, or through a
link); an existing or unplaceable destination is refused; the script runs as a subprocess and creates no
default directories.

**Mutation checks** (a guard disabled in memory, the new file run; 9 of 9 caught): catalog opened `rw` (1
failure), root refusal (2), links (2), scope (1), output guard (2), PDF unreadable relabelled non-PDF (7),
whole-file read (1), encrypted class (3), raw-directory containment (1).

| Group | Files | Exit | Result |
| --- | --- | --- | --- |
| new, and Phase 3.13 invariant | `test_store_inventory.py`, `test_pdf_render_mode_invariant.py` | 0 | 133 passed |
| reading | `tests/reading`, `tests/api/routers/test_reading_progress.py`, `tests/multi_user/test_learning_reading_turns.py` | 1 | 616 passed, 2 failed, 1 skipped, 1 warning |
| shared PDF, direct readers, MinerU | `tests/utils/test_pdf_*.py`, `test_direct_pdf_readers_input_contract.py`, `test_read_pdf_*.py`, `test_mineru_normalization.py` | 0 | 1143 passed, 1 xfailed |
| RAG readers, extractor | the two sorted-readers files, `test_llamaindex_pdf_failure_dispatch.py`, `test_document_extractor.py` | 0 | 267 passed |
| union (changed paths) | new file, invariant, `test_engine`, `test_router`, `test_reading_page_render`, `test_reading_pdf_media`, `test_ingestion`, the PDF, research, MinerU and RAG-reader files above | 1 | 1752 passed, 1 xfailed, 1 failed |

Command: `PYTHONDONTWRITEBYTECODE=1 <venv>\Scripts\python.exe -m pytest -p no:cacheprovider -q <files>`,
sequential, foreground, nothing stopped or timed out. The repo's pytest configuration hides warning detail
(counts only). **Failures** (the two in the reading group; the union shows the first only because it omits the
extension-router file): `test_router.py::test_epub_contract_exposes_source_refs_original_and_position`
(`application/epub` from this host's MIME registry instead of `application/epub+zip`) and
`test_extension_router.py::test_async_reading_action_can_be_retried_after_timeout[True]` (a 0.01 s timeout
race). Both were run again on a `git archive HEAD` export in this phase and fail there too. **Not re-run
this phase:** the storage-layout order interaction, the `main.yaml`-dependent embedding, LightRAG and
source-visual tests, `test_cache.py`, `test_assessment.py` and the learning/mastery groups; they are
unrelated to files this phase touches, and their Phase 3.13 verification stands but was not repeated. Not
run: `ruff`/`black` (not installed in the environment) and the repository hygiene scripts.

### 8. Real-store availability

**Not available; no real inventory was run.** The one documented location (the refresh script's documentation
names `data/user/workspace/reading`, and the store resolves the workspace's `reading` feature folder; the
catalog is `_catalog.sqlite3` inside it) does not exist on this machine (two existence checks, repeated from Phase 3.13); no root
was supplied by the owner; no other folder was searched, listed or opened, and no per-user workspace was
looked for. To run it, the store owner invokes the command of section 1 with the real folder, for example
`scripts\reading_inventory.py --store-root <path-to-reading-folder> --format json --output <file-outside-it>`,
ideally from a copy of the store or with the application stopped (a running application may write while the
read-only scan reads; the scan itself never writes). The production data status stays **unresolved**.

### 9. Open decisions and unchanged items

Unresolved, owner: (a) the routing policy for a PDF recorded or named as another format (nothing is
rerouted); (b) what, if anything, should happen to mismatched records once a real inventory exists (this
phase offers no remediation); (c) a real inventory of production data. Unchanged: PyMuPDF default,
dependency declarations, Docker and compose files, suffix routing in `ingest`, all Phase 3.8-3.13
contracts. **Commercial licensing and version pinning of PyMuPDF/MuPDF and pypdfium2 remain unresolved.**
Nothing was staged, committed or pushed.
