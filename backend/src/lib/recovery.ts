import bcrypt from "bcryptjs";
import { and, eq, isNull } from "drizzle-orm";
import { db } from "../db";
import { recoveryCodes } from "../db/schema";
import { randomToken } from "./tokens";

const CODE_COUNT = 10;

/** Regenerates the user's recovery codes and returns the plaintext set — the only
 *  time it is ever available, since only hashes are stored. */
export async function generateRecoveryCodes(userId: number): Promise<string[]> {
  const codes = Array.from({ length: CODE_COUNT }, () => randomToken(6).toUpperCase().slice(0, 10));
  await db.delete(recoveryCodes).where(eq(recoveryCodes.userId, userId));
  await db.insert(recoveryCodes).values(
    await Promise.all(
      codes.map(async (code) => ({ userId, codeHash: await bcrypt.hash(code, 10) })),
    ),
  );
  return codes;
}

export async function consumeRecoveryCode(userId: number, code: string): Promise<boolean> {
  const rows = await db
    .select()
    .from(recoveryCodes)
    .where(and(eq(recoveryCodes.userId, userId), isNull(recoveryCodes.usedAt)));

  for (const row of rows) {
    if (await bcrypt.compare(code, row.codeHash)) {
      await db
        .update(recoveryCodes)
        .set({ usedAt: new Date() })
        .where(eq(recoveryCodes.id, row.id));
      return true;
    }
  }
  return false;
}
