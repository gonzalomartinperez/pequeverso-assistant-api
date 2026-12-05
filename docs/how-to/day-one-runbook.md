# Day-one runbook (VPS readiness, MV-R)

The VPS is not purchased and this repository deploys nothing (DR-13): image publication and
deploy apply stay disabled until the owner activates them in one step. This page only links the
prepared pieces so day one is assembly, not design. It states no host facts; vps-ops owns
the server, Coolify, DNS and proxy.

1. **Owner steps (only these):** purchase the VPS, point DNS, enter secrets in Coolify from
   the [inventory](../reference/secrets-inventory.md) (names only; template
   [`deploy/secrets.sops.example.yaml`](../../deploy/secrets.sops.example.yaml)).
2. **Pick the candidates.** Run the `release-candidate` workflow
   ([`release-candidate.yml`](../../.github/workflows/release-candidate.yml)) on the release
   commit. Each of the API, PostgreSQL and Neo4j artifacts holds the OCI archive, the CycloneDX
   SBOM and `release-candidate.json` (git SHA, verified digest, base image digests,
   `pushed: false`). Check the SHA is the intended `main` commit.
3. **Publish by digest (owner-authorized, separate step).** Only after the owner enables it,
   push the verified archives to the chosen registry and record the digests in the vps-ops release
   record. Never deploy a tag.
4. **Configure.** Hand [`deploy/coolify/pequeverso-assistant-api.example.yaml`](../../deploy/coolify/pequeverso-assistant-api.example.yaml)
   to vps-ops (health, resources, environment names) and the contract in
   [deployment contract](../reference/deployment-contract.md).
5. **Monitor.** Install [`deploy/monitoring`](../../deploy/monitoring/alerts.yml) rules; CI
   checks them with `promtool` on every candidate run.
6. **Verify** with the owner-run list in the deployment contract (readiness, origin, SSE
   through the proxy, migrations, restore drill, rollback) before enabling the assistant.
