import bcrypt from "bcryptjs";
import { eq } from "drizzle-orm";
import { db, pool } from ".";
import { tasks, users } from "./schema";
import { DEFAULT_TIMEOUT_SECONDS } from "../lib/task-flow";

const ADMIN_EMAIL = process.env.SEED_ADMIN_EMAIL ?? "admin@example.com";
const ADMIN_PASSWORD = process.env.SEED_ADMIN_PASSWORD ?? "Admin123!";

async function seed() {
  const [existingAdmin] = await db.select().from(users).where(eq(users.email, ADMIN_EMAIL)).limit(1);

  const admin =
    existingAdmin ??
    (
      await db
        .insert(users)
        .values({
          name: "ผู้ดูแลระบบ",
          email: ADMIN_EMAIL,
          passwordHash: await bcrypt.hash(ADMIN_PASSWORD, 12),
          role: "admin",
          emailVerified: true,
        })
        .returning()
    )[0];

  if (!admin) throw new Error("failed to create admin user");
  console.info(`admin: ${ADMIN_EMAIL} / ${existingAdmin ? "(รหัสผ่านเดิม)" : ADMIN_PASSWORD}`);

  const sampleKey = "SEED-RR-DEMO-001";
  const [existingTask] = await db.select().from(tasks).where(eq(tasks.idempotencyKey, sampleKey)).limit(1);
  if (!existingTask) {
    await db.insert(tasks).values({
      documentType: "RR",
      idempotencyKey: sampleKey,
      status: "QUEUED",
      timeoutSeconds: DEFAULT_TIMEOUT_SECONDS.RR,
      createdBy: admin.id,
      payload: {
        date: "2026-08-12",
        supplier_code: "ดิจิตอล จำกัด",
        po_number: "PO Number 1",
        bill_no: "06/1225",
        bill_date: "2026-08-12",
        remarks: "รับของตาม PO ครบทุกรายการ",
        receipt_mode: "full",
        items: [],
      },
    });
    console.info("seeded 1 ตัวอย่างงาน RR (QUEUED)");
  }
}

seed()
  .then(() => pool.end())
  .catch(async (error) => {
    console.error(error);
    await pool.end();
    process.exit(1);
  });
