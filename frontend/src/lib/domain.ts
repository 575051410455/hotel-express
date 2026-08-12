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

export const STATUS_LABELS: Record<TaskStatus, string> = {
  PENDING: "รอจัดคิว",
  BLOCKED: "รองานแม่",
  QUEUED: "อยู่ในคิว",
  PROCESSING: "กำลังทำงาน",
  COMPLETED: "สำเร็จ",
  FAILED: "ล้มเหลว",
  NEEDS_REVIEW: "รอตรวจสอบ",
  CANCELLED: "ยกเลิก",
};

export const STATUS_CLASSES: Record<TaskStatus, string> = {
  PENDING: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
  BLOCKED: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300",
  QUEUED: "bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300",
  PROCESSING: "bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300",
  COMPLETED: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300",
  FAILED: "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300",
  // deliberately the loudest colour: these are the ones that may have written a
  // document to Express already and must not be blindly re-run
  NEEDS_REVIEW: "bg-orange-200 text-orange-900 dark:bg-orange-950 dark:text-orange-200",
  CANCELLED: "bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-400",
};

export interface TaskListItem {
  id: string;
  documentType: DocumentType;
  status: TaskStatus;
  documentNo: string | null;
  idempotencyKey: string;
  priority: number;
  attempts: number;
  errorCode: string | null;
  errorMessage: string | null;
  screenshotUrl: string | null;
  parentTaskId: string | null;
  workerId: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  createdAt: string;
  createdByEmail: string | null;
}

export interface TaskDetail extends TaskListItem {
  payload: Record<string, unknown>;
  resultData: Record<string, unknown> | null;
  timeoutSeconds: number;
  maxAttempts: number;
  leaseExpiresAt: string | null;
  updatedAt: string;
}

export interface TaskEventItem {
  id: number;
  taskId: string;
  event: string;
  fromStatus: TaskStatus | null;
  toStatus: TaskStatus | null;
  message: string | null;
  metadata: Record<string, unknown> | null;
  createdAt: string;
}

export interface WorkerItem {
  id: string;
  hostname: string | null;
  version: string | null;
  online: boolean;
  lastSeenAt: string;
  currentTask: { id: string; documentType: DocumentType; status: TaskStatus } | null;
}
