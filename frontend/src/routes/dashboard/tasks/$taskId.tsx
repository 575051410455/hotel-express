import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, createFileRoute } from "@tanstack/react-router";
import { AlertTriangle, ArrowRight, RotateCcw, ShieldCheck, XCircle } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ApiError, api, unwrap } from "@/lib/api";
import { DOCUMENT_TYPE_LABELS, STATUS_CLASSES, STATUS_LABELS } from "@/lib/domain";
import type { TaskDetail, TaskEventItem, TaskListItem } from "@/lib/domain";
import { formatDateTime, formatDuration } from "@/lib/utils";

export const Route = createFileRoute("/dashboard/tasks/$taskId")({ component: TaskDetailPage });

interface DetailResponse {
  task: TaskDetail;
  events: TaskEventItem[];
  children: TaskListItem[];
}

function TaskDetailPage() {
  const { taskId } = Route.useParams();
  const queryClient = useQueryClient();

  const detail = useQuery({
    queryKey: ["task", taskId],
    queryFn: async () => unwrap<DetailResponse>(await api.tasks[":id"].$get({ param: { id: taskId } })),
    refetchInterval: (query) =>
      query.state.data?.task.status === "PROCESSING" || query.state.data?.task.status === "QUEUED" ? 5_000 : false,
  });

  const invalidate = async () => {
    await queryClient.invalidateQueries({ queryKey: ["task", taskId] });
    await queryClient.invalidateQueries({ queryKey: ["tasks"] });
    await queryClient.invalidateQueries({ queryKey: ["task-stats"] });
  };

  const retry = useMutation({
    mutationFn: async () => unwrap(await api.tasks[":id"].retry.$post({ param: { id: taskId } })),
    onSuccess: async () => {
      toast.success("ส่งงานกลับเข้าคิวแล้ว");
      await invalidate();
    },
    onError: (error) => toast.error(error instanceof ApiError ? error.message : "สั่งรันใหม่ไม่สำเร็จ"),
  });

  const cancel = useMutation({
    mutationFn: async () => unwrap(await api.tasks[":id"].cancel.$post({ param: { id: taskId } })),
    onSuccess: async () => {
      toast.success("ยกเลิกงานแล้ว");
      await invalidate();
    },
    onError: (error) => toast.error(error instanceof ApiError ? error.message : "ยกเลิกไม่สำเร็จ"),
  });

  const resolve = useMutation({
    mutationFn: async (documentNo: string) =>
      unwrap(await api.tasks[":id"].resolve.$post({ param: { id: taskId }, json: { documentNo } })),
    onSuccess: async () => {
      toast.success("ปิดงานเรียบร้อย");
      await invalidate();
    },
    onError: (error) => toast.error(error instanceof ApiError ? error.message : "ปิดงานไม่สำเร็จ"),
  });

  if (detail.isLoading) return <Skeleton className="h-96" />;
  if (!detail.data) return <p className="text-sm text-muted-foreground">ไม่พบงานนี้</p>;

  const { task, events, children } = detail.data;
  const needsReview = task.status === "NEEDS_REVIEW";

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <Badge className={STATUS_CLASSES[task.status]}>{STATUS_LABELS[task.status]}</Badge>
        <div>
          <h2 className="text-lg font-semibold">
            {task.documentType} — {DOCUMENT_TYPE_LABELS[task.documentType]}
          </h2>
          <p className="text-xs text-muted-foreground" dir="ltr">
            {task.id}
          </p>
        </div>
        <div className="flex-1" />
        {["PENDING", "BLOCKED", "QUEUED"].includes(task.status) ? (
          <Button variant="outline" onClick={() => cancel.mutate()} disabled={cancel.isPending} className="gap-1.5">
            <XCircle className="size-4" />
            ยกเลิกงาน
          </Button>
        ) : null}
        {["FAILED", "NEEDS_REVIEW", "CANCELLED"].includes(task.status) ? (
          <Button onClick={() => retry.mutate()} disabled={retry.isPending} className="gap-1.5">
            <RotateCcw className="size-4" />
            สั่งรันใหม่
          </Button>
        ) : null}
      </div>

      {needsReview ? (
        <Card className="border-orange-400 dark:border-orange-700">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base text-orange-700 dark:text-orange-300">
              <AlertTriangle className="size-4" />
              ต้องตรวจสอบก่อนสั่งรันใหม่
            </CardTitle>
            <CardDescription>
              งานนี้ล้มเหลวหลังจากอาจกดบันทึกไปแล้ว การรันซ้ำโดยไม่ตรวจสอบจะสร้างเอกสารบัญชีซ้ำ
              (เจ้าหนี้ซ้ำ สต็อกซ้ำ ภาษีซื้อซ้ำ) — ให้เปิด Express หรือไฟล์ .DBF ยืนยันก่อนว่าเอกสารเข้าไปแล้วหรือยัง
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form
              className="flex flex-wrap items-end gap-2"
              onSubmit={(event) => {
                event.preventDefault();
                const value = new FormData(event.currentTarget).get("documentNo");
                if (typeof value === "string" && value.trim()) resolve.mutate(value.trim());
              }}
            >
              <div className="space-y-1.5">
                <label htmlFor="documentNo" className="text-sm font-medium">
                  เอกสารเข้าไปแล้ว — เลขที่
                </label>
                <input
                  id="documentNo"
                  name="documentNo"
                  dir="ltr"
                  placeholder="RR6808001"
                  className="h-9 w-56 rounded-md border border-input bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
                />
              </div>
              <Button type="submit" variant="secondary" disabled={resolve.isPending} className="gap-1.5">
                <ShieldCheck className="size-4" />
                ปิดงานว่าสำเร็จ
              </Button>
            </form>
          </CardContent>
        </Card>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-1">
          <CardHeader>
            <CardTitle className="text-base">ข้อมูลงาน</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            <Field label="เลขที่เอกสาร" value={task.documentNo ?? "—"} mono />
            <Field label="Idempotency key" value={task.idempotencyKey} mono />
            <Field label="Worker" value={task.workerId ?? "—"} mono />
            <Field label="ครั้งที่รัน" value={`${task.attempts} / ${task.maxAttempts}`} />
            <Field label="Timeout" value={`${task.timeoutSeconds} วินาที`} />
            <Separator className="my-2" />
            <Field label="สร้างเมื่อ" value={formatDateTime(task.createdAt)} />
            <Field label="เริ่มทำงาน" value={formatDateTime(task.startedAt)} />
            <Field label="จบเมื่อ" value={formatDateTime(task.finishedAt)} />
            <Field label="ใช้เวลา" value={formatDuration(task.startedAt, task.finishedAt)} />
            {task.parentTaskId ? (
              <>
                <Separator className="my-2" />
                <Link
                  to="/dashboard/tasks/$taskId"
                  params={{ taskId: task.parentTaskId }}
                  className="flex items-center gap-1 text-sm text-primary underline-offset-4 hover:underline"
                >
                  ไปที่งานแม่ <ArrowRight className="size-3.5" />
                </Link>
              </>
            ) : null}
          </CardContent>
        </Card>

        <Card className="lg:col-span-2">
          <CardContent className="pt-5">
            <Tabs defaultValue="payload">
              <TabsList>
                <TabsTrigger value="payload">Payload</TabsTrigger>
                <TabsTrigger value="result">ผลลัพธ์</TabsTrigger>
                <TabsTrigger value="timeline">Timeline</TabsTrigger>
                {task.screenshotUrl ? <TabsTrigger value="screenshot">ภาพหน้าจอ</TabsTrigger> : null}
              </TabsList>

              <TabsContent value="payload">
                <JsonBlock value={task.payload} />
              </TabsContent>

              <TabsContent value="result">
                {task.errorMessage ? (
                  <div className="mb-3 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm">
                    <p className="font-medium text-destructive">{task.errorCode ?? "ERROR"}</p>
                    <p className="mt-1 whitespace-pre-wrap">{task.errorMessage}</p>
                  </div>
                ) : null}
                <JsonBlock value={task.resultData ?? {}} />
              </TabsContent>

              <TabsContent value="timeline">
                <ol className="space-y-3">
                  {events.length === 0 ? (
                    <p className="text-sm text-muted-foreground">ยังไม่มีเหตุการณ์</p>
                  ) : (
                    events.map((event) => (
                      <li key={event.id} className="flex gap-3 text-sm">
                        <span className="w-32 shrink-0 text-xs text-muted-foreground">
                          {formatDateTime(event.createdAt)}
                        </span>
                        <div className="min-w-0">
                          <p className="font-medium">
                            {event.event}
                            {event.toStatus ? (
                              <span className="mr-2 text-muted-foreground"> → {STATUS_LABELS[event.toStatus]}</span>
                            ) : null}
                          </p>
                          {event.message ? (
                            <p className="whitespace-pre-wrap text-muted-foreground">{event.message}</p>
                          ) : null}
                        </div>
                      </li>
                    ))
                  )}
                </ol>
              </TabsContent>

              {task.screenshotUrl ? (
                <TabsContent value="screenshot">
                  <img
                    src={task.screenshotUrl}
                    alt="ภาพหน้าจอตอนล้มเหลว"
                    className="w-full rounded-md border border-border"
                  />
                </TabsContent>
              ) : null}
            </Tabs>
          </CardContent>
        </Card>
      </div>

      {children.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">งานลูก</CardTitle>
            <CardDescription>งานที่รอเลขที่เอกสารจากงานนี้ก่อนจึงจะเข้าคิว</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            {children.map((child) => (
              <Link
                key={child.id}
                to="/dashboard/tasks/$taskId"
                params={{ taskId: child.id }}
                className="flex items-center gap-3 rounded-md border border-border p-3 text-sm transition-colors hover:bg-accent"
              >
                <Badge className={STATUS_CLASSES[child.status]}>{STATUS_LABELS[child.status]}</Badge>
                <span className="font-medium">{child.documentType}</span>
                <span className="min-w-0 flex-1 truncate text-muted-foreground" dir="ltr">
                  {child.idempotencyKey}
                </span>
              </Link>
            ))}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

function Field({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className={mono ? "font-mono text-xs" : "text-sm"} dir={mono ? "ltr" : undefined}>
        {value}
      </span>
    </div>
  );
}

function JsonBlock({ value }: { value: unknown }) {
  return (
    <pre
      dir="ltr"
      className="max-h-96 overflow-auto rounded-md border border-border bg-muted/40 p-3 font-mono text-xs"
    >
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}
