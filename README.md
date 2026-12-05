<div align="center">
  <h1>Pequeverso Assistant API</h1>
  <p>Advisory, read-only shopping assistant backend for the Pequeverso storefront, grounded in code.</p>
  <a href="https://github.com/gonzalomartinperez/pequeverso-assistant-api/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/gonzalomartinperez/pequeverso-assistant-api/actions/workflows/ci.yml/badge.svg?branch=develop"></a>
  <a href="https://github.com/gonzalomartinperez/pequeverso-assistant-api/releases"><img alt="Release" src="https://img.shields.io/github/v/release/gonzalomartinperez/pequeverso-assistant-api?include_prereleases&style=flat-square"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/license-MIT-blue?style=flat-square"></a>
</div>

## Why

Adult buyers ask what the Pequeverso kits include, which one fits their child and how the
published scope compares. This API answers those questions for the storefront's native
assistant and then points to the storefront and Hotmart for checkout. It is advisory and
read-only: it has no cart, order, payment, refund or account tools.

Grounding is enforced in code. The model names catalog ids; the server resolves them against
the catalog exported from the storefront and applies the answer rules, so every product, link
and price shown is server-validated. The native assistant answers in neutral Latin American
Spanish ([ADR-0006](docs/decisions/ADR-0006-native-spanish-compatible-policy.md)).

## Highlights

- Versioned HTTP and SSE contract for the storefront, with exported artifacts in
  [`contracts/`](contracts/manifest.json) and a drift check in CI. Revision 1.7 adds, all
  additive and off until a server flag is on: `capabilities` on the session, typed answer
  `blocks` and opt-in `run.progress` events ([API contract](docs/reference/api-contract.md)).
- Grounded answers: ids resolved against the catalog, prices withheld when unverified, one
  accountable generation per turn and no automatic model retries.
- Public GraphRAG: lexical, vector and bounded graph retrieval behind a finite LangGraph flow
  ([graph retrieval](docs/explanation/graph-retrieval.md)).
- Fixture mode by default: the full pipeline runs deterministically with no credentials.
- Private, content-free operations summary for the backoffice; tracing and analytics are opt-in.
- Layer rules, ratchets and a scorecard keep quality measurable ([Quality](#quality)).

## Architecture

```mermaid
flowchart LR
  V[Visitor] --> S[Storefront native assistant]
  S -->|HTTP and SSE v1| A[Assistant API]
  B[Backoffice] -->|private ops token| A
  A --> P[(PostgreSQL public and private schemas)]
  A --> N[(Neo4j public projection)]
  A --> O[Model provider]
  A -.->|optional, off by default| H[Three public Hotmart articles]
  X[vps-ops] -.->|builds, deploys, observes| A
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/explanation/architecture/system-dark.svg">
  <img src="docs/explanation/architecture/system-light.svg" alt="Assistant API boundaries: session and CSRF, validated evidence, public and private PostgreSQL, Neo4j projection, bounded model generation, backoffice and vps-ops.">
</picture>

Domain and application code use the standard library only; adapters hold SQL, Cypher, the
LangGraph stack and provider SDKs, and only `bootstrap` wires concrete classes. Details:
[architecture](docs/explanation/architecture.md), [diagram sources](docs/explanation/architecture/README.md).

## Quickstart

Credential-free fixture profile (versions come from [`pyproject.toml`](pyproject.toml) and
[`.python-version`](.python-version)):

```bash
uv sync --locked
uv run uvicorn app.main:app --reload --port 8000   # fixture provider, bundled catalog, ./data/
```

The full local check mirrors CI:

```bash
just check
```

## Usage

Open a session; the response carries `csrf_token` and sets the session cookie. Every mutation
needs an allowlisted `Origin` header ([API contract](docs/reference/api-contract.md)):

```bash
curl -s -c /tmp/j -H 'Origin: http://localhost:3000' -H 'Content-Type: application/json' \
  -X POST localhost:8000/api/v1/session -d '{}'
```

Ask a question with that token and a unique idempotency key; the answer streams as SSE
(`run.started`, `message.delta`, then the authoritative `message.completed`). Clients that
send `X-Assistant-Blocks: 1` or `X-Assistant-Progress: 1` also receive typed `blocks` or
`run.progress` events when the session's `capabilities` enable them:

```bash
curl -N -b /tmp/j -H 'Origin: http://localhost:3000' -H 'Content-Type: application/json' \
  -H 'X-CSRF-Token: <csrf_token>' -H 'Idempotency-Key: local-0001' \
  -X POST localhost:8000/api/v1/messages -d '{"content":"¿Qué incluye el kit?"}'
```

Example payloads live in [`contracts/examples/`](contracts/examples/session.created.json) (for
instance [`stream.recommendation.sse`](contracts/examples/stream.recommendation.sse)). Captures
of the native assistant are in [`docs/verification/assistant/`](docs/verification/assistant/2026-10-18/README.md).

## Quality

| Gate | Tool | Threshold |
| --- | --- | --- |
| Required check | `ci-gate` ([CI profile](docs/reference/ci.md)) | green on every PR |
| Static, types, layers | ruff, mypy, vulture, import-linter, complexity ratchet | no new findings |
| Tests and coverage | pytest | floors in [`ratchets/coverage.json`](ratchets/coverage.json), only rise |
| Golden set | cassette replay ([evaluation](docs/reference/evaluation.md)) | pass rate in [`ratchets/golden.json`](ratchets/golden.json) |
| Mutation | mutation ratchet | per-module scores in [`ratchets/mutation.json`](ratchets/mutation.json) |
| Contract | `contracts.export --check` | no drift from the code |

Scorecard: [docs/master-plan/scorecard.md](docs/master-plan/scorecard.md). All
[`ratchets/`](ratchets/) baselines can only improve. Real-model reports are separate and need
owner authorization.

## Documentation

The index is [`docs/README.md`](docs/README.md), organized with Diátaxis:

- Tutorials: none yet; the index tracks them.
- How-to: [`docs/how-to/`](docs/how-to/) for operations and dependency updates.
- Reference: [`docs/reference/`](docs/reference/) for the API contract, catalog, deployment, CI and the [glossary](docs/reference/glossary.md).
- Explanation: [`docs/explanation/`](docs/explanation/) and [decisions](docs/decisions/).
- Evidence and plan: [`docs/verification/`](docs/verification/) and [`docs/master-plan/`](docs/master-plan/README.md).

## Ecosystem

| Repository | Role |
|---|---|
| [portfolio](https://github.com/gonzalomartinperez/portfolio) | Public bilingual portfolio site |
| [portfolio-assistant-api](https://github.com/gonzalomartinperez/portfolio-assistant-api) | Portfolio assistant API (RAG, evals) |
| [portfolio-backoffice](https://github.com/gonzalomartinperez/portfolio-backoffice) | Portfolio backoffice (IAM, operations) |
| [pequeverso](https://github.com/gonzalomartinperez/pequeverso) | Pequeverso public store site |
| [pequeverso-assistant-api](https://github.com/gonzalomartinperez/pequeverso-assistant-api) | Pequeverso shopping assistant API |
| [pequeverso-backoffice](https://github.com/gonzalomartinperez/pequeverso-backoffice) | Pequeverso backoffice (IAM, operations) |
| vps-ops (private) | Operations CLI and deploy contract |

## Contributing and security

Read [CONTRIBUTING.md](CONTRIBUTING.md) for the check command and branch flow. Report
vulnerabilities as described in [SECURITY.md](SECURITY.md). Questions go through
[SUPPORT.md](SUPPORT.md); participation follows the [Code of Conduct](CODE_OF_CONDUCT.md).

## Scope and limits

- Deployment belongs to `vps-ops`; the storefront widget is disabled by default behind a
  build-time flag until the gates in the
  [deployment contract](docs/reference/deployment-contract.md) are verified.
- Fixture mode is the default; paid model calls and live evaluations need the owner's
  explicit authorization.
- Verification evidence in `docs/verification/` is dated and does not authorize activation.

## License

Software is under the [MIT License](LICENSE); brand, content, media and data are reserved,
see [NOTICE.md](NOTICE.md).
