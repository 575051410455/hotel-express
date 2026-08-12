import { and, eq, isNull } from "drizzle-orm";
import type { Context, MiddlewareHandler } from "hono";
import { db } from "../db";
import { users } from "../db/schema";
import { CSRF_COOKIE, readAccessToken, setCsrfCookie } from "../lib/cookies";
import { verifyAccessToken } from "../lib/jwt";
import { randomToken } from "../lib/tokens";
import { getCookie } from "hono/cookie";
import type { User } from "../db/schema";

export interface AuthEnv {
  Variables: {
    user: User | null;
  };
}

export type SafeUser = Omit<User, "passwordHash" | "twoFactorCode" | "twoFactorCodeExpiresAt">;

export function toSafeUser(user: User): SafeUser {
  const { passwordHash: _p, twoFactorCode: _c, twoFactorCodeExpiresAt: _e, ...rest } = user;
  return rest;
}

/** Populates c.var.user when a valid access token is present. Never rejects — routes
 *  that require a user call requireAuth. */
export const getUser: MiddlewareHandler<AuthEnv> = async (c, next) => {
  c.set("user", null);
  const token = readAccessToken(c);
  if (token) {
    const payload = verifyAccessToken(token);
    if (payload) {
      const [user] = await db
        .select()
        .from(users)
        .where(and(eq(users.id, payload.sub), isNull(users.deletedAt)))
        .limit(1);
      if (user && !isExpired(user)) {
        c.set("user", user);
        // Sliding window: every authenticated request re-issues the CSRF cookie so a
        // long-lived session never hits a stale/expired token mid-work.
        if (!getCookie(c, CSRF_COOKIE)) setCsrfCookie(c, randomToken(24));
        else setCsrfCookie(c, getCookie(c, CSRF_COOKIE) as string);
      }
    }
  }
  await next();
};

export function isExpired(user: User): boolean {
  return user.expiresAt !== null && user.expiresAt.getTime() <= Date.now();
}

export const requireAuth: MiddlewareHandler<AuthEnv> = async (c, next) => {
  if (!c.get("user")) {
    return c.json({ success: false, message: "ต้องเข้าสู่ระบบก่อน", code: "UNAUTHORIZED" }, 401);
  }
  await next();
};

export const requireAdmin: MiddlewareHandler<AuthEnv> = async (c, next) => {
  const user = c.get("user");
  if (!user) {
    return c.json({ success: false, message: "ต้องเข้าสู่ระบบก่อน", code: "UNAUTHORIZED" }, 401);
  }
  if (user.role !== "admin") {
    return c.json({ success: false, message: "ต้องเป็นผู้ดูแลระบบ", code: "FORBIDDEN" }, 403);
  }
  await next();
};

export function currentUser(c: Context<AuthEnv>): User {
  const user = c.get("user");
  if (!user) throw new Error("currentUser called on an unauthenticated request");
  return user;
}
