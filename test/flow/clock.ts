// The flow check's clock in the service (test/flow/clock.py, dmalis/shepherdr#585): preloaded into a flow run's
// service (bun --preload test/flow/clock.ts service/main.ts), Date.now() is the run's time, which stands still while the
// test reads a step. Read again at most every 20 ms, so a step's clock change is seen before the read it is for.
// Without the run's clock.json, the real clock.
import { readFileSync } from "node:fs";
import { join } from "node:path";

const dir = process.env.FLOW_HC_DIR;
if (dir) {
  const file = join(dir, "clock.json");
  const real = Date.now.bind(Date);
  let at = -Infinity, lag = 0, stopped: number | null = null;
  Date.now = () => {
    const t = real();
    if (t - at > 20) {
      at = t;
      try {
        const c = JSON.parse(readFileSync(file, "utf8"));
        lag = Number(c.lag) || 0;
        stopped = typeof c.stopped === "number" ? c.stopped : null;
      } catch {
        lag = 0;
        stopped = null;
      }
    }
    return Math.floor((stopped ?? t) - lag); // as clock.py's int()
  };
}
