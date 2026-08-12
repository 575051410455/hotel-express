import { and, eq, gt, isNull } from "drizzle-orm";
import { db } from "../db";
import { passwordResetTokens, users } from "../db/schema";
import { sendEmail } from "./email";
import { passwordResetEmail } from "./email-templates";
import { hashToken, randomToken } from "./tokens";

const RESET_TTL_MS = 60 * 60 * 1000;

export async function issuePasswordReset(email: string): Promise<void> {
  const [user] = await db
    .select()
    .from(users)
    .where(and(eq(users.email, email.toLowerCase()), isNull(users.deletedAt)))
    .limit(1);
  // Silently succeed for unknown addresses so this endpoint cannot enumerate users.
  if (!user) return;

  const token = randomToken();
  await db.insert(passwordResetTokens).values({
    userId: user.id,
    tokenHash: hashToken(token),
    expiresAt: new Date(Date.now() + RESET_TTL_MS),
  });
  await sendEmail(user.email, passwordResetEmail(token));
}

export async function consumePasswordReset(token: string): Promise<number | null> {
  const [row] = await db
    .select()
    .from(passwordResetTokens)
    .where(
      and(
        eq(passwordResetTokens.tokenHash, hashToken(token)),
        isNull(passwordResetTokens.usedAt),
        gt(passwordResetTokens.expiresAt, new Date()),
      ),
    )
    .limit(1);
  if (!row) return null;

  await db
    .update(passwordResetTokens)
    .set({ usedAt: new Date() })
    .where(eq(passwordResetTokens.id, row.id));
  return row.userId;
}
