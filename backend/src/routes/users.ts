import bcrypt from "bcryptjs";
import { and, count, desc, eq, ilike, isNull, or } from "drizzle-orm";
import { Hono } from "hono";
import { zValidator } from "@hono/zod-validator";
import { z } from "zod";
import { db } from "../db";
import { users } from "../db/schema";
import { recordAudit } from "../lib/audit";
import { storeUpload } from "../lib/avatar";
import { currentUser, requireAdmin, requireAuth, toSafeUser } from "../middleware/auth";
import type { AuthEnv } from "../middleware/auth";

const listQuery = z.object({
  page: z.coerce.number().int().min(1).default(1),
  pageSize: z.coerce.number().int().min(1).max(100).default(20),
  search: z.string().optional(),
});

const profilePatch = z.object({
  name: z.string().min(1).max(255).optional(),
  firstName: z.string().max(120).nullish(),
  lastName: z.string().max(120).nullish(),
  phone: z.string().max(40).nullish(),
  country: z.string().max(80).nullish(),
});

const adminUserBody = z.object({
  name: z.string().min(1).max(255),
  email: z.string().email(),
  password: z.string().min(8).max(128),
  role: z.enum(["admin", "user"]).default("user"),
  expiresAt: z.string().datetime().nullish(),
});

export const usersRoute = new Hono<AuthEnv>()
  .get("/", requireAdmin, zValidator("query", listQuery), async (c) => {
    const { page, pageSize, search } = c.req.valid("query");
    const filter = search
      ? and(
          isNull(users.deletedAt),
          or(ilike(users.name, `%${search}%`), ilike(users.email, `%${search}%`)),
        )
      : isNull(users.deletedAt);

    const rows = await db
      .select()
      .from(users)
      .where(filter)
      .orderBy(desc(users.createdAt))
      .limit(pageSize)
      .offset((page - 1) * pageSize);
    const [total] = await db.select({ value: count() }).from(users).where(filter);

    return c.json({
      success: true,
      data: { items: rows.map(toSafeUser), total: total?.value ?? 0, page, pageSize },
    });
  })

  .post("/", requireAdmin, zValidator("json", adminUserBody), async (c) => {
    const body = c.req.valid("json");
    const email = body.email.toLowerCase();
    const [existing] = await db.select().from(users).where(eq(users.email, email)).limit(1);
    if (existing) return c.json({ success: false, message: "อีเมลนี้ถูกใช้แล้ว", code: "EMAIL_TAKEN" }, 409);

    const [created] = await db
      .insert(users)
      .values({
        name: body.name,
        email,
        role: body.role,
        passwordHash: await bcrypt.hash(body.password, 12),
        expiresAt: body.expiresAt ? new Date(body.expiresAt) : null,
      })
      .returning();
    if (!created) return c.json({ success: false, message: "สร้างผู้ใช้ไม่สำเร็จ" }, 500);

    await recordAudit(c, "users.create", currentUser(c).id, { targetUserId: created.id });
    return c.json({ success: true, data: { user: toSafeUser(created) } }, 201);
  })

  .patch("/me", requireAuth, zValidator("json", profilePatch), async (c) => {
    const user = currentUser(c);
    const [updated] = await db
      .update(users)
      .set({ ...c.req.valid("json"), updatedAt: new Date() })
      .where(eq(users.id, user.id))
      .returning();
    if (!updated) return c.json({ success: false, message: "ไม่พบผู้ใช้" }, 404);
    return c.json({ success: true, data: { user: toSafeUser(updated) } });
  })

  .post("/me/password", requireAuth, zValidator("json", z.object({
    currentPassword: z.string().min(1),
    newPassword: z.string().min(8).max(128),
  })), async (c) => {
    const user = currentUser(c);
    const { currentPassword, newPassword } = c.req.valid("json");
    if (!(await bcrypt.compare(currentPassword, user.passwordHash))) {
      return c.json({ success: false, message: "รหัสผ่านเดิมไม่ถูกต้อง", code: "INVALID_PASSWORD" }, 400);
    }
    await db
      .update(users)
      .set({ passwordHash: await bcrypt.hash(newPassword, 12), updatedAt: new Date() })
      .where(eq(users.id, user.id));
    await recordAudit(c, "users.password_changed", user.id);
    return c.json({ success: true, message: "เปลี่ยนรหัสผ่านเรียบร้อย" });
  })

  .post("/me/avatar", requireAuth, async (c) => {
    const form = await c.req.formData();
    const file = form.get("file");
    if (!(file instanceof File)) {
      return c.json({ success: false, message: "ไม่พบไฟล์", code: "NO_FILE" }, 400);
    }
    try {
      const stored = await storeUpload("avatars", file);
      const [updated] = await db
        .update(users)
        .set({ avatarUrl: stored.url, updatedAt: new Date() })
        .where(eq(users.id, currentUser(c).id))
        .returning();
      if (!updated) return c.json({ success: false, message: "ไม่พบผู้ใช้" }, 404);
      return c.json({ success: true, data: { user: toSafeUser(updated) } });
    } catch (error) {
      return c.json({ success: false, message: (error as Error).message, code: "INVALID_FILE" }, 400);
    }
  })

  .patch("/:id", requireAdmin, zValidator("json", z.object({
    name: z.string().min(1).max(255).optional(),
    role: z.enum(["admin", "user"]).optional(),
    twoFactorEnabled: z.boolean().optional(),
    expiresAt: z.string().datetime().nullish(),
  })), async (c) => {
    const id = Number(c.req.param("id"));
    if (!Number.isInteger(id)) return c.json({ success: false, message: "id ไม่ถูกต้อง" }, 400);
    const body = c.req.valid("json");
    const [updated] = await db
      .update(users)
      .set({
        ...body,
        expiresAt: body.expiresAt === undefined ? undefined : body.expiresAt ? new Date(body.expiresAt) : null,
        updatedAt: new Date(),
      })
      .where(and(eq(users.id, id), isNull(users.deletedAt)))
      .returning();
    if (!updated) return c.json({ success: false, message: "ไม่พบผู้ใช้" }, 404);
    await recordAudit(c, "users.update", currentUser(c).id, { targetUserId: id });
    return c.json({ success: true, data: { user: toSafeUser(updated) } });
  })

  .delete("/:id", requireAdmin, async (c) => {
    const id = Number(c.req.param("id"));
    if (!Number.isInteger(id)) return c.json({ success: false, message: "id ไม่ถูกต้อง" }, 400);
    const actor = currentUser(c);
    if (actor.id === id) {
      return c.json({ success: false, message: "ลบบัญชีตัวเองไม่ได้", code: "SELF_DELETE" }, 400);
    }
    const [deleted] = await db
      .update(users)
      .set({ deletedAt: new Date(), updatedAt: new Date() })
      .where(and(eq(users.id, id), isNull(users.deletedAt)))
      .returning();
    if (!deleted) return c.json({ success: false, message: "ไม่พบผู้ใช้" }, 404);
    await recordAudit(c, "users.delete", actor.id, { targetUserId: id });
    return c.json({ success: true, message: "ลบผู้ใช้เรียบร้อย" });
  });
