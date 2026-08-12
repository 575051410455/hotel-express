import { useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "@/components/data-table";
import { Skeleton } from "@/components/ui/skeleton";
import { api, unwrap } from "@/lib/api";
import { formatDateTime } from "@/lib/utils";

export const Route = createFileRoute("/dashboard/audit-logs")({ component: AuditLogsPage });

interface AuditLogItem {
  id: number;
  action: string;
  userId: number | null;
  userEmail: string | null;
  ipAddress: string | null;
  userAgent: string | null;
  metadata: Record<string, unknown> | null;
  createdAt: string;
}

const columns: ColumnDef<AuditLogItem, unknown>[] = [
  {
    accessorKey: "createdAt",
    header: "เวลา",
    cell: ({ row }) => <span className="text-xs">{formatDateTime(row.original.createdAt)}</span>,
  },
  { accessorKey: "action", header: "การกระทำ" },
  {
    accessorKey: "userEmail",
    header: "ผู้ใช้",
    cell: ({ row }) => row.original.userEmail ?? <span className="text-muted-foreground">ระบบ</span>,
  },
  {
    accessorKey: "ipAddress",
    header: "IP",
    cell: ({ row }) => (
      <span className="font-mono text-xs" dir="ltr">
        {row.original.ipAddress ?? "—"}
      </span>
    ),
  },
  {
    accessorKey: "metadata",
    header: "รายละเอียด",
    cell: ({ row }) => (
      <span className="font-mono text-[11px] text-muted-foreground" dir="ltr">
        {row.original.metadata ? JSON.stringify(row.original.metadata) : "—"}
      </span>
    ),
  },
];

function AuditLogsPage() {
  const logs = useQuery({
    queryKey: ["audit-logs"],
    queryFn: async () =>
      unwrap<{ items: AuditLogItem[] }>(await api["audit-logs"].$get({ query: { pageSize: "100" } })),
  });

  if (logs.isLoading) return <Skeleton className="h-96" />;

  return (
    <DataTable
      columns={columns}
      data={logs.data?.items ?? []}
      searchPlaceholder="ค้นหาการกระทำ / ผู้ใช้…"
      emptyMessage="ยังไม่มีบันทึกการใช้งาน"
    />
  );
}
