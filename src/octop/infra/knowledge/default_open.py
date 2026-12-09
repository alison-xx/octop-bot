"""Knowledge-base selection defaults for a single chat turn."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from octop.infra.db.repos.knowledge import KnowledgeBaseRow


def merge_knowledge_base_ids(
    visible_bases: Sequence[KnowledgeBaseRow],
    explicit_ids: list[str] | None,
    *,
    owner_user_id: int,
    extra_ids: Sequence[str] | None = None,
    company_default_ids: Sequence[str] = (),
    company_required_ids: Sequence[str] = (),
) -> list[str]:
    """Use the actor's own default-open bases when a turn omits a list.

    ``default_open`` is per-owner preference: shared bases marked default-open
    are auto-injected only for the creating user, not for other viewers.
    ``extra_ids`` (expert composer picks) are unioned in when still visible.
    The company's ``default`` bases join like the owner's own default-open ones; its
    ``required`` bases join every turn, an explicit list included.
    """
    visible_ids = {base.id for base in visible_bases}
    required = [kb_id for kb_id in company_required_ids if kb_id in visible_ids]
    if explicit_ids is not None:
        return list(explicit_ids) + [kb_id for kb_id in required if kb_id not in explicit_ids]
    selected: list[str] = []
    for base in visible_bases:
        if base.default_open and int(base.owner_user_id) == int(owner_user_id):
            selected.append(base.id)
    for kb_id in [*(extra_ids or []), *company_default_ids, *required]:
        text = str(kb_id).strip()
        if text and text in visible_ids and text not in selected:
            selected.append(text)
    return selected


def stamp_turn_knowledge_config(
    request: dict[str, Any],
    *,
    visible_bases: Sequence[KnowledgeBaseRow],
    explicit_ids: list[str] | None,
    owner_user_id: int,
    extra_ids: Sequence[str] | None = None,
    company_default_ids: Sequence[str] = (),
    company_required_ids: Sequence[str] = (),
    is_admin: bool = False,
    locale: str,
) -> list[str]:
    """Write this turn's knowledge-base selection onto the harness request."""
    from octop.infra.knowledge.hint import catalog_for_selected_bases  # noqa: PLC0415

    selected_ids = merge_knowledge_base_ids(
        visible_bases,
        explicit_ids,
        owner_user_id=owner_user_id,
        extra_ids=extra_ids,
        company_default_ids=company_default_ids,
        company_required_ids=company_required_ids,
    )
    configurable = dict(request.get("configurable") or {})
    configurable["knowledge_base_ids"] = selected_ids
    configurable["knowledge_base_catalog"] = catalog_for_selected_bases(visible_bases, selected_ids)
    configurable["user_is_admin"] = is_admin
    configurable["locale"] = locale
    request["configurable"] = configurable
    return selected_ids
