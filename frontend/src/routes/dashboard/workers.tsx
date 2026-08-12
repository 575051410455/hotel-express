import { useQuery } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { Bot } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api, unwrap } from "@/lib/api";
import { DOCUMENT_TYPE_LABELS, STATUS_CLASSES, STATUS_LABELS } from "@/lib/domain";
import type { WorkerItem } from "@/lib/domain";
import { formatDateTime } from "@/lib/utils";

export const Route = createFileRoute("/dashboard/workers")({ component: WorkersPage });

function WorkersPage() {
  const workers = useQuery({
    queryKey: ["workers"],
    queryFn: async () => unwrap<{ items: WorkerItem[] }>(await api.workers.$get()),
    refetchInterval: 10_000,
  });

  if (workers.isLoading) return <Skeleton className="h-64" />;

  const items = workers.data?.items ?? [];

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle className="text-base">RPA Worker</CardTitle>
          <CardDescription>
            worker ต้องรันบนเครื่องเดียวกับ Express และรับงานทีละใบ (concurrency = 1) เพราะขับ GUI ผ่าน focus เดียว
          </CardDescription>
        </CardHeader>
      </Card>

      {items.length === 0 ? (
        <Card>
          <CardContent className="p-10 text-center text-sm text-muted-foreground">
            ยังไม่มี worker เชื่อมต่อเข้ามา — รัน worker พร้อม WORKER_TOKEN เพื่อให้ปรากฏที่นี่
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {items.map((worker) => (
            <Card key={worker.id}>
              <CardHeader>
                <div className="flex items-center gap-2">
                  <Bot className="size-4 text-muted-foreground" />
                  <CardTitle className="min-w-0 flex-1 truncate text-sm" title={worker.id}>
                    {worker.id}
                  </CardTitle>
                  <Badge className={worker.online ? STATUS_CLASSES.COMPLETED : STATUS_CLASSES.CANCELLED}>
                    {worker.online ? "ออนไลน์" : "ออฟไลน์"}
                  </Badge>
                </div>
                <CardDescription>
                  {worker.hostname ?? "ไม่ทราบเครื่อง"}
                  {worker.version ? ` · v${worker.version}` : ""}
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                <p className="text-xs text-muted-foreground">เห็นล่าสุด {formatDateTime(worker.lastSeenAt)}</p>
                {worker.currentTask ? (
                  <Link
                    to="/dashboard/tasks/$taskId"
                    params={{ taskId: worker.currentTask.id }}
                    className="flex items-center gap-2 rounded-md border border-border p-2 transition-colors hover:bg-accent"
                  >
                    <Badge className={STATUS_CLASSES[worker.currentTask.status]}>
                      {STATUS_LABELS[worker.currentTask.status]}
                    </Badge>
                    <span className="truncate text-xs">
                      {worker.currentTask.documentType} — {DOCUMENT_TYPE_LABELS[worker.currentTask.documentType]}
                    </span>
                  </Link>
                ) : (
                  <p className="text-xs text-muted-foreground">ว่าง</p>
                )}
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
