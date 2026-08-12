import { useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import type { ColumnDef } from "@tanstack/react-table";
import { DataTable } from "@/components/data-table";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { api, unwrap } from "@/lib/api";
import { STATUS_CLASSES } from "@/lib/domain";
import { formatDateTime } from "@/lib/utils";

export const Route = createFileRoute("/dashboard/users")({ component: UsersPage });

interface UserItem {
  id: number;
  name: string;
  email: string;
  role: string;
  twoFactorEnabled: boolean;
  expiresAt: string | null;
  createdAt: string;
}

const columns: ColumnDef<UserItem, unknown>[] = [
  { accessorKey: "name", header: "ชื่อ" },
  {
    accessorKey: "email",
    header: "อีเมล",
    cell: ({ row }) => (
      <span dir="ltr" className="font-mono text-xs">
        {row.original.email}
      </span>
    ),
  },
  {
    accessorKey: "role",
    header: "สิทธิ์",
    cell: ({ row }) => (
      <Badge className={row.original.role === "admin" ? STATUS_CLASSES.PROCESSING : STATUS_CLASSES.PENDING}>
        {row.original.role === "admin" ? "ผู้ดูแลระบบ" : "ผู้ใช้งาน"}
      </Badge>
    ),
  },
  {
    accessorKey: "twoFactorEnabled",
    header: "2FA",
    cell: ({ row }) => (row.original.twoFactorEnabled ? "เปิด" : "ปิด"),
  },
  {
    accessorKey: "expiresAt",
    header: "หมดอายุ",
    cell: ({ row }) => <span className="text-xs">{formatDateTime(row.original.expiresAt)}</span>,
  },
  {
    accessorKey: "createdAt",
    header: "สร้างเมื่อ",
    cell: ({ row }) => <span className="text-xs">{formatDateTime(row.original.createdAt)}</span>,
  },
];

function UsersPage() {
  const users = useQuery({
    queryKey: ["users"],
    queryFn: async () => unwrap<{ items: UserItem[] }>(await api.users.$get({ query: { pageSize: "100" } })),
  });

  if (users.isLoading) return <Skeleton className="h-96" />;

  return (
    <DataTable
      columns={columns}
      data={users.data?.items ?? []}
      searchPlaceholder="ค้นหาชื่อ / อีเมล…"
      emptyMessage="ยังไม่มีผู้ใช้งาน"
    />
  );
}
