import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ApiError, api, unwrap } from "@/lib/api";
import { DOCUMENT_TYPES, DOCUMENT_TYPE_LABELS } from "@/lib/domain";
import type { DocumentType } from "@/lib/domain";

/** Sample payloads matching the RPA flows, so an operator can start from a valid
 *  shape instead of writing JSON from scratch. */
const PAYLOAD_TEMPLATES: Record<DocumentType, Record<string, unknown>> = {
  RR: {
    date: "2026-08-12",
    supplier_code: "ดิจิตอล จำกัด",
    po_number: "PO Number 1",
    bill_no: "06/1225",
    bill_date: "2026-08-12",
    remarks: "รับของตาม PO ครบทุกรายการ",
    receipt_mode: "full",
    items: [],
  },
  GR: {
    date: "2026-08-12",
    supplier_code: "ดิจิตอล จำกัด",
    reference: { documentNo: "RR6808001", amount: 10000 },
    approval_no: "07",
    approval_date: "2026-08-12",
    return_goods: true,
    items: [{ code: "ITEM-001", qty: 1, price: 1000 }],
  },
  PS: {
    date: "2026-08-12",
    supplier_code: "ดิจิตอล จำกัด",
    references: [{ documentNo: "RR6808001", amount: 10000 }],
    cash_amount: 5000,
    other_payments: [{ method: "prepaid_cheque", chequeNo: "0012345", bank: "KBANK", amount: 5000 }],
  },
  OE: {
    date: "2026-08-12",
    supplier_code: "Max Data",
    bill_no: "IN-0091",
    bill_date: "2026-08-12",
    description: "ค่าโฆษณาออนไลน์",
    lines: [{ expense_code: "ADV", amount: 10000 }],
    withholding_tax: {
      book_no: "08/001",
      income_category: "ค่าโฆษณา",
      base_amount: 10000,
      rate: 2,
      filing_type: "PND53",
    },
  },
  IV: {
    date: "2026-08-12",
    customer_code: "สบายใจ จำกัด",
    po_reference: "PO-2026-001",
    salesman: "S01",
    vat_basis: "accrual",
    items: [{ code: "CPU-P3-750", qty: 2, price: 4500 }],
  },
  SR: {
    date: "2026-08-12",
    customer_code: "สบายใจ จำกัด",
    reference: { documentNo: "IV6808001", amount: 9000 },
    return_goods: true,
    items: [{ code: "CPU-P3-750", qty: 1, price: 4500 }],
  },
  RE: {
    date: "2026-08-12",
    customer_code: "สบายใจ จำกัด",
    references: [{ documentNo: "IV6808001", amount: 9000 }],
    cash_amount: 9000,
    other_payments: [],
    print_receipt_tax_invoice: false,
  },
};

interface CreateTaskDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function CreateTaskDialog({ open, onOpenChange }: CreateTaskDialogProps) {
  const queryClient = useQueryClient();
  const [documentType, setDocumentType] = useState<DocumentType>("RR");
  const [idempotencyKey, setIdempotencyKey] = useState("");
  const [payloadText, setPayloadText] = useState(() => JSON.stringify(PAYLOAD_TEMPLATES.RR, null, 2));

  const create = useMutation({
    mutationFn: async () => {
      let payload: Record<string, unknown>;
      try {
        payload = JSON.parse(payloadText) as Record<string, unknown>;
      } catch {
        throw new ApiError("payload ไม่ใช่ JSON ที่ถูกต้อง", 400);
      }
      const response = await api.tasks.$post({
        json: { documentType, payload, idempotencyKey, priority: 0 },
      });
      return unwrap<{ task: { id: string } }>(response);
    },
    onSuccess: async () => {
      toast.success("สร้างงานเข้าคิวแล้ว");
      await queryClient.invalidateQueries({ queryKey: ["tasks"] });
      await queryClient.invalidateQueries({ queryKey: ["task-stats"] });
      onOpenChange(false);
      setIdempotencyKey("");
    },
    onError: (error) => toast.error(error instanceof ApiError ? error.message : "สร้างงานไม่สำเร็จ"),
  });

  function handleTypeChange(value: string) {
    const next = value as DocumentType;
    setDocumentType(next);
    setPayloadText(JSON.stringify(PAYLOAD_TEMPLATES[next], null, 2));
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>สร้างงานคีย์เอกสาร</DialogTitle>
          <DialogDescription>
            งานจะเข้าคิวให้ RPA worker คีย์เข้า Express — ตรวจ payload ให้ครบก่อนสร้าง
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label>ประเภทเอกสาร</Label>
              <Select value={documentType} onValueChange={handleTypeChange}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {DOCUMENT_TYPES.map((value) => (
                    <SelectItem key={value} value={value}>
                      {value} — {DOCUMENT_TYPE_LABELS[value]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="idempotency-key">Idempotency key</Label>
              <Input
                id="idempotency-key"
                value={idempotencyKey}
                onChange={(event) => setIdempotencyKey(event.target.value)}
                placeholder="RR-2026-08-12-PO1"
              />
              <p className="text-[11px] text-muted-foreground">
                กันสร้างเอกสารซ้ำ — key เดิมจะไม่ถูกคีย์ซ้ำอีก
              </p>
            </div>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="payload">Payload (JSON)</Label>
            <textarea
              id="payload"
              value={payloadText}
              onChange={(event) => setPayloadText(event.target.value)}
              spellCheck={false}
              rows={16}
              dir="ltr"
              className="w-full rounded-md border border-input bg-background p-3 font-mono text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring"
            />
          </div>
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            ยกเลิก
          </Button>
          <Button onClick={() => create.mutate()} disabled={create.isPending || !idempotencyKey.trim()}>
            {create.isPending ? "กำลังสร้าง…" : "สร้างงาน"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
