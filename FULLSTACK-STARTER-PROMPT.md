# Fullstack Starter Prompt

Prompt สำหรับ copy-paste ไปใช้สร้างโปรเจกต์ใหม่ ให้ได้ infrastructure ชุดเดียวกับ `cs-app`
(Bun + Hono + Drizzle + PostgreSQL / Vite + React 19 + TanStack Router + shadcn/ui)

แก้ 3 จุดก่อนใช้: `<PROJECT_NAME>`, `<COOKIE_PREFIX>`, และหัวข้อ **Domain ของโปรเจกต์นี้** ท้าย prompt

---

## ▶ Prompt (copy ตั้งแต่บรรทัดล่างนี้ลงไป)

````
สร้างโปรเจกต์ fullstack ใหม่ชื่อ `<PROJECT_NAME>` เป็น monorepo 2 โฟลเดอร์ (backend / frontend)
ใช้ Bun เป็น runtime + package manager ทั้งหมด (ห้ามใช้ npm/yarn/pnpm)
ทำให้เสร็จเป็น infrastructure ที่รันได้จริง แล้วค่อยต่อ feature ทีหลัง

# 1. โครงสร้าง

<PROJECT_NAME>/
├── backend/          Bun + Hono + Drizzle ORM + PostgreSQL
├── frontend/         Vite + React 19 + TanStack Router + TanStack Query + shadcn/ui + Tailwind v4
├── docs/             ARCHITECTURE.md, CHANGELOG.md, ROLLBACK.md
├── .github/workflows/ci.yml
└── README.md

# 2. Backend (`backend/`)

Stack: `hono`, `drizzle-orm`, `pg`, `zod` (v4), `@hono/zod-validator`, `@hono/swagger-ui`,
`jsonwebtoken`, `bcryptjs`, `nodemailer`, `dotenv`; dev: `drizzle-kit`, `@types/bun`

scripts:
  start / dev (bun --watch) / db:generate / db:migrate / db:push / db:studio / db:seed
  test (bun test) / typecheck (tsc --noEmit)

โครงไฟล์:
  src/index.ts         Bun.serve + validate PORT ด้วย zod
  src/app.ts           Hono app + middleware chain + `export type ApiRoutes = typeof apiRoutes`
  src/db/index.ts      drizzle(node-postgres Pool) + DATABASE_SSL = disable|require|no-verify
  src/db/schema.ts     ตาราง (ดูข้อ 3)
  src/db/seed.ts       seed admin + ข้อมูลตัวอย่าง
  src/lib/             jwt.ts, cookies.ts, tokens.ts, audit.ts, email.ts, email-templates.ts,
                       password-reset.ts, recovery.ts, avatar.ts
  src/middleware/      auth.ts (getUser, requireAdmin), rate-limit.ts
  src/routes/          auth.ts, users.ts, audit-logs.ts

app.ts middleware chain (ลำดับสำคัญ):
  1. cors — allowlist จาก ALLOWED_ORIGINS (dev เพิ่ม localhost), `credentials: true`,
     allowHeaders มี `x-csrf-token`
  2. prettyJSON
  3. secureHeaders — เปิด CSP เฉพาะ production (defaultSrc 'self', frameAncestors 'none',
     objectSrc 'none', connectSrc รวม allowed origins)
  4. logger
  5. `/api/*` → generalLimiter (rate limit)
  6. `/api/*` → csrfCheck (403 ถ้าไม่ผ่าน)
  7. `/uploads/*` → serveStatic + `X-Content-Type-Options: nosniff`,
     `Cache-Control: private`, `Content-Disposition: inline`
  8. routes รวมแบบ chain: `app.basePath("/api").route("/auth", authRoute).route(...)`
     เพื่อให้ type ไหลไปหา frontend ได้
  9. `GET /health` → `{ status, timestamp }`; notFound → 404 JSON
 10. dev only: `/docs` (swagger-ui) + `/api/openapi.json`
 11. SPA fallback: serveStatic `./frontend/dist` แล้ว fallback `index.html`

Auth (ต้องได้ครบ):
  - JWT access 15m / refresh 7d, **แยก secret ด้วย domain separation**
    (`${SECRET_KEY}::access` และ `::refresh`) เพื่อกัน token สลับบทบาท
  - SECRET_KEY ต้อง >= 32 ตัวอักษร; ใน production ถ้าไม่มีให้ throw ตอน boot,
    ใน dev ให้ warn + ใช้ค่า fallback
  - เก็บ token ใน httpOnly cookie: `<COOKIE_PREFIX>_access`, `<COOKIE_PREFIX>_refresh`
    (sameSite Lax, secure ตาม COOKIE_SECURE, domain ตาม COOKIE_DOMAIN)
    และรองรับ `Authorization: Bearer` เป็น fallback
  - CSRF แบบ double-submit: cookie `<COOKIE_PREFIX>_csrf` (httpOnly=false) เทียบกับ header
    `x-csrf-token` ด้วย `timingSafeEqual` เฉพาะ method ที่ไม่ปลอดภัย และเฉพาะเมื่อมี auth cookie
    + sliding-window: ต่ออายุ CSRF cookie ทุก authenticated request (max-age 24h)
  - refresh token rotation: เก็บ hash ลง DB, มี `revokedAt` / `replacedById` ตรวจ reuse
  - login lockout: `failedLoginAttempts` + `lockedUntil`
  - 2FA ทางอีเมล (code + expiry) + recovery codes (เก็บ hash, ใช้ครั้งเดียว)
  - password reset ผ่าน token hash + expiry + usedAt
  - account expiry: ถ้า `expiresAt` ผ่านแล้ว → 403 `ACCOUNT_EXPIRED`
  - `ALLOW_PUBLIC_REGISTRATION=false` → `/api/auth/register` ตอบ 403

Rate limit: interface `RateLimitStore` เดียว มี 2 backend
  - memory (Map + cleanup interval, `unref()`)
  - postgres (atomic UPSERT increment ตาราง rate_limit_buckets)
  เลือกด้วย `RATE_LIMIT_BACKEND` (ว่าง = memory ใน dev, postgres ใน prod)
  แยก limiter: generalLimiter, authLimiter (เข้มกว่า) ; key = IP + prefix
  IP อ่านจาก `x-forwarded-for` เฉพาะเมื่อ `TRUST_PROXY=true`

Response shape ทุก endpoint: `{ success: boolean, message?: string, data?: ... }`
Validate input ทุกเส้นด้วย `zValidator` + zod schema

# 3. Database schema (Drizzle, postgres dialect)

ตารางพื้นฐานที่ต้องมี (ที่เหลือเป็น domain-specific):
  users                id, name, email(unique), passwordHash, role(default "user"),
                       failedLoginAttempts, lockedUntil, twoFactorEnabled, twoFactorCode,
                       twoFactorCodeExpiresAt, avatarUrl, expiresAt, emailVerified,
                       firstName, lastName, phone, country, deletedAt (soft delete),
                       createdAt, updatedAt
  refresh_tokens       id, userId, tokenHash, expiresAt, revokedAt, replacedById, createdAt
  recovery_codes       id, userId, codeHash, usedAt, createdAt
  password_reset_tokens id, userId, tokenHash, expiresAt, usedAt, createdAt
  rate_limit_buckets   key(pk), count, resetAt
  audit_logs           id, userId, action, ipAddress, userAgent, metadata(jsonb), createdAt

Convention: `integer().primaryKey().generatedAlwaysAsIdentity()`, ชื่อคอลัมน์ใน DB เป็น
snake_case (ระบุใน `varchar("password_hash")`) แต่ field ใน TS เป็น camelCase,
timestamp ใช้ `defaultNow().notNull()`
drizzle.config.ts: out `./drizzle`, schema `./src/db/schema.ts`, dialect postgresql

# 4. Frontend (`frontend/`)

Stack: React 19, Vite 7, TypeScript strict, Tailwind v4 (`@tailwindcss/vite` — ไม่ใช้
tailwind.config.js), shadcn/ui (radix-ui + class-variance-authority + tailwind-merge + clsx),
TanStack Router (file-based + autoCodeSplitting), TanStack Query v5, TanStack Table,
react-hook-form + zod + @hookform/resolvers, lucide-react, sonner, next-themes, recharts

vite.config.ts:
  - plugins: tanstackRouter({ target: 'react', autoCodeSplitting: true }), react, tailwindcss
  - alias: `@` → ./src, **`@backend` → ../backend**  ← จุดสำคัญ ทำให้ import type ข้าม workspace ได้
  - server.proxy: `/api` และ `/uploads` → http://localhost:3000

**Type-safe API client** (หัวใจของ infra นี้ — ต้องทำแบบนี้):
```ts
// src/lib/api.ts
import { hc } from "hono/client";
import type { ApiRoutes } from "@backend/src/app";

const client = hc<ApiRoutes>("/", {
  fetch: (input, init) => {
    const headers = new Headers(init?.headers);
    const method = (init?.method ?? "GET").toUpperCase();
    if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
      const csrf = readCsrfToken();          // อ่านจาก document.cookie
      if (csrf) headers.set("x-csrf-token", csrf);
    }
    return fetch(input, { ...init, headers, credentials: "include" });
  },
});
export const api = client.api;
```
พร้อม `queryOptions` ของ TanStack Query สำหรับ current user (`staleTime: Infinity`, `retry: false`)
และ export type ที่ frontend ใช้ร่วม

main.tsx: QueryClient (staleTime 5 นาที, retry false) → QueryClientProvider → RouterProvider,
router มี `context: { queryClient }`, `defaultPreload: "intent"`, และ
`declare module "@tanstack/react-router" { interface Register { router: typeof router } }`

Routes: `__root.tsx`, `index.tsx`, `login.tsx`, `forgot-password.tsx`, `reset-password.tsx`,
`dashboard.tsx` (layout + sidebar + auth guard ใน `beforeLoad` ด้วย queryClient.ensureQueryData)
และ `dashboard/settings/`
Components พื้นฐาน: app-sidebar, site-header, nav-user, theme-provider + theme-toggle (dark mode),
data-table (TanStack Table + sort/filter/pagination), command-palette (Cmd+K), skeleton loaders

# 5. Env (`backend/.env.example` — commit ตัวนี้ ห้าม commit `.env`)

DATABASE_URL, DATABASE_SSL(disable|require|no-verify)
NODE_ENV, PORT, SECRET_KEY (พร้อมคอมเมนต์วิธี generate)
COOKIE_DOMAIN, COOKIE_SECURE
TRUST_PROXY, ALLOWED_ORIGINS, FRONTEND_ORIGIN
ALLOW_PUBLIC_REGISTRATION, RATE_LIMIT_BACKEND
SMTP_HOST/PORT/USER/PASS/FROM  (ถ้า SMTP_HOST ว่าง: dev → log code ลง stdout, prod → warn)

# 6. CI (`.github/workflows/ci.yml`)

on push/PR → main, concurrency cancel-in-progress, timeout 10 นาที
oven-sh/setup-bun@v2 (pin เวอร์ชันให้ตรง lockfile)
ขั้นตอน: install backend (--frozen-lockfile) → backend typecheck →
install frontend → **vite build ก่อน** (เพราะ routeTree.gen.ts ถูก generate ตอน build) →
`bunx tsc -b --force`

# 7. เงื่อนไขงาน

- TypeScript strict ทั้งสองฝั่ง ห้ามใช้ `any`
- คอมเมนต์อธิบาย "ทำไม" เฉพาะจุดที่ตัดสินใจไม่ตรงไปตรงมา (เช่น sliding-window CSRF,
  domain-separated secret) ไม่ต้องคอมเมนต์โค้ดที่อ่านเข้าใจได้เอง
- `bun run typecheck` ต้องผ่านทั้ง backend และ frontend ก่อนบอกว่าเสร็จ
- README ต้องมี quick start ที่ copy-paste แล้วรันได้จริง (db:push → db:seed → dev ทั้งสอง terminal)
- seed สร้าง admin ตัวอย่างพร้อมบอก email/password ใน README

# 8. Domain ของโปรเจกต์นี้

<<< เขียนตรงนี้ว่าโปรเจกต์ใหม่ทำอะไร มี entity อะไรบ้าง ต้องการหน้าไหน
    เช่น "ระบบจองห้องประชุม: rooms, bookings, approvals — หน้า calendar + admin approve" >>>

เริ่มจากทำ infrastructure ข้อ 1–7 ให้รันได้ก่อน (login/logout/dashboard ว่าง ๆ ผ่าน)
แล้วค่อยทำ domain ข้อ 8
````

---

## หมายเหตุการใช้งาน

| อยากได้ | ทำ |
|---|---|
| โปรเจกต์เล็ก ไม่ต้องการ 2FA/audit | ตัดข้อ 2 หัวข้อ 2FA + recovery และตาราง `recovery_codes`, `audit_logs` ออก |
| ไม่ใช้ PostgreSQL | เปลี่ยน `dialect` + driver ใน drizzle.config.ts และ `src/db/index.ts` (ส่วนอื่นไม่กระทบ) |
| Deploy หลาย instance | บังคับ `RATE_LIMIT_BACKEND=postgres` (memory store ไม่ share ข้าม instance) |
| คัดลอกโค้ดจริงแทนการ generate ใหม่ | copy `backend/src/lib/`, `backend/src/middleware/`, `frontend/src/lib/api.ts` จาก cs-app ตรง ๆ แล้วแก้ `<COOKIE_PREFIX>` |
