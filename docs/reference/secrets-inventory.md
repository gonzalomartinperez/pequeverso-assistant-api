# Secrets inventory (names only)

Derived from `Settings` in [`app/bootstrap/config.py`](../../app/bootstrap/config.py) and the
operator jobs in `app/bootstrap/env_schema.py`; the published list is
[`contracts/env.schema.json`](../../contracts/env.schema.json). **No value, default or
example credential appears here.** The entry point for values is the owner's secret entry in
Coolify (vps-ops [rotation procedure](https://github.com/gonzalomartinperez/vps-ops/blob/develop/docs/how-to/rotate-secrets.md)).
[`tests/test_secrets_inventory.py`](../../tests/test_secrets_inventory.py) fails if a setting is
missing from this page or if a `SecretStr` setting is not classified as a secret.

Owner column: **owner** = the repository owner enters it once at VPS day one; **vps-ops** =
generated or held by the deploy repository's SOPS custody; **api** = this repository's code
defines the name and validation. Secrets are set in Coolify as runtime-only (not available
at build time) and are scoped to the API and the operator job that needs them.

## Secrets

| Name | Purpose | Required | Owner | Rotation notes |
|---|---|---|---|---|
| `OPENAI_API_KEY` | Pequeverso's own OpenAI project key (never the portfolio's) | Production when `AI_PROVIDER=openai` | owner | Rotate on leak or advisory; create the new key in the same project, update Coolify, redeploy, revoke the old one. Never test with a billed call |
| `CLIENT_HASH_KEY` | HMAC key for pseudonymous rate limiting, at least 32 random characters | Production | vps-ops | Rotation resets client buckets only (no stored identifiers); safe at any redeploy |
| `OPS_READ_TOKEN` | Bearer for `/internal/v1/ops/*`, shared only with the backoffice | Optional (unset: endpoint does not exist) | vps-ops | Rotate both sides in one deploy window; the backoffice reads the same value |
| `POSTGRES_PRIVATE_DSN` | Runtime DSN for private application state | Production (`APPLICATION_STORAGE=postgres`) | vps-ops | Role password rotation via `ALTER ROLE` then update; never owner or indexer identities |
| `POSTGRES_KNOWLEDGE_DSN` | Runtime DSN, read-only knowledge capability | Production (`KNOWLEDGE_BACKEND=graphrag`) | vps-ops | Same as above; separate role from the private DSN |
| `NEO4J_PASSWORD` | Password of the private authenticated Bolt user | Production (`graphrag`) | vps-ops | Change inside Neo4j first, then update the secret and restart the API |
| `POSTGRES_MIGRATION_DSN` | Job only: schema migration (`knowledge_jobs migrate`) | Only while running that job | vps-ops | Never mounted in the API container; remove after the job |
| `POSTGRES_IMPORT_DSN` | Job only: explicit SQLite import | Only while running that job | vps-ops | Never mounted in the API container; remove after the job |

Image-level variables of the database containers (for example the official PostgreSQL
`POSTGRES_PASSWORD`) are bootstrap inputs owned by vps-ops, outside `Settings`.

## Plain configuration (not secret)

| Group | Names | Notes |
|---|---|---|
| Runtime | `ENVIRONMENT`, `ASSISTANT_ENABLED`, `LOG_STREAM`, `SERVICE_REVISION` | `ASSISTANT_ENABLED=false` is the kill switch; `SERVICE_REVISION` is baked into the image |
| Provider | `AI_PROVIDER`, `ALLOW_PAID_AI`, `OPENAI_MODEL`, `OPENAI_REASONING_EFFORT`, `OPENAI_TIMEOUT_SECONDS`, `OPENAI_MAX_RETRIES`, `FIXTURE_CHUNK_DELAY_MS` | Paid use only with explicit owner authorization |
| Pricing and budget | `PRICING_REVISION`, `PRICE_INPUT_PER_MILLION`, `PRICE_CACHED_INPUT_PER_MILLION`, `PRICE_CACHE_WRITE_PER_MILLION`, `PRICE_OUTPUT_PER_MILLION`, `EMBEDDING_INPUT_PRICE_PER_MILLION`, `MONTHLY_BUDGET_USD`, `DAILY_BUDGET_USD`, `BUDGET_SAFETY_MARGIN` | Design targets, not billing settings |
| Limits | `MAX_MESSAGE_CHARS`, `MAX_OUTPUT_TOKENS`, `MAX_INPUT_TOKENS`, `MAX_EVIDENCE_CHARS`, `HISTORY_MESSAGES`, `MESSAGES_PER_SESSION_PER_DAY`, `MESSAGES_PER_CLIENT_PER_HOUR`, `SESSIONS_PER_CLIENT_PER_HOUR`, `MAX_CONCURRENT_RUNS`, `RUN_TIMEOUT_SECONDS`, `HEARTBEAT_SECONDS`, `MAX_BODY_BYTES` | Defaults are the tested values |
| Sessions and browser | `SESSION_RETENTION_HOURS`, `SESSION_COOKIE_SECURE`, `SESSION_COOKIE_SAMESITE`, `ALLOWED_ORIGINS`, `TRUSTED_PROXY_CIDRS` | Production requires exact HTTPS origins and secure cookies |
| Telemetry and analytics | `PRODUCT_ANALYTICS_ENABLED`, `PRODUCT_ANALYTICS_COUNTRY_ENABLED`, `PRODUCT_ANALYTICS_COUNTRY_PROXY_IPS`, `OBSERVABILITY_ENABLED`, `TELEMETRY_OTLP_ENDPOINT`, `TELEMETRY_TRACE_SAMPLING_RATIO`, `TELEMETRY_EXPORT_TIMEOUT_SECONDS` | All off until infrastructure enables them |
| Features | `OFFICIAL_HELP_ENABLED`, `FLAG_BLOCKS_V2`, `FLAG_PROGRESS_EVENTS`, `FLAG_MEMORY` | Off until each gate passes |
| Catalog | `CATALOG_URL`, `CATALOG_FILE`, `CATALOG_ALLOWED_HOSTS`, `CATALOG_REFRESH_SECONDS`, `CATALOG_PRICE_MAX_AGE_HOURS` | Bundled snapshot unless the storefront publishes one |
| Storage | `DATABASE_PATH`, `APPLICATION_STORAGE`, `KNOWLEDGE_BACKEND`, `POSTGRES_PRIVATE_POOL_SIZE`, `POSTGRES_KNOWLEDGE_POOL_SIZE`, `NEO4J_URI`, `NEO4J_USERNAME` | `NEO4J_URI` carries no inline credentials |

## SOPS template

[`deploy/secrets.sops.example.yaml`](../../deploy/secrets.sops.example.yaml) lists the secret
names above with `ENC-PLACEHOLDER` values. It is a handoff template for vps-ops, which owns
the real SOPS file, the recipients and the key custody; it is not encrypted and holds no value.
