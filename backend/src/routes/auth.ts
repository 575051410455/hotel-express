import bcrypt from "bcryptjs";
import { and, eq, isNull } from "drizzle-orm";
import { Hono } from "hono";
import { zValidator } from "@hono/zod-validator";
import { z } from "zod";
import { db } from "../db";
import { refreshTokens, users } from "../db/schema";
import type { User } from "../db/schema";
import { recordAudit } from "../lib/audit";
import {
  clearAuthCookies,
  readRefreshToken,
  setAccessCookie,
  setCsrfCookie,
  setRefreshCookie,
} from "../lib/cookies";
import { ALLOW_PUBLIC_REGISTRATION } from "../lib/env";
import { REFRESH_TOKEN_TTL_DAYS, signAccessToken, signRefreshToken, verifyRefreshToken } from "../lib/jwt";
import { sendEmail } from "../lib/email";
import { twoFactorEmail } from "../lib/email-templates";
import { consumePasswordReset, issuePasswordReset } from "../lib/password-reset";
import { consumeRecoveryCode, generateRecoveryCodes } from "../lib/recovery";
import { hashToken, numericCode, randomToken } from "../lib/tokens";
import { authLimiter } from "../middleware/rate-limit";
import { currentUser, isExpired, requireAuth, toSafeUser } from "../middleware/auth";
import type { AuthEnv } from "../middleware/auth";

const MAX_FAILED_ATTEMPTS = 5;
const LOCK_DURATION_MS = 15 * 60 * 1000;
const TWO_FACTOR_TTL_MS = 10 * 60 * 1000;

const credentials = z.object({
  email: z.string().email(),
  password: z.string().min(1),
  code: z.string().optional(),
  recoveryCode: z.string().optional(),
});

const registration = z.object({
  name: z.string().min(1).max(255),
  email: z.string().email(),
  password: z.string().min(8).max(128),
});

async function issueSession(c: Parameters<typeof setAccessCookie>[0], user: User) {
  const jti = randomToken(16);
  const refresh = signRefreshToken({ sub: user.id, jti });
  await db.insert(refreshTokens).values({
    userId: user.id,
    tokenHash: hashToken(refresh),
    expiresAt: new Date(Date.now() + REFRESH_TOKEN_TTL_DAYS * 24 * 60 * 60 * 1000),
  });

  setAccessCookie(c, signAccessToken({ sub: user.id, email: user.email, role: user.role }));
  setRefreshCookie(c, refresh);
  setCsrfCookie(c, randomToken(24));
}

export const authRoute = new Hono<AuthEnv>()
  .post("/register", authLimiter, zValidator("json", registration), async (c) => {
    if (!ALLOW_PUBLIC_REGISTRATION) {
      return c.json(
        { success: false, message: "ระบบปิดการสมัครสมาชิกด้วยตนเอง", code: "REGISTRATION_DISABLED" },
        403,
      );
    }
    const { name, email, password } = c.req.valid("json");
    const normalized = email.toLowerCase();

    const [existing] = await db.select().from(users).where(eq(users.email, normalized)).limit(1);
    if (existing) {
      return c.json({ success: false, message: "อีเมลนี้ถูกใช้แล้ว", code: "EMAIL_TAKEN" }, 409);
    }

    const [created] = await db
      .insert(users)
      .values({ name, email: normalized, passwordHash: await bcrypt.hash(password, 12) })
      .returning();
    if (!created) return c.json({ success: false, message: "สร้างบัญชีไม่สำเร็จ" }, 500);

    await issueSession(c, created);
    await recordAudit(c, "auth.register", created.id);
    return c.json({ success: true, data: { user: toSafeUser(created) } }, 201);
  })

  .post("/login", authLimiter, zValidator("json", credentials), async (c) => {
    const { email, password, code, recoveryCode } = c.req.valid("json");
    const [user] = await db
      .select()
      .from(users)
      .where(and(eq(users.email, email.toLowerCase()), isNull(users.deletedAt)))
      .limit(1);

    const invalid = { success: false, message: "อีเมลหรือรหัสผ่านไม่ถูกต้อง", code: "INVALID_CREDENTIALS" } as const;
    if (!user) return c.json(invalid, 401);

    if (user.lockedUntil && user.lockedUntil.getTime() > Date.now()) {
      return c.json(
        { success: false, message: "บัญชีถูกล็อกชั่วคราว กรุณารอสักครู่", code: "ACCOUNT_LOCKED" },
        423,
      );
    }

    if (!(await bcrypt.compare(password, user.passwordHash))) {
      const attempts = user.failedLoginAttempts + 1;
      await db
        .update(users)
        .set({
          failedLoginAttempts: attempts,
          lockedUntil: attempts >= MAX_FAILED_ATTEMPTS ? new Date(Date.now() + LOCK_DURATION_MS) : null,
          updatedAt: new Date(),
        })
        .where(eq(users.id, user.id));
      await recordAudit(c, "auth.login_failed", user.id, { attempts });
      return c.json(invalid, 401);
    }

    if (isExpired(user)) {
      return c.json({ success: false, message: "บัญชีหมดอายุแล้ว", code: "ACCOUNT_EXPIRED" }, 403);
    }

    if (user.twoFactorEnabled) {
      if (recoveryCode) {
        if (!(await consumeRecoveryCode(user.id, recoveryCode))) {
          return c.json({ success: false, message: "รหัสกู้คืนไม่ถูกต้อง", code: "INVALID_RECOVERY_CODE" }, 401);
        }
      } else if (!code) {
        const generated = numericCode();
        await db
          .update(users)
          .set({
            twoFactorCode: hashToken(generated),
            twoFactorCodeExpiresAt: new Date(Date.now() + TWO_FACTOR_TTL_MS),
            updatedAt: new Date(),
          })
          .where(eq(users.id, user.id));
        await sendEmail(user.email, twoFactorEmail(generated));
        return c.json({ success: true, message: "ส่งรหัสยืนยันไปที่อีเมลแล้ว", data: { twoFactorRequired: true } });
      } else {
        const expired = !user.twoFactorCodeExpiresAt || user.twoFactorCodeExpiresAt.getTime() < Date.now();
        if (expired || user.twoFactorCode !== hashToken(code)) {
          return c.json({ success: false, message: "รหัสยืนยันไม่ถูกต้องหรือหมดอายุ", code: "INVALID_2FA_CODE" }, 401);
        }
      }
    }

    await db
      .update(users)
      .set({
        failedLoginAttempts: 0,
        lockedUntil: null,
        twoFactorCode: null,
        twoFactorCodeExpiresAt: null,
        updatedAt: new Date(),
      })
      .where(eq(users.id, user.id));

    await issueSession(c, user);
    await recordAudit(c, "auth.login", user.id);
    return c.json({ success: true, data: { user: toSafeUser(user), twoFactorRequired: false } });
  })

  .post("/refresh", async (c) => {
    const token = readRefreshToken(c);
    if (!token) return c.json({ success: false, message: "ไม่มี refresh token", code: "NO_REFRESH_TOKEN" }, 401);

    const payload = verifyRefreshToken(token);
    if (!payload) {
      clearAuthCookies(c);
      return c.json({ success: false, message: "refresh token ไม่ถูกต้อง", code: "INVALID_REFRESH_TOKEN" }, 401);
    }

    const [stored] = await db
      .select()
      .from(refreshTokens)
      .where(eq(refreshTokens.tokenHash, hashToken(token)))
      .limit(1);

    if (!stored || stored.expiresAt.getTime() < Date.now()) {
      clearAuthCookies(c);
      return c.json({ success: false, message: "refresh token หมดอายุ", code: "INVALID_REFRESH_TOKEN" }, 401);
    }

    if (stored.revokedAt) {
      // A revoked token being presented means it leaked: drop every session for
      // this user rather than just refusing this one request.
      await db
        .update(refreshTokens)
        .set({ revokedAt: new Date() })
        .where(and(eq(refreshTokens.userId, stored.userId), isNull(refreshTokens.revokedAt)));
      clearAuthCookies(c);
      await recordAudit(c, "auth.refresh_reuse_detected", stored.userId);
      return c.json({ success: false, message: "ตรวจพบการใช้ token ซ้ำ", code: "REFRESH_REUSE" }, 401);
    }

    const [user] = await db
      .select()
      .from(users)
      .where(and(eq(users.id, stored.userId), isNull(users.deletedAt)))
      .limit(1);
    if (!user || isExpired(user)) {
      clearAuthCookies(c);
      return c.json({ success: false, message: "บัญชีใช้งานไม่ได้", code: "ACCOUNT_EXPIRED" }, 403);
    }

    const jti = randomToken(16);
    const nextToken = signRefreshToken({ sub: user.id, jti });
    const [next] = await db
      .insert(refreshTokens)
      .values({
        userId: user.id,
        tokenHash: hashToken(nextToken),
        expiresAt: new Date(Date.now() + REFRESH_TOKEN_TTL_DAYS * 24 * 60 * 60 * 1000),
      })
      .returning();

    await db
      .update(refreshTokens)
      .set({ revokedAt: new Date(), replacedById: next?.id ?? null })
      .where(eq(refreshTokens.id, stored.id));

    setAccessCookie(c, signAccessToken({ sub: user.id, email: user.email, role: user.role }));
    setRefreshCookie(c, nextToken);
    setCsrfCookie(c, randomToken(24));
    return c.json({ success: true, data: { user: toSafeUser(user) } });
  })

  .post("/logout", async (c) => {
    const token = readRefreshToken(c);
    if (token) {
      await db
        .update(refreshTokens)
        .set({ revokedAt: new Date() })
        .where(eq(refreshTokens.tokenHash, hashToken(token)));
    }
    clearAuthCookies(c);
    return c.json({ success: true, message: "ออกจากระบบแล้ว" });
  })

  .get("/me", requireAuth, async (c) => {
    return c.json({ success: true, data: { user: toSafeUser(currentUser(c)) } });
  })

  .post("/forgot-password", authLimiter, zValidator("json", z.object({ email: z.string().email() })), async (c) => {
    await issuePasswordReset(c.req.valid("json").email);
    return c.json({ success: true, message: "ถ้าอีเมลนี้มีอยู่ในระบบ เราได้ส่งลิงก์ตั้งรหัสผ่านใหม่ไปแล้ว" });
  })

  .post(
    "/reset-password",
    authLimiter,
    zValidator("json", z.object({ token: z.string().min(1), password: z.string().min(8).max(128) })),
    async (c) => {
      const { token, password } = c.req.valid("json");
      const userId = await consumePasswordReset(token);
      if (!userId) {
        return c.json({ success: false, message: "ลิงก์ไม่ถูกต้องหรือหมดอายุ", code: "INVALID_RESET_TOKEN" }, 400);
      }
      await db
        .update(users)
        .set({
          passwordHash: await bcrypt.hash(password, 12),
          failedLoginAttempts: 0,
          lockedUntil: null,
          updatedAt: new Date(),
        })
        .where(eq(users.id, userId));
      // every existing session is invalidated when the password changes
      await db
        .update(refreshTokens)
        .set({ revokedAt: new Date() })
        .where(and(eq(refreshTokens.userId, userId), isNull(refreshTokens.revokedAt)));
      await recordAudit(c, "auth.password_reset", userId);
      return c.json({ success: true, message: "ตั้งรหัสผ่านใหม่เรียบร้อย" });
    },
  )

  .post("/recovery-codes", requireAuth, async (c) => {
    const user = currentUser(c);
    const codes = await generateRecoveryCodes(user.id);
    await recordAudit(c, "auth.recovery_codes_generated", user.id);
    return c.json({ success: true, data: { codes } });
  });
