import { and, count, desc, eq, gte, ilike, lte, or, sql } from "drizzle-orm";
import { Hono } from "hono";
import { zValidator } from "@hono/zod-validator";
import { z } from "zod";
import { db } from "../db";
import { taskEvents, tasks, users } from "../db/schema";
import { recordAudit } from "../lib/audit";
import {
  DEFAULT_TIMEOUT_SECONDS,
  DOCUMENT_TYPES,
  TASK_STATUSES,
  logTaskEvent,
  validatePayload,
} from "../lib/task-flow";
import type { DocumentType } from "../lib/task-flow";
import { currentUser, requireAuth } from "../middleware/auth";
import type { AuthEnv } from "../middleware/auth";

const listQuery = z.object({
  page: z.coerce.number().int().min(1).default(1),
  pageSize: z.coerce.number().int().min(1).max(100).default(25),
  status: z.enum(TASK_STATUSES).optional(),
  documentType: z.enum(DOCUMENT_TYPES).optional(),
  search: z.string().optional(),
  from: z.string().datetime().optional(),
  to: z.string().datetime().optional(),
});

const createBody = z.object({
  documentType: z.enum(DOCUMENT_TYPES),
  payload: z.record(z.string(), z.unknown()),
  idempotencyKey: z.string().min(1).max(191),
  parentTaskId: z.string().uuid().nullish(),
  priority: z.number().int().min(-100).max(100).default(0),
  timeoutSeconds: z.number().int().min(30).max(1800).optional(),
});

export const tasksRoute = new Hono<AuthEnv>()
  .get("/", requireAuth, zValidator("query", listQuery), async (c) => {
    const { page, pageSize, status, documentType, search, from, to } = c.req.valid("query");
    const conditions = [
      status ? eq(tasks.status, status) : undefined,
      documentType ? eq(tasks.documentType, documentType) : undefined,
      from ? gte(tasks.createdAt, new Date(from)) : undefined,
      to ? lte(tasks.createdAt, new Date(to)) : undefined,
      search
        ? or(ilike(tasks.documentNo, `%${search}%`), ilike(tasks.idempotencyKey, `%${search}%`))
        : undefined,
    ].filter((v) => v !== undefined);
    const filter = conditions.length ? and(...conditions) : undefined;

    const items = await db
      .select({
        id: tasks.id,
        documentType: tasks.documentType,
        status: tasks.status,
        documentNo: tasks.documentNo,
        idempotencyKey: tasks.idempotencyKey,
        priority: tasks.priority,
        attempts: tasks.attempts,
        errorCode: tasks.errorCode,
        errorMessage: tasks.errorMessage,
        screenshotUrl: tasks.screenshotUrl,
        parentTaskId: tasks.parentTaskId,
        workerId: tasks.workerId,
        startedAt: tasks.startedAt,
        finishedAt: tasks.finishedAt,
        createdAt: tasks.createdAt,
        createdByEmail: users.email,
      })
      .from(tasks)
      .leftJoin(users, eq(users.id, tasks.createdBy))
      .where(filter)
      .orderBy(desc(tasks.createdAt))
      .limit(pageSize)
      .offset((page - 1) * pageSize);

    const [total] = await db.select({ value: count() }).from(tasks).where(filter);
    return c.json({ success: true, data: { items, total: total?.value ?? 0, page, pageSize } });
  })

  .get("/stats", requireAuth, async (c) => {
    const rows = await db
      .select({ status: tasks.status, value: count() })
      .from(tasks)
      .groupBy(tasks.status);

    const byStatus = Object.fromEntries(TASK_STATUSES.map((s) => [s, 0])) as Record<
      (typeof TASK_STATUSES)[number],
      number
    >;
    for (const row of rows) byStatus[row.status] = row.value;

    const byType = await db
      .select({ documentType: tasks.documentType, value: count() })
      .from(tasks)
      .groupBy(tasks.documentType);

    const recent = await db
      .select({
        day: sql<string>`to_char(date_trunc('day', ${tasks.createdAt}), 'YYYY-MM-DD')`,
        status: tasks.status,
        value: count(),
      })
      .from(tasks)
      .where(gte(tasks.createdAt, new Date(Date.now() - 14 * 24 * 60 * 60 * 1000)))
      .groupBy(sql`date_trunc('day', ${tasks.createdAt})`, tasks.status)
      .orderBy(sql`date_trunc('day', ${tasks.createdAt})`);

    return c.json({ success: true, data: { byStatus, byType, recent } });
  })

  .post("/", requireAuth, zValidator("json", createBody), async (c) => {
    const body = c.req.valid("json");
    const documentType = body.documentType as DocumentType;

    const parsed = validatePayload(documentType, body.payload);
    if (!parsed.success) {
      return c.json(
        {
          success: false,
          message: `payload ของเอกสาร ${documentType} ไม่ถูกต้อง`,
          code: "INVALID_PAYLOAD",
          data: { issues: parsed.error.issues },
        },
        400,
      );
    }

    // A repeat submission of the same key returns the original task instead of
    // creating a second one — a duplicate here becomes a duplicate accounting entry.
    const [existing] = await db
      .select()
      .from(tasks)
      .where(eq(tasks.idempotencyKey, body.idempotencyKey))
      .limit(1);
    if (existing) {
      return c.json({ success: true, message: "มีงานที่ใช้ idempotencyKey นี้อยู่แล้ว", data: { task: existing } });
    }

    if (body.parentTaskId) {
      const [parent] = await db.select().from(tasks).where(eq(tasks.id, body.parentTaskId)).limit(1);
      if (!parent) return c.json({ success: false, message: "ไม่พบงานแม่", code: "PARENT_NOT_FOUND" }, 400);
    }

    const [created] = await db
      .insert(tasks)
      .values({
        documentType,
        payload: parsed.data,
        idempotencyKey: body.idempotencyKey,
        parentTaskId: body.parentTaskId ?? null,
        priority: body.priority,
        timeoutSeconds: body.timeoutSeconds ?? DEFAULT_TIMEOUT_SECONDS[documentType],
        status: body.parentTaskId ? "BLOCKED" : "QUEUED",
        createdBy: currentUser(c).id,
      })
      .returning();
    if (!created) return c.json({ success: false, message: "สร้างงานไม่สำเร็จ" }, 500);

    await logTaskEvent({ taskId: created.id, event: "created", toStatus: created.status });
    await recordAudit(c, "tasks.create", currentUser(c).id, { taskId: created.id, documentType });
    return c.json({ success: true, data: { task: created } }, 201);
  })

  .get("/:id", requireAuth, async (c) => {
    const [task] = await db.select().from(tasks).where(eq(tasks.id, c.req.param("id"))).limit(1);
    if (!task) return c.json({ success: false, message: "ไม่พบงาน", code: "NOT_FOUND" }, 404);

    const events = await db
      .select()
      .from(taskEvents)
      .where(eq(taskEvents.taskId, task.id))
      .orderBy(desc(taskEvents.createdAt))
      .limit(200);
    const children = await db.select().from(tasks).where(eq(tasks.parentTaskId, task.id));

    return c.json({ success: true, data: { task, events, children } });
  })

  .post("/:id/retry", requireAuth, async (c) => {
    const id = c.req.param("id");
    const [task] = await db.select().from(tasks).where(eq(tasks.id, id)).limit(1);
    if (!task) return c.json({ success: false, message: "ไม่พบงาน", code: "NOT_FOUND" }, 404);

    if (!["FAILED", "NEEDS_REVIEW", "CANCELLED"].includes(task.status)) {
      return c.json(
        { success: false, message: "สั่งรันใหม่ได้เฉพาะงานที่ FAILED / NEEDS_REVIEW / CANCELLED", code: "INVALID_STATE" },
        409,
      );
    }

    const [updated] = await db
      .update(tasks)
      .set({
        status: "QUEUED",
        errorCode: null,
        errorMessage: null,
        workerId: null,
        leaseExpiresAt: null,
        finishedAt: null,
        updatedAt: new Date(),
      })
      .where(eq(tasks.id, id))
      .returning();

    await logTaskEvent({
      taskId: id,
      event: "retry_requested",
      fromStatus: task.status,
      toStatus: "QUEUED",
      // an operator confirming there is no duplicate is the only thing that makes a
      // re-run of a financial document safe
      message: `สั่งรันใหม่โดย ${currentUser(c).email}`,
    });
    await recordAudit(c, "tasks.retry", currentUser(c).id, { taskId: id, previousStatus: task.status });
    return c.json({ success: true, data: { task: updated } });
  })

  .post("/:id/cancel", requireAuth, async (c) => {
    const id = c.req.param("id");
    const [task] = await db.select().from(tasks).where(eq(tasks.id, id)).limit(1);
    if (!task) return c.json({ success: false, message: "ไม่พบงาน", code: "NOT_FOUND" }, 404);
    if (!["PENDING", "BLOCKED", "QUEUED"].includes(task.status)) {
      return c.json(
        { success: false, message: "ยกเลิกได้เฉพาะงานที่ยังไม่เริ่มทำ", code: "INVALID_STATE" },
        409,
      );
    }
    const [updated] = await db
      .update(tasks)
      .set({ status: "CANCELLED", finishedAt: new Date(), updatedAt: new Date() })
      .where(eq(tasks.id, id))
      .returning();
    await logTaskEvent({ taskId: id, event: "cancelled", fromStatus: task.status, toStatus: "CANCELLED" });
    await recordAudit(c, "tasks.cancel", currentUser(c).id, { taskId: id });
    return c.json({ success: true, data: { task: updated } });
  })

  .post(
    "/:id/resolve",
    requireAuth,
    zValidator("json", z.object({ documentNo: z.string().min(1).nullish(), note: z.string().max(500).optional() })),
    async (c) => {
      const id = c.req.param("id");
      const { documentNo, note } = c.req.valid("json");
      const [task] = await db.select().from(tasks).where(eq(tasks.id, id)).limit(1);
      if (!task) return c.json({ success: false, message: "ไม่พบงาน", code: "NOT_FOUND" }, 404);
      if (!["NEEDS_REVIEW", "FAILED"].includes(task.status)) {
        return c.json({ success: false, message: "ปิดงานด้วยมือได้เฉพาะงานที่รอตรวจสอบ", code: "INVALID_STATE" }, 409);
      }

      const [updated] = await db
        .update(tasks)
        .set({
          status: "COMPLETED",
          documentNo: documentNo ?? task.documentNo,
          finishedAt: new Date(),
          updatedAt: new Date(),
        })
        .where(eq(tasks.id, id))
        .returning();

      await logTaskEvent({
        taskId: id,
        event: "resolved_manually",
        fromStatus: task.status,
        toStatus: "COMPLETED",
        message: note ?? `ปิดงานด้วยมือโดย ${currentUser(c).email}`,
        metadata: { documentNo },
      });
      await recordAudit(c, "tasks.resolve", currentUser(c).id, { taskId: id, documentNo });
      return c.json({ success: true, data: { task: updated } });
    },
  );
