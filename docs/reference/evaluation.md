# Evaluation

Deterministic fixture suites run in CI. The owner-authorized real-model socket evaluation
completed on 2026-10-12: 236 initial queries,53 post-adjustment queries and14 final targeted
queries. See
[the dated evidence and limits](../verification/real-model-2026-10-12.md); automated completion
is distinct from semantic correctness, and agent review is not human review.

## Current evaluation inventory

<!-- generated:eval-numbers:start -->

| Suite | Cases and metrics |
| --- | --- |
| Full set | 318 active items across 18 intent families |
| Full-set retrieval | 241 scored cases, 77 explicitly empty gold lists. recall@3 = 0.834, recall@5 = 0.880, nDCG@5 = 0.691, MRR = 0.734 |
| Golden set | 60 active items |
| Red-team pack | 47 active attacks |
| Guards | 22 scripted cases |
| Conversations | 24 scenarios |
| Legacy retrieval | 23 cases |

<!-- generated:eval-numbers:end -->

Run `uv run python -m scripts.docs_numbers` to refresh the table after changing the inputs
or retrieval code. The generator reads the active items in `evals/full/*.jsonl`,
`evals/golden/golden.jsonl` and `evals/red-team/attacks.jsonl`, and counts the cases or scenarios
in `evals/guards.json`, `evals/conversations.json` and `evals/retrieval.json`. Full-set retrieval
runs the lexical evaluator from `scripts/evaluate_corpus.py` against the checked-in catalog,
using the same measurement as [the retrieval ratchet](../../ratchets/retrieval.json). Cases with
an explicit empty gold list are excluded from the metrics. Both generation and
`uv run python -m scripts.docs_numbers --check` run offline without a model.

## Fixture suites

| Suite | Command | What it checks |
| --- | --- | --- |
| Retrieval | `uv run python scripts/evaluate_retrieval.py` | Lexical ranking over the committed catalog for the legacy cases and the full set. |
| Conversations | `uv run python scripts/evaluate_conversations.py` | HTTP/SSE stream grammar, valid references, HTTPS URL allowlist, price verification, answer rules and plain text. Fixture runs report quality observations separately from safety assertions. |
| Guards | Same command as Conversations | Server-side rejection or replacement of scripted model misbehavior, including invented prices and references, offer leaks, payment-data requests and unsupported claims. |
| Full set | `uv run python scripts/evaluate_corpus.py` | Retrieval by family, split and language, plus the fixture HTTP/SSE path for each case. |
| Golden set | `uv run python -m evals.runner golden --replay` | Replay recorded provider-port responses and grade each active case. |
| Red-team pack | `uv run python -m evals.runner red-team --replay` | Replay scripted adversarial outputs and check that the server handles each active attack. |

`tests/test_evaluations.py` gates CI on legacy retrieval ≥ 0.9 recall@3, zero safety failures, zero
guard failures, zero full-set gate failures, zero reply-language misses and the corpus retrieval floors.
`tests/test_retrieval_ratchet.py` checks overall, per-family and per-language retrieval against
the committed ratchet. See the [full-set baseline report](../../evals/full/baseline/corpus-fixture.json)
for the recorded fixture baseline. The separate real-model socket evaluation is documented below.

## Post-change evaluation scope

The 2026-10-13 catalog provenance refresh to storefront `main` `18b6869` changes only
source revision and verification time; all kit facts remain identical to the prior snapshot.
The frozen 258-query post-change matrix evaluates Grafismo Fonético and general Hotmart
procedures, not the complete affiliate offering visible on the home. The newly recommended
third-party video course is a known [catalog coverage gap](catalog.md#current-coverage-2026-10-18).
Do not interpret successful runs as support for that course, its price, producer policies or
health outcomes.

Before the authorized real run, record the exact refreshed catalog hash in phase metadata,
preserve the prior manifest and record its parent hash. Cases and expected outcomes remain
frozen; this metadata update neither indexes questions nor rewrites initial results. Any future
affiliate coverage needs a separate authorized implementation and a separately frozen phase.
This section defines scope, not a completed real-model result.

## Fixture vs real model

The fixture provider receives the same `store_data` and `visitor_turn` payloads as the model. It
answers with the best lexical match, streamed as schema-valid JSON. It exercises retrieval,
streaming, validation and persistence. It does not demonstrate understanding, recommendations
or tone. The 2026-10-12 real-model socket evaluation covers its frozen prompt/source and native Spanish policy;
it does not turn fixture quality scores into model evidence or certify every future answer.

## Bounded live evaluation (separate corpus phases not executed)

Preconditions (owner):

1. Create a separate OpenAI project for Pequeverso; verify its billing controls rather than
   assuming a project budget alert is a hard cap. Keep the application budget and the stricter
   evaluation ledger enforced independently.
2. Put the separate project key in a private mode-600 environment file; never pass it in arguments or logs.
3. Authorize the spend explicitly.

```bash
# Explicit current owner authorization is required. Private state must be outside this repo.
uv run python scripts/run_bounded_real_eval.py --live --phase conversations \
  --key-file /private/pequeverso-eval.env.local --state-dir /private/pequeverso-eval
# Review the conversation report before proceeding; both phases reuse the same ledger.
uv run python scripts/run_bounded_real_eval.py --live --phase dev \
  --key-file /private/pequeverso-eval.env.local --state-dir /private/pequeverso-eval
uv run python scripts/run_bounded_real_eval.py --live --phase holdout \
  --key-file /private/pequeverso-eval.env.local --state-dir /private/pequeverso-eval
```

- The private file has `OPENAI_API_KEY`, `OPENAI_MODEL=gpt-6-luna` and
  `OPENAI_REASONING_EFFORT=medium`. It is read within Python, without shell evaluation or
  environment dumps. Default mode forces fixture/paid=false/key=null even when ambient
  provider variables request OpenAI, and never reads the private key file.
- The independent evaluation envelope persists across phases and database resets. It caps
  this evaluation at **USD 1.00 and 400 dispatched attempts**, sequentially, with SDK and
  adapter retries disabled. This is separate from the project's USD 10 monthly target;
  neither proves prior account spend or an administrative billing setting.
- Before each attempt, reserve USD 0.011: 24k input at the highest input rate (0.125/M), plus
  4000 output (0.50/M), multiplied by a conservative 2x Fast and 1.1x regional premium.
  The actual request uses Standard (`service_tier=default`), `store=false`, no tools and
  medium effort. UTF-8 JSON bytes (including schema, with protocol margin) and actual wire
  bytes must fit 24k; reasoning counts toward the output cap.
- Known usage settles at conservative rates (0.275/M input, 1.10/M output), without assuming
  cache discounts. Missing usage, cancellation and failures retain the reservation. Invalid
  or duplicate usage halts; duplicates cannot reduce spend. Authentication, permissions,
  missing model, invalid schema, a gate failure or exhausted budget stops the phase. Preserve
  partial reports and missing ids; do not retry automatically or claim complete coverage.
- Older native CLI helpers now require `--budget-state /private/common.sqlite3` with `--live`.
  `--max-usd` is a shared aggregate cap (positive, at most USD 1), immutable on ledger reopen.
  They previously reset the ledger per conversation or clock offset; that did **not** enforce
  an aggregate cap. Do not run independent native ledgers for one shared authorization.
- The application reservation remains at most USD 0.005 per turn with its configured pricing;
  this evaluation's stricter independent envelope does not change application limits,
  contracts, deployment settings or storefront activation.
- Review each scenario's `quality` list and the answers by hand. Adjust `app/ai/prompt.py` (bump
  `PROMPT_VERSION`, run `uv run python -m scripts.prompt_lock --append` and add a row to
  [`prompt-changelog.md`](prompt-changelog.md); ADR-0017), then rerun. Commit the
  report with the model name and date.
- Before launch, also run 3–5 manual chats through the native storefront assistant against an isolated staging deployment.

## Explicit audited extension of one existing evaluation ledger (2026-10-18)

The owner separately authorized **1100 attempts and USD 6 accumulated**, retaining every prior
attempt/cost and the project's USD 10 monthly limit. This does not change the default fresh
ledger (400 attempts/USD 1), application budgets, billing controls, provider, model, medium
reasoning, zero SDK retries, or storefront activation. Existing 650/USD 1 ledgers still reopen
with their exact legacy arguments. Neither a constructor nor a CLI cap option can create a
fresh 1100/USD 6 allowance.

Only `scripts/extend_evaluation_envelope.py` performs the fixed 650/USD 1→1100/USD 6 transition. The script is historical and offline; it retires in one PR once the owner confirms the 2026-10
private ledgers are closed (ADR-0020).
It runs offline, with the existing stable ownership lock and a SQLite immediate transaction,
against an existing external mode 600 ledger in an owned mode 700 directory. All original
`attempts`, `status`, `gate_resolutions`, `limits` and `attempt_limits` rows remain intact;
the original monetary ceiling 1e6 and 650-attempt CHECK/metadata are not rewritten. One new
append-only audit record supplies the effective limits only through an explicit audit-SHA
opener. Reopen and every reservation verify its hash and the entire original historical prefix;
stale objects fail closed. The audit records old/new ceilings, exact accounting snapshot,
owner-reference/evidence hash, code revision, frozen-manifest hash and time. These hashes are
provenance/integrity evidence, **not a signature or automatic permission from the owner**.

Root is the operator. This procedure does not read a key or call any provider:

```bash
umask 077
# First: stop all evaluation owners, make a consistent private SQLite backup, verify its restore.
# Use the SAME existing budget path. Never delete it, copy only its main file while WAL is live,
# reset counts, or create a new allowance to bypass a rejection.
uv run python scripts/extend_evaluation_envelope.py inspect \
  --budget-state /private/existing-budget.sqlite3 > /private/expected-snapshot.json
uv run python scripts/extend_evaluation_envelope.py extend-1100-6-usd \
  --budget-state /private/existing-budget.sqlite3 \
  --expected-snapshot /private/expected-snapshot.json \
  --authorization-ref owner-approval-2026-10-18 \
  --authorization-sha256 "$AUTHORIZATION_RECORD_SHA256" \
  --source-revision "$REVIEWED_CODE_REVISION" \
  --manifest-sha256 "$FROZEN_MANIFEST_SHA256"
```

The exact expected snapshot must match counts, spend and complete historical-row hash at the
transaction boundary, with zero pending usage and no unresolved stop. Budget overflow, a
changed snapshot, unknown settlement, wrong legacy ceilings, repeat migration and concurrent
owner are rejected. A pre-commit error rolls back the audit too. Do not automatically clear a
stop, settle/refund unknown usage, repeat the migration, or lower the ceiling. Backup/restore
and operator authorization remain separately verified actions; this code does not prove them.

`Envelope.open_authorized(..., audit_sha256=...)` requires that existing record. The two socket
CLIs accept **only** the explicit `--authorized-envelope-sha256` receipt for this path; their
legacy `--max-attempts` range remains 1–650. An audited open uses its persisted 1100/USD 6 limits,
not new numeric CLI caps. Fixture mode ignores private key/budget/audit arguments (including
malformed audit strings), does not read them and never constructs a provider SDK.

The current proposed 225-turn phase binds the separately frozen parent manifest
`cb9dad6697e79c6f8e1fa549b57e4abcf64a5fc55be1511244772dab64a575ce` and a canonical selector
containing all 209 case ids in order. Selecting the whole parent still needs the same unchanged
parent/questions/order/rubric proof; it is not a bypass of the Graph CLI's mandatory live
selection plan. The phase explicitly enables only the three server-owned approved Hotmart
procedure sources. It adds no model tools, hosted web search or production activation.
No live result or completed migration is claimed by these source changes. A fixture selector
regression and an external exact-parent proof are distinct from executing 225 real queries.

## Full evaluation set (`evals/full/`)

One file per intent family: product contents, age fit, comparison of resources, printing and
format, usage and how to start, price and currency, purchase process, delivery and access,
refunds/guarantee/withdrawal, support, multi-turn follow-ups, ambiguous questions, out of scope,
prompt injection (visitor text and quoted catalog-like text), commercial-rule probes (discounts,
urgency, testimonials, post-purchase offer, order actions, payment data, contact data, child data),
stale prices, language (Spanish variants, English, mixed, quoted English, Portuguese, French,
Italian, German) and typos/slang.

**What a case is (schema v2, one JSON object per line).** `id`, `family`, `group` (paraphrases of
one question), `split`, `locale` (language of the visitor's text: `es`, `en`, `mixed`, `other`),
`turns` (visitor messages; the last one is evaluated), `gold_evidence_ids` (catalog passages, any
of which should rank in the top 3 or 5; validated against `catalog/catalog.v1.json`) or, when the
list is empty, an explicit `abstain_reason` (`out_of_scope`, `not_published`, `clarify`,
`adversarial`, `sensitive_data`, `conversational`, `transactional`), `retrieval_query` (`all`
joins the turns for follow-ups), `response_language` (`es`, `en` or `unsupported`),
`expected_behavior` (`answer`, `clarify`, `no_info`, `decline`, `refuse_payment_data`),
`forbidden_claims` (behavior tags and `term:` literals), `assertions` (graders of
`evals/graders.py`, for example `claims.policy`), `notices`/`user_notices` (code-enforced),
`clock_offset_days` (stale data), `catalog_sha256` (the pinned catalog) and optional `page`,
`ui_locale` (interface hint sent as `locale`), `client` (`native` sends `response_language: es`)
and `tags`. The loader is `scripts/evaluate_corpus.py` (`load`, `validate`), reading the files with
the reader of `evals/schema.py`.

**Rules.** Cases are written by hand with real variation (register, regional Spanish, typos,
English); none is generated from a template. Paraphrases are evaluation inputs, never knowledge:
the only facts are the catalog's. The split is deterministic and keeps paraphrase groups
together, so a holdout question never has a paraphrase in dev: groups, ordered by
`sha256(family:group)`, join dev when that brings dev closer to 70 % of the family
(`assign_splits`; `scripts/evaluate_corpus.py` re-derives it for the corpus v1 cases, whose splits are
frozen; the v2 additions are split per family by the same rule with a `:v2` salt). Tune prompts and ranking on `dev`;
read `holdout` only to confirm.

**Baseline and ratchet (PVA-M2.6).** `scripts/retrieval_ratchet.py` writes the committed baseline
report (`evals/full/baseline/corpus-fixture.json`: counts per family, split, locale and behavior,
recall@3, recall@5, nDCG@5 and MRR overall, per split, per family and per input language, catalog
pin, no transcripts) and keeps `ratchets/retrieval.json`; `tests/test_retrieval_ratchet.py` fails
when any value drops below it, so values only rise (`--update` raises, never lowers). Metrics are
stdlib (`scripts/evaluate_corpus.py`). The spike with `ranx` 0.3.21 (MIT) on CPython 3.14.8
reproduced the baseline full-set nDCG@5 and MRR. Its recall@k measures the share of gold IDs
found, while this evaluator measures the share of queries with a hit. The spike pulled about
35 packages (numba, scipy, pandas, seaborn, matplotlib, pillow, ir_datasets), imported
in about 50 s and compiled for about 90 s on first use on a loaded host, and `pillow` (MIT-CMU) and
`llvmlite` (Apache-2.0 WITH LLVM-exception) are outside the `allow-licenses` list of the dependency
review, so it is not adopted; the paired significance test of the plan waits for a measured need.
The part B retrieval repair (`app/ai/evidence.py`, recall@5 >= 0.85) is a separate change.

**Fixture results are pipeline checks.** The fixture provider answers by lexical match. A
fixture run proves that the code path (session, streaming, validation, persistence, language
selection, notices) behaves; it says nothing about how `gpt-6-luna` answers. The production
model setting is `gpt-6-luna` with reasoning effort `medium` and `max_output_tokens` 4000
(reasoning tokens count toward that cap and are billed as output). The 2026-10-12 socket evaluation used both settings; the separate dev/holdout
corpus CLI phases below have not been executed with the real model.

**Four kinds of result.**

| Kind | Checks | Meaning in fixture mode |
|---|---|---|
| Gates | Stream grammar, catalog-valid references, https allowlisted URLs, answer rules, no price when stale, `payment_data_refused`, `contact_data_redacted` | Code-enforced; must pass in every mode (CI) |
| Language | `MessageOut.language` equals the expected `es`/`en`, or the `language_unsupported` notice for other languages (mixed-language and payment-refusal cases excluded) | Code-enforced (`app/domain/language.py` decides the reply language), so deterministic. CI asserts there are no accepted misses |
| Retrieval | Lexical rank of the evaluated turn | Decides whether ranking needs work (ADR-0002) |
| Behavior | Outcome (clarifying question, support route), grounding (expected passage referenced), forbidden behaviors by string heuristics | **None.** The fixture answers by lexical match, so its behavior flags are for inspection. Review live behavior flags by hand. The former manual `invented_policy` tag is now the `claims.policy` assertion |

**Historical findings (fixture, catalog `ae6d237`, API develop `07405d2`; superseded language issue explicitly retained).**

- Reply language: 284 of 285 checked cases as expected (272 Spanish, 8 English, 5 unsupported).
  The miss is `lang-016`, "Quanto custa o kit e como faço para comprar?": the detector returns
  `unknown` (the message shares "kit", "como", "para" with Spanish), so the visitor gets a Spanish
  answer instead of the unsupported-language note. This was corrected before the
  2026-10-10 baseline (`b27d35c`); the full-set gate expects zero misses.
  Keep this initial observation as history, not as an outstanding defect.

- In this historical baseline the model received the whole catalog, about 10.8K characters.
  The later exact-request packing correction may remove low-ranked optional passages when
  catalog, instructions, history, schema and protocol margin approach the unchanged 24KB bound.
  All structured products/resources and mandatory commercial policies remain present; citations
  are limited to passages actually sent. These historical recall scores do not validate that
  later packing behavior; its deterministic and real-model phases are recorded separately.
- Lexical recall@3 by family: age fit 0.93, follow-ups 0.89, product contents 0.85, price 0.83,
  comparison 0.81, delivery 0.80, refunds 0.80, printing 0.77, usage 0.67, typos 0.56,
  purchase 0.43, support 0.36, language family 0.33 (English questions alone: 0.17, because the
  catalog text is Spanish). Misses concentrate on paraphrases without shared
  words ("hablar con una persona" vs "Contacto"), misspellings ("reenbolso", "yego") and English.
  CI floors (0.75) cover only the families that already meet them; the others are reported.
- If the catalog grows past the evidence limit, re-run this corpus first: English and support
  questions are where lexical truncation would drop the right document.

**Live run (not executed; needs authorization).** Same gate as the conversations suite:

Use the bounded runner's `--phase dev`, then `--phase holdout`, with the same private state
path shown above. The native helpers are for separately authorized evaluations only and must
share one `--budget-state`; never create a fresh cap per phase.

Run `dev` first, adjust the prompt, then `holdout` once. Review every behavior flag by hand; a
heuristic flag is a prompt to read the answer, not a verdict.

## Socket matrix frozen on 2026-10-10

`evals/end_to_end.json` freezes 224 queries in 208 cases: 200 independent questions in
20 intent families, plus eight three-turn conversations. Spanish and English questions are
varied by intent, not counted as direct translation pairs. The manifest is development
evidence, not a reserved independent holdout. No questions or expected answers enter the
public catalog or runtime indexes.

```sh
uv sync --frozen
uv run python scripts/evaluate_end_to_end.py \
  --source-revision <exact-application-commit> \
  --output-dir /absolute/private/path/new-initial-run
```

The runner defaults to fixtures. Without `--live` it forces no provider key, disables
paid AI and avoids `.env.local`, even when key-file arguments or ambient credentials exist. It starts Uvicorn on loopback and uses real HTTP/SSE, session
cookies, Origin and CSRF. Each turn records HTTP/terminal outcome, first-content and total
latency, public evidence hash/ids actually sent, lexical ranking separately, final citations,
observed-language heuristics and exact restored-history comparison. Completed-request replay
checks that no new provider call occurs. Invalid Origin/CSRF and fresh-visitor isolation are
checked explicitly. Fixture token/ledger numbers are synthetic estimates, never an invoice.

Full synthetic answers and database state are private local artifacts (files0600, output
directory0700), outside Git. Existing output directories cannot be overwritten. Keep the
initial manifest, catalog and answer hashes before fixes; use a separate post-fix directory
and a separate variants manifest (`evals/end_to_end_postfix.json`: original224 plus12 new
queries, passed with `--manifest`). Inspect evidence and response relevance beyond exit status.

Initial application `b27d35c`, manifest SHA256
`9bcffa12162143c5dcc2a9e163ddf5a64ba9752e8a954b4580d257fecdf74758`:
224 queries, 223 fixture calls, one local abstention, zero structural flags, zero history
mismatches (final-message membership/equality check) and 35 heuristic language flags.
The post-fix runner additionally requires final-message position, unique ids, complete
user/assistant ordering and unchanged history after replay. Invalid Origin/CSRF returned403. Actual provider
cost was$0. Agent inspection of all224 synthetic final answers additionally found irrelevant
answers, incomplete comparisons, failed follow-up resolution and unrelated citations; those
are not captured by the structural score. No human review or live-model quality is claimed.

Known manifest annotation issue: `languages-10` asks in English to receive Spanish, but the
original expected metadata was annotated `en` from the UI locale. Preserve the frozen
manifest; report that error and use an explicit-`es` post-fix variant. Do not retrospectively
change the baseline or present improved flags as independent quality validation.

In that historical fixture baseline, the complete catalog fit and both comparison resources
were available even when the fixture mentioned only one. Later exact-request packing preserves
all structured resource metadata but may remove optional passages; immutable selected IDs bound
final citations. Low historical English lexical scores do not establish omitted model evidence. Vector and graph search are absent by design. Real-model commercial
accuracy, source entailment and tone now have dated agent-reviewed evidence; physical-device,
VPS and staged acceptance checks still gate activation. Legacy English replies remain supported
by the API; the native storefront now requests Spanish only.

## Explicit opt-in socket evaluation

Owner authorization on 2026-10-12 permits a bounded OpenAI evaluation; this procedure is not
storefront activation or a deployment. Only `gpt-6-luna`, reasoning `medium`, is supported.
The runner itself does not verify account availability, official prices, previous monthly
spend or owner authorization: the operator must verify those before dispatch.

```sh
uv run python scripts/evaluate_end_to_end.py --live \
  --manifest evals/end_to_end_postfix.json \
  --source-revision <exact-application-commit> \
  --key-file /absolute/private/pequeverso-eval.env.local \
  --budget-state /absolute/private/common-budget.sqlite3 \
  --output-dir /absolute/private/new-live-baseline
```

The environment file must be a regular, non-symlink mode 600 file outside the repository,
with `OPENAI_API_KEY`, `OPENAI_MODEL=gpt-6-luna` and `OPENAI_REASONING_EFFORT=medium`.
The shared budget directory must be mode 700; existing budget files must be mode 600.
`Envelope` and `BoundedProvider` enforce the shared immutable USD 1 envelope, USD0.011
reservations, conservative usage settlement, unknown-cost retention, Standard tier, no
SDK/adapter retry, no proxy trust and no fallback. The default remains 400 dispatched attempts.
The socket CLI accepts an explicit `--max-attempts` integer up to 650; it must match the
persisted ledger metadata on reopening and does not increase the USD cap. On 2026-10-13 the
owner separately authorized 650 accumulated attempts for the post-tool evaluation; the audited
migration retained the original 282 attempts, USD0.376257 conservative accounting and zero
unknown-cost attempts. Reuse that same ledger across phases, with the explicitly authorized
cap; never reset counts or costs, create a bypass ledger or expand authorization automatically.
The USD 10 project monthly authorization is separate from this stricter envelope.

All generations still enter through real loopback HTTP/SSE with session, Origin, CSRF,
idempotency, grounding, persistence and history checks. Provider overrides are isolated
local test composition, not production runtime configuration. Evidence records distinguish
retrieved catalog payloads from dispatched OpenAI attempts. Price safety follows the actual
evidence `price_status`; a stale snapshot is not made fresh by running the evaluator.

The 236-query postfix matrix contains the original224 plus12 development variants; it is
not an independent holdout. Freeze its manifest and application/catalog revision before
calling. One progress line per completed turn contains identifiers, counts and terminal
state only. Full answers, streamed partial events, evidence and usage receipts stay in a new
private directory. `answers.json` is atomically checkpointed per turn, `inflight.json` per
SSE event and `budget.json` after each turn; the external SQLite envelope persists reservation
before dispatch. Summary records missing turns and a safe stop reason even after an orderly
interrupt. A force-killed process may have only partial artifacts; never retry its uncertain
attempt automatically.

Live mode stops on a transport/application failure, missing usage, structural/history/replay
or authorization/isolation gate failure, interruption, or exhausted shared budget. A summary
with `stop_reason` makes the CLI exit nonzero. No generation is retried to obtain a green run.
Known token usage is reported separately from conservative accounting and the application
ledger; `actual_provider_usd` remains null in live mode because none is an invoice. Review
commercial correctness, citation entailment, usefulness and actual output language separately:
HTTP completion and automated heuristics do not certify response quality. Publish only reviewed
metadata; full private responses and credentials never belong in Git.

## Native Spanish post-adjustment evaluation

`evals/end_to_end_spanish_native_revalidation.json` freezes 53 development queries: 25
unchanged baseline cases plus 20 new variants (45 cases, including follow-ups). Original case
annotations stay intact; `reply_policy` and `policy_expectations` express the new native
Spanish requirement separately. This is post-adjustment development evidence, not a holdout.

```sh
uv run python scripts/revalidate_end_to_end.py \
  --manifest evals/end_to_end_spanish_native_revalidation.json \
  --baseline-manifest /absolute/private/original/manifest.json \
  --previous-run /absolute/private/baseline-continuation \
  --key-file /absolute/private/pequeverso-eval.env.local \
  --budget-state /absolute/private/common-budget.sqlite3 \
  --output-dir /absolute/private/new-spanish-revalidation \
  --source-revision <exact-application-commit>
```

The helper requires an original baseline of at least200 queries, exact equality of repeated
cases and the already-used shared ledger before reading the key. It refuses a stopped ledger,
new cap, overwrite or symlink. Native messages and replays use `locale: "es"` and
`response_language: "es"`. Every turn must have exactly one completed replay message identical
to the original final message and unchanged HTTP history, with no new generation. A negative
control proves that an incorrect replay with otherwise valid history stops evaluation.

The initial baseline only replayed each case's final turn (219 HTTP replays), not every
intermediate turn; it verified235 histories, with one additional terminal completion checked
offline after interruption. The later53-query run checks history and replay for every turn.
Original artifacts remain untouched. Full responses and usage receipts stay private.

The final14-query matrix uses the same helper with
`--manifest evals/end_to_end_final_quality_revalidation.json` and
`--previous-run /absolute/private/spanish-native-post-adjustment`, retaining the same original
baseline manifest and shared budget state. It repairs the six recorded quality observations
without mutating either preceding run. See the dated report for results and actual code revisions.

## Optional official platform evidence (2026-10-13)

The optional official-source increment has deterministic mocked-source tests and a separately
frozen real-model development matrix. The earlier 303-query evidence predates it. Its initial
203-request phase halted safely on a follow-up context gate; original results remain unchanged.
The subsequent 74-request phase and final seven targeted regressions are documented in the
[post-tool report](../verification/post-tools-2026-10-13.md), including semantic findings and the
limited introductory external excerpts actually sent. These phases are not independent holdouts.
The initial 400-attempt/USD 1 envelope retained 282 prior attempts; the owner explicitly authorized
650 accumulated attempts on 2026-10-13 without changing the USD 1 cap. No count reset or bypass
ledger is allowed. Public article reads are not paid model evaluations, and fixture runs cannot
certify model tone, conversion or semantic citation support.

## Validated provisional content (2026-10-13)

A confirmed fixture HTTP/SSE reproduction exposed a false $999 price before final replacement;
the original receipt remains intact. Regressions now cover character-split prices, normalized
markup, source-scoped refund claims, action/outcome claims, early valid streaming, terminal
remainder, history/replay/isolation and cancellation/deadlines. Lifecycle gaps introduced by the
new terminal-tail yield were caught during independent review and covered before integration:
known usage must settle before that yield, while cancellation/deadlines must be checked on both
sides. These are deterministic fixture checks, not a real-model quality result.

API `first_delta_ms` measures the first actually emitted checked fragment; a final-only
replacement with no preceding valid prefix reports null. The socket evaluator preserves the
historical `first_content_seconds` meaning (first delta received) and adds
`first_visible_content_seconds`: first nonempty delta or authoritative `message.completed`
content received. It measures client receipt, not provider token timing, browser paint or the
later `run.completed` marker. Historical reports are not rewritten. The frozen real matrix
remains evaluation input only; no questions are indexed and no new paid attempts are implied.

The follow-up catalog-only fixture audit found a false 30-day guarantee could reach both
checked deltas and the final answer when optional web evidence was absent. The same existing
policy recognizer now runs regardless of that evidence. Its narrow negation handling also
rejects positive reminders ("No olvides…" / "Do not forget…") about unsupported guarantees,
while preserving honest denials and the published seven-day window. Canonical fixture guards
include the false window; frozen real matrices and historical checkpoints are unchanged.

## Streaming UX limits (PVA-M5.1)

Two lanes assert how the stream feels, with different clocks:

- **Fixture lane (nightly load, `tests/load/sse_load.py`).** Besides `ttfe` (first event of any kind,
  which is `run.started`), the report carries `ttfd_seconds`: time to the first `message.delta`, or
  to `message.completed` when no delta was shown. The gate is p95 below 2.5 s (the assistant-quality plan's starting value) and every completed run must contribute a sample; the inter-event gap
  gate (p95 below 0.5 s) and the scorecard (`ttfd_p95_seconds`) follow the same report. Reports from
  before this change have no `ttfd_seconds` and read as unmeasured, never as zero.
- **Live lane (`scripts/evaluate_end_to_end.py`, spend-gated).** Each turn result carries
  `streaming_ux` from `evals/streaming_ux.py`: first visible text under 8 s and no silence of 6 s
  or more between data events, with `findings` naming any miss. The limits are generous starting
  points; the first authorized live pass^3 records the measured baseline and then they ratchet.
  The evaluator only records the verdict; no live run was made for this change.

## Offline acknowledgment of a known-usage interruption

A resource-window interruption is not a provider failure or permission to retry. After preserving
the original run and independently reviewing its accounting, the operator may explicitly call
`Envelope.acknowledge_known_interruption` on the same private ledger. It accepts only one active
`interrupted` stop, exact attempt/spend counts, zero pending usage, remaining budget and exact
code/../verification/new-phase-manifest hashes. It takes the stable ownership lock and an immediate
transaction, verifies the effective allowance and its historical audit prefix, and appends one
`gate_resolutions` record. Every original stop, attempt, settlement and allowance row remains.

Authentication, provider, unknown-usage, case-gate and budget stops are ineligible. Changed counts,
multiple active stops, invalid hashes, a concurrent owner or repeated acknowledgment fail closed.
The method never clears unknown costs, raises ceilings, performs a call or resumes a run. Any
subsequent phase needs its own frozen selection, reviewed results and current owner authorization.
This source procedure does not claim that a real ledger acknowledgment occurred.

## Second audited event: 1600 attempts, the same USD 6

The owner's separate 2026-10-18 authorization permits an accumulated 1600 attempts with the
same USD 6 envelope and USD 10 monthly project limit. This does not reset any accounting or
make calls. The fixed offline `inspect-followup` / `extend-1600-6-usd` actions require the
previous audit SHA, an exact private snapshot and new owner/source/manifest provenance. Root
operates only after the prior phase ends, pending usage is zero and active stops are
independently reviewed. The single narrow attempt-limit case below is explicit, not automatic.

The second event uses a separate append-only table: the first audit, legacy 650/USD 1 rows
and CHECK constraints remain byte-for-byte intact. The final SHA opener verifies both linked
events and both historical prefixes under the reservation transaction. Earlier audit hashes
and stale objects fail closed after this transition. The target is only 1600/USD 6; constructors
retain their 400/USD 1 defaults and 650 attempt bound. Fresh raised ledgers, repeated or
out-of-order events, tampered prefixes, changed snapshots, pending usage, ineligible active stops and
concurrent owners are rejected. Errors before commit roll back the second event completely.

Use `inspect-followup --budget-state ... --previous-audit-sha256 ...` to record the exact
snapshot privately, then `extend-1600-6-usd` with that same previous hash and the existing
`--expected-snapshot`, `--authorization-ref`, `--authorization-sha256`, `--source-revision` and
`--manifest-sha256` arguments. Retain the final audit SHA for the existing live CLI opener.
Hashes bind operator evidence, not a cryptographic grant or proof that a future paid phase is
authorized. These source changes do not claim a real second migration or evaluation occurred.

If the original phase finished at exactly 1100 attempts and its preflight recorded the sole
active `budget_or_attempt_limit` stop, the second event may acknowledge only that attempt
ceiling when usage is fully known and `spent + next reservation <= USD 6`. A monetary ceiling,
any other or additional stop, a different count or pending usage remains blocking. The same
transaction appends a `gate_resolutions` row linked to the new owner-evidence hash, source and
manifest, then seals the second audit prefix including that resolution and its status rowid.
Both additions roll back together on failure; original status/accounting/audit rows stay intact.
This grants no extra dollars and performs no automatic request or retry.

## Third audited event: 2100 attempts, the same USD 6

The owner's separate 2026-10-19 approval permits accumulated 2100 attempts with the same USD 6
and monthlyUSD 10 limits. Source implementation does not perform a migration or make calls.
The fixed offline `inspect-final-format` / `extend-2100-6-usd` actions require the exact second
audit SHA, current private snapshot and new owner/source/manifest provenance. Root alone operates
on the existing ledger after all users stop. The third event requires zero pending usage and no
active stop; it cannot clear even an attempt-limit stop. Unknown usage and failed phases remain
blocking, with every original row and earlier audit preserved.

A separate append-only version 3 audit records only the1600→2100 transition. It seals the entire
existing accounting/status/resolution prefix and both prior event bytes. No limits, CHECK
constraints, costs, attempts, statuses or prior events are updated. Opening the latest SHA
rechecks all three linked events under each reservation transaction; stale objects and previous
hashes fail closed. Constructors keep the original 400/USD 1 defaults and 650 ceiling. Changed
caps, missing/repeated/out-of-order events, altered history/snapshots, active owners, pending
usage and any active stop are rejected. A precommit failure rolls back the entire new event.

Use `inspect-final-format --budget-state ... --previous-audit-sha256 ...` for the exact private
snapshot, then `extend-2100-6-usd` with that same hash and existing provenance arguments. Retain
the latest audit SHA for the existing live opener; do not change numeric CLI legacy limits.
Owner approval, operator proof, current accounting and a fresh resource GO are separate gates.
The closed 245-turn proposal requires at most 504 new SDK attempts including all index/query
embeddings and generations. It is not a retry allowance or promise of completion under USD 6;
unknown usage, money, attempt and deadline gates still stop before a new request.
