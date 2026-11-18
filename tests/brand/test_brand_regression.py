"""Brand regression test for the Lernfaro customer-facing identity (Phase 4.54).

The invariant is narrow and intentional:

    **Lernfaro is the only primary customer-facing product name.**

Customer-facing surfaces must not present ``SmartTutor`` (the pre-migration
brand) or ``DeepTutor`` (the upstream project) as the current product name.

Explicitly allowed, and therefore never flagged:

* Legacy SmartTutor signed license product identifiers
  (``deeptutor/license/models.py`` ``PRODUCT`` — a frozen signed claim).
* Historical phase reports (``docs-for-user/PHASE_4_*.md``) and the pre-4.54
  brand reports/checklists, which must not be rewritten.
* Brand-transition documentation that names the old brand on purpose.
* Required upstream DeepTutor attribution (``LICENSE``, notices, About page).
* Technical compatibility identifiers: the ``deeptutor`` package, API routes,
  ``DEEPTUTOR_*`` env vars, cookies, storage paths, browser settings keys.
* Developer documentation explaining the fork origin.

The test is fast and deterministic: it reads files from disk only. It does not
run the app, the network or a browser.
"""

from __future__ import annotations

from pathlib import Path
import re

import pytest

#: Repository root (this file lives in tests/brand/ at the root).
REPO_ROOT = Path(__file__).resolve().parents[2]

#: Files that render product identity to a customer.
CUSTOMER_FACING_GLOBS = [
    "web/app/**/*.tsx",
    "web/app/**/*.ts",
    "web/components/**/*.tsx",
    "web/components/**/*.ts",
    "web/features/**/*.tsx",
    "web/features/**/*.ts",
    "web/lib/**/*.ts",
    "web/locales/**/*.json",
]

#: Paths that are always allowlisted.
ALLOWLIST_PATHS = [
    # Historical reports must remain as written.
    "docs-for-user/PHASE_4_*.md",
    # Pre-4.54 brand documents kept as compatibility references.
    "docs-for-user/SMARTTUTOR_*.md",
    "docs-for-user/TRADEMARK_RESEARCH.md",
    "docs-for-user/OPENMAIC_VISUAL_TUTOR_FEASIBILITY.md",
    # Upstream attribution and developer documentation.
    "docs-for-user/UPSTREAM_*.md",
    "docs-for-user/PRODUCT_ROADMAP_RECONCILIATION.md",
    "docs-for-user/POST_V1_7_1_STABILIZATION.md",
    "docs-for-user/COMMERCIAL_*.md",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    # Internal compatibility identifiers (never renamed).
    "deeptutor/**/*.py",
    "deeptutor_cli/**/*.py",
    # License fixtures/tests legitimately name the frozen signed claim.
    "tests/license/**/*.py",
    # Developer-only CI and agent configuration.
    ".github/**",
    ".claude/**",
    # Sample/template and utility pages (not production customer-facing UI).
    "web/app/(utility)/avatar-preview/page.tsx",
    "web/app/(workspace)/co-writer/sampleTemplate.ts",
]

#: Lines that may mention the old brand for a legitimate technical reason.
ALLOWLIST_LINE_PATTERNS = [
    "SMARTTUTOR_LICENSE_PRIVATE_KEY",  # frozen owner-tooling env var
    "SMARTTUTOR_LICENSE_PRIVATE_KEY_FILE",  # frozen owner-tooling env var
    "PHASE 4.54",  # migration note
    "pre-4.54",  # migration note
    "legacy",  # compatibility explanation
    "Legacy",  # compatibility explanation
    # Upstream provenance / legal disclaimers.
    "HKUDS/DeepTutor",
    "DeepTutor (HKUDS)",
    "github.com/HKUDS/DeepTutor",
    "HKUDS or The University of Hong Kong",
    "Apache License 2.0",
    "Apache-2.0",
    # Technical identifiers.
    "deeptutor",
    "DEEPTUTOR_",
    "dt_token",
    "model_catalog",
    "api/settings",
    "dt_",
    "data/system",
    "data/user",
    "data/users",
    "data/knowledge_bases",
    "data/memory",
    "data/partners",
]

#: Spellings that are never acceptable, anywhere in customer-facing files.
FORBIDDEN_SPELLINGS = [
    "LernFaro",
    "Lern Faro",
    "Lern-faro",
    "Lernfaros",
    "SmartBookTutor",
]

#: The pre-migration brand. Rejected as a *current* product name.
LEGACY_BRAND = "SmartTutor"


def _rel(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix()


def _is_allowlisted_path(path: Path) -> bool:
    return any(path.match(pattern) for pattern in ALLOWLIST_PATHS)


def _is_allowlisted_line(line: str) -> bool:
    return any(pattern in line for pattern in ALLOWLIST_LINE_PATTERNS)


def _customer_facing_files() -> list[Path]:
    files: list[Path] = []
    for glob_pattern in CUSTOMER_FACING_GLOBS:
        files.extend(REPO_ROOT.glob(glob_pattern))
    return sorted(set(files))


def _scan(path: Path, needle: str) -> list[tuple[int, str]]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:  # pragma: no cover - unreadable file
        return []
    hits: list[tuple[int, str]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if needle not in line:
            continue
        if _is_allowlisted_line(line):
            continue
        hits.append((lineno, line.rstrip()))
    return hits


def test_no_customer_facing_legacy_brand():
    """No customer-facing file presents SmartTutor as the current product name."""
    violations: list[tuple[Path, int, str]] = []
    for path in _customer_facing_files():
        if _is_allowlisted_path(path):
            continue
        for lineno, line in _scan(path, LEGACY_BRAND):
            violations.append((path, lineno, line))

    if violations:
        detail = "\n".join(
            f"  {_rel(p)}:{n}: {line[:110]}" for p, n, line in violations[:25]
        )
        raise AssertionError(
            "The pre-migration brand is still shown on a customer-facing surface. "
            "Use Lernfaro, or add an allowlist entry if the line is a frozen "
            "compatibility identifier or required attribution.\n" + detail
        )


def test_no_inconsistent_lernfaro_spellings():
    """The canonical spelling is exactly ``Lernfaro`` everywhere in the UI."""
    violations: list[tuple[Path, int, str]] = []
    for path in _customer_facing_files():
        for spelling in FORBIDDEN_SPELLINGS:
            for lineno, line in _scan(path, spelling):
                violations.append((path, lineno, line))
    if violations:
        detail = "\n".join(
            f"  {_rel(p)}:{n}: {line[:110]}" for p, n, line in violations[:25]
        )
        raise AssertionError(
            "Inconsistent Lernfaro spelling. The only canonical spelling is "
            "'Lernfaro'.\n" + detail
        )


def test_product_identity_declares_lernfaro():
    """The centralized product identity is Lernfaro."""
    identity = REPO_ROOT / "web" / "lib" / "productIdentity.ts"
    text = identity.read_text(encoding="utf-8")
    assert 'displayName: "Lernfaro"' in text
    assert 'applicationTitle: "Lernfaro"' in text
    assert 'titleSuffix: "Lernfaro"' in text
    assert 'subtitle: "AI-Powered Personalized Learning Platform"' in text
    assert 'logoSrc: "/brand/lernfaro-logo.svg"' in text
    # The provisional tagline must not become a hardcoded identifier.
    assert "Lernen. Verstehen. Weiterkommen." not in text


def test_upstream_attribution_preserved_in_identity():
    """Upstream DeepTutor attribution remains in the product identity."""
    text = (REPO_ROOT / "web" / "lib" / "productIdentity.ts").read_text(
        encoding="utf-8"
    )
    assert "Based on DeepTutor (HKUDS)" in text
    assert "github.com/HKUDS/DeepTutor" in text
    assert "Apache-2.0" in text


def test_browser_title_and_metadata_use_identity():
    """The app shell title, icons and social metadata come from the identity."""
    layout = (REPO_ROOT / "web" / "app" / "layout.tsx").read_text(encoding="utf-8")
    assert "PRODUCT_IDENTITY.applicationTitle" in layout
    assert "PRODUCT_IDENTITY.description" in layout
    assert "PRODUCT_IDENTITY.faviconSrc" in layout
    assert "openGraph" in layout


def test_pwa_manifest_uses_identity():
    """The web app manifest names Lernfaro and is not hardcoded per tenant."""
    manifest = (REPO_ROOT / "web" / "app" / "manifest.ts").read_text(
        encoding="utf-8"
    )
    assert "PRODUCT_IDENTITY.applicationTitle" in manifest
    assert "PRODUCT_IDENTITY.displayName" in manifest
    assert "PRODUCT_IDENTITY.faviconSrc" in manifest


@pytest.mark.parametrize(
    "relative_path",
    [
        "web/app/(auth)/login/page.tsx",
        "web/app/(auth)/register/page.tsx",
        "web/components/sidebar/SidebarShell.tsx",
        "web/features/ui-layout/classic/ClassicSidebarShell.tsx",
        "web/components/layout/AppShell.tsx",
        "web/features/settings/sections/SetupWizardSection.tsx",
        "web/features/settings/sections/LicenseSettingsSection.tsx",
        "web/features/settings/sections/AboutSettingsSection.tsx",
        "web/app/(admin)/admin/users/page.tsx",
    ],
)
def test_required_surface_uses_lernfaro(relative_path: str):
    """Every required customer surface resolves its brand identity."""
    text = (REPO_ROOT / relative_path).read_text(encoding="utf-8")
    assert "Lernfaro" in text or "PRODUCT_IDENTITY" in text, (
        f"{relative_path} does not reference the Lernfaro product identity"
    )


def test_brand_assets_are_our_own_and_referenced():
    """The UI references the Lernfaro assets, not the pre-migration filename."""
    logo = REPO_ROOT / "web" / "public" / "brand" / "lernfaro-logo.svg"
    wordmark = REPO_ROOT / "web" / "public" / "brand" / "lernfaro-wordmark.svg"
    favicon = REPO_ROOT / "web" / "public" / "brand" / "favicon.svg"
    for asset in (logo, wordmark, favicon):
        assert asset.exists(), f"missing brand asset: {_rel(asset)}"
        text = asset.read_text(encoding="utf-8")
        assert "Lernfaro" in text
        # Our own symbol: no upstream logo markup is copied in.
        assert "deeptutor" not in text.lower()

    for relative_path in (
        "web/components/sidebar/SidebarShell.tsx",
        "web/features/ui-layout/classic/ClassicSidebarShell.tsx",
        "web/components/layout/AppShell.tsx",
        "web/components/sidebar/WorkspaceMenu.tsx",
        "web/components/chat/home/SessionLoadingView.tsx",
    ):
        text = (REPO_ROOT / relative_path).read_text(encoding="utf-8")
        assert "lernfaro-logo.svg" in text, relative_path
        assert "smarttutor-logo.svg" not in text, relative_path


def test_about_page_has_legal_notices():
    """The About page keeps the required attribution and legal notices."""
    about = (
        REPO_ROOT
        / "web"
        / "features"
        / "settings"
        / "sections"
        / "AboutSettingsSection.tsx"
    ).read_text(encoding="utf-8")
    assert "Legal & Notices" in about
    assert "Apache" in about
    assert "HKUDS" in about
    assert "independently branded educational software product" in about
    assert "not affiliated with or endorsed by HKUDS" in about


@pytest.mark.parametrize("locale", ["en", "de", "de-AT", "fa-IR", "zh"])
def test_locale_uses_lernfaro(locale: str):
    """Each maintained locale uses Lernfaro and not the pre-migration brand."""
    path = REPO_ROOT / "web" / "locales" / locale / "app.json"
    text = path.read_text(encoding="utf-8")
    assert "Lernfaro" in text, f"{locale}/app.json does not reference Lernfaro"
    for line in text.splitlines():
        if LEGACY_BRAND in line:
            raise AssertionError(
                f"{locale}/app.json still uses the pre-migration brand: {line[:100]}"
            )
        if "DeepTutor" in line and "HKUDS/DeepTutor" not in line and "DeepTutor (HKUDS)" not in line:
            raise AssertionError(
                f"{locale}/app.json uses DeepTutor as product name: {line[:100]}"
            )


def test_license_machine_identity_is_frozen_and_separate():
    """The signed product claim stays stable while display branding changes.

    This is the compatibility invariant behind "old licenses keep working": the
    signed ``product`` claim is independent of the customer-facing brand.
    """
    models = (REPO_ROOT / "deeptutor" / "license" / "models.py").read_text(
        encoding="utf-8"
    )
    assert 'PRODUCT = "SmartTutor"' in models
    assert 'PRODUCT_DISPLAY_NAME = "Lernfaro"' in models
    assert "PRODUCT_ALIASES" in models
    assert "if self.product not in PRODUCT_ALIASES:" in models


def test_customer_documentation_is_lernfaro_branded():
    """The active customer/owner documents are Lernfaro-branded and exist."""
    docs = REPO_ROOT / "docs-for-user"
    required = [
        "LERNFARO_PRODUCT_OVERVIEW.md",
        "LERNFARO_INSTALLATION_GUIDE.md",
        "LERNFARO_SELF_HOSTED_DEPLOYMENT_GUIDE.md",
        "LERNFARO_DEDICATED_DEPLOYMENT_GUIDE.md",
        "LERNFARO_FIRST_RUN_SETUP_GUIDE.md",
        "LERNFARO_LICENSE_ACTIVATION_GUIDE.md",
        "LERNFARO_ADMINISTRATOR_GUIDE.md",
        "LERNFARO_PROVIDER_MODEL_CONFIGURATION_GUIDE.md",
        "LERNFARO_BACKUP_RESTORE_GUIDE.md",
        "LERNFARO_OWNER_ACCEPTANCE_PACK.md",
        "LERNFARO_RELEASE_READINESS_CHECKLIST.md",
    ]
    # The pre-migration brand may only appear in the documented transition note
    # and in references to legacy signed licenses.
    allowed_mentions = (
        "previously branded SmartTutor",
        "Previously branded SmartTutor",
        "SmartTutor license",
        "SmartTutor licenses",
        "pre-migration brand",
        "SmartTutor -> Lernfaro",
        "frozen for compatibility",
        "frozen at `SmartTutor`",
        "SmartTutor-managed dedicated",  # historical deployment label
        "product claim `SmartTutor`",  # frozen signed claim
        "hassanbht/SmartTutor",  # remote repository name (technical identifier)
        "SmartTutor.git",  # remote repository name (technical identifier)
    )
    for name in required:
        path = docs / name
        assert path.exists(), f"missing document: docs-for-user/{name}"
        text = path.read_text(encoding="utf-8")
        assert "Lernfaro" in text
        for line in text.splitlines():
            if LEGACY_BRAND not in line:
                continue
            # The blockquoted brand-transition note is exactly where the old
            # brand belongs in current customer documentation.
            if line.lstrip().startswith(">"):
                continue
            assert any(allowed in line for allowed in allowed_mentions), (
                f"docs-for-user/{name} presents the pre-migration brand outside "
                f"the transition note: {line.strip()[:110]}"
            )



def test_phase_report_exists_and_names_lernfaro():
    """The engineering report exists and uses the current brand.

    It is deliberately not scanned like customer documentation: an evidence
    report must be able to quote the pre-migration brand, the frozen license
    claim and the remote repository name.
    """
    report = (
        REPO_ROOT
        / "docs-for-user"
        / "PHASE_4_54_LERNFARO_BRAND_MIGRATION_REPORT.md"
    )
    assert report.exists()
    text = report.read_text(encoding="utf-8")
    assert "Lernfaro" in text
    assert "not staged" in text or "0 staged" in text


def test_historical_reports_are_preserved():
    """Historical phase reports keep their original names and brand."""
    docs = REPO_ROOT / "docs-for-user"
    preserved = [
        "PHASE_4_51_SMARTTUTOR_BRAND_AND_ACCEPTANCE_REPORT.md",
        "PHASE_4_52_RELEASE_HARDENING_ACCEPTANCE_REPORT.md",
        "PHASE_4_53_FINAL_RELEASE_CANDIDATE_REPORT.md",
        "SMARTTUTOR_OWNER_ACCEPTANCE_PACK.md",
        "SMARTTUTOR_RELEASE_READINESS_CHECKLIST.md",
        "SMARTTUTOR_BRAND_MIGRATION_INVENTORY.md",
    ]
    for name in preserved:
        path = docs / name
        assert path.exists(), f"historical document was deleted: {name}"
        assert "SmartTutor" in path.read_text(encoding="utf-8"), (
            f"{name} was rewritten; historical reports must stay as written"
        )


def test_no_reintroduced_smarttutor_asset_paths():
    """Customer-facing code does not reference the pre-migration asset path."""
    for path in _customer_facing_files():
        if path.suffix == ".json":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        assert not re.search(r"/brand/smarttutor-logo\.svg", text), _rel(path)
