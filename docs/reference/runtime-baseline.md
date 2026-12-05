# GraphRAG runtime profile — 2026-10-17

The current source profile uses Python **3.14.10** in the images (`.python-version`, used by local and CI uv environments, pins 3.14.8), uv **0.13.7**, PostgreSQL **18.6** with
pgvector **0.8.7**, Neo4j Community **5.26.32** on the 5.26 LTS line, LangGraph **1.2.19**,
LangChain Core **1.6.12**, LangSmith **0.14.17**, psycopg **3.3.6** / pool **3.3.3** and Neo4j
driver **6.4.1**. Exact dependency resolution is in `uv.lock`; container bases are digest-pinned.
Frozen `--no-build` installs avoid ad hoc native builds. Python 3.15 is a stable branch but the
selected GraphRAG dependency wheel set is incomplete; the owner permits 3.14 compatibility.
The failed CP315 frozen install identified PyYAML 6.0.3, uuid-utils 0.17.1 and zstandard 0.25.0
without compatible wheels. The CP314 frozen 74-package installation passed. Pequeverso has no
Lingua dependency; this intentional return does not claim Python 3.15 or its Docker tags are unavailable.

LangGraph and LangChain 1.x have their own published support policy; Python and PostgreSQL
use support schedules without the LTS label. LangSmith is a separately versioned dependency;
local SDK beta/deprecation warnings are explicitly scoped, not globally ignored. OTel's locked
tree includes beta components. No version badge establishes production security or deployment.
See [operator gates](../how-to/knowledge-operations.md) and [GraphRAG component evidence](../explanation/graph-retrieval.md).
The dated earlier baseline below remains historical evidence and is not relabeled.

Current container recipes are `infra/docker/{app,postgres,neo4j}/Dockerfile`, built with the
repository root as context. Recipe relocation does not update dependency/image pins or make
historical artifacts current. See [the deployment contract](deployment-contract.md).

## Historical pre-GraphRAG baseline — 2026-10-17 (17:35 UTC cohort)

The owner authorized execution of the shared deployment-readiness plan. This repository owns
its code, tests, image and runtime contract. The private vps-ops inventory owns the shared
baseline/routing/release policy; Coolify remains the sole deployment executor.

| Applicable component | Exact committed lock version |
| --- | --- |
| `fastapi` | `0.143.3` |
| `uvicorn` | `0.54.0` |
| `openai` | `3.33.0` |
| `pydantic` | `2.14.1` |
| `pydantic-settings` | `2.16.0` |
| `opentelemetry-sdk` | `1.45.1` |
| `mypy` | `2.4.0` |
| `ruff` | `0.17.1` |
| `pytest` | `9.1.1` |

The lockfile is authoritative for the complete dependency graph. This dated view does not
assert that these versions remain the newest forever or that an image has been published.
Python 3.15.0 is maintained stable, not named LTS; uv 0.13.7 is stable tooling.
This historical pre-GraphRAG candidate had no Lingua dependency and used SQLite rather than
the portfolio retrieval stack; it is superseded by the current production profile above.
The portfolio remains an immutable implementation reference, not evidence that Pequeverso
has passed its own checks. This candidate deliberately uses regular GIL CPython; no global lazy
imports, experimental JIT or free-threaded runtime is enabled.

Python 3.15.0 was [released on 2026-10-09](https://www.python.org/downloads/release/python-3150/).
The earlier unavailable-tag observation in the deployment contract is historical. The official
`3.15.0-slim-trixie` multi-platform manifest is now
`sha256:2da676046630d7bf14c6764ae1143dc7fa0377a53f94bf5a642f0b214aca5bce`;
its Linux amd64 manifest is
`sha256:a83d68dc3d8f1048ff5628bc6f8c9f859938eb5add44ca947b70105b0383e961`.
The uv 0.13.7 manifest is
`sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490`.
Both digests were verified against public registry metadata on 2026-10-17; metadata alone
does not prove installation, ABI behavior or application correctness. The complete locked
Python dependency graph has candidate CP315-compatible wheels on Linux amd64. Frozen install
and runtime tests remain required. Mypy targets 3.15; Ruff keeps the pre-existing conservative
`py313` syntax target to avoid unrelated rewrites.

See [candidate verification](../verification/runtime-cohort-2026-10-17.md) for release-note review,
configuration and actual-SDK transport regressions, measured checks and outstanding gates.

## Image and operations boundaries

Build dependencies are isolated from the runtime. Frozen installs and dependency-cache mounts
reduce repeated downloads; cache content is not copied into the runtime. Dockerfile frontend
and image bases are digest-pinned. Private registry visibility and immutable release manifests
remain prerequisites for publication and deployment; local image identifiers are not registry
provenance. Images are built in application verification, never rebuilt on the VPS.

The HTTP image uses UID65532, a read-only root with its declared writable paths and an exec-form Python probe. No new provider calls, accounts, network service or model-budget setting is introduced. OpenTelemetry stays opt-in; FastAPI0.143 changes automatic exporter setup to opt-in. This matches the explicit exporter policy rather than enabling ambient hooks.

Databases and writable data stay isolated by project. Secret values are excluded from Git,
images, source build arguments and diagnostics. Runtime credentials are delivered by Coolify;
recovery credentials remain independently available. Existing public websites stay on Business
and their assistant activation remains deferred. No deployment trigger is enabled.

## Verification and remaining gates

Frozen installation, formatting/linting, typing, unit/contract checks and fixture-mode verification were run locally. No paid provider call or real key was used. Exact-image and real-service/restore evidence must accompany the release; migration rollback is separately reviewed.

See [deployment contract](deployment-contract.md) for ports, health, secrets, data and shutdown.
The shared baseline does not promise zero downtime, production capacity or an advisory-free
image. Current unfixed OS findings remain visible; no package is removed or scanner weakened
merely to change a vulnerability count.
