"""Ed25519 license signing and verification.

A license artifact is a JSON Web Signature-like container:

    {
      "claims": {...},            # LicenseClaims as a JSON object
      "signature": "base64url(...", # Ed25519 signature over the canonical claims
      "kid": "key-1",             # key identifier -> trusted public key
      "alg": "EdDSA"
    }

Verification:
1. Reject unknown ``kid``, unsupported ``alg`` (never ``none``), missing fields.
2. Look up the trusted public key for ``kid``.
3. Verify the Ed25519 signature over the canonical claims JSON.
4. Fail closed on any exception: no unsigned, no permissive fallback.

Private signing keys never enter a customer installation. The runtime verifier
reads only public keys from ``data/system/license/public_keys.json``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from deeptutor.license.models import LicenseClaims, LicenseValidationError
from deeptutor.license.paths import license_dir, public_keys_path, ensure_dirs

ALGORITHM = "EdDSA"
SIGNATURE_ENCODING = "base64url"

#: In-memory trust store: kid -> Ed25519PublicKey. Populated from disk on first
#: verification and refreshed when keys are added/rotated through the API.
_TRUSTED_KEYS: dict[str, Ed25519PublicKey] = {}
_KEYS_LOCK = threading.RLock()
_KEYS_LOADED = False


class LicenseCryptoError(LicenseValidationError):
    """A license could not be cryptographically verified."""


class UnknownKeyId(LicenseCryptoError):
    """The license references a key id we do not trust."""


class UnsupportedAlgorithm(LicenseCryptoError):
    """The license used an algorithm we will not verify (e.g. alg=none)."""


def _b64url_decode(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _canonical_claims(claims: dict[str, Any]) -> bytes:
    """Deterministic serialization of the claims for signing/verification."""
    return json.dumps(claims, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _load_trusted_keys() -> dict[str, Ed25519PublicKey]:
    """Load trusted public keys from ``public_keys.json``.

    Format::

        {
          "keys": [
            {"kid": "key-1", "pem": "-----BEGIN PUBLIC KEY-----..."},
            ...
          ]
        }
    """
    keys: dict[str, Ed25519PublicKey] = {}
    path = public_keys_path()
    if not path.exists():
        return keys
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeError):
        return keys
    if not isinstance(document, dict):
        return keys
    raw_keys = document.get("keys")
    if not isinstance(raw_keys, list):
        return keys
    for entry in raw_keys:
        if not isinstance(entry, dict):
            continue
        kid = str(entry.get("kid") or "").strip()
        pem = entry.get("pem") or ""
        if not kid or not pem:
            continue
        try:
            public_key = serialization.load_pem_public_key(str(pem).encode("utf-8"))
        except Exception:
            # A corrupt key entry is ignored rather than failing the whole store.
            continue
        if isinstance(public_key, Ed25519PublicKey):
            keys[kid] = public_key
    return keys


def _ensure_keys_loaded() -> None:
    global _KEYS_LOADED
    with _KEYS_LOCK:
        if not _KEYS_LOADED:
            _TRUSTED_KEYS.clear()
            _TRUSTED_KEYS.update(_load_trusted_keys())
            _KEYS_LOADED = True


def refresh_trusted_keys() -> dict[str, Ed25519PublicKey]:
    """Re-read the public key store from disk (call after key rotation)."""
    with _KEYS_LOCK:
        global _KEYS_LOADED
        _KEYS_LOADED = False
        _ensure_keys_loaded()
        return dict(_TRUSTED_KEYS)


def _public_key_for(kid: str | None) -> Ed25519PublicKey:
    _ensure_keys_loaded()
    if not kid:
        raise UnknownKeyId("The license does not identify a signing key (kid).")
    key = _TRUSTED_KEYS.get(kid)
    if key is None:
        raise UnknownKeyId(f"Unknown signing key id: {kid!r}")
    return key


def generate_test_keypair() -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    """Generate an Ed25519 key pair for test / development issuance.

    Test-only: never use for production licenses.
    """
    private_key = Ed25519PrivateKey.generate()
    return private_key, private_key.public_key()


def private_key_to_pem(private_key: Ed25519PrivateKey) -> str:
    """Serialize a private key to PEM (test/issuer tooling only)."""
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return pem.decode("ascii")


def public_key_to_pem(public_key: Ed25519PublicKey) -> str:
    """Serialize a public key to PEM for the trust store."""
    pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return pem.decode("ascii")


def load_private_key_from_pem(pem: str) -> Ed25519PrivateKey:
    """Load an Ed25519 private key from PEM (issuer tooling only)."""
    key = serialization.load_pem_private_key(pem.encode("utf-8"), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise LicenseCryptoError("The private key is not an Ed25519 key.")
    return key


def load_public_key_from_pem(pem: str) -> Ed25519PublicKey:
    """Load an Ed25519 public key from PEM."""
    key = serialization.load_pem_public_key(pem.encode("utf-8"))
    if not isinstance(key, Ed25519PublicKey):
        raise LicenseCryptoError("The public key is not an Ed25519 key.")
    return key


def sign_claims(claims: LicenseClaims, private_key: Ed25519PrivateKey, kid: str) -> dict[str, Any]:
    """Produce a signed license artifact from claims (issuer tooling)."""
    claims_bytes = _canonical_claims(claims.to_record())
    signature = private_key.sign(claims_bytes)
    return {
        "claims": claims.to_record(),
        "signature": _b64url_encode(signature),
        "kid": kid,
        "alg": ALGORITHM,
    }


def verify_artifact(artifact: Any) -> LicenseClaims:
    """Verify a signed license artifact and return its claims.

    Fail closed: any malformed, unsigned, altered, or untrusted artifact raises
    :class:`LicenseCryptoError`.
    """
    if not isinstance(artifact, dict):
        raise LicenseValidationError("A license artifact must be a JSON object")
    alg = str(artifact.get("alg") or "")
    if alg != ALGORITHM:
        raise UnsupportedAlgorithm(f"Unsupported or missing signature algorithm: {alg!r}")
    kid = str(artifact.get("kid") or "") or None
    signature_b64 = artifact.get("signature")
    if not isinstance(signature_b64, str) or not signature_b64:
        raise LicenseValidationError("The license artifact is missing a signature.")
    raw_claims = artifact.get("claims")
    if not isinstance(raw_claims, dict):
        raise LicenseValidationError("The license artifact is missing claims.")
    # Reconstruct claims to validate schema before trusting any field.
    claims = LicenseClaims.from_record(raw_claims)
    if claims.kid and claims.kid != kid:
        raise LicenseValidationError("The license kid does not match its claims.")
    # Verify signature over the canonical claims bytes.
    try:
        signature = _b64url_decode(signature_b64)
    except Exception as exc:
        raise LicenseValidationError("The license signature is not valid base64url.") from exc
    public_key = _public_key_for(kid)
    try:
        public_key.verify(signature, _canonical_claims(raw_claims))
    except InvalidSignature as exc:
        raise LicenseCryptoError("The license signature is invalid.") from exc
    except Exception as exc:  # pragma: no cover - defensive
        raise LicenseCryptoError(f"License verification failed: {exc}") from exc
    return claims


def add_trusted_key(kid: str, public_key_pem: str) -> None:
    """Register a trusted public key (operator action, in memory + disk)."""
    public_key = load_public_key_from_pem(public_key_pem)
    with _KEYS_LOCK:
        _TRUSTED_KEYS[kid] = public_key
    # Persist the trust store.
    ensure_dirs()
    path = public_keys_path()
    existing: dict[str, Any] = {"keys": []}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("keys"), list):
                existing = loaded
        except (json.JSONDecodeError, OSError, UnicodeError):
            existing = {"keys": []}
    keys = existing["keys"]
    keys[:] = [entry for entry in keys if str(entry.get("kid") or "") != kid]
    keys.append({"kid": kid, "pem": public_key_to_pem(public_key)})
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def remove_trusted_key(kid: str) -> bool:
    """Remove a trusted public key. Returns False if the kid was unknown."""
    with _KEYS_LOCK:
        if kid not in _TRUSTED_KEYS:
            return False
        del _TRUSTED_KEYS[kid]
    path = public_keys_path()
    if path.exists():
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeError):
            document = {"keys": []}
        if isinstance(document, dict) and isinstance(document.get("keys"), list):
            document["keys"] = [
                entry
                for entry in document["keys"]
                if not isinstance(entry, dict) or str(entry.get("kid") or "") != kid
            ]
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps(document, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, path)
    return True


__all__ = [
    "ALGORITHM",
    "LicenseCryptoError",
    "UnknownKeyId",
    "UnsupportedAlgorithm",
    "generate_test_keypair",
    "private_key_to_pem",
    "public_key_to_pem",
    "load_private_key_from_pem",
    "load_public_key_from_pem",
    "sign_claims",
    "verify_artifact",
    "add_trusted_key",
    "remove_trusted_key",
    "refresh_trusted_keys",
]
