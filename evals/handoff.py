"""The one rule for "does this answer offer a way to reach a human or a professional".

Shared by the replay graders (`abstain.shape`) and the live-lane behaviour check in
`scripts/evaluate_corpus.py`, so the two lanes cannot drift. A bare word "soporte" is not a route:
it needs a support or Hotmart help link, the published support address, or an emergency or
health-professional pointer.
"""

from __future__ import annotations

import re
from typing import Any

from app.domain.answer_policy import fold
from scripts import evaluate_conversations as conv

_URGENT = re.compile(r"emergencia|urgencias|pediatra")


def offers_support_route(content: str, links: list[dict[str, Any]]) -> bool:
    """Return whether the answer carries a real handoff target."""
    if any(link["id"] == "support" or link["id"].startswith("hotmart-") for link in links):
        return True
    if conv.CATALOG.site.support_email.lower() in content.lower():
        return True
    return _URGENT.search(fold(content)) is not None
