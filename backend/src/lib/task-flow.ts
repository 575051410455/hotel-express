import { and, eq, inArray } from "drizzle-orm";
import { z } from "zod";
import { db } from "../db";
import { taskEvents, tasks } from "../db/schema";
import type { Task } from "../db/schema";

export const DOCUMENT_TYPES = ["RR", "GR", "PS", "OE", "IV", "SR", "RE"] as const;
export type DocumentType = (typeof DOCUMENT_TYPES)[number];

export const TASK_STATUSES = [
  "PENDING",
  "BLOCKED",
  "QUEUED",
  "PROCESSING",
  "COMPLETED",
  "FAILED",
  "NEEDS_REVIEW",
  "CANCELLED",
] as const;
export type TaskStatus = (typeof TASK_STATUSES)[number];

export const DOCUMENT_TYPE_LABELS: Record<DocumentType, string> = {
  RR: "ซื้อเงินเชื่อ",
  GR: "ใบลดหนี้/ส่งคืนสินค้า",
  PS: "จ่ายชำระหนี้",
  OE: "ค่าใช้จ่ายอื่น ๆ",
  IV: "ขายเงินเชื่อ",
  SR: "ใบลดหนี้/รับคืนสินค้า",
  RE: "รับชำระหนี้",
};

/** Per-type ceilings rather than one flat number: PS and RE go through the
 *  cash-then-cheque split-save sequence (save, dismiss the mismatch warning, then
 *  fill the cheque panel), which takes far longer than keying a plain RR. */
export const DEFAULT_TIMEOUT_SECONDS: Record<DocumentType, number> = {
  RR: 120,
  GR: 150,
  PS: 240,
  OE: 90,
  IV: 120,
  SR: 150,
  RE: 240,
};

const isoDate = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, "ต้องเป็นรูปแบบ YYYY-MM-DD");
const money = z.number().finite().nonnegative();

const itemLine = z.object({
  code: z.string().min(1),
  qty: z.number().positive(),
  price: money.optional(),
});

const referencedDoc = z.object({
  documentNo: z.string().min(1),
  amount: money.optional(),
});

const otherPayment = z.object({
  method: z.enum(["cheque", "transfer", "prepaid_cheque"]),
  chequeNo: z.string().optional(),
  bank: z.string().optional(),
  dueDate: isoDate.optional(),
  amount: money,
});

// Payload shapes mirror the RPA flows in PRD §4; the worker reads these keys directly.
const rrPayload = z.object({
  date: isoDate,
  supplier_code: z.string().min(1),
  po_number: z.string().nullish(),
  bill_no: z.string().min(1),
  bill_date: isoDate,
  remarks: z.string().max(30).optional(),
  receipt_mode: z.enum(["full", "partial"]).default("full"),
  items: z.array(itemLine).default([]),
});

const grPayload = z.object({
  date: isoDate,
  supplier_code: z.string().min(1),
  reference: referencedDoc,
  approval_no: z.string().min(1),
  approval_date: isoDate,
  // Y = goods physically returned (stock moves), N = price correction only
  return_goods: z.boolean().default(true),
  items: z.array(itemLine).min(1),
});

const psPayload = z.object({
  date: isoDate,
  supplier_code: z.string().min(1),
  references: z.array(referencedDoc).min(1),
  cash_amount: money.default(0),
  other_payments: z.array(otherPayment).default([]),
});

const oePayload = z.object({
  date: isoDate,
  supplier_code: z.string().min(1),
  bill_no: z.string().min(1),
  bill_date: isoDate,
  description: z.string().max(30),
  lines: z.array(z.object({ expense_code: z.string().min(1), amount: money })).min(1),
  withholding_tax: z
    .object({
      book_no: z.string().min(1),
      income_category: z.string().min(1),
      base_amount: money,
      rate: z.number().min(0).max(100),
      filing_type: z.enum(["PND3", "PND53"]).default("PND53"),
    })
    .nullish(),
});

const ivPayload = z.object({
  date: isoDate,
  customer_code: z.string().min(1),
  po_reference: z.string().nullish(),
  salesman: z.string().nullish(),
  branch_tax_address: z.string().nullish(),
  // service items realise VAT on receipt, not on the invoice (PRD §4.4)
  vat_basis: z.enum(["accrual", "cash"]).default("accrual"),
  items: z.array(itemLine.extend({ price: money })).min(1),
});

const srPayload = z.object({
  date: isoDate,
  customer_code: z.string().min(1),
  reference: referencedDoc,
  return_goods: z.boolean().default(true),
  items: z.array(itemLine).min(1),
});

const rePayload = z.object({
  date: isoDate,
  customer_code: z.string().min(1),
  references: z.array(referencedDoc).min(1),
  cash_amount: money.default(0),
  other_payments: z.array(otherPayment).default([]),
  // service receipts must be printed with the red printer (receipt over tax invoice)
  print_receipt_tax_invoice: z.boolean().default(false),
});

export const PAYLOAD_SCHEMAS = {
  RR: rrPayload,
  GR: grPayload,
  PS: psPayload,
  OE: oePayload,
  IV: ivPayload,
  SR: srPayload,
  RE: rePayload,
} as const;

export function validatePayload(documentType: DocumentType, payload: unknown) {
  return PAYLOAD_SCHEMAS[documentType].safeParse(payload);
}

export async function logTaskEvent(input: {
  taskId: string;
  event: string;
  fromStatus?: TaskStatus | null;
  toStatus?: TaskStatus | null;
  message?: string | null;
  metadata?: Record<string, unknown> | null;
}): Promise<void> {
  await db.insert(taskEvents).values({
    taskId: input.taskId,
    event: input.event,
    fromStatus: input.fromStatus ?? null,
    toStatus: input.toStatus ?? null,
    message: input.message ?? null,
    metadata: input.metadata ?? null,
  });
}

/** Children wait on their parent's resultData (the Express-generated RR/IV number),
 *  so completing a parent both unblocks them and merges that number into payload. */
export async function releaseChildren(parent: Task): Promise<void> {
  const children = await db
    .select()
    .from(tasks)
    .where(and(eq(tasks.parentTaskId, parent.id), inArray(tasks.status, ["BLOCKED", "PENDING"])));

  for (const child of children) {
    const payload = (child.payload ?? {}) as Record<string, unknown>;
    const merged = {
      ...payload,
      parent_document_no: parent.documentNo,
      parent_result: parent.resultData ?? null,
    };
    await db
      .update(tasks)
      .set({ status: "QUEUED", payload: merged, updatedAt: new Date() })
      .where(eq(tasks.id, child.id));
    await logTaskEvent({
      taskId: child.id,
      event: "parent_completed",
      fromStatus: child.status,
      toStatus: "QUEUED",
      message: `งานแม่เสร็จแล้ว (${parent.documentNo ?? parent.id}) — ปลดล็อกเข้าคิว`,
    });
  }
}

/** Reclaims tasks whose worker stopped heartbeating.
 *
 *  A lease that expires mid-document is NOT re-queued: the worker may have pressed
 *  Save already, and re-running would key a duplicate accounting document. It goes
 *  to NEEDS_REVIEW for a human to verify against the .DBF first. */
export async function reapExpiredLeases(): Promise<number> {
  const stale = await db
    .select()
    .from(tasks)
    .where(eq(tasks.status, "PROCESSING"));

  const now = Date.now();
  let reaped = 0;
  for (const task of stale) {
    if (!task.leaseExpiresAt || task.leaseExpiresAt.getTime() > now) continue;
    await db
      .update(tasks)
      .set({
        status: "NEEDS_REVIEW",
        errorCode: "LEASE_EXPIRED",
        errorMessage: "worker หยุดส่ง heartbeat ระหว่างทำงาน — ต้องตรวจสอบว่าเอกสารถูกบันทึกไปแล้วหรือยัง",
        finishedAt: new Date(),
        updatedAt: new Date(),
      })
      .where(eq(tasks.id, task.id));
    await logTaskEvent({
      taskId: task.id,
      event: "lease_expired",
      fromStatus: "PROCESSING",
      toStatus: "NEEDS_REVIEW",
      metadata: { workerId: task.workerId },
    });
    reaped += 1;
  }
  return reaped;
}
