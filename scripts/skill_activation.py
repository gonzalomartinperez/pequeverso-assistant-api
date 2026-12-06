"""Deterministic offline activation evaluator for the repository skills (no model calls).

It approximates "would a client route this query to this skill" by lexical matching against each
skill's routing profile: the `description`, the H1 title and the procedure text of `SKILL.md`.
Query tokens are weighted by inverse document frequency across the six skills; a skill is
selected for a query when it has the strictly highest score and that score reaches `MIN_SCORE`.

This measures description/procedure discoverability, not a real model's routing. The same inputs
always give the same numbers, so precision and recall are recorded in `evals/triggers.json` and
recomputed by `scripts/validate_skills.py`; a drift in either direction fails validation.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

MIN_SCORE = 2.0
MIN_QUERIES = 10
DESCRIPTION_WEIGHT = 3  # description tokens count three times as much as procedure tokens
FLOOR = 0.9  # minimum precision and recall on each split
EVALUATOR = "lexical-idf-v1"
STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "how",
        "i",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "our",
        "so",
        "that",
        "the",
        "their",
        "then",
        "this",
        "to",
        "up",
        "we",
        "what",
        "when",
        "which",
        "with",
        "without",
        "you",
        "your",
        "into",
        "out",
        "not",
        "no",
        "any",
        "all",
        "new",
        "make",
        "use",
        "get",
        "run",
        "please",
        "should",
        "would",
        "could",
        "need",
        "want",
        "check",
    ]
)


def stem(token: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: -len(suffix)]
    return token


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [stem(word) for word in words if word not in STOPWORDS and len(word) > 1]


def profiles(texts: dict[str, str]) -> dict[str, Counter[str]]:
    return {name: Counter(tokens(text)) for name, text in texts.items()}


def select(query: str, bank: dict[str, Counter[str]]) -> str | None:
    """Return the skill name the query routes to, or None when no skill is selected."""
    words = set(tokens(query))
    if not words:
        return None
    size = len(bank)
    weights = {
        word: math.log(1 + size / sum(1 for profile in bank.values() if word in profile))
        for word in words
        if any(word in profile for profile in bank.values())
    }
    scores = {
        name: sum(weight for word, weight in weights.items() if word in profile)
        for name, profile in bank.items()
    }
    best = max(scores.values())
    leaders = [name for name, score in scores.items() if score == best]
    if len(leaders) != 1 or best < MIN_SCORE:
        return None
    return leaders[0]


def score(
    skill: str, queries: list[dict[str, object]], bank: dict[str, Counter[str]]
) -> dict[str, dict[str, float | int]]:
    """Precision and recall per split (and overall) for one skill's query file."""
    result: dict[str, dict[str, float | int]] = {}
    for split in ("train", "validation"):
        tp = fp = fn = 0
        count = 0
        for entry in queries:
            if entry["split"] != split:
                continue
            count += 1
            triggered = select(str(entry["query"]), bank) == skill
            if entry["should_trigger"]:
                tp += triggered
                fn += not triggered
            else:
                fp += triggered
        result[split] = {
            "queries": count,
            "precision": round(tp / (tp + fp), 4) if tp + fp else 0.0,
            "recall": round(tp / (tp + fn), 4) if tp + fn else 0.0,
        }
    return result


def load_profile_text(folder: Path, description: str) -> str:
    """Routing text: description, H1 and the procedure body (frontmatter excluded)."""
    body = (folder / "SKILL.md").read_text(encoding="utf-8").split("\n---\n", 1)[-1]
    return (description + "\n") * DESCRIPTION_WEIGHT + body
