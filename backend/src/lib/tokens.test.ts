import { describe, expect, test } from "bun:test";
import { hashToken, numericCode, randomToken, safeEqual } from "./tokens";
import { DEFAULT_TIMEOUT_SECONDS, validatePayload } from "./task-flow";

describe("tokens", () => {
  test("hashToken is stable and hides the input", () => {
    expect(hashToken("abc")).toBe(hashToken("abc"));
    expect(hashToken("abc")).not.toBe("abc");
    expect(hashToken("abc")).not.toBe(hashToken("abd"));
  });

  test("randomToken does not repeat", () => {
    expect(randomToken()).not.toBe(randomToken());
  });

  test("numericCode has the requested length", () => {
    expect(numericCode(6)).toMatch(/^\d{6}$/);
  });

  test("safeEqual handles mismatched lengths without throwing", () => {
    expect(safeEqual("abc", "abc")).toBe(true);
    expect(safeEqual("abc", "abcd")).toBe(false);
    expect(safeEqual("abc", "abd")).toBe(false);
  });
});

describe("payload validation", () => {
  test("accepts a well-formed RR payload", () => {
    const result = validatePayload("RR", {
      date: "2026-08-12",
      supplier_code: "ดิจิตอล จำกัด",
      po_number: "PO Number 1",
      bill_no: "06/1225",
      bill_date: "2026-08-12",
      receipt_mode: "full",
    });
    expect(result.success).toBe(true);
  });

  test("rejects a Buddhist-era style date", () => {
    const result = validatePayload("RR", {
      date: "12/08/2569",
      supplier_code: "x",
      bill_no: "1",
      bill_date: "2026-08-12",
    });
    expect(result.success).toBe(false);
  });

  test("PS allows a split cash + cheque payment", () => {
    const result = validatePayload("PS", {
      date: "2026-08-12",
      supplier_code: "ดิจิตอล จำกัด",
      references: [{ documentNo: "RR6808001", amount: 10000 }],
      cash_amount: 5000,
      other_payments: [{ method: "prepaid_cheque", chequeNo: "0012345", amount: 5000 }],
    });
    expect(result.success).toBe(true);
  });

  test("payment documents get a longer timeout than a plain purchase", () => {
    expect(DEFAULT_TIMEOUT_SECONDS.PS).toBeGreaterThan(DEFAULT_TIMEOUT_SECONDS.RR);
    expect(DEFAULT_TIMEOUT_SECONDS.RE).toBeGreaterThan(DEFAULT_TIMEOUT_SECONDS.IV);
  });
});
