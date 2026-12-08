/**
 * Consumer decoder check (T18). Feeds this repository's published contract examples to the REAL
 * decoders of the sibling consumers, checked out read-only at the SHAs pinned in
 * `.github/consumer-pins.json`. Nothing is written to the consumer checkouts and nothing is
 * edited there; their sources are only imported.
 *
 *   node tests/js/consumer-decoders.mts --storefront <dir> --backoffice <dir> [--report out.json] [--pins file]
 *
 * Exit 0 when every case that is not a recorded known gap decodes. A recorded gap that fails is
 * reported as `known-gap` (visible, with its tracking reference); a gap that now decodes is
 * reported as `gap-closed` and fails the run so the pin file is updated and the gap cannot rot.
 */
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

type Pins = {
  storefront: { sha: string };
  backoffice: { sha: string };
  known_gaps: { consumer: string; case: string; tracking: string }[];
};
type Outcome = { consumer: string; case: string; status: string; detail?: string };

const root = resolve(import.meta.dirname, "../..");
const args = new Map<string, string>();
for (let i = 2; i < process.argv.length; i += 2) {
  args.set(process.argv[i] ?? "", process.argv[i + 1] ?? "");
}
const storefront = args.get("--storefront");
const backoffice = args.get("--backoffice");
if (!storefront || !backoffice) throw new Error("--storefront and --backoffice are required");

const pinsFile = args.get("--pins") ?? join(root, ".github/consumer-pins.json");
const pins = JSON.parse(readFileSync(pinsFile, "utf8")) as Pins;
const gaps = new Map(pins.known_gaps.map((gap) => [`${gap.consumer}:${gap.case}`, gap.tracking]));
const examples = join(root, "contracts/examples");

/** Splits an SSE example into `[event name, JSON payload]` frames (comment frames ignored). */
function frames(text: string): [string, unknown][] {
  const result: [string, unknown][] = [];
  for (const block of text.split(/\n\n+/)) {
    const lines = block.split("\n").filter((line) => !line.startsWith(":") && line.length > 0);
    const event = lines.find((line) => line.startsWith("event: "))?.slice(7);
    const data = lines.find((line) => line.startsWith("data: "))?.slice(6);
    if (event && data) result.push([event, JSON.parse(data)]);
  }
  return result;
}

const sse = (await import(
  pathToFileURL(join(resolve(storefront), "src/features/assistant/adapters/sse.ts")).href
)) as { validateEvent: (value: unknown, frameType: string) => unknown };
const ops = (await import(
  pathToFileURL(join(resolve(backoffice), "src/features/operations/adapters/validate.ts")).href
)) as { parseOpsSummary: (value: unknown) => unknown };

const errors = (await import(
  pathToFileURL(join(resolve(storefront), "src/features/assistant/adapters/validate.ts")).href
)) as { parseErrorBody: (value: unknown) => { code: string; retryable: boolean } | null };

const outcomes: Outcome[] = [];
function record(consumer: string, name: string, run: () => void): void {
  const key = `${consumer}:${name}`;
  let failure: string | undefined;
  try {
    run();
  } catch (error) {
    failure = error instanceof Error ? error.message : String(error);
  }
  const tracking = gaps.get(key);
  if (failure === undefined) {
    outcomes.push({ consumer, case: name, status: tracking ? "gap-closed" : "ok" });
  } else {
    outcomes.push({
      consumer,
      case: name,
      status: tracking ? "known-gap" : "failed",
      detail: tracking ? `${failure} (tracked: ${tracking})` : failure,
    });
  }
}

for (const file of readdirSync(examples).filter((name) => name.endsWith(".sse")).sort()) {
  const parsed = frames(readFileSync(join(examples, file), "utf8"));
  record("storefront", file, () => {
    if (parsed.length === 0) throw new Error("no frames parsed");
    for (const [event, payload] of parsed) sse.validateEvent(payload, event);
  });
}
/** Every code of an error example must decode to the code and retryability it carries. */
function decodeErrors(file: string, shape: "envelope" | "problem"): void {
  const bodies = JSON.parse(readFileSync(join(examples, file), "utf8")) as Record<
    string,
    { retryable?: boolean; error?: { retryable?: boolean } }
  >;
  for (const [code, body] of Object.entries(bodies)) {
    const parsed = errors.parseErrorBody(body);
    if (parsed === null) throw new Error(`${code}: not decoded as the v1 error envelope (${shape} shape)`);
    if (parsed.code !== code) throw new Error(`${code}: decoded as ${parsed.code}`);
    const published = shape === "envelope" ? body.error?.retryable : body.retryable;
    if (parsed.retryable !== published) {
      throw new Error(`${code}: decoded retryable ${parsed.retryable}, published ${published}`);
    }
  }
}
record("storefront", "errors.json", () => decodeErrors("errors.json", "envelope"));
// Opt-in problem details (revision 1.8): the storefront never sends Accept: application/problem+json.
record("storefront", "errors.problem.json", () => decodeErrors("errors.problem.json", "problem"));
record("backoffice", "ops.summary.json", () => {
  ops.parseOpsSummary(JSON.parse(readFileSync(join(examples, "ops.summary.json"), "utf8")));
});

const report = { pins: { storefront: pins.storefront.sha, backoffice: pins.backoffice.sha }, outcomes };
const out = args.get("--report");
if (out) writeFileSync(out, `${JSON.stringify(report, null, 2)}\n`);
for (const o of outcomes) {
  const line = `${o.status.padEnd(10)} ${o.consumer}:${o.case}${o.detail ? ` - ${o.detail}` : ""}`;
  console.log(line);
  if (o.status === "known-gap") console.log(`::warning title=consumer gap::${line}`);
}
const bad = outcomes.filter((o) => o.status === "failed" || o.status === "gap-closed");
if (bad.length > 0) {
  console.error(`${bad.length} consumer decoder case(s) need attention`);
  process.exit(1);
}
