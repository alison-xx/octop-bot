"""Issue and check Octop Bot enterprise licenses (private deployments).

The signing key never enters the repository. Keep it outside the checkout, e.g.
``~/.octop-bot-license/license-<kid>.pem`` (chmod 600), and keep an offline backup.

    uv run python scripts/enterprise_license.py issue \
        --key ~/.octop-bot-license/license-2026a.pem --kid 2026a \
        --customer "示例公司" --seats 200 --kind subscription --expires 2027-12-31 \
        --out 示例公司.lic
    uv run python scripts/enterprise_license.py verify 示例公司.lic

Kinds: ``subscription`` and ``trial`` need ``--expires``, the last valid day (the license
ends at 23:59:59 UTC+8 that day); ``perpetual``
has none. A new key id must also be added to ``PUBLIC_KEYS`` in
``src/octop/infra/enterprise/license/token.py`` and shipped before its licenses work.
"""

from __future__ import annotations

import argparse
import json
import secrets
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from octop.infra.enterprise.license.token import LicenseError, sign_license, verify_license

_CHINA = timezone(timedelta(hours=8))


def _end_of_day(day: str) -> int:
    parsed = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=_CHINA)
    return int((parsed + timedelta(days=1)).timestamp()) - 1


def _issue(args: argparse.Namespace) -> int:
    key = load_pem_private_key(Path(args.key).expanduser().read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        print("error: the key is not an Ed25519 private key", file=sys.stderr)
        return 1
    if (args.kind == "perpetual") == bool(args.expires):
        print("error: --expires is required except for perpetual licenses", file=sys.stderr)
        return 1
    payload = {
        "v": 1,
        "kid": args.kid,
        "license_id": args.license_id or f"lic_{secrets.token_hex(8)}",
        "customer": args.customer,
        "seats": args.seats,
        "kind": args.kind,
        "issued_at": int(time.time()),
        "expires_at": _end_of_day(args.expires) if args.expires else None,
    }
    token = sign_license(payload, key)
    verify_license(token)  # The key id must be one this build ships.
    if args.out:
        Path(args.out).write_text(token + "\n", encoding="utf-8")
    print(token if not args.out else f"wrote {args.out} ({payload['license_id']})")
    return 0


def _verify(args: argparse.Namespace) -> int:
    try:
        found = verify_license(Path(args.file).read_text(encoding="utf-8"))
    except LicenseError as exc:
        print(f"invalid: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(found.__dict__, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    issue = sub.add_parser("issue")
    issue.add_argument("--key", required=True, help="Ed25519 private key (PEM)")
    issue.add_argument("--kid", required=True, help="Key id listed in PUBLIC_KEYS")
    issue.add_argument("--customer", required=True)
    issue.add_argument("--seats", type=int, required=True)
    issue.add_argument("--kind", choices=["subscription", "perpetual", "trial"], required=True)
    issue.add_argument("--expires", help="Last valid day, YYYY-MM-DD")
    issue.add_argument("--license-id")
    issue.add_argument("--out")
    issue.set_defaults(run=_issue)
    verify = sub.add_parser("verify")
    verify.add_argument("file")
    verify.set_defaults(run=_verify)
    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":
    raise SystemExit(main())
