# Repository metadata draft (PVA-M6.7, OD-09)

Status: the description below was approved by the owner on 2026-12-07 and applied with `gh repo edit --description`. The topic changes are not applied; they stay with the owner.

Current live values (read with `gh api repos/gonzalomartinperez/pequeverso-assistant-api` on 2026-12-05): a 170-character description and 14 topics (`ai-assistant`, `ecommerce`, `fastapi`, `graphrag`, `langgraph`, `llm-evaluation`, `neo4j`, `openai`, `pequeverso`, `pgvector`, `python`, `rag`, `server-sent-events`, `sqlite`).

## Proposed description (154 characters, limit 160)

> Advisory, read-only shopping assistant API for Pequeverso: FastAPI and LangGraph GraphRAG, grounded in the catalog with server-validated prices and links.

Every claim is in the README: advisory and read-only, FastAPI, LangGraph GraphRAG, catalog grounding, server-validated prices and links.

## Proposed topics (10, limit 20 on GitHub; target 8 to 12)

`ai-assistant`, `fastapi`, `graphrag`, `langgraph`, `llm-evaluation`, `neo4j`, `pgvector`, `python`, `rag`, `server-sent-events`

Removed from the current set: `ecommerce` and `pequeverso` (broad or brand-only), `openai` (the model provider sits behind a port), `sqlite` (fixture and local store, not the production store).

## Command after approval

```bash
gh repo edit gonzalomartinperez/pequeverso-assistant-api \
  --description "Advisory, read-only shopping assistant API for Pequeverso: FastAPI and LangGraph GraphRAG, grounded in the catalog with server-validated prices and links." \
  --remove-topic ecommerce --remove-topic pequeverso \
  --remove-topic openai --remove-topic sqlite
```
