"""See the company's resources as one member gets them (``docs/octop-bot-enterprise.md`` §8).

Every item says why: the rules that name the member, ``open`` when the resource has no
rules (everyone keeps it), ``not_named`` when rules exist and none names the member, or
``unassigned`` for a company connector no rule gives to anyone (E2d: nobody gets it).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Literal

from octop.infra.agents.providers.resolved import list_resolved_models
from octop.infra.enterprise.assignments import (
    MODE_DENIED,
    Viewer,
    effective_mode,
    matches,
    viewer_for,
)
from octop.infra.enterprise.distribution import Rule, default_model
from octop.infra.enterprise.knowledge import granted
from octop.infra.users.groups import (
    RESOURCE_CONNECTOR,
    RESOURCE_EXPERT_TEMPLATE,
    RESOURCE_KNOWLEDGE_BASE,
    RESOURCE_MODEL,
    model_resource_key,
)

Source = Literal["rules", "open", "not_named", "unassigned"]


@dataclass(frozen=True)
class Item:
    key: str
    name: str
    visible: bool
    mode: str | None
    """required, default, available or denied; ``None`` when no rule names the member."""
    source: Source
    rules: list[Rule] = field(default_factory=list)
    """The rules that name the member."""
    knowledge_permission: str | None = None
    """Knowledge bases only: ``edit`` or ``manage`` granted to the member."""


@dataclass(frozen=True)
class Preview:
    viewer: Viewer
    models: list[Item]
    bots: list[Item]
    knowledge: list[Item]
    default_model: str | None
    connectors: list[Item] = field(default_factory=list)
    """Company connectors (E2d)."""


def _rule(row: Any) -> Rule:
    return Rule(
        str(row.subject_type),
        str(row.subject_id),
        str(row.mode),
        bool(getattr(row, "include_children", True)),
    )


def _item(key: str, name: str, rows: list[Any], viewer: Viewer, **extra: Any) -> Item:
    named = [row for row in rows if matches(row, viewer)]
    mode = effective_mode(rows, viewer)
    if named:
        source: Source = "rules"
        visible = mode != MODE_DENIED
    elif any(row.mode != MODE_DENIED for row in rows):
        source, visible = "not_named", False
    else:
        source, visible = "open", True
    return Item(key, name, visible, mode, source, [_rule(r) for r in named], **extra)


def preview(repos: Any, user_id: int) -> Preview:
    """What the member gets, with the rules behind each model, company Bot and knowledge base."""
    viewer = viewer_for(repos, user_id)
    rules = repos.org_assignment_repo.by_resource(RESOURCE_MODEL)
    models = []
    for model in list_resolved_models(repos.provider_repo.list_all()):
        key = model_resource_key(str(model["provider_name"]), str(model["model"]))
        models.append(_item(key, str(model["name"]), rules.get(key, []), viewer))
    rules = repos.org_assignment_repo.by_resource(RESOURCE_EXPERT_TEMPLATE)
    bots = [
        _item(row.id, row.name, rules.get(row.id, []), viewer)
        for row in repos.published_expert_repo.list_all()
    ]
    rules = repos.org_assignment_repo.by_resource(RESOURCE_KNOWLEDGE_BASE)
    with_grants = {row.kb_id for row in repos.knowledge_acl_repo.list_all()}
    knowledge = [
        _item(
            base.id,
            base.name,
            rules.get(base.id, []),
            viewer,
            knowledge_permission=granted(repos, base.id, viewer),
        )
        for base in repos.knowledge_repo.list_all()
        if base.id in rules or base.id in with_grants
    ]
    rules = repos.org_assignment_repo.by_resource(RESOURCE_CONNECTOR)
    connectors = []
    for row in repos.connector_repo.list_org_owned():
        item = _item(row.instance_id, row.display_name, rules.get(row.instance_id, []), viewer)
        if item.source == "open":
            # Unlike other resources, a company connector without rules reaches nobody.
            item = replace(item, visible=False, source="unassigned")
        connectors.append(item)
    return Preview(viewer, models, bots, knowledge, default_model(repos, user_id), connectors)


__all__ = ["Item", "Preview", "Source", "preview"]
