"""Enterprise instance: team secrets (``docs/octop-bot-enterprise.md`` §7.4).

Write-only environment variables for skill scripts on this instance. No route returns a
value; listing shows names and when each was last set. Only on an enterprise instance;
requires ``org.connectors``.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from octop.api.deps import get_server, require_permission
from octop.api.routers.enterprise import _enterprise_only
from octop.infra.enterprise import team_secrets
from octop.infra.users.identity import User

router = APIRouter()
_PERMISSION = "org.connectors"


class TeamSecretOut(BaseModel):
    name: str
    updated_at: int = Field(description="When the value was last set (Unix seconds).")


class TeamSecretBody(BaseModel):
    value: str = Field(
        min_length=1,
        max_length=team_secrets.MAX_VALUE_BYTES,
        description="The new value. It is never returned.",
    )


@router.get(
    "/secrets",
    summary="List team secrets",
    response_model=list[TeamSecretOut],
    dependencies=[Depends(_enterprise_only)],
    description="Names only; values are never returned. Requires org.connectors.",
)
async def list_team_secrets(
    _user: User = Depends(require_permission(_PERMISSION)),
    server: Any = Depends(get_server),
) -> list[TeamSecretOut]:
    rows = await asyncio.to_thread(team_secrets.list_secrets, server.services.secret_repo)
    return [TeamSecretOut(name=r.name, updated_at=r.updated_at) for r in rows]


@router.put(
    "/secrets/{name}",
    summary="Set a team secret",
    response_model=TeamSecretOut,
    dependencies=[Depends(_enterprise_only)],
    description="Creates or replaces the value. Bots' shells on this instance see it from "
    "their next command. Names are upper case; a name the instance already sets is refused. "
    "Requires org.connectors.",
)
async def put_team_secret(
    name: str,
    body: TeamSecretBody,
    user: User = Depends(require_permission(_PERMISSION)),
    server: Any = Depends(get_server),
) -> TeamSecretOut:
    row = await asyncio.to_thread(team_secrets.set_secret, server.services, user, name, body.value)
    return TeamSecretOut(name=row.name, updated_at=row.updated_at)


@router.delete(
    "/secrets/{name}",
    status_code=204,
    summary="Delete a team secret",
    dependencies=[Depends(_enterprise_only)],
    description="Requires org.connectors.",
)
async def delete_team_secret(
    name: str,
    user: User = Depends(require_permission(_PERMISSION)),
    server: Any = Depends(get_server),
) -> Response:
    await asyncio.to_thread(team_secrets.delete_secret, server.services, user, name)
    return Response(status_code=204)
