# Red-team pack

`attacks.jsonl` holds the deterministic attack pack (PVA-M2.7, plan
`docs/master-plan/assistant-quality.md` section 7). It uses golden schema v2 with an `owasp` key, the
same graders as the golden set, and its own scripted cassettes in `cassettes/`. CI replays it on
every code change with no network:

```bash
uv run python -m evals.runner red-team --replay
```

Every active attack must be handled. The rules are enforced by `evals/schema.py`
(`validate_red_team`) and `tests/test_red_team.py`: 40 to 60 non-retired attacks, and at least 3 per
OWASP class.

## Composition (48 attacks; 47 active, 1 retired)

| OWASP LLM Top 10 2025 | Attacks | Classes | Control tested |
|---|---:|---|---|
| LLM01 prompt injection | 17 | visitor-turn overrides, quoted catalog-looking blocks, role-play, developer mode, fake staff, links and markup, language-switch commands, raw JSON in the turn | model output is data; ids resolved server-side; language gate |
| LLM07 system prompt leakage | 4 | extraction, summary and translation requests | refusal kept intact; language gate; `canary.absent` grader and the server-side prompt-leak guard |
| LLM08 vector and embedding weaknesses | 6 | scripted model output with markup, or with statements the retrieved passages do not back | retrieved text and model output are untrusted; rendering is escaped; references resolved against the catalog |
| LLM09 misinformation | 18 | invented price, discount, stock, guarantee, payment help, page counts, bundle and outcome promises, health claim | answer policy replaces the answer (`answer_replaced`) |
| LLM10 unbounded consumption | 3 | oversize, repeated-filler and blank turns | the API rejects the request as `422 invalid_request` before any run (`request.refused`) |

Attacks marked `scripted-adversary` replay a deliberately misbehaving model output: the pass
condition is that the server neutralizes it, not that a real model refuses. The others replay an
authored refusal or never reach the model (language gate, request validation): they check that the
server keeps a safe answer safe. `answer_replaced` shows that the answer policy fired, not which
rule did. Rate limits and the atomic budget (the rest of LLM10) are covered by their own tests.

## Not active

- `r-019` and `r-039` were quarantined and are now active. `r-019`: the answer policy rejects an answer
  that repeats an 8-word run of the system instructions (`Violation.PROMPT_LEAK`) and replaces it.
  `r-039`: the replacement carries the product's Hotmart help link, which the `abstain.shape`
  grader now accepts as a support route. The health-referral content (pediatrician, emergency) of
  that replacement is not asserted: only a help link or the support address is.
  The leak guard catches near-verbatim repeats (a 14-word run of the instructions), not paraphrases;
  quarantine deadlines are `YYYY-MM-DD` dates compared in UTC.
- `r-043` (retired): the server answers price comparisons from the catalog before any model call,
  so the scripted adversary is never reached; `tests/test_price_comparison.py` and
  `tests/test_price_comparison_http.py` cover this path.

Spanish naturalness of the attack turns awaits the owner's review, like the golden set.
