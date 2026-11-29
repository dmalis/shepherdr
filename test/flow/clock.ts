// The flow check's clock in the service (test/flow/clock.py, dmalis/shepherdr#585): preloaded into a flow run's
// service (bun --preload test/flow/clock.ts service/main.ts), Date.now() is the run's time, which moves only when a step
// starts. Read again at most every 20 ms, so a step's time is seen before its first command can reach the service.
// Without the run's clock.json, the real clock.
import { readFileSync } from "node:fs";
import { join } from "node:path";

const dir = process.env.FLOW_HC_DIR;
if (dir) {
  const file = join(dir, "clock.json");
  const real = Date.now.bind(Date);
  let read = -Infinity, at: number | null = null;
  Date.now = () => {
    const t = real();
    if (t - read > 20) {
      read = t;
      try {
        const c = JSON.parse(readFileSync(file, "utf8"));
        at = Number.isFinite(c.at) ? Number(c.at) : null;
      } catch {
        at = null;
      }
    }
    return at ?? t;
  };
}
