import json

import pytest

from app.ai.output import MAX_OUTPUT_CHARS, AnswerStreamParser, parse_draft
from app.domain.errors import FailureCode, RejectedError


def _feed(raw: str, size: int) -> tuple[str, AnswerStreamParser]:
    parser = AnswerStreamParser()
    streamed = "".join(parser.feed(raw[i : i + size]) for i in range(0, len(raw), size))
    return streamed, parser


@pytest.mark.parametrize("size", [1, 2, 3, 5, 64])
def test_answer_streams_exactly_regardless_of_chunking(size: int) -> None:
    answer = 'Línea 1\n"comillas" \\ barra — emoji 🌟 y ñ'
    raw = json.dumps(
        {
            "answer": answer,
            "references": [{"kind": "product", "id": "x"}],
            "sources": [],
            "follow_ups": ["¿Y luego?"],
        }
    )
    streamed, parser = _feed(raw, size)
    assert streamed == answer
    draft = parser.finish()
    assert draft.answer == answer
    assert draft.references[0].id == "x"
    assert draft.follow_ups == ("¿Y luego?",)


def test_ascii_escaped_surrogate_pairs_decode() -> None:
    raw = json.dumps(
        {"answer": "hola 🌟", "references": [], "sources": [], "follow_ups": []}, ensure_ascii=True
    )
    streamed, _ = _feed(raw, 1)
    assert streamed == "hola 🌟"


def test_invalid_output_fails_generation() -> None:
    parser = AnswerStreamParser()
    parser.feed('{"answer": "incompleto')
    with pytest.raises(RejectedError):
        parser.finish()


def test_output_is_bounded() -> None:
    parser = AnswerStreamParser()
    with pytest.raises(RejectedError):
        parser.feed('{"answer": "' + "a" * 20_000)


def _failure(call, *args) -> FailureCode:
    with pytest.raises(RejectedError) as caught:
        call(*args)
    return caught.value.code


def test_failures_use_the_generation_failed_code() -> None:
    parser = AnswerStreamParser()
    assert _failure(parser.feed, "a" * (MAX_OUTPUT_CHARS + 1)) is FailureCode.GENERATION_FAILED
    broken = AnswerStreamParser()
    broken.feed("{not json")
    assert _failure(broken.finish) is FailureCode.GENERATION_FAILED
    for bad in (None, [], {"answer": 1}, {}, {"answer": "x", "references": "no"}):
        assert _failure(parse_draft, bad) is FailureCode.GENERATION_FAILED
    for field in ("sources", "follow_ups"):
        assert _failure(parse_draft, {"answer": "x", field: "no"}) is FailureCode.GENERATION_FAILED


def test_output_bound_is_inclusive_and_cumulative() -> None:
    parser = AnswerStreamParser()
    assert parser.feed("a" * MAX_OUTPUT_CHARS) == ""
    with pytest.raises(RejectedError):
        parser.feed("b")
    assert MAX_OUTPUT_CHARS == 16_000


def test_stream_seeks_key_waits_and_stops_after_the_closing_quote() -> None:
    parser = AnswerStreamParser()
    assert parser.feed('{"other": 1, "ans') == ""
    assert parser.feed('wer" :  "Hi') == "Hi"
    assert parser.feed(' there"') == " there"
    assert parser.feed(', "references": []}') == ""
    assert parser.finish().answer == "Hi there"
    assert parser.feed("") == ""


def test_escape_sequences_decode_and_partial_escapes_wait() -> None:
    expected = {
        '"': '"',
        "\\": "\\",
        "/": "/",
        "b": "\b",
        "f": "\f",
        "n": "\n",
        "r": "\r",
        "t": "\t",
    }
    for code, char in expected.items():
        parser = AnswerStreamParser()
        assert parser.feed('{"answer": "a\\' + code + 'z"') == "a" + char + "z"
    unknown = AnswerStreamParser()
    assert unknown.feed('{"answer": "a\\qz"') == "aqz"
    split = AnswerStreamParser()
    assert split.feed('{"answer": "a\\') == "a"
    assert split.feed("n") == "\n"
    unicode_split = AnswerStreamParser()
    assert unicode_split.feed('{"answer": "\\u00') == ""
    assert unicode_split.feed("e1") == "\u00e1"
    assert unicode_split.feed('"') == ""
    assert _feed('{"answer": "\\u00e1\\uffff"', 1)[0] == "á\uffff"


def test_surrogates_pair_split_and_lone_high_surrogate_is_replaced() -> None:
    parser = AnswerStreamParser()
    assert parser.feed('{"answer": "\\ud83c') == ""
    assert parser.feed("\\udf1f") == "\U0001f31f"
    assert _feed('{"answer": "\\ud83cxabcdefg"}', 1)[0] == "\ufffdxabcdefg"
    assert _feed('{"answer": "\\ud83c\\u0041"}', 1)[0] == "\ufffdA"
    # Boundaries of the surrogate ranges.
    assert _feed('{"answer": "\\ud7ffz"}', 1)[0] == "\ud7ffz"
    assert _feed('{"answer": "\\udbff\\udc00"}', 3)[0] == chr(0x10FFFF - 0x3FF)
    assert _feed('{"answer": "\\ud800\\udfff"}', 2)[0] == chr(0x103FF)


def test_parse_draft_defaults_filters_and_truncates() -> None:
    minimal = parse_draft({"answer": "x"})
    assert (minimal.references, minimal.sources, minimal.follow_ups) == ((), (), ())
    refs = [{"kind": "product", "id": str(n)} for n in range(14)]
    draft = parse_draft(
        {
            "answer": "x",
            "references": [
                *refs[:2],
                "str",
                {"kind": 1, "id": "a"},
                {"kind": "k", "id": 2},
                {"id": "a"},
                *refs[2:],
            ],
            "sources": [str(n) for n in range(10)],
            "follow_ups": ["a", 1, "b", None, "c", "d", "e", "f", "g"],
        }
    )
    # The 12-item cut applies to the raw list, before invalid entries are dropped.
    assert [r.id for r in draft.references] == [str(n) for n in range(8)]
    assert all(r.kind == "product" for r in draft.references)
    assert draft.sources == tuple(str(n) for n in range(8))
    assert draft.follow_ups == ("a", "b", "c", "d")
    assert parse_draft({"answer": "x", "sources": ["a", 1, "b"]}).sources == ("a", "b")
