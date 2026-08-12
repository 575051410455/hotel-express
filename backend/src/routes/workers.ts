import { desc, eq } from "drizzle-orm";
import { Hono } from "hono";
import { db } from "../db";
import { tasks, workers } from "../db/schema";
import { requireAuth } from "../middleware/auth";
import type { AuthEnv } from "../middleware/auth";

// A worker is considered offline once it stops heartbeating for this long.
const OFFLINE_AFTER_MS = 60_000;

export const workersRoute = new Hono<AuthEnv>().get("/", requireAuth, async (c) => {
  const rows = await db.select().from(workers).orderBy(desc(workers.lastSeenAt));
  const now = Date.now();

  const items = await Promise.all(
    rows.map(async (worker) => {
      const current = worker.currentTaskId
        ? (
            await db
              .select({ id: tasks.id, documentType: tasks.documentType, status: tasks.status })
              .from(tasks)
              .where(eq(tasks.id, worker.currentTaskId))
              .limit(1)
          )[0] ?? null
        : null;
      return {
        ...worker,
        online: now - worker.lastSeenAt.getTime() < OFFLINE_AFTER_MS,
        currentTask: current,
      };
    }),
  );

  return c.json({ success: true, data: { items } });
});
