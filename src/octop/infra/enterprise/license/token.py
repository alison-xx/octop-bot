"""The license token: a signed, offline-verifiable seat grant for a private deployment.

``OCTOPLIC1.<payload>.<signature>``: both parts are unpadded base64url. The signature is
Ed25519 over the ASCII text ``OCTOPLIC1.<payload>``. The payload is JSON::

    {"v": 1, "kid": "2026a", "license_id": "...", "customer": "...", "seats": 200,
     "kind": "subscription" | "perpetual" | "trial", "issued_at": 1765238400,
     "expires_at": 1796774400 | null}

Only the public halves of the signing keys live here. Licenses are issued with
``scripts/enterprise_license.py`` and a private key that never enters the repository.
"""

from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass
from typing import Any, Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

PREFIX = "OCTOPLIC1"
MAX_TOKEN_LENGTH = 4096

# Key id → public key. A new key gets a new id; old ids stay so issued licenses keep working.
PUBLIC_KEYS: dict[str, bytes] = {
    "2026a": b"""-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAojPERdGTFJnz4Ex2wKJEnOEhn8fgQulAxYkC4y9PBSE=
-----END PUBLIC KEY-----
""",
}

LicenseKind = Literal["subscription", "perpetual", "trial"]
_KINDS: tuple[LicenseKind, ...] = ("subscription", "perpetual", "trial")


class LicenseError(ValueError):
    """The text is not a license this build accepts."""


@dataclass(frozen=True)
class License:
    license_id: str
    customer: str
    seats: int
    kind: LicenseKind
    issued_at: int
    expires_at: int | None
    key_id: str


def _b64decode(part: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
    except (binascii.Error, ValueError) as exc:
        raise LicenseError("license is not valid base64url") from exc


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _parse_payload(data: dict[str, Any], key_id: str) -> License:
    if data.get("v") != 1:
        raise LicenseError("unsupported license version")
    license_id, customer = data.get("license_id"), data.get("customer")
    seats, kind = data.get("seats"), data.get("kind")
    issued_at, expires_at = data.get("issued_at"), data.get("expires_at")
    if not isinstance(license_id, str) or not license_id.strip():
        raise LicenseError("license_id is missing")
    if not isinstance(customer, str) or not customer.strip():
        raise LicenseError("customer is missing")
    if isinstance(seats, bool) or not isinstance(seats, int) or seats < 1:
        raise LicenseError("seats must be a positive integer")
    if kind not in _KINDS:
        raise LicenseError("unknown license kind")
    if isinstance(issued_at, bool) or not isinstance(issued_at, int):
        raise LicenseError("issued_at is missing")
    if expires_at is not None and (
        isinstance(expires_at, bool) or not isinstance(expires_at, int) or expires_at <= issued_at
    ):
        raise LicenseError("expires_at must be after issued_at")
    if kind == "perpetual" and expires_at is not None:
        raise LicenseError("a perpetual license has no expiry")
    if kind != "perpetual" and expires_at is None:
        raise LicenseError("subscription and trial licenses expire")
    return License(
        license_id=license_id.strip(),
        customer=customer.strip(),
        seats=seats,
        kind=kind,
        issued_at=issued_at,
        expires_at=expires_at,
        key_id=key_id,
    )


def verify_license(text: str, public_keys: dict[str, bytes] | None = None) -> License:
    """Return the license when its signature matches a known key, else raise ``LicenseError``.

    Time is not checked here; see ``license.state`` for expiry.
    """
    token = "".join(text.split())
    if not token or len(token) > MAX_TOKEN_LENGTH:
        raise LicenseError("license is empty or too long")
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != PREFIX:
        raise LicenseError("not an Octop Bot license")
    payload_raw = _b64decode(parts[1])
    signature = _b64decode(parts[2])
    try:
        data = json.loads(payload_raw)
    except ValueError as exc:
        raise LicenseError("license payload is not JSON") from exc
    if not isinstance(data, dict):
        raise LicenseError("license payload is not an object")
    key_id = data.get("kid")
    keys = PUBLIC_KEYS if public_keys is None else public_keys
    if not isinstance(key_id, str) or key_id not in keys:
        raise LicenseError("license was signed with an unknown key")
    pem = keys[key_id]
    key = load_pem_public_key(pem)
    if not isinstance(key, Ed25519PublicKey):
        raise LicenseError("license key is not Ed25519")
    try:
        key.verify(signature, f"{PREFIX}.{parts[1]}".encode("ascii"))
    except InvalidSignature as exc:
        raise LicenseError("license signature is invalid") from exc
    return _parse_payload(data, key_id)


def sign_license(payload: dict[str, Any], private_key: Ed25519PrivateKey) -> str:
    """Issue a token (issuance script and tests). ``payload`` must carry ``kid``."""
    if not isinstance(payload.get("kid"), str):
        raise LicenseError("payload needs a key id")
    _parse_payload(payload, payload["kid"])
    body = _b64encode(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode())
    signature = private_key.sign(f"{PREFIX}.{body}".encode("ascii"))
    return f"{PREFIX}.{body}.{_b64encode(signature)}"
