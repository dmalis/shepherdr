// Delivery's record as the page gets it (core rebuild layer 12, docs/specs/layers/12-the-page.md): one message of the
// conversation store (outbox.py's state(): its envelope, when it was recorded, each recipient's mark) with what its
// sender sees of each mark added, from the contract's seen(mark). So the page reads a delivery state and never works
// one out (web/shared/marks.ts). The demo feeds the page through it; layer 12b moves it into the service, beside its read of the
// store's rows (kept here until then: nothing in the service calls it yet).
//
// Interface: pageMessage(record, sender, contract?) -> PageMessage.
import { Contract } from "../../service/protocol/contract.ts";
import type { Kind, Mark } from "../shared/protocol-gen.ts";
import type { PageMessage } from "../shared/marks.ts";

/** outbox.py's record: the envelope as checked, when it was recorded (ms), each recipient's mark */
export interface DeliveryRecord {
  id: string;
  at: number;
  envelope: { kind: Kind; to: string[]; re?: string; body?: string; payload?: Record<string, unknown>; from?: string };
  marks: Record<string, { state: Mark; since: number; cause?: string }>;
}

let shared: Contract | null = null;

/** sender: the caller check's answer the store keeps beside the envelope (its `sender` column) */
export function pageMessage(r: DeliveryRecord, sender: string, contract: Contract = (shared ??= Contract.load())): PageMessage {
  const e = r.envelope;
  const marks: PageMessage["marks"] = {};
  for (const [to, m] of Object.entries(r.marks))
    marks[to] = { state: m.state, seen: contract.seen(m.state), since: m.since, ...(m.cause ? { cause: m.cause } : {}) };
  return {
    id: r.id, at: r.at, kind: e.kind, from: sender, to: [...e.to],
    ...(e.re ? { re: e.re } : {}), ...(e.body ? { body: e.body } : {}), ...(e.payload ? { payload: e.payload } : {}),
    marks,
  };
}
