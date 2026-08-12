import { and, count, desc, eq, gte, lte } from "drizzle-orm";
import { Hono } from "hono";
import { zValidator } from "@hono/zod-validator";
import { z } from "zod";
import { db } from "../db";
import { auditLogs, users } from "../db/schema";
import { requireAdmin } from "../middleware/auth";
import type { AuthEnv } from "../middleware/auth";

const query = z.object({
  page: z.coerce.number().int().min(1).default(1),
  pageSize: z.coerce.number().int().min(1).max(100).default(50),
  action: z.string().optional(),
  userId: z.coerce.number().int().optional(),
  from: z.string().datetime().optional(),
  to: z.string().datetime().optional(),
});

export const auditLogsRoute = new Hono<AuthEnv>().get(
  "/",
  requireAdmin,
  zValidator("query", query),
  async (c) => {
    const { page, pageSize, action, userId, from, to } = c.req.valid("query");
    const conditions = [
      action ? eq(auditLogs.action, action) : undefined,
      userId ? eq(auditLogs.userId, userId) : undefined,
      from ? gte(auditLogs.createdAt, new Date(from)) : undefined,
      to ? lte(auditLogs.createdAt, new Date(to)) : undefined,
    ].filter((v) => v !== undefined);
    const filter = conditions.length ? and(...conditions) : undefined;

    const items = await db
      .select({
        id: auditLogs.id,
        action: auditLogs.action,
        userId: auditLogs.userId,
        userEmail: users.email,
        ipAddress: auditLogs.ipAddress,
        userAgent: auditLogs.userAgent,
        metadata: auditLogs.metadata,
        createdAt: auditLogs.createdAt,
      })
      .from(auditLogs)
      .leftJoin(users, eq(users.id, auditLogs.userId))
      .where(filter)
      .orderBy(desc(auditLogs.createdAt))
      .limit(pageSize)
      .offset((page - 1) * pageSize);

    const [total] = await db.select({ value: count() }).from(auditLogs).where(filter);
    return c.json({ success: true, data: { items, total: total?.value ?? 0, page, pageSize } });
  },
);
