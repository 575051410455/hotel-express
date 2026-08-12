import nodemailer from "nodemailer";
import type { Transporter } from "nodemailer";
import { isProduction } from "./env";
import type { EmailBody } from "./email-templates";

let transporter: Transporter | null = null;
let warned = false;

function getTransporter(): Transporter | null {
  const host = process.env.SMTP_HOST;
  if (!host) {
    if (!warned) {
      warned = true;
      if (isProduction) {
        console.warn("[email] SMTP_HOST is not set — outgoing mail is disabled in production");
      } else {
        console.warn("[email] SMTP_HOST is not set — mail bodies will be logged to stdout");
      }
    }
    return null;
  }
  if (!transporter) {
    const port = Number(process.env.SMTP_PORT ?? 587);
    transporter = nodemailer.createTransport({
      host,
      port,
      secure: port === 465,
      auth: process.env.SMTP_USER
        ? { user: process.env.SMTP_USER, pass: process.env.SMTP_PASS ?? "" }
        : undefined,
    });
  }
  return transporter;
}

export async function sendEmail(to: string, body: EmailBody): Promise<void> {
  const mailer = getTransporter();
  if (!mailer) {
    // In dev the 2FA / reset code has to reach the developer somehow.
    if (!isProduction) console.info(`\n[email → ${to}] ${body.subject}\n${body.text}\n`);
    return;
  }
  await mailer.sendMail({
    from: process.env.SMTP_FROM ?? "Express Auto-Key <no-reply@localhost>",
    to,
    subject: body.subject,
    text: body.text,
    html: body.html,
  });
}
