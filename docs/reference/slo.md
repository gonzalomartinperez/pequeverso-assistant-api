# Service level objectives

Targets for the Pequeverso assistant API. **They are targets, not commitments or an SLA.** Until
the VPS exists (PVA-MV, owned by `vps-ops`) nothing here is measured on real traffic: the
latency and streaming figures come from the fixture-provider nightly load run
(`tests/load/sse_load.py`, `ratchets/perf.json`) on a shared GitHub runner, and the availability
and error SLIs have no production series yet. D7 stays under its floor of 90 until a real
scrape has produced at least one full 30-day window. Targets are revisited with that baseline.

Sources: availability 99.5% monthly in `docs/master-plan/roadmap.md` (PVA-MV.2) and
`docs/master-plan/ecosystem.md`; streaming gates in `docs/master-plan/testing.md` and the
constants of `tests/load/sse_load.py`; metric names in `app/adapters/observability/telemetry.py`
(see [observability](observability.md)).

## Objectives

| ID | SLI | Objective (30 days) | Measured today |
|---|---|---|---|
| `SLO-AVAIL` | Fraction of 30 s samples in which the API is scraped and `pequeverso_ready` is 1 | 99.5% | no (no collector) |
| `SLO-ERRORS` | Fraction of completed HTTP requests whose `status_class` is not `5xx` | 99.5% (same bound as the load gate "error and premature close < 0.5%") | load harness only |
| `SLO-LATENCY` | p95 of `pequeverso_http_request_duration_seconds` on non-LLM routes | p95 at most 0.5 s | no |
| `SLO-TTFE` | Time to first SSE event, p95 | below 1.5 s | runtime histogram `pequeverso_sse_first_event_seconds`, nightly load gate |
| `SLO-TTFD` | Time to first visible text delta, p95 | below 2.5 s | runtime histogram `pequeverso_sse_first_delta_seconds`, nightly load gate |
| `SLO-GAP` | Gap between consecutive SSE events, p95 | below 0.5 s | runtime histogram `pequeverso_sse_event_gap_seconds`, nightly load gate |

`SLO-LATENCY` is the only objective without a declared number in the plan (the roadmap only says
"non-LLM p95"). 0.5 s is a proposal: it is a bucket boundary of the existing histogram
(`0.01, 0.05, 0.1, 0.5, 1, 5, ...`), so it can be evaluated without new instrumentation. Replace
it with the measured VPS baseline.

## SLI definitions

- **Availability.** `1 - avg_over_time(pequeverso:readiness_unavailable:bool[30d])`, where the
  recorded boolean is `1 - (pequeverso_ready or up * 0)` for the job. A failed scrape counts as
  unavailable. Readiness is the local database/catalog check behind `/readyz`; it is not an
  OpenAI probe and says nothing about model availability.
- **Errors.** `sum(rate(pequeverso_http_requests_total{status_class="5xx"}[w])) / sum(rate(pequeverso_http_requests_total[w]))`.
  HTTP 200 SSE runs that fail inside the stream are recorded as run outcomes
  (`pequeverso_runs_window{outcome}`, a trailing 24 h gauge) and are not part of this ratio.
- **Non-LLM latency.** `histogram_quantile(0.95, sum by (le) (rate(pequeverso_http_request_duration_seconds_bucket{route!~".*/messages"}[5m])))`.
  `POST /api/v1/messages` streams the model answer, and its histogram covers the whole stream
  lifetime, so it is excluded. Private `/internal/*` routes are excluded in practice by the
  scrape bearer, and the `unmatched` route label should be inspected before trusting the number.
- **Streaming (TTFE, TTFD, gap).** Exported as content-free runtime histograms by the telemetry
  middleware, which times SSE frames from the response byte stream (no ids, text or payload is
  read or stored; heartbeat comments are excluded): `pequeverso_sse_first_event_seconds` (request
  start to the first frame), `pequeverso_sse_first_delta_seconds` (to the first `message.delta`)
  and `pequeverso_sse_event_gap_seconds` (between consecutive frames). Buckets include 0.5, 1.5
  and 2.5 s so the objectives are evaluated exactly. p95 is
  `histogram_quantile(0.95, sum by (le) (rate(<metric>_bucket[5m])))` (recording rules
  `pequeverso:sse_*:p95_5m`). The nightly SSE load run against the fixture provider (12 streams,
  900 s) and the live golden lane still assert the same numbers before release. The histograms are
  measured at the API; client-perceived latency through the proxy stays a `vps-ops` collector concern.
  Streams that never emit a frame are censored (they appear in the error and run-outcome SLIs, not
  here), and a slow client's backpressure inflates gaps. The alerts need at least 0.02 streams per
  second (about six in five minutes) so one slow stream cannot page.

## Error budgets

A 99.5% objective over 30 days (43 200 minutes) allows 0.5% bad time: **216 minutes**
(3 h 36 min) per 30 days, for `SLO-AVAIL` and for `SLO-ERRORS` expressed as time at full error.
At 14.4x burn the budget lasts about 2 days and a 1 h window spends 2% of it; at 6x it lasts
5 days and a 6 h window spends 5%.

The percentile objectives are not budgeted this way: a nightly run that breaches a gate fails
the scorecard instead.

## Burn-rate alert policy

Multi-window, multi-burn-rate: both the long and the short window must exceed the threshold.
Rules live in `deploy/monitoring/alerts.yml` (group `pequeverso-assistant-api-slo`), each alert
carries an `slo` label naming the objective above, and
`tests/test_slo_doc.py` checks that every such label exists here.

| Alert | Condition (burn rate x 0.5% budget) | Severity | SLO |
|---|---|---|---|
| `PequeversoApiAvailabilityBurnFast` | 1 h and 5 m above 14.4x | critical | `SLO-AVAIL` |
| `PequeversoApiAvailabilityBurnSlow` | 6 h and 30 m above 6x | warning | `SLO-AVAIL` |
| `PequeversoApiErrorBudgetBurnFast` | 1 h and 5 m above 14.4x | critical | `SLO-ERRORS` |
| `PequeversoApiErrorBudgetBurnSlow` | 6 h and 30 m above 6x | warning | `SLO-ERRORS` |
| `PequeversoApiStreamingTtfeSlow` | p95 above 1.5 s for 10 m | warning | `SLO-TTFE` |
| `PequeversoApiStreamingTtfdSlow` | p95 above 2.5 s for 10 m | warning | `SLO-TTFD` |
| `PequeversoApiStreamingGapSlow` | p95 above 0.5 s for 10 m | warning | `SLO-GAP` |

The earlier single-window alerts (`PequeversoApiNotReady`, `PequeversoApiHttpErrors`) stay as
fast symptoms. Rules are validated with `promtool check rules` and unit-tested with `promtool test rules deploy/monitoring/alerts.test.yml` (healthy, failed scrape, slow stream, availability burn and recovery) using the digest-pinned image in
`.github/workflows/release-candidate.yml` (job `monitoring`). Routing severities to a pager and
the real Prometheus are `vps-ops` work; this repository only ships the rule proposals.
