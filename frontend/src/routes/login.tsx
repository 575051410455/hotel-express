import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, createFileRoute, redirect, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, api, currentUserQueryOptions, unwrap } from "@/lib/api";
import type { CurrentUser } from "@/lib/api";

const schema = z.object({
  email: z.string().email("อีเมลไม่ถูกต้อง"),
  password: z.string().min(1, "กรุณากรอกรหัสผ่าน"),
  code: z.string().optional(),
});

type FormValues = z.infer<typeof schema>;

export const Route = createFileRoute("/login")({
  beforeLoad: async ({ context }) => {
    const user = await context.queryClient.ensureQueryData(currentUserQueryOptions);
    if (user) throw redirect({ to: "/dashboard" });
  },
  component: LoginPage,
});

function LoginPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [twoFactorRequired, setTwoFactorRequired] = useState(false);

  const form = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: { email: "", password: "", code: "" },
  });

  const login = useMutation({
    mutationFn: async (values: FormValues) => {
      const response = await api.auth.login.$post({
        json: { email: values.email, password: values.password, code: values.code || undefined },
      });
      return unwrap<{ user?: CurrentUser; twoFactorRequired?: boolean }>(response);
    },
    onSuccess: async (data) => {
      if (data.twoFactorRequired) {
        setTwoFactorRequired(true);
        toast.info("ส่งรหัสยืนยันไปที่อีเมลแล้ว");
        return;
      }
      queryClient.setQueryData(["current-user"], data.user ?? null);
      await navigate({ to: "/dashboard" });
    },
    onError: (error) => {
      toast.error(error instanceof ApiError ? error.message : "เข้าสู่ระบบไม่สำเร็จ");
    },
  });

  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <Card className="w-full max-w-sm">
        <CardHeader>
          <CardTitle>เข้าสู่ระบบ</CardTitle>
          <CardDescription>Express ERP Auto-Key — ระบบควบคุมงานคีย์เอกสาร</CardDescription>
        </CardHeader>
        <CardContent>
          <form className="space-y-4" onSubmit={form.handleSubmit((values) => login.mutate(values))}>
            <div className="space-y-1.5">
              <Label htmlFor="email">อีเมล</Label>
              <Input id="email" type="email" autoComplete="email" {...form.register("email")} />
              {form.formState.errors.email ? (
                <p className="text-xs text-destructive">{form.formState.errors.email.message}</p>
              ) : null}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="password">รหัสผ่าน</Label>
              <Input id="password" type="password" autoComplete="current-password" {...form.register("password")} />
              {form.formState.errors.password ? (
                <p className="text-xs text-destructive">{form.formState.errors.password.message}</p>
              ) : null}
            </div>

            {twoFactorRequired ? (
              <div className="space-y-1.5">
                <Label htmlFor="code">รหัสยืนยันจากอีเมล</Label>
                <Input id="code" inputMode="numeric" autoComplete="one-time-code" {...form.register("code")} />
              </div>
            ) : null}

            <Button type="submit" className="w-full" disabled={login.isPending}>
              {login.isPending ? "กำลังเข้าสู่ระบบ…" : "เข้าสู่ระบบ"}
            </Button>

            <p className="text-center text-xs text-muted-foreground">
              <Link to="/forgot-password" className="underline underline-offset-4">
                ลืมรหัสผ่าน?
              </Link>
            </p>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
