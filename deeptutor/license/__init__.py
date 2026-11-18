"""Lernfaro software license engine.

Provides installation-scoped software licensing: a signed license artifact
binds a customer organization to an installation, grants bounded feature
entitlements, and seats. Provider credentials and AI billing data are never
part of a license; DeepTutor's native provider/model configuration remains the
single source of truth for AI provider selection.
"""

from deeptutor.license.config import (
    ENFORCEMENT_ENFORCED,
    ENFORCEMENT_PERMISSIVE,
    ENFORCEMENT_MODES,
    LicenseConfig,
    load_license_config,
    save_license_config,
)
from deeptutor.license.crypto import (
    ALGORITHM,
    LicenseCryptoError,
    UnknownKeyId,
    UnsupportedAlgorithm,
    generate_test_keypair,
    load_private_key_from_pem,
    load_public_key_from_pem,
    private_key_to_pem,
    public_key_to_pem,
    sign_claims,
    verify_artifact,
)
from deeptutor.license.installation import (
    generate_installation_id,
    get_installation_id,
    reset_installation_id,
)
from deeptutor.license.models import (
    Deployment,
    FEATURE_ENTITLEMENTS,
    LicenseClaims,
    LicenseError,
    LicenseNotFound,
    LicenseRecord,
    LicenseStatus,
    SCHEMA_VERSION,
    build_claims,
    new_license_id,
    parse_moment,
    utc_now,
)
from deeptutor.license.service import LicenseService, SeatLimitReached, license_service

__all__ = [
    "SCHEMA_VERSION",
    "Deployment",
    "FEATURE_ENTITLEMENTS",
    "LicenseStatus",
    "LicenseError",
    "LicenseNotFound",
    "LicenseRecord",
    "LicenseClaims",
    "LicenseCryptoError",
    "UnknownKeyId",
    "UnsupportedAlgorithm",
    "SeatLimitReached",
    "ALGORITHM",
    "ENFORCEMENT_PERMISSIVE",
    "ENFORCEMENT_ENFORCED",
    "ENFORCEMENT_MODES",
    "LicenseConfig",
    "build_claims",
    "new_license_id",
    "parse_moment",
    "utc_now",
    "generate_installation_id",
    "get_installation_id",
    "reset_installation_id",
    "generate_test_keypair",
    "load_private_key_from_pem",
    "load_public_key_from_pem",
    "private_key_to_pem",
    "public_key_to_pem",
    "sign_claims",
    "verify_artifact",
    "load_license_config",
    "save_license_config",
    "LicenseService",
    "license_service",
]
