import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { Link, createFileRoute } from "@tanstack/react-router";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, unwrap } from "@/lib/api";

const schema = z.object({ email: z.string().email("อีเมลไม่ถูกต้อง") });
type FormValues = z.infer<typeof schema>;

export const Route = createFileRoute("/forgot-password")({ component: ForgotPasswordPage });

function ForgotPasswordPage() {
  const form = useForm<FormValues>({ resolver: zodResolver(schema), defaultValues: { email: "" } });

  const request = useMutation({
    mutationFn: async (values: FormValues) => {
      const response = await api.auth["forgot-password"].$post({ json: values });
      return unwrap<unknown>(response);
    },
    // The API answers identically for known and unknown addresses; the UI must not
    // leak the difference either.
    onSuccess: () => toast.success("ถ้าอีเมลนี้มีอยู่ในระบบ เราได้ส่งลิงก์ตั้งรหัสผ่านใหม่ไปแล้ว"),
    onError: () => toast.error("ส่งคำขอไม่สำเร็จ"),
  });

  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <Card className="w-full max-w-sm">
        <CardHeader>
          <CardTitle>ลืมรหัสผ่าน</CardTitle>
          <CardDescription>กรอกอีเมลเพื่อรับลิงก์ตั้งรหัสผ่านใหม่</CardDescription>
        </CardHeader>
        <CardContent>
          <form className="space-y-4" onSubmit={form.handleSubmit((values) => request.mutate(values))}>
            <div className="space-y-1.5">
              <Label htmlFor="email">อีเมล</Label>
              <Input id="email" type="email" {...form.register("email")} />
              {form.formState.errors.email ? (
                <p className="text-xs text-destructive">{form.formState.errors.email.message}</p>
              ) : null}
            </div>
            <Button type="submit" className="w-full" disabled={request.isPending}>
              {request.isPending ? "กำลังส่ง…" : "ส่งลิงก์"}
            </Button>
            <p className="text-center text-xs text-muted-foreground">
              <Link to="/login" className="underline underline-offset-4">
                กลับไปหน้าเข้าสู่ระบบ
              </Link>
            </p>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
