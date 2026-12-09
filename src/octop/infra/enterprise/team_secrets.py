"""Team secrets: company environment variables for skill scripts (``docs/octop-bot-enterprise.md``
§7.4, §12).

A manager writes a name and a value; nobody reads the value back over any API. Values are
sealed in ``secrets`` (``team_secret:<NAME>``) and live only on the instance:

- they are set in this process's environment, so the shell a Bot's ``execute`` runs on the
  instance inherits them, while the model's context and every response never carry them;
- a tool result that prints a value is masked before the model, the chat or the history see
  it (:class:`TeamSecretRedactMiddleware`); an encoded or transformed value is not caught;
- Docker sandboxes, cloud computers and members' own computers never get them.

A name the instance already sets in its environment is refused, and so is any name that
would steer the Octop process itself (``OCTOP_*``, proxies, loader and locale variables).
"""

from __future__ import annotations

import logging
import os
import re
import threading
from dataclasses import dataclass
from typing import Any

from octop.infra.crypto.fernet import decrypt_str, encrypt_str
from octop.infra.errors import ErrorCode, OctopError

logger = logging.getLogger(__name__)

PREFIX = "team_secret:"
PURPOSE = "team_secret_fernet"
MAX_SECRETS = 100
MAX_VALUE_BYTES = 8192
MIN_MASKED_LENGTH = 6
"""Shorter values are not masked in tool output: they would match ordinary text."""

_NAME = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
_RESERVED_PREFIXES = (
    "OCTOP_",
    "HARNESS_",
    "LD_",
    "DYLD_",
    "PYTHON",
    "UV_",
    "NODE_",
    "NPM_",
    "LC_",
    "GIT_",
    "SSH_",
    "XDG_",
)
_RESERVED = frozenset(
    {
        "PATH",
        "HOME",
        "USER",
        "USERNAME",
        "LOGNAME",
        "SHELL",
        "PWD",
        "TMPDIR",
        "TEMP",
        "TMP",
        "LANG",
        "LANGUAGE",
        "TERM",
        "TZ",
        "DISPLAY",
        "HOSTNAME",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        "BASH_ENV",
        "ENV",
        "PROMPT_COMMAND",
        "IFS",
    }
)

_lock = threading.Lock()
_applied: dict[str, str] = {}
"""Names this module set in ``os.environ``, with their values (for masking)."""


@dataclass(frozen=True)
class TeamSecret:
    name: str
    updated_at: int


def check_name(name: str) -> str:
    cleaned = (name or "").strip()
    if not _NAME.match(cleaned):
        raise _bad("a name is 2-64 upper-case letters, digits or _, starting with a letter")
    if cleaned in _RESERVED or cleaned.startswith(_RESERVED_PREFIXES):
        raise _bad(f"{cleaned} is reserved for the instance itself")
    with _lock:
        mine = cleaned in _applied
    if not mine and cleaned in os.environ:
        # The instance already sets it (its own config or the admin env file): never override.
        raise _bad(f"{cleaned} is already set on this instance")
    return cleaned


def list_secrets(secret_repo: Any) -> list[TeamSecret]:
    return [
        TeamSecret(name=key[len(PREFIX) :], updated_at=int(updated))
        for key, updated in secret_repo.list_prefix(PREFIX)
    ]


def set_secret(services: Any, actor: Any, name: str, value: str) -> TeamSecret:
    cleaned = check_name(name)
    if not value or len(value.encode("utf-8")) > MAX_VALUE_BYTES:
        raise _bad(f"a value is 1-{MAX_VALUE_BYTES} bytes")
    if "\x00" in value:
        raise _bad("a value cannot contain NUL")
    repo = services.secret_repo
    names = {s.name for s in list_secrets(repo)}
    if cleaned not in names and len(names) >= MAX_SECRETS:
        raise _bad(f"at most {MAX_SECRETS} team secrets")
    repo.put(PREFIX + cleaned, encrypt_str(repo, PURPOSE, value))
    services.audit_repo.write(
        actor=actor.username, action="security.team_secret.set", target=cleaned
    )
    apply(repo)
    return next(s for s in list_secrets(repo) if s.name == cleaned)


def delete_secret(services: Any, actor: Any, name: str) -> None:
    cleaned = (name or "").strip()
    if not services.secret_repo.delete(PREFIX + cleaned):
        raise OctopError(ErrorCode.NOT_FOUND, "team secret not found", status=404)
    services.audit_repo.write(
        actor=actor.username, action="security.team_secret.delete", target=cleaned
    )
    apply(services.secret_repo)


def apply(secret_repo: Any) -> None:
    """Make this process's environment match the stored team secrets.

    Run at boot and after every change. A stored name the instance now sets itself is skipped.
    """
    wanted: dict[str, str] = {}
    for key, _updated in secret_repo.list_prefix(PREFIX):
        name = key[len(PREFIX) :]
        blob = secret_repo.get(key)
        if blob is None:
            continue
        try:
            wanted[name] = decrypt_str(secret_repo, PURPOSE, blob)
        except Exception:  # a value sealed with a lost key: leave it out, keep the rest
            logger.warning("team secret %s could not be opened; skipped", name)
    with _lock:
        for name in list(_applied):
            if name not in wanted:
                os.environ.pop(name, None)
                del _applied[name]
        for name, value in wanted.items():
            if name not in _applied and name in os.environ:
                logger.warning("team secret %s is already set on this instance; skipped", name)
                continue
            os.environ[name] = value
            _applied[name] = value


def apply_at_boot(secret_repo: Any) -> None:
    """Load team secrets at boot, only on an enterprise instance; never fail the boot."""
    from octop.infra.desktop import bot_enterprise_enabled  # noqa: PLC0415

    if not bot_enterprise_enabled():
        return
    try:
        apply(secret_repo)
    except Exception:
        logger.exception("team secrets could not be loaded")


def mask(text: str) -> str:
    """Replace every applied team secret value in *text* with its name."""
    with _lock:
        pairs = [(v, n) for n, v in _applied.items() if len(v) >= MIN_MASKED_LENGTH]
    # Longest first, so a value that contains another is masked whole.
    for value, name in sorted(pairs, key=lambda p: len(p[0]), reverse=True):
        if value in text:
            text = text.replace(value, f"[team secret {name}]")
    return text


def has_values() -> bool:
    with _lock:
        return bool(_applied)


def _bad(message: str) -> OctopError:
    return OctopError(ErrorCode.SLASH_BAD_ARGS, message, status=400)
