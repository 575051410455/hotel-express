import { sql } from "drizzle-orm";
import type { MiddlewareHandler } from "hono";
import { db } from "../db";
import { rateLimitBuckets } from "../db/schema";
import { clientIp } from "../lib/audit";
import { isProduction } from "../lib/env";

export interface RateLimitResult {
  count: number;
  resetAt: Date;
}

export interface RateLimitStore {
  increment(key: string, windowMs: number): Promise<RateLimitResult>;
}

class MemoryStore implements RateLimitStore {
  #buckets = new Map<string, RateLimitResult>();

  constructor() {
    const timer = setInterval(() => {
      const now = Date.now();
      for (const [key, bucket] of this.#buckets) {
        if (bucket.resetAt.getTime() <= now) this.#buckets.delete(key);
      }
    }, 60_000);
    // unref so this housekeeping timer never keeps the process alive on shutdown
    timer.unref?.();
  }

  async increment(key: string, windowMs: number): Promise<RateLimitResult> {
    const now = Date.now();
    const existing = this.#buckets.get(key);
    if (!existing || existing.resetAt.getTime() <= now) {
      const fresh = { count: 1, resetAt: new Date(now + windowMs) };
      this.#buckets.set(key, fresh);
      return fresh;
    }
    existing.count += 1;
    return existing;
  }
}

class PostgresStore implements RateLimitStore {
  async increment(key: string, windowMs: number): Promise<RateLimitResult> {
    const resetAt = new Date(Date.now() + windowMs);
    // Single atomic UPSERT: the window is reset inside the same statement that
    // increments it, so concurrent instances cannot both "reset and count 1".
    const rows = await db
      .insert(rateLimitBuckets)
      .values({ key, count: 1, resetAt })
      .onConflictDoUpdate({
        target: rateLimitBuckets.key,
        set: {
          count: sql`case when ${rateLimitBuckets.resetAt} <= now() then 1 else ${rateLimitBuckets.count} + 1 end`,
          resetAt: sql`case when ${rateLimitBuckets.resetAt} <= now() then ${resetAt.toISOString()}::timestamptz else ${rateLimitBuckets.resetAt} end`,
        },
      })
      .returning();

    const row = rows[0];
    return row ? { count: row.count, resetAt: row.resetAt } : { count: 1, resetAt };
  }
}

function selectStore(): RateLimitStore {
  const configured = process.env.RATE_LIMIT_BACKEND;
  const backend = configured || (isProduction ? "postgres" : "memory");
  // memory buckets are per-process; with more than one instance they under-count
  if (backend === "postgres") return new PostgresStore();
  return new MemoryStore();
}

const store = selectStore();

interface LimiterOptions {
  prefix: string;
  limit: number;
  windowMs: number;
}

function createLimiter({ prefix, limit, windowMs }: LimiterOptions): MiddlewareHandler {
  return async (c, next) => {
    const key = `${prefix}:${clientIp(c)}`;
    const { count, resetAt } = await store.increment(key, windowMs);
    const remaining = Math.max(0, limit - count);

    c.header("X-RateLimit-Limit", String(limit));
    c.header("X-RateLimit-Remaining", String(remaining));
    c.header("X-RateLimit-Reset", String(Math.ceil(resetAt.getTime() / 1000)));

    if (count > limit) {
      const retryAfter = Math.max(1, Math.ceil((resetAt.getTime() - Date.now()) / 1000));
      c.header("Retry-After", String(retryAfter));
      return c.json(
        { success: false, message: "มีคำขอมากเกินไป กรุณาลองใหม่ภายหลัง", code: "RATE_LIMITED" },
        429,
      );
    }
    await next();
  };
}

export const generalLimiter = createLimiter({ prefix: "gen", limit: 300, windowMs: 60_000 });
export const authLimiter = createLimiter({ prefix: "auth", limit: 10, windowMs: 60_000 });
