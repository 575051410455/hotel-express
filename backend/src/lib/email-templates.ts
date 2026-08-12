import { FRONTEND_ORIGIN } from "./env";

export interface EmailBody {
  subject: string;
  text: string;
  html: string;
}

function layout(title: string, body: string): string {
  return `<!doctype html><html><body style="font-family:system-ui,sans-serif;line-height:1.6;color:#111">
<h2 style="margin:0 0 16px">${title}</h2>
${body}
<p style="color:#666;font-size:12px;margin-top:24px">Express Auto-Key</p>
</body></html>`;
}

export function twoFactorEmail(code: string): EmailBody {
  return {
    subject: "รหัสยืนยันการเข้าสู่ระบบ (2FA)",
    text: `รหัสยืนยันของคุณคือ ${code} หมดอายุใน 10 นาที`,
    html: layout(
      "รหัสยืนยันการเข้าสู่ระบบ",
      `<p style="font-size:28px;letter-spacing:6px;font-weight:700">${code}</p><p>รหัสหมดอายุใน 10 นาที</p>`,
    ),
  };
}

export function passwordResetEmail(token: string): EmailBody {
  const url = `${FRONTEND_ORIGIN}/reset-password?token=${encodeURIComponent(token)}`;
  return {
    subject: "ตั้งรหัสผ่านใหม่",
    text: `เปิดลิงก์นี้เพื่อตั้งรหัสผ่านใหม่ (หมดอายุใน 1 ชั่วโมง): ${url}`,
    html: layout(
      "ตั้งรหัสผ่านใหม่",
      `<p><a href="${url}">คลิกที่นี่เพื่อตั้งรหัสผ่านใหม่</a></p><p>ลิงก์หมดอายุใน 1 ชั่วโมง</p>`,
    ),
  };
}

export function taskFailedEmail(documentType: string, taskId: string, message: string): EmailBody {
  const url = `${FRONTEND_ORIGIN}/dashboard/tasks/${taskId}`;
  return {
    subject: `[Auto-Key] งาน ${documentType} ล้มเหลว`,
    text: `งาน ${documentType} (${taskId}) ล้มเหลว: ${message}\n${url}`,
    html: layout(
      `งาน ${documentType} ล้มเหลว`,
      `<p>${message}</p><p><a href="${url}">ดูรายละเอียดงาน</a></p>`,
    ),
  };
}
