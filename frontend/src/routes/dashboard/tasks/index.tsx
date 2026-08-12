import { useQuery } from "@tanstack/react-query";
import { createFileRoute, useNavigate } from "@tanstack/react-router";
import type { ColumnDef } from "@tanstack/react-table";
import { useState } from "react";
import { Plus } from "lucide-react";
import { CreateTaskDialog } from "@/components/create-task-dialog";
import { DataTable } from "@/components/data-table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { api, unwrap } from "@/lib/api";
import {
  DOCUMENT_TYPE_LABELS,
  DOCUMENT_TYPES,
  STATUS_CLASSES,
  STATUS_LABELS,
  TASK_STATUSES,
} from "@/lib/domain";
import type { TaskListItem, TaskStatus, DocumentType } from "@/lib/domain";
import { formatDateTime } from "@/lib/utils";

export const Route = createFileRoute("/dashboard/tasks/")({ component: TasksPage });

const columns: ColumnDef<TaskListItem, unknown>[] = [
  {
    accessorKey: "status",
    header: "สถานะ",
    cell: ({ row }) => (
      <Badge className={STATUS_CLASSES[row.original.status]}>{STATUS_LABELS[row.original.status]}</Badge>
    ),
  },
  {
    accessorKey: "documentType",
    header: "ประเภทเอกสาร",
    cell: ({ row }) => (
      <div>
        <p className="font-medium">{row.original.documentType}</p>
        <p className="text-xs text-muted-foreground">{DOCUMENT_TYPE_LABELS[row.original.documentType]}</p>
      </div>
    ),
  },
  {
    accessorKey: "documentNo",
    header: "เลขที่เอกสาร",
    cell: ({ row }) => row.original.documentNo ?? <span className="text-muted-foreground">—</span>,
  },
  { accessorKey: "idempotencyKey", header: "Idempotency key" },
  {
    accessorKey: "attempts",
    header: "ครั้งที่รัน",
    cell: ({ row }) => <span className="tabular-nums">{row.original.attempts}</span>,
  },
  {
    accessorKey: "createdAt",
    header: "สร้างเมื่อ",
    cell: ({ row }) => <span className="text-xs">{formatDateTime(row.original.createdAt)}</span>,
  },
];

function TasksPage() {
  const navigate = useNavigate();
  const [status, setStatus] = useState<TaskStatus | "ALL">("ALL");
  const [documentType, setDocumentType] = useState<DocumentType | "ALL">("ALL");
  const [createOpen, setCreateOpen] = useState(false);

  const tasks = useQuery({
    queryKey: ["tasks", { status, documentType }],
    queryFn: async () =>
      unwrap<{ items: TaskListItem[]; total: number }>(
        await api.tasks.$get({
          query: {
            pageSize: "100",
            ...(status === "ALL" ? {} : { status }),
            ...(documentType === "ALL" ? {} : { documentType }),
          },
        }),
      ),
    refetchInterval: 10_000,
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Select value={status} onValueChange={(value) => setStatus(value as TaskStatus | "ALL")}>
          <SelectTrigger className="w-44">
            <SelectValue placeholder="สถานะ" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="ALL">ทุกสถานะ</SelectItem>
            {TASK_STATUSES.map((value) => (
              <SelectItem key={value} value={value}>
                {STATUS_LABELS[value]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <Select value={documentType} onValueChange={(value) => setDocumentType(value as DocumentType | "ALL")}>
          <SelectTrigger className="w-52">
            <SelectValue placeholder="ประเภทเอกสาร" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="ALL">ทุกประเภท</SelectItem>
            {DOCUMENT_TYPES.map((value) => (
              <SelectItem key={value} value={value}>
                {value} — {DOCUMENT_TYPE_LABELS[value]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>

        <div className="flex-1" />

        <Button onClick={() => setCreateOpen(true)} className="gap-1.5">
          <Plus className="size-4" />
          สร้างงานใหม่
        </Button>
      </div>

      {tasks.isLoading ? (
        <Skeleton className="h-96" />
      ) : (
        <DataTable
          columns={columns}
          data={tasks.data?.items ?? []}
          searchPlaceholder="ค้นหาเลขที่เอกสาร / key…"
          emptyMessage="ยังไม่มีงานในเงื่อนไขนี้"
          onRowClick={(task) => void navigate({ to: "/dashboard/tasks/$taskId", params: { taskId: task.id } })}
        />
      )}

      <CreateTaskDialog open={createOpen} onOpenChange={setCreateOpen} />
    </div>
  );
}
