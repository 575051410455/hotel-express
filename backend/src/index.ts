import { z } from "zod";
import app from "./app";
import { reapExpiredLeases } from "./lib/task-flow";

const port = z.coerce.number().int().min(1).max(65535).default(3000).parse(process.env.PORT ?? 3000);

// Nothing else notices a worker that died mid-document, so sweep leases on a timer
// as well as on every claim.
const reaper = setInterval(() => {
  reapExpiredLeases().catch((error) => console.error("[reaper]", error));
}, 30_000);
reaper.unref?.();

const server = Bun.serve({ port, fetch: app.fetch });

console.info(`[server] listening on http://localhost:${server.port}`);
