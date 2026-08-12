import { and, asc, desc, eq, isNull, or, sql } from "drizzle-orm";
import { Hono } from "hono";
import { zValidator } from "@hono/zod-validator";
import { z } from "zod";
import { db } from "../db";
import { tasks, workers } from "../db/schema";
import { storeUpload } from "../lib/avatar";
import { WORKER_TOKEN } from "../lib/env";
import { safeEqual } from "../lib/tokens";
import { logTaskEvent, reapExpiredLeases, releaseChildren } from "../lib/task-flow";
import type { MiddlewareHandler } from "hono";

/** The RPA worker is a machine client on the LAN, not a browser: it authenticates
 *  with a shared bearer token and is therefore exempt from the cookie/CSRF flow. */
const requireWorkerToken: MiddlewareHandler = async (c, next) => {
  if (!WORKER_TOKEN) {
    return c.json({ success: false, message: "WORKER_TOKEN ยังไม่ได้ตั้งค่าในเซิร์ฟเวอร์", code: "NOT_CONFIGURED" }, 503);
  }
  const header = c.req.header("authorization") ?? "";
  const presented = header.toLowerCase().startsWith("bearer ") ? header.slice(7).trim() : "";
  if (!presented || !safeEqual(presented, WORKER_TOKEN)) {
    return c.json({ success: false, message: "worker token ไม่ถูกต้อง", code: "UNAUTHORIZED" }, 401);
  }
  await next();
};

const claimBody = z.object({
  workerId: z.string().min(1).max(120),
  hostname: z.string().max(191).optional(),
  version: z.string().max(40).optional(),
});

const completeBody = z.object({
  workerId: z.string().min(1).max(120),
  documentNo: z.string().max(64).nullish(),
  resultData: z.record(z.string(), z.unknown()).optional(),
});

const failBody = z.object({
  workerId: z.string().min(1).max(120),
  errorCode: z.string().max(80).optional(),
  errorMessage: z.string().max(4000),
  // set when the failure happened after Save was pressed: the document may exist,
  // so the task must go to a human instead of back into the queue
  requiresReview: z.boolean().default(false),
});

async function touchWorker(workerId: string, hostname?: string, version?: string, currentTaskId?: string | null) {
  await db
    .insert(workers)
    .values({ id: workerId, hostname: hostname ?? null, version: version ?? null, currentTaskId: currentTaskId ?? null })
    .onConflictDoUpdate({
      target: workers.id,
      set: {
        hostname: hostname ?? null,
        version: version ?? null,
        currentTaskId: currentTaskId ?? null,
        lastSeenAt: new Date(),
      },
    });
}

export const workerRoute = new Hono()
  .use("*", requireWorkerToken)

  /** Long-poll-free claim: the worker calls this on a loop and gets either a task or
   *  null. Selection and lease are done in one UPDATE ... WHERE id = (SELECT ... FOR
   *  UPDATE SKIP LOCKED) so two workers can never take the same document. */
  .post("/claim", zValidator("json", claimBody), async (c) => {
    const { workerId, hostname, version } = c.req.valid("json");
    await reapExpiredLeases();
    await touchWorker(workerId, hostname, version, null);

    const claimed = await db.execute<{ id: string }>(sql`
      update ${tasks}
      set status = 'PROCESSING',
          worker_id = ${workerId},
          attempts = ${tasks.attempts} + 1,
          started_at = coalesce(${tasks.startedAt}, now()),
          lease_expires_at = now() + (${tasks.timeoutSeconds} || ' seconds')::interval,
          updated_at = now()
      where id = (
        select t.id from ${tasks} t
        where t.status = 'QUEUED'
        order by t.priority desc, t.created_at asc
        limit 1
        for update skip locked
      )
      returning id
    `);

    const claimedId = claimed.rows[0]?.id;
    if (!claimedId) return c.json({ success: true, data: { task: null } });

    const [task] = await db.select().from(tasks).where(eq(tasks.id, claimedId)).limit(1);
    if (!task) return c.json({ success: true, data: { task: null } });

    await touchWorker(workerId, hostname, version, task.id);
    await logTaskEvent({
      taskId: task.id,
      event: "claimed",
      fromStatus: "QUEUED",
      toStatus: "PROCESSING",
      metadata: { workerId, attempt: task.attempts },
    });

    return c.json({
      success: true,
      data: {
        task: {
          id: task.id,
          documentType: task.documentType,
          payload: task.payload,
          idempotencyKey: task.idempotencyKey,
          timeoutSeconds: task.timeoutSeconds,
          attempts: task.attempts,
          leaseExpiresAt: task.leaseExpiresAt,
        },
      },
    });
  })

  .post("/tasks/:id/heartbeat", zValidator("json", claimBody.pick({ workerId: true }).extend({
    step: z.string().max(120).optional(),
  })), async (c) => {
    const id = c.req.param("id");
    const { workerId, step } = c.req.valid("json");
    const [task] = await db.select().from(tasks).where(eq(tasks.id, id)).limit(1);
    if (!task) return c.json({ success: false, message: "ไม่พบงาน", code: "NOT_FOUND" }, 404);
    if (task.workerId !== workerId || task.status !== "PROCESSING") {
      return c.json({ success: false, message: "งานนี้ไม่ได้ถืออยู่โดย worker นี้", code: "LEASE_LOST" }, 409);
    }

    const leaseExpiresAt = new Date(Date.now() + task.timeoutSeconds * 1000);
    await db.update(tasks).set({ leaseExpiresAt, updatedAt: new Date() }).where(eq(tasks.id, id));
    await touchWorker(workerId, undefined, undefined, id);
    if (step) await logTaskEvent({ taskId: id, event: "step", message: step });

    return c.json({ success: true, data: { leaseExpiresAt } });
  })

  .post("/tasks/:id/complete", zValidator("json", completeBody), async (c) => {
    const id = c.req.param("id");
    const { workerId, documentNo, resultData } = c.req.valid("json");
    const [task] = await db.select().from(tasks).where(eq(tasks.id, id)).limit(1);
    if (!task) return c.json({ success: false, message: "ไม่พบงาน", code: "NOT_FOUND" }, 404);
    if (task.status === "COMPLETED") return c.json({ success: true, data: { task } });
    if (task.workerId !== workerId) {
      return c.json({ success: false, message: "งานนี้ไม่ได้ถืออยู่โดย worker นี้", code: "LEASE_LOST" }, 409);
    }

    const [updated] = await db
      .update(tasks)
      .set({
        status: "COMPLETED",
        documentNo: documentNo ?? null,
        resultData: resultData ?? null,
        errorCode: null,
        errorMessage: null,
        leaseExpiresAt: null,
        finishedAt: new Date(),
        updatedAt: new Date(),
      })
      .where(eq(tasks.id, id))
      .returning();

    await logTaskEvent({
      taskId: id,
      event: "completed",
      fromStatus: task.status,
      toStatus: "COMPLETED",
      message: documentNo ? `เลขที่เอกสาร ${documentNo}` : undefined,
      metadata: { workerId },
    });
    await touchWorker(workerId, undefined, undefined, null);
    if (updated) await releaseChildren(updated);

    return c.json({ success: true, data: { task: updated } });
  })

  .post("/tasks/:id/fail", zValidator("json", failBody), async (c) => {
    const id = c.req.param("id");
    const { workerId, errorCode, errorMessage, requiresReview } = c.req.valid("json");
    const [task] = await db.select().from(tasks).where(eq(tasks.id, id)).limit(1);
    if (!task) return c.json({ success: false, message: "ไม่พบงาน", code: "NOT_FOUND" }, 404);
    if (task.workerId !== workerId) {
      return c.json({ success: false, message: "งานนี้ไม่ได้ถืออยู่โดย worker นี้", code: "LEASE_LOST" }, 409);
    }

    // Only failures that provably happened before Save may be retried automatically.
    const canRetry = !requiresReview && task.attempts < task.maxAttempts;
    const status = requiresReview ? "NEEDS_REVIEW" : canRetry ? "QUEUED" : "FAILED";

    const [updated] = await db
      .update(tasks)
      .set({
        status,
        errorCode: errorCode ?? null,
        errorMessage,
        workerId: status === "QUEUED" ? null : workerId,
        leaseExpiresAt: null,
        finishedAt: status === "QUEUED" ? null : new Date(),
        updatedAt: new Date(),
      })
      .where(eq(tasks.id, id))
      .returning();

    await logTaskEvent({
      taskId: id,
      event: "failed",
      fromStatus: task.status,
      toStatus: status,
      message: errorMessage,
      metadata: { workerId, errorCode, requiresReview },
    });
    await touchWorker(workerId, undefined, undefined, null);

    return c.json({ success: true, data: { task: updated } });
  })

  .post("/tasks/:id/screenshot", async (c) => {
    const id = c.req.param("id");
    const form = await c.req.formData();
    const file = form.get("file");
    if (!(file instanceof File)) return c.json({ success: false, message: "ไม่พบไฟล์", code: "NO_FILE" }, 400);

    const [task] = await db.select().from(tasks).where(eq(tasks.id, id)).limit(1);
    if (!task) return c.json({ success: false, message: "ไม่พบงาน", code: "NOT_FOUND" }, 404);

    try {
      const stored = await storeUpload("screenshots", file);
      await db
        .update(tasks)
        .set({ screenshotUrl: stored.url, updatedAt: new Date() })
        .where(eq(tasks.id, id));
      await logTaskEvent({ taskId: id, event: "screenshot", metadata: { url: stored.url } });
      return c.json({ success: true, data: { url: stored.url } });
    } catch (error) {
      return c.json({ success: false, message: (error as Error).message, code: "INVALID_FILE" }, 400);
    }
  })

  /** Lets the worker confirm, before re-keying, whether a document for this
   *  idempotency key already went in — the guard against duplicate AP entries. */
  .get("/lookup", zValidator("query", z.object({ idempotencyKey: z.string().min(1) })), async (c) => {
    const { idempotencyKey } = c.req.valid("query");
    const [task] = await db
      .select({
        id: tasks.id,
        status: tasks.status,
        documentNo: tasks.documentNo,
        documentType: tasks.documentType,
      })
      .from(tasks)
      .where(eq(tasks.idempotencyKey, idempotencyKey))
      .limit(1);
    return c.json({ success: true, data: { task: task ?? null } });
  })

  .get("/queue", async (c) => {
    const pending = await db
      .select({ id: tasks.id, documentType: tasks.documentType, priority: tasks.priority, createdAt: tasks.createdAt })
      .from(tasks)
      .where(or(eq(tasks.status, "QUEUED"), and(eq(tasks.status, "BLOCKED"), isNull(tasks.workerId))))
      .orderBy(desc(tasks.priority), asc(tasks.createdAt))
      .limit(50);
    const active = await db.select().from(workers).orderBy(desc(workers.lastSeenAt));
    return c.json({ success: true, data: { pending, workers: active } });
  });
