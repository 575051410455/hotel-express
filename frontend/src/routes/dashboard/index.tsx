import { useQuery } from "@tanstack/react-query";
import { Link, createFileRoute } from "@tanstack/react-router";
import { AlertTriangle, Bot, CheckCircle2, Clock, Loader2 } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api, unwrap } from "@/lib/api";
import { DOCUMENT_TYPE_LABELS, STATUS_CLASSES, STATUS_LABELS } from "@/lib/domain";
import type { DocumentType, TaskListItem, TaskStatus, WorkerItem } from "@/lib/domain";
import { formatDateTime } from "@/lib/utils";

export const Route = createFileRoute("/dashboard/")({ component: DashboardOverview });

interface StatsResponse {
  byStatus: Record<TaskStatus, number>;
  byType: { documentType: DocumentType; value: number }[];
  recent: { day: string; status: TaskStatus; value: number }[];
}

function DashboardOverview() {
  const stats = useQuery({
    queryKey: ["task-stats"],
    queryFn: async () => unwrap<StatsResponse>(await api.tasks.stats.$get()),
    refetchInterval: 15_000,
  });

  const attention = useQuery({
    queryKey: ["tasks", { status: "NEEDS_REVIEW" }],
    queryFn: async () =>
      unwrap<{ items: TaskListItem[] }>(
        await api.tasks.$get({ query: { status: "NEEDS_REVIEW", pageSize: "5" } }),
      ),
    refetchInterval: 15_000,
  });

  const workers = useQuery({
    queryKey: ["workers"],
    queryFn: async () => unwrap<{ items: WorkerItem[] }>(await api.workers.$get()),
    refetchInterval: 10_000,
  });

  if (stats.isLoading) {
    return (
      <div className="grid gap-4 md:grid-cols-4">
        {Array.from({ length: 4 }).map((_, index) => (
          <Skeleton key={index} className="h-28" />
        ))}
      </div>
    );
  }

  const byStatus = stats.data?.byStatus;
  const chartData = buildChartData(stats.data?.recent ?? []);

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          label="อยู่ในคิว"
          value={(byStatus?.QUEUED ?? 0) + (byStatus?.PENDING ?? 0) + (byStatus?.BLOCKED ?? 0)}
          icon={<Clock className="size-4" />}
        />
        <StatCard label="กำลังทำงาน" value={byStatus?.PROCESSING ?? 0} icon={<Loader2 className="size-4" />} />
        <StatCard label="สำเร็จ" value={byStatus?.COMPLETED ?? 0} icon={<CheckCircle2 className="size-4" />} />
        <StatCard
          label="ต้องตรวจสอบ"
          value={(byStatus?.NEEDS_REVIEW ?? 0) + (byStatus?.FAILED ?? 0)}
          icon={<AlertTriangle className="size-4" />}
          highlight
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="text-base">งานย้อนหลัง 14 วัน</CardTitle>
            <CardDescription>แยกตามผลลัพธ์ของงาน</CardDescription>
          </CardHeader>
          <CardContent className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                <XAxis dataKey="day" fontSize={11} tickLine={false} axisLine={false} />
                <YAxis fontSize={11} tickLine={false} axisLine={false} allowDecimals={false} />
                <Tooltip />
                <Legend />
                <Bar dataKey="สำเร็จ" stackId="a" fill="#10b981" radius={[0, 0, 0, 0]} />
                <Bar dataKey="ล้มเหลว" stackId="a" fill="#ef4444" radius={[0, 0, 0, 0]} />
                <Bar dataKey="รอตรวจสอบ" stackId="a" fill="#f59e0b" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">RPA Worker</CardTitle>
            <CardDescription>สถานะเครื่องที่รันงาน</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {workers.data?.items.length ? (
              workers.data.items.map((worker) => (
                <div key={worker.id} className="flex items-center gap-2 text-sm">
                  <Bot className="size-4 text-muted-foreground" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium">{worker.id}</p>
                    <p className="truncate text-xs text-muted-foreground">
                      เห็นล่าสุด {formatDateTime(worker.lastSeenAt)}
                    </p>
                  </div>
                  <Badge className={worker.online ? STATUS_CLASSES.COMPLETED : STATUS_CLASSES.CANCELLED}>
                    {worker.online ? "ออนไลน์" : "ออฟไลน์"}
                  </Badge>
                </div>
              ))
            ) : (
              <p className="text-sm text-muted-foreground">ยังไม่มี worker เชื่อมต่อเข้ามา</p>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">งานที่รอตรวจสอบ</CardTitle>
          <CardDescription>
            งานเหล่านี้อาจกดบันทึกไปแล้วก่อนล้มเหลว — ต้องยืนยันกับ Express ก่อนสั่งรันใหม่
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-2">
          {attention.data?.items.length ? (
            attention.data.items.map((task) => (
              <Link
                key={task.id}
                to="/dashboard/tasks/$taskId"
                params={{ taskId: task.id }}
                className="flex items-center gap-3 rounded-md border border-border p-3 text-sm transition-colors hover:bg-accent"
              >
                <Badge className={STATUS_CLASSES[task.status]}>{STATUS_LABELS[task.status]}</Badge>
                <span className="font-medium">{DOCUMENT_TYPE_LABELS[task.documentType]}</span>
                <span className="min-w-0 flex-1 truncate text-muted-foreground">{task.errorMessage ?? "—"}</span>
                <span className="shrink-0 text-xs text-muted-foreground">{formatDateTime(task.createdAt)}</span>
              </Link>
            ))
          ) : (
            <p className="text-sm text-muted-foreground">ไม่มีงานค้างตรวจสอบ</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function StatCard({
  label,
  value,
  icon,
  highlight,
}: {
  label: string;
  value: number;
  icon: React.ReactNode;
  highlight?: boolean;
}) {
  return (
    <Card className={highlight && value > 0 ? "border-orange-400 dark:border-orange-700" : undefined}>
      <CardContent className="flex items-center gap-3 p-5">
        <div className="flex size-9 items-center justify-center rounded-md bg-muted text-muted-foreground">{icon}</div>
        <div>
          <p className="text-xs text-muted-foreground">{label}</p>
          <p className="text-2xl font-semibold tabular-nums">{value}</p>
        </div>
      </CardContent>
    </Card>
  );
}

function buildChartData(recent: StatsResponse["recent"]) {
  const byDay = new Map<string, { day: string; สำเร็จ: number; ล้มเหลว: number; รอตรวจสอบ: number }>();
  for (const row of recent) {
    const entry = byDay.get(row.day) ?? { day: row.day.slice(5), สำเร็จ: 0, ล้มเหลว: 0, รอตรวจสอบ: 0 };
    if (row.status === "COMPLETED") entry.สำเร็จ += row.value;
    else if (row.status === "FAILED" || row.status === "CANCELLED") entry.ล้มเหลว += row.value;
    else if (row.status === "NEEDS_REVIEW") entry.รอตรวจสอบ += row.value;
    byDay.set(row.day, entry);
  }
  return [...byDay.values()];
}
