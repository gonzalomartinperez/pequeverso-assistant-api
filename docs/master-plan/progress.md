# Progress log — pequeverso-assistant-api

Updated only at milestones (ecosystem 3A). Append a new section per milestone; never rewrite history. A new session reads `RESUME.md` first.

## M0 — Plan written (pending merge to develop)

| Field | Value |
|---|---|
| Milestone | M0 Plans merged (the docs-only PR of `docs/master-plan/` into `develop` is the exit action) |
| Date | 2026-11-09 |
| develop SHA at baseline | `6912579245506bbd60f745243905ce4974dfbfe9` (merge of PR #98, 2026-10-19); `origin/main` `e3e69960472b68c2ae8955e720c81893a2138803` |
| Checkpoint tag | `checkpoint/M0` after the plan PR merges (owner-approved push) |

### Scorecard snapshot (planner estimates, provisional until the M3 independent re-score; `scorecard.md`)

| Lens 1 | D1 | D2 | D3 | D4 | D5 | D6 | D7 | D8 | mean |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Baseline | 88 | 80 | 72 | 72 | 70 | 55 | 72 | 65 | 71.8 |

| Lens 2 (API mapping) | P1 | P2 | P3 | P4 | P5 | P6 | mean |
|---|---:|---:|---:|---:|---:|---:|---:|
| Baseline | 80 | 85 | 62 | 78 | 85 | 85 | 79.2 |

Lens 3 (assistant messaging for CRO): 80.

### Measured baseline (develop `6912579`, details in `audit.md`)

1,698 tests passed, 45 skipped; line coverage 84.95%, branch 76.5% (local, services absent); mypy strict 0 errors; ruff 0 on the current rule set (1,331 findings on the ecosystem families); 19 functions above complexity 10 (max 36, `create_app`); Trivy: 1 CRITICAL (`certifi 2026.7.22`, GHSA-6q48-6c7w-9gw2) and 51 HIGH, all base-OS; recall@3 0.689 and recall@5 0.737 overall, English 0.167 (6 cases), out-of-scope 0.00, support 0.364, stale-data 0.40, purchase-process 0.429; real-model review 195 of 245 turns acceptable (0 P1, 4 P2).

### What changed

Only `docs/master-plan/` is added (planning). No code, deploy, spend or production change.

### Next item

**PVA-M1.2 — P0 certifi.** Replace `.github/dependabot.yml` with the weekly multi-ecosystem group, close the 8 stale `dependabot/*` branches with a pointer, have the owner switch Dependabot security updates off. certifi is fixed by the manual PR `fix/deps-certifi` (certifi `2026.10.18` only), opened by 2026-11-11 and merged by 2026-11-13; the first weekly PR follows on Monday 2026-11-16 09:00 America/Argentina/Buenos_Aires. Then M1.4 (`ci.yml` and `ci-gate`).

### Known issues

- Dependabot currently opens several PRs and has 8 remote branches; the 7-day critical SLA for certifi ends on 2026-11-16 (manual PR by 2026-11-13).
- Local coverage understates PostgreSQL adapter coverage (service-gated tests); the combined value is unknown until M2.3.
- No live model evidence exists for `develop`; the last real runs used the 2026-10-18 and 2026-10-19 sources.
- `AGENTS.md` still says `main` is the default branch and requires the check named `checks`.
- `docs/reference/evaluation.md` case counts are stale (see `audit.md` P2-3).

### Pending owner decisions

none: all PVA decisions are resolved by delegation (README section 6). Owner inputs (3, the only ones): (1) the one-time 20% spot-check of judge labels (DR-05, about 1 h); (2) owner-only repository and release actions: applying the ruleset requiring `ci-gate`, private vulnerability reporting on, Dependabot security updates off, GitHub App or PAT for release-please, merging the weekly Dependabot PR, the release-please PR and the promotion to `main` (M7); (3) the standing per-run authorization before any live or paid run, including the VPS purchase and activation (MV; DR-04 caps apply).

## M1 — Foundation (agent work merged; checkpoint pending)

| Field | Value |
|---|---|
| Milestone | M1 Foundation: every task merged or parked; `checkpoint/M1` is tagged by the orchestrator after verification |
| Date | 2026-11-14 |
| develop SHA | `cad7f5b1613a3f4f1a6b48ae6adeaf0caad500f0` (merge of PR #127) before this docs PR |
| Standards | `engineering-standards` v1.0.0 (`1f33be46bcb95f42f550f74608bc679cae5575ad`), `standards.lock` |

### What changed

| Task | PR | Result |
|---|---|---|
| PVA-M1.2 | #116 | certifi 2026.10.23 on develop (GHSA-6q48-6c7w-9gw2 fixed there); single weekly multi-ecosystem `dependabot.yml`; security-update PRs off, alerts on (verified) |
| PVA-M1.3 | #124 | classifier and `pull_request_target` workflow retired (about 750 lines); `deps-weekly-guard` caller; `tests/test_dependabot_config.py`; skill `api-review-weekly-dependencies` |
| PVA-M1.4 | #126 | `ci.yml` with `classify`, `.github/ci-profile.json`, shared docs and security jobs, `ci-gate`; `checks` kept as an alias until the ruleset switch; markdownlint and lychee green |
| PVA-M1.5 | #120 | pytest-xdist and pytest-randomly, `unit`/`services` lanes, `pyyaml` and `types-PyYAML` declared |
| PVA-M1.6 | #125 | Scorecard, daily vulnerability job (tracker issue #123), read-only settings check; CodeQL default setup enabled |
| PVA-M1.7 | #122 | hadolint, container-structure-test, dockle, CycloneDX SBOM artifact, Grype gate, reproducibility check; base Python 3.14.10 (liblzma5 pin dropped, zlib1g pinned until the base ships it) |
| PVA-M1.8 | #127 | community files and hooks from the standard (drift-checked), CONTRIBUTING (absorbs `docs/engineering-standards.md`), CODEOWNERS, justfile, retired-domain test, AGENTS workflow wording |
| PVA-M1.9 | #121 | `.agents/skills` canonical, metadata, trigger stubs, validator and tests |
| PVA-M1.11 | #118, #124 | ADR-0012, ADR-0015, ADR-0016 |
| Carry-overs | #119 | owner decisions (OD-76) and README template resynced; "daily job notifies" wording already followed OD-75; Biome not applicable (no `package.json`, PVA-D2b) |

Parked: PVA-M1.1 (E2 sandbox observation Monday 2026-11-16), PVA-M1.10 (release-please needs an owner GitHub App).

### Exit criteria evidence

- develop green on the full profile: every merge ran all jobs (push runs always run everything); last PR run all green including `ci-gate`.
- Weekly PR: configured and tested on develop; not observable yet (Monday 2026-11-16) and only effective once the config reaches `main` (see Known issues).
- Image builds reproducibly with SBOM: two consecutive `identical manifests` results (run 43556888072 and its re-run), SBOM artifact `sbom-app-cyclonedx`, 0 fixable High or Critical with one tracked, expiring ignore (CPython 3.14.11 unreleased, issue #123, expires 2026-12-14).
- CI durations (latest green PR run): classify 18 s, static 56 s, database 182 s, container 176 s, gate 15 s; job critical path about 4.5 min, wall time 8.8 min with runner queueing. The 10-run p50 for PVA-M1.5 and the docs-only budget are still to be measured.

### Known issues

- **GitHub reads Dependabot config, scheduled workflows, `workflow_dispatch` and `pull_request_target` from the default branch `main`** (PVA-D17). Until M7 or an owner-authorized hotfix: Dependabot keeps the old multi-PR config (first run Monday 2026-11-16 06:00 ART), the old classifier still runs on PRs, and `deps-weekly-guard` (schedule), `vuln-daily`, Scorecard and `drift` (schedule) do not run.
- Dependabot alert #1 (certifi) stays open because `main` still has certifi 2026.7.22.
- `.python-version` stays 3.14.8 (local uv 0.12.10 cannot install 3.14.10); the image runs 3.14.10.
- The Dependabot group is `weekly-all`; the standard name is `weekly` (drift warning only).
- HEALTHCHECK calls `/health/ready`; the plan text says `/health/live` (left unchanged, liveness semantics are out of M1 scope).
- Bytecode is compiled with one sorted `compileall` (`UV_COMPILE_BYTECODE=0`) for reproducibility, a justified deviation from ecosystem 8.2.

### Owner inputs needed

1. Authorize a hotfix to `main` limited to `.github/dependabot.yml` (and optionally the guard and scheduled workflows), before Monday 2026-11-16 06:00 ART, or accept several Dependabot PRs until M7.
2. Apply the `ci-gate` ruleset (`engineering-standards/scripts/apply-rulesets.sh --flow release`, dry run first), then remove the `checks` alias.
3. Enable private vulnerability reporting (SECURITY.md relies on it).
4. GitHub App or token for release-please (PVA-M1.10).

### Next item

PVA-M1.1 after the Monday observation (update ADR-0016), then M2 starting with PVA-M2.1 (ruff migration) once `checkpoint/M1` is tagged.

## M2 — Quality net (agent work merged)

| Field | Value |
|---|---|
| Milestone | M2 Quality net: every task merged |
| Date | 2026-11-15 (last M2 merge #144); M2.6 part B merged 2026-11-21 (#151) |
| Checkpoint tag | `checkpoint/M2` by the orchestrator |

| Task | PR | Result |
|---|---|---|
| PVA-M2.1 | #129, #130 | ruff format at 100 columns; ecosystem families with a legacy ratchet (`ratchets/ruff.json`) |
| PVA-M2.2 | #132 | import-linter contracts, complexity ratchet (19 functions), vulture |
| PVA-M2.3 | #136 | branch coverage floors, diff-coverage gate |
| PVA-M2.4 | #133, #134 | golden set v1 (60 items), schema v2 loader, grader registry |
| PVA-M2.5 | #138 | cassette replay at the provider port, golden gate in CI |
| PVA-M2.6 | #146, #151 | full set v2 (318 items), audited qrels, baseline, retrieval ratchet; repair steps 1 and 2 (Spanish folding, curated query lexicon): recall@5 0.730 to 0.880, holdout 0.757 to 0.843 |
| PVA-M2.7 | #142 | red-team pack mapped to OWASP LLM |
| PVA-M2.8 | #135 | ten Hypothesis properties, `ci` and `nightly` profiles |
| PVA-M2.9 | #140 | mutmut lane with a module ratchet (PR floor 60%) |
| PVA-M2.10 | #139, #144 | security matrix, fault injection, SSE conformance; oasdiff gate, Schemathesis, stateful links |
| PVA-M2.11 | #137 | Locust SSE load harness, nightly |
| PVA-M2.12 | #141 | `scripts/scorecard.py` and the nightly quality workflow |
| PVA-M2.13 | #131 | prompt lock per `PROMPT_VERSION` |
| PVA-M2-X | #145 | assistant v2 scaffolding with red memory tests |

## M3 — Phase A polish (agent work merged; checkpoint pending)

| Field | Value |
|---|---|
| Milestone | M3 Phase A polish: every task merged or parked; `checkpoint/M3` is tagged by the orchestrator after verification |
| Date | 2026-11-21 |
| develop SHA | `2675e7d` (merge of #151) plus the docs PRs #156 and #159 before #160 |

| Task | PR | Result |
|---|---|---|
| PVA-M1.1 (carried) | #152 | ADR-0016 records the observed weekly Dependabot run: one `weekly-all` PR at 09:24 ART on Monday, superseded by Dependabot itself, never two open; default branch is now `develop` |
| PVA-M3.1 | #154 | contract revision 1.6: analytics ingest in `openapi.json`, new `openapi.internal.json` (health, ops), oasdiff gate over both specs; ingest example kept apart from the pinned analytics source set |
| PVA-M3.2 | #149 | `LOG_STREAM`; CLIs log to stderr; third-party records below WARNING counted; `prompt_version` on terminal runs; only server-generated request ids logged; `Clock` injected; AST test for wall-clock calls |
| PVA-M3.3 | #148 | `/healthz` and `/readyz` with `version` and `schema_version`; generated `contracts/env.schema.json`; HEALTHCHECK on `/healthz`; ADR-0019 |
| PVA-M3.4 | #153, #155, #156, #158 | ADR Confirmation sections, ADR-0013 (RFC 9457 mapping, table tested) and ADR-0014; Diátaxis layout with a link guard; README on the template with the README check on; generated evaluation numbers with a `--check`; rewritten `ci.md` and `dependency-updates.md` |
| PVA-M3.5 | #151, #157 | per-family recall@5 at or above the M2 baseline; eight catalog content gaps as owner questions in `docs/explanation/business-questions.md` |
| PVA-M3.6 | #160 | first independent re-score, `scorecard.md` section "M3 independent re-score (2026-11-21)" |
| PVA-M3.8 | #159 | every operation of revision 1.6 documented with examples validated against the specs |

Parked: PVA-M3.7 (real golden cassettes and a live pass^3 need the owner's authorization and spend).

### Exit criteria evidence

- **P0 and P1:** P0-1 closed. P1-2 and P1-6 closed. P1-1 is partly closed: the golden gate runs in CI, but language and purchase-process recall stay below 0.70 and there is no live gate. P1-5 is mostly closed; image provenance and publication are scheduled for M7. P1-3 (complexity) is deferred to M4 by the plan. P1-4 (85% coverage floor) is deferred to PVA-M4.12, at the M4 exit. Source: the independent re-score.
- **First re-score recorded:** Lens 1 mean 80.8, Lens 2 mean 86.3, Lens 3 84 (`scorecard.md`).
- **No regression against the M2 ratchets:** retrieval raised; ruff, complexity, coverage and golden ratchets hold; the mutation PR floor passed on the changed `evidence.py`; `contracts.export --check` and `docs_numbers --check` green.

### Known issues

- `ratchets/mutation.json` has no recorded per-module scores (`modules: {}`). The PR floor applies, but the M2.9 baseline record is missing. To fix early in M4: record it from the weekly full-scope run.
- ADR numbering shifted. ADR-0018 is release tagging (M1.10) and ADR-0019 is the health aliases, so the plan's M4 ADR for the SQLite fixture profile (PVA-D12) takes the next free number.
- Recommendation for PVA-M4-X: in fixture mode, decline and no-information answers often lack the support link (`docs/explanation/business-questions.md`). A `validate_final` rule could attach it in code; confirm on the live lane.
- The ingest spec does not document the `Origin` header or the route/section pairing, and Schemathesis reaches only the disabled-channel 404 for ingest (#154 follow-ups).
- The local commit guard reads gitleaks' default rules, not `.github/gitleaks.toml`, so merge commits that touch manifest digest lines trip it. Prefer a rebase on unpushed task branches.

### Owner inputs needed

1. Authorize and fund PVA-M3.7: record real golden cassettes and run the first live pass^3.
2. Answer the catalog content questions 8 to 15 in `docs/explanation/business-questions.md`.
3. Still open from M1: private vulnerability reporting; merging the weekly Dependabot PR (#150). The `develop` ruleset already requires `ci-gate` (read 2026-11-21), so the `checks` alias job can be retired in M4.

### Next item

M4, starting with PVA-M4.1 (split `create_app`) once `checkpoint/M3` is tagged. Record the mutation baseline first.

## M4 — Architecture and typing (agent work merged; checkpoint pending)

| Field | Value |
|---|---|
| Milestone | M4 Architecture and typing: every task merged or parked; `checkpoint/M4` is tagged by the orchestrator after verification |
| Date | 2026-11-22 |
| develop SHA | `9236c9d` (merge of #188) before this docs PR |

| Task | PR | Result |
|---|---|---|
| PVA-M4.1 | #162 | `create_app` (36) and `lifespan` (12) split into `wiring.py`, `lifespan.py`, `routes.py`; composition helpers stay in `container.py` because tests patch that namespace |
| PVA-M4.2 | #163 | `fail_closed` (29) as an ordered table of 22 rules, one test per rule |
| PVA-M4.3 | #165, #170 | `_ModelRun.events` (17) and `ChatService.start` (29) as named steps; `log.exception` kept for unexpected errors (Codex adversarial finding) |
| PVA-M4.4 | #166 | `finalize` (21) and `check_content` (13) as stages |
| PVA-M4.5 | #164 | analytics router and report validators below 10 |
| PVA-M4.6 | #167, #168 | the remaining nine functions below 10; `ratchets/complexity.json` is empty |
| PVA-M4.7 | #173 | import-linter authoritative: 11 contracts (new `acyclic_siblings`), empty baseline, a negative fixture per contract, grimp visibility check; the AST guard keeps the third-party allowlist (recorded deviation), SQL and Cypher placement and classification (ADR-0011) |
| PVA-M4.8 | #161 | `.mts` analytics pointer test, Node pin in `.nvmrc`, non-blocking Node 26 lane (`compat.yml`) |
| PVA-M4.9 | #169 | ADR-0020: the SQLite fixture profile stays; the ledger-extension script retires on owner confirmation |
| PVA-M4.10 | #171 | non-blocking Python 3.15 lane; Pyrefly stays report only (82 findings against strict mypy 0) |
| PVA-M4.11 | #172, #175 to #177, #182 to #188 | ruff legacy ratchet 0 (from 615), no legacy per-file ignores left; justified per-file ignores live in `pyproject.toml` |
| PVA-M4.12 | #178 | 165 tests; combined branch coverage 89.32% (floor 85), static 85.39% (floor 82) |
| PVA-M4-X | #174, #180, #181 | prompt prefix byte-stability; `MemoryStore` port, in-memory adapter, `Flags` port, all flags off (ADR-0021; the M2-X memory tests are green); block builder from the catalog (`blocks_v2` off). Guarantee-window validator parked (see below); graph-node restructure moved to PVA-M5-X |
| Carried | #179 | mutation baseline per module recorded (`ratchets/mutation.json`) |

Parked:

- **PVA-M4-X guarantee-window validator** (branch `chore/pva-m4x-guarantee-validator`, not merged). Two Codex attempts and two independent reviews. The second review still found false positives (baby ages in months, "bebés desde los 6 meses", replaced whole answers) and a negation bypass ("Si quieres tienes 30 días de garantía" accepted). A regex gate over free Spanish text that replaces visible answers is too brittle for M4. Recommendation: in M5 or M6, drive it from the golden and full sets with the live lane (spend-gated) or from structured guarantee references; keep the eval grader `guarantee.days` as the check until then.
- **PVA-M4-X graph nodes of section 7.1** (`guard_input`, `route`, parallel legs, `finalize_blocks`, `memory_propose`). They depend on the blocks wire contract and the memory consent record, so they land with PVA-M5-X; the one structured call, ADR-0003 and ADR-0008 are unchanged.
- **Node 26 flip** (OD-77, E10): needs two weeks of green `compat` runs; eligible 2026-12-06.

### Exit criteria evidence

- **Guards enforce with an empty baseline:** `lint-imports` 11 kept, 0 broken, no `ignore_imports` (test-enforced); `ratchets/complexity.json` has no functions; `ratchets/ruff.json` total 0 and `ratchets/ruff-legacy.toml` empty; negative fixtures fail each contract.
- **0 type errors:** `uv run mypy` (strict) reports no issues in 148 source files.
- **Contract cross jobs:** `contracts.export --check` and the oasdiff gate green on every PR; descriptions-only contract regeneration in #172 (non-breaking). The consumer repositories have no workflow named for the assistant contract; they keep snapshots and refresh deliberately.
- **CI:** every merged PR passed `ci-gate`; compat lanes (Node 26, Python 3.15) passed their test steps on develop (runs 44973943289, 44973663631).

### Known issues

- Locally (WSL, shared machine, load 25 to 55) `test_runtime_shutdown`, `test_cleanup_drain_cannot_spin_before_done_callbacks_run` and `test_real_composition_deadline_covers_initial_slow_receive` time out, on unmodified develop too; green in CI.
- The local commit guard reads gitleaks default rules; `.gitleaksignore` (#172) lists the two manifest digest lines it misreads.
- `.github/workflows/compat.yml` runs on pushes to develop; scheduled workflows still read `main` until M7.
- Mutation floors below the weekly target 75: answers 63, language 66, knowledge 69, visitor_context 69, budget 72, page_claims 72, output 74 (PVA-M6.1).
- A janitor process removed an idle task worktree during this run; commit early in task worktrees.

### Owner inputs needed

1. Confirm that the 2026-10 private evaluation ledgers are closed, so `scripts/extend_evaluation_envelope.py` can retire (ADR-0020).
2. Still open: PVA-M3.7 (real golden cassettes and a live pass^3, spend), catalog questions 8 to 15 (`docs/explanation/business-questions.md`), private vulnerability reporting, the weekly Dependabot PR, DR-07 legal review before memory can be enabled.

### Next item

M5, starting with PVA-M5-X (contract revision 1.7: blocks, progress, capabilities; it absorbs the parked graph nodes) once `checkpoint/M4` is tagged.
(Superseded by the M5 section below.)

## M5 — API and conversational UX (agent work merged; checkpoint pending)

| Field | Value |
|---|---|
| Milestone | M5 API and conversational UX: every task merged or parked; `checkpoint/M5` is tagged by the orchestrator after verification |
| Date | 2026-12-05 |
| develop SHA | the merge of the last M5 docs PR |

| Task | PR | Result |
|---|---|---|
| Container gate (unblocker) | #193 | `libc6` and `libc-bin` pinned to `2.41-12+deb13u5` beside the zlib1g pin; the Grype High gate was failing every PR |
| PVA-M5-X (part 1) | #192 | contract 1.7: typed `blocks` on `message.completed` (header `X-Assistant-Blocks` and `FLAG_BLOCKS_V2`), `capabilities` on the session, `blocks.schema.json` published, ADR-0022; a card never carries a price the legacy entry lacks |
| PVA-M5-X (part 2) | #195 | opt-in `run.progress` events (header `X-Assistant-Progress` and `FLAG_PROGRESS_EVENTS`), dropped without a sequence number otherwise; `run-progress.schema.json` published |
| PVA-M5.1 | #194 | `ttfd_seconds` (time to first visible text) in the nightly load with a p95 gate and scorecard metric; `streaming_ux` verdict per live turn |
| PVA-M5.3 | #196 | error catalogue (16 codes) and event catalogue (7 events) with examples; a test keeps them equal to the code |
| PVA-M5.4 | #197 | consumer parity: legacy clients see the 1.6 stream with every flag on; private and analytics artifacts pinned to their 1.6 digests; handoffs written |

Review chain for each code PR: the reviewer subagent plus a Codex second opinion; every finding reproduced before acting. Notable catches: the OpenAPI `MessageOut` collapsing to a bare object, a price drifting between a card and the legacy entry, citation excerpts mentioning a price, six lifecycle tests that read raw run events, example sequence numbers, a client checkpoint write counted as server silence.

Parked:

- **PVA-M5-X feedback endpoint.** Needs a content-free table in both storage profiles (SQLite migration 003 and a PostgreSQL private-schema migration with its role grants and restore fixture) and an ownership check through the run store. Reasons and values are already specified (`up` or `down`; `incorrect`, `outdated`, `unhelpful`, `other`, `none`). `capabilities.feedback` stays false until it ships, so no client can show a control that does nothing.
- **PVA-M5-X memory endpoints** (read, confirm one fact, forget) and the consent record. They depend on where the consent record lives and on the DR-07 review (ADR-0021 open question). `capabilities.memory` stays false; the in-memory port and its isolation tests stay as they are.
- **PVA-M5-X graph nodes** of section 7.1 (`guard_input`, `route`, parallel legs, `finalize_blocks`, `memory_propose`) and the guarantee-window validator. They only pay off once memory and web legs exist, and the one structured call (ADR-0003, ADR-0008) is unchanged; the eval grader `guarantee.days` stays the check.
- **PVA-M5.2** conversational polish through the prompt gate needs live runs (spend). Recorded as out of scope for now.
- **Independent M5 score** is taken at M6 with the full re-score.

### Exit criteria evidence

- Contract 1.7 is additive: `contracts.export --check` and the oasdiff gate were green on #192 and #195; the consumer parity test pins the 1.6 digests of the private and analytics artifacts.
- Every error and stream event has a documented example (`tests/test_contract_documentation.py`).
- Time to first delta and inter-event gaps are asserted in the nightly load and recorded per live turn.
- Roadmap exit (P1, P2, P4, P5, P6 at 95, P3 at 90) is not scored here; see the M6 re-score.

### Handoffs (other repositories, opened by their own leads)

- Storefront: refresh the pinned snapshot; teach its SSE validator `run.progress` before sending `X-Assistant-Progress`; render blocks before sending `X-Assistant-Blocks`. A read-only run of its validator over the 1.7 examples passes except the opt-in progress transcript.
- Backoffice: no refresh needed (ops artifacts byte-identical to 1.6).

### Known issues

- `contracts/manifest.json` digest lines trip the local gitleaks default rules; each regeneration may need a new fingerprint in `.gitleaksignore` (CI allowlists them in `.github/gitleaks.toml`).
- The first nightly with the `ttfd` gate has not run yet.

### Next item

M6, starting with PVA-M6.1 (mutation floors at target), once `checkpoint/M5` is tagged. The M5 parked items above are candidates if their blockers clear.

## M6 — Excellence verified (agent work merged; checkpoint pending)

| Field | Value |
|---|---|
| Milestone | M6: tasks merged or parked; `checkpoint/M6` is tagged by the orchestrator after verification. The two consecutive green nightly scorecards have not run yet |
| Date | 2026-12-05 |

| Task | PR | Result |
|---|---|---|
| PVA-M6.8 | #199 | OD-53 grep test over tracked files; allowlist is the five planning files by exact path |
| PVA-M6.7 | #200 | README on the template with the 1.7 features, contract doc fixes, repository description and topics drafted in `repo-metadata-draft.md` (awaiting owner approval; `gh repo edit` not run) |
| PVA-M6.6 (in repo) | #201 | `release-candidate` workflow (OCI archives with provenance mode=max and SBOM for API, PostgreSQL 18 and Neo4j 5.26, verified digest, `release-candidate.json`, artifacts only, no push), `promtool check rules`, secrets inventory (names only) with SOPS template, Coolify handoff template (`apply_enabled: false`), day-one runbook |
| PVA-M6.1 | #202 | tests that kill survivors; full run 47503290217: all 18 scoped modules at or above 75 (page_claims 75.61); floors raised in this docs PR |
| Flake and image gate | #203 | `test_actual_export_header_stall...` made deterministic (200 of 200 local runs under load); OpenSSL pinned to 3.5.10-1~deb13u1 after the Grype High gate failed every PR |
| Rollback rehearsal | #204, #205 | revert of #199 merged green, re-applied by reverting the revert, merged green; steps in `docs/how-to/rollback.md` |
| D7 SLOs | #207 | `docs/reference/slo.md`, burn-rate recording rules and alerts, test tying alerts to SLOs |
| PVA-M6.4 | this PR | independent re-score in `scorecard.md` |

Parked: PVA-M6.2 (owner labels, DR-05), PVA-M6.3 (live full-set run, spend DR-04), PVA-M6.5 (two nightly scorecards: the last scheduled scorecard run was 2026-11-30; the next is expected 2026-12-07), PVA-M5 feedback endpoint (needs a storage design slice in both profiles), memory and consent (DR-07), PVA-M5.2 and PVA-M3.7 (spend).

Handoffs: storefront (pequeverso) must teach its stream validator `run.progress` before sending `X-Assistant-Progress`; vps-ops registry entries by digest from `release-candidate.json`, secret names, health path choice (`/health/ready` or `/readyz`), Coolify translation, backoffice release-candidate job, full-stack rehearsal on a disposable VM after the owner authorizes it.

Open risks and gaps from the re-score: skill activation evals were stubs at scoring time and are real since #209 (deterministic lexical evaluator, precision and recall recomputed by the validator); no tagged release (M7); the Grype ignore for CVE-2026-119170 expires 2026-12-14 and the base bump to Python 3.14.11 is not yet released (renew with the owner or bump before 2026-12-14, otherwise `tests/test_container_layout.py` fails from 2026-12-15); PR p50 and flake reports are now collected by `scripts/ci_history.py` (#213; first measurement: PR p50 382 s against the 300 s budget over 33 runs, tracked as D4 work); the consumer decoder job exists since #221 (pinned SHAs, `known_gaps` visible) but a broader consumer-driven contract test suite is still missing.

### Next item

Wait for two consecutive green nightly scorecards; handle the Grype ignore by 2026-12-14; M7 after all repositories reach M6.

## In-flight tasks

Updated on each task merge (one row per task from `roadmap.md` that is `in-progress` or finished since the last milestone; the roadmap Status column is authoritative). Find the true next task with the RESUME command in `roadmap.md` (last section).

| Task ID | Branch / PR | Status | Last update |
|---|---|---|---|
| PVA-M1.1 to M1.11 | #116, #118 to #127, #143, #152 | done | 2026-11-21 |
| PVA-M2.1 to M2.13, M2-X | see the M2 section | done | 2026-11-21 |
| PVA-M3.1 to M3.6, M3.8 | see the M3 section | done | 2026-11-21 |
| PVA-M3.7 | - | parked (owner authorization and spend) | 2026-11-21 |
| PVA-M4.1 to M4.12 | see the M4 section | done | 2026-11-22 |
| PVA-M4-X | #174, #180, #181 | partly done; guarantee validator and graph nodes parked (M4 section) | 2026-11-22 |
| PVA-M5-X | #192, #195 | partly done: blocks, capabilities, progress; feedback, memory endpoints, graph nodes parked (M5 section) | 2026-12-05 |
| PVA-M5.1, M5.3, M5.4 | #194, #196, #197 | done | 2026-12-05 |
| PVA-M5.2 | - | parked (live runs, spend) | 2026-12-05 |
| PVA-M6.1, M6.4, M6.7, M6.8 | #199, #200, #202, this PR | done | 2026-12-05 |
| PVA-M6.6 | #201 | partly done (in-repo pieces; vps-ops and rehearsal are handoffs) | 2026-12-05 |
| PVA-M6.2, M6.3, M6.5 | - | parked or pending (labels, spend, nightly scorecards) | 2026-12-05 |

## Ecosystem status (nine repositories; identical table in every repo)

| Repo | Plan | Milestone | Branch and SHA at planning (`git rev-parse origin/<branch>` after `git fetch -q`, 2026-11-09) | Notes |
|---|---|---|---|---|
| portfolio | v2 written | M0 | `develop` `0a1ff564f66475a1d9a360a9c927ac804accbf83` | bilingual site; hero particle system v2 |
| portfolio-assistant-api | v2 written | M0 | `develop` `e749ca762fb3f1e74225d9126d4eb1bbd88e2885` | RAG assistant API; eval and typing debt |
| portfolio-backoffice | v2 written | M0 | `develop` `e356b13d81d509e640b3b318c0d37c7b4abcce1c` | assistant and site analytics ops |
| pequeverso | v2 written | M0 | `develop` `cbf519ce9c49f35a2536d4606520221a4a6debe0` | Spanish-only store; consent opt-in ships at M7 |
| pequeverso-assistant-api (this repo) | v2 written | M6 in progress (M0 to M5 done; see the milestone sections above) | `develop` `6912579245506bbd60f745243905ce4974dfbfe9` | Spanish-only shopping assistant API; golden set and judge validation |
| pequeverso-backoffice | v2 written | M0 | `develop` `4d4fb9633f2d355ed80b3f05407cbd3a2a5cf5e0` | local folder `pequeverso-assistant-backoffice` |
| vps-ops | v2 written | M0 | `main` `f52c3e693250b17a2f8783f83cf1b5bf8097f238` | private, main-only; VPS not bought |
| pequeverso-marketing | v2 written | M0 | `main` `7d26bf4240c9034e339ee4545e5f883c75fd816f` | private, main-only; Spanish plan |
| dropshipping-ops | v2 written | M0 | `main` `8ff028365944ee69ef47fd7a871b1b63da4be089` | private, main-only; exploratory business line |

(This repo's Milestone cell was refreshed on 2026-12-05 from the milestone sections above; its SHA stays the planning-time value, the current one is in git. SHAs read with `git -C <repo> rev-parse origin/<branch>` after `git fetch -q` on 2026-11-09; the other rows are refreshed from the ecosystem tracker when the M0 PRs merge; this repo does not own them.)
