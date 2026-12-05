# ADR-0022: Typed blocks and capabilities on the v1 wire (revision 1.7)

Status: accepted (2026-12-05). Master-plan task PVA-M5-X, `docs/master-plan/assistant-experience.md`
section 4.

## Context and problem statement

The block builder (ADR-0021 slice, `app/application/blocks.py`) existed but nothing sent its output.
Clients also had no way to know which optional features a server offers, so a widget could render a
control that does nothing.

## Decision outcome

- `MessageOut.blocks` is an optional array on `message.completed`. A request opts in with the header
  `X-Assistant-Blocks: 1`, and the server must also have the `blocks_v2` flag on
  (`FLAG_BLOCKS_V2`). Either missing means no `blocks` member at all (never `null`).
- The legacy fields stay populated (dual write). Removing them would be a `contract-major` change.
- Blocks are built when the run completes, from the catalog in force at that moment, like the legacy
  fields. Stored history is not rebuilt, so no price can be re-derived for an old message.
- A card never carries a price that the same message's legacy `products[]` entry lacks or states
  differently: if the catalog moved between finalization and completion, the card shows no price.
  A citation excerpt that mentions a price is sent without its `quote`.
- A failing block builder is logged (content-free) and the message is sent without `blocks`; the
  stored answer is never lost.
- `SessionOut.capabilities` reports `blocks`, `progress`, `memory`, `feedback`, `web`. Each is true
  only when the feature exists and its flag is on. `progress`, `memory` and `feedback` stay false
  until their slices ship; `web` follows `OFFICIAL_HELP_ENABLED`.
- The block union stays a hand-maintained JSON Schema (`contracts/blocks.schema.json`) published in
  the manifest. OpenAPI types `blocks` as an array of objects whose description names that schema. Tests build
  real blocks and validate them against it.
- Flags come from settings (`FLAG_*`) through `StaticFlags`; a DB-backed adapter can replace it later
  without touching callers.

- `run.progress` is a new SSE event (`RunProgressEvent`), emitted by the run itself at fixed points
  and mapped to the wire only when the request sends `X-Assistant-Progress: 1` and
  `FLAG_PROGRESS_EVENTS` is on; otherwise it is dropped before it takes a sequence number, so
  streams without the opt-in are byte-identical to 1.6. `contracts/run-progress.schema.json` is
  published like the blocks schema.

## Confirmation

- `tests/test_progress_wire.py`: phase order, no visitor text, dropped without both opt-ins with
  contiguous sequences, published example.
- `tests/test_blocks_wire.py`: opt-in matrix (flag and header), schema validation of built blocks,
  capabilities, CORS allow-list for the new request headers.
- `tests/test_draft_contract_schemas.py`: valid and invalid examples against the schema.
- `contracts.export --check` and the oasdiff gate: additive only against 1.6.
