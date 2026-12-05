# Handoff to the backoffice (`pequeverso-backoffice`)

The repository was previously named `pequeverso-assistant-backoffice`; its original chat-shell
name was `pequeverso-assistant-web`. Historical evidence keeps the name used at the time.

The public conversation moved into the storefront (native, no iframe). This repository's web
app becomes the private operations backoffice. It consumes **only** the private ops API.

## Contract 1.6

The generated `contracts/openapi.internal.json` documents the health probes and private
operations, including the bearer scheme. The backoffice may compile against this artifact
from the exact merged API commit. Existing private requests and responses stay compatible.

| Item | Value |
|---|---|
| Contract | `GET /internal/v1/ops/summary`, schema `contracts/ops.schema.json`, example `contracts/examples/ops.summary.json` (contract revision 1.2; pin from the merged commit of this repository, never a working tree) |
| Auth | `Authorization: Bearer <OPS_READ_TOKEN>`, server-side only (never `NEXT_PUBLIC_*`, never in the browser) |
| Network | Private Docker network, e.g. `OPS_API_URL=http://pequeverso-assistant-api:8000`. `/internal/*` is never routed by the public proxy |
| Errors | `404` when the API has no token configured; `401 unauthorized` for a missing/wrong token; `5xx`/timeout → show "no disponible" |
| Local | `OPS_READ_TOKEN=<32+ chars> uv run uvicorn app.main:app --port 8000` (fixture: `service.synthetic: true`) |

Rendering rules: unknown values are `null` → "no disponible", never 0; `daily` has only days
with records and `metrics_since` marks the start of history (do not draw gaps as zeros);
`service.synthetic` must be shown prominently; money is USD decimal strings; spend is
confirmed / estimated / pending (definitions in docs/reference/api-contract.md).


## Optional telemetry extension (2026-10-12)

Private summary revision1.2 stays unchanged. When API observability is explicitly enabled,
`GET /internal/v1/ops/telemetry` adds an independent schema1.0 snapshot using the same server-side
bearer. Pin `contracts/ops.telemetry.schema.json` and its example from the exact merged API
commit. A404/unavailable telemetry snapshot must not prevent the older summary from rendering.
Use null/unknown labels for unavailable process resources and provider checks; do not infer
provider availability from readiness or historical uptime from one process's lifetime.

Prometheus text metrics are private and authenticated; OTLP only exports safe manual attributes.
The backoffice's own metrics token is separate from the API ops token; neither reaches client
props, browser code or URLs. The backoffice owns its authorization, private endpoint and SDK
contract. vps-ops owns shared receivers and scrapes. See [observability](../observability.md).

## Revision 1.7 (2026-12-05)

The private operations artifacts (`ops.schema.json`, `ops.telemetry.schema.json` and their
examples) are byte-identical to revision 1.6; `tests/test_consumer_parity.py` pins their digests.
No backoffice refresh is needed for 1.7.
