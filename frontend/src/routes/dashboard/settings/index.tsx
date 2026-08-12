import { useMutation, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, api, unwrap } from "@/lib/api";
import type { CurrentUser } from "@/lib/api";

export const Route = createFileRoute("/dashboard/settings/")({ component: SettingsPage });

function SettingsPage() {
  const { user } = Route.useRouteContext();
  const queryClient = useQueryClient();

  const [name, setName] = useState(user.name);
  const [phone, setPhone] = useState(user.phone ?? "");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);

  const saveProfile = useMutation({
    mutationFn: async () =>
      unwrap<{ user: CurrentUser }>(await api.users.me.$patch({ json: { name, phone: phone || null } })),
    onSuccess: async (data) => {
      queryClient.setQueryData(["current-user"], data.user);
      toast.success("บันทึกโปรไฟล์แล้ว");
    },
    onError: (error) => toast.error(error instanceof ApiError ? error.message : "บันทึกไม่สำเร็จ"),
  });

  const changePassword = useMutation({
    mutationFn: async () =>
      unwrap(await api.users.me.password.$post({ json: { currentPassword, newPassword } })),
    onSuccess: () => {
      setCurrentPassword("");
      setNewPassword("");
      toast.success("เปลี่ยนรหัสผ่านแล้ว");
    },
    onError: (error) => toast.error(error instanceof ApiError ? error.message : "เปลี่ยนรหัสผ่านไม่สำเร็จ"),
  });

  const generateCodes = useMutation({
    mutationFn: async () => unwrap<{ codes: string[] }>(await api.auth["recovery-codes"].$post()),
    onSuccess: (data) => {
      setRecoveryCodes(data.codes);
      toast.success("สร้างรหัสกู้คืนใหม่แล้ว — เก็บไว้ให้ดี จะแสดงครั้งเดียว");
    },
    onError: () => toast.error("สร้างรหัสกู้คืนไม่สำเร็จ"),
  });

  return (
    <div className="grid max-w-3xl gap-4">
      <Card>
        <CardHeader>
          <CardTitle className="text-base">โปรไฟล์</CardTitle>
          <CardDescription>ข้อมูลผู้ใช้ที่แสดงในระบบ</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="name">ชื่อ</Label>
              <Input id="name" value={name} onChange={(event) => setName(event.target.value)} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="phone">เบอร์โทร</Label>
              <Input id="phone" value={phone} onChange={(event) => setPhone(event.target.value)} dir="ltr" />
            </div>
          </div>
          <Button onClick={() => saveProfile.mutate()} disabled={saveProfile.isPending}>
            บันทึกโปรไฟล์
          </Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">เปลี่ยนรหัสผ่าน</CardTitle>
          <CardDescription>เปลี่ยนแล้วอุปกรณ์อื่นยังใช้ session เดิมได้จนกว่าจะหมดอายุ</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="current-password">รหัสผ่านเดิม</Label>
              <Input
                id="current-password"
                type="password"
                value={currentPassword}
                onChange={(event) => setCurrentPassword(event.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="new-password">รหัสผ่านใหม่</Label>
              <Input
                id="new-password"
                type="password"
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
              />
            </div>
          </div>
          <Button
            onClick={() => changePassword.mutate()}
            disabled={changePassword.isPending || !currentPassword || newPassword.length < 8}
          >
            เปลี่ยนรหัสผ่าน
          </Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">รหัสกู้คืน</CardTitle>
          <CardDescription>ใช้เข้าระบบแทนรหัส 2FA ได้ครั้งละหนึ่งรหัส</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <Button variant="outline" onClick={() => generateCodes.mutate()} disabled={generateCodes.isPending}>
            สร้างรหัสกู้คืนชุดใหม่
          </Button>
          {recoveryCodes ? (
            <div className="grid grid-cols-2 gap-2 rounded-md border border-border bg-muted/40 p-3 sm:grid-cols-5">
              {recoveryCodes.map((code) => (
                <code key={code} className="text-center font-mono text-xs" dir="ltr">
                  {code}
                </code>
              ))}
            </div>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}
