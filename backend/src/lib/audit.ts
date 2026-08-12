import type { Context } from "hono";
import { db } from "../db";
import { auditLogs } from "../db/schema";
import { TRUST_PROXY } from "./env";

export function clientIp(c: Context): string {
  // x-forwarded-for is caller-controlled unless a proxy we trust rewrote it, so it
  // is only read when TRUST_PROXY says there is such a proxy in front.
  if (TRUST_PROXY) {
    const forwarded = c.req.header("x-forwarded-for");
    const first = forwarded?.split(",")[0]?.trim();
    if (first) return first;
  }
  const info = c.env as { remoteAddr?: { address?: string } } | undefined;
  return info?.remoteAddr?.address ?? c.req.header("x-real-ip") ?? "unknown";
}

export async function recordAudit(
  c: Context,
  action: string,
  userId: number | null,
  metadata?: Record<string, unknown>,
): Promise<void> {
  try {
    await db.insert(auditLogs).values({
      userId,
      action,
      ipAddress: clientIp(c),
      userAgent: c.req.header("user-agent") ?? null,
      metadata: metadata ?? null,
    });
  } catch (error) {
    // auditing must never break the request it is describing
    console.error("[audit] failed to record", action, error);
  }
}
