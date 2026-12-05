"""PVA-M5.3: every public error and stream event is documented with a published example."""

from __future__ import annotations

import json
import re
import typing
from pathlib import Path

from app.domain.errors import RETRYABLE, FailureCode
from app.presentation.events import StreamEvent
from app.presentation.middleware import RETRY_AFTER, STATUS
from tests.support import parse_sse

ROOT = Path(__file__).resolve().parents[1]
DOC = (ROOT / "docs" / "reference" / "api-contract.md").read_text(encoding="utf-8")
ERROR_ROW = re.compile(r"^\| `([a-z_]+)` \| (\d{3}) \| (yes|no) \| *(\d*) *\|")
EVENT_ROW = re.compile(r"^\| `([a-z.]+)`[^|]*\| (yes|no) \| (.+) \|$")


def test_error_table_equals_the_code_and_each_code_has_an_example() -> None:
    rows = {
        m[1]: (int(m[2]), m[3] == "yes", m[4])
        for line in DOC.splitlines()
        if (m := ERROR_ROW.match(line))
    }
    expected = {
        code.value: (STATUS[code], code in RETRYABLE, str(RETRY_AFTER.get(code, "")))
        for code in FailureCode
    }
    assert rows == expected
    examples = json.loads((ROOT / "contracts/examples/errors.json").read_text(encoding="utf-8"))
    assert set(examples) == {code.value for code in FailureCode}


def _event_types() -> set[str]:
    union = typing.get_args(typing.get_args(StreamEvent)[0])
    return {typing.get_args(model.model_fields["type"].annotation)[0] for model in union}


def test_event_table_lists_every_event_and_its_examples_contain_it() -> None:
    rows = {m[1]: m[3] for line in DOC.splitlines() if (m := EVENT_ROW.match(line))}
    assert set(rows) == _event_types()
    for event, cell in rows.items():
        links = re.findall(r"\]\(\.\./\.\./(contracts/examples/[^)]+)\)", cell)
        assert links, event
        seen: set[str] = set()
        for link in links:
            path = ROOT / link
            assert path.is_file(), link
            seen |= {e["type"] for e in parse_sse(path.read_text(encoding="utf-8"))}
        assert event in seen, (event, links)
