# ADR-0015: Licence exceptions for psycopg (LGPL-3.0) and hypothesis (MPL-2.0)

Status: accepted (2026-11-14); enforcement implemented (2026-12-05, see Amendment 2). Master-plan task PVA-M1.11, decision PVA-D15 (resolved by delegation, 2026-11-09).

## Context and problem statement

The ecosystem dependency policy allows permissive licences (MIT, BSD, Apache-2.0, ISC, PSF and
similar) by default; any copyleft licence needs a recorded exception. Two dependencies need one:

- `psycopg` (with the `binary` and `pool` extras), `psycopg-binary` and `psycopg-pool`
  (LGPL-3.0): the PostgreSQL 18 driver and pool used by `app/adapters/postgres` at runtime
  (ADR-0009). `psycopg-binary` bundles `libpq` and its dependencies, which carry their own
  permissive licences (PostgreSQL licence, OpenSSL and others).
- `hypothesis` (MPL-2.0): property-based testing planned for the development group
  (master plan `testing.md`; planned for M2, not yet in `uv.lock`), never installed in the
  runtime image.

## Considered options

1. Accept both as recorded exceptions.
2. Replace psycopg with asyncpg (Apache-2.0) and skip property-based tests.

## Decision outcome

Option 1.

- psycopg is used unmodified, as a dynamically imported library, from the public PyPI wheels,
  and a user of the image can replace it. Our reading is that this use is compatible with
  LGPL-3.0 provided the licence texts travel with the library; this is an engineering
  assessment, not legal advice (a lawyer review before M7 is already recommended, DR-07).
  Switching to asyncpg (Apache-2.0) would rewrite the six adapter modules built on psycopg's
  `AsyncConnectionPool` and `sql` composition for no product gain.
- hypothesis is a development-only tool. MPL-2.0 is file-level copyleft; we never modify its
  files and never distribute it (it is not in the image). Hand-written examples
  cannot cover the input spaces the property tests target.

### Consequences

- Good: no driver rewrite; property-based testing becomes available in M2.
- Bad: two non-permissive licences in the dependency tree need a check on every update.
- Any modification of psycopg or hypothesis sources, static linking, or a move of hypothesis into
  the runtime group voids this exception and needs a new ADR.

## Confirmation

- Enforced since 2026-12 (gap lane C, T6): `scripts/licence_check.py`, run in the `static` CI job,
  reads `ratchets/licence-exceptions.json` and fails any installed package that declares a
  copyleft family (LGPL, MPL, GPL, AGPL, EPL, CDDL, EUPL, SSPL) without an exception for exactly
  that package and family, or that lists a dev-only exception as a direct runtime dependency.
  The shared SPDX allow-list in `ci.yml` stays global (it cannot be per package), so this check is
  what makes the exceptions package-specific. `tests/test_licence_check.py` holds the negative
  fixtures (an unrelated LGPL or MPL package fails).
- The built image keeps the psycopg distribution licence files: the container structure test
  (PVA-M1.7) or the SBOM review of the weekly PR confirms them under `/opt/venv`.
- `pyproject.toml` keeps `hypothesis` (when added) in the `dev` dependency group only, and the
  runtime image is built with `--no-dev`.

## Amendment (2026-11-14, PVA-M2.2): BSD-2-Clause-Views for grimp

`import-linter` (BSD-2-Clause, dev group only, ADR-0011) depends on `grimp`, declared as
`BSD-2-Clause AND BSD-2-Clause-Views AND BSD-3-Clause`. BSD-2-Clause-Views is BSD-2-Clause plus a
non-binding sentence that views in the software are the authors' own: permissive, no copyleft.
The shared dependency-review job accepts only an SPDX allow-list (no per-package exception), so
`BSD-2-Clause-Views` is added to the list in `.github/workflows/ci.yml`. grimp stays a development
dependency; the runtime image is built with `--no-dev` and never contains it. Any runtime
dependency under this licence needs a review in its PR.

## Amendment 2 (2026-12-05, gap lane C T6): enforcement and previously unrecorded MPL-2.0 packages

The package-specific check (see Confirmation) found three further MPL-2.0 packages that the global
allow-list had admitted without a record: `certifi` (runtime, CA bundle), `orjson` (runtime,
`MPL-2.0 AND (Apache-2.0 OR MIT)`) and `pathspec` (dev, via mutation and lint tooling). MPL-2.0 is
file-level copyleft; all three are used unmodified from PyPI wheels and are recorded in
`ratchets/licence-exceptions.json` under the same terms as hypothesis: any modification of their
sources voids the exception. Adding a package to that file requires an amendment here.
