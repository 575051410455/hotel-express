# hotel-express

**Express ERP Auto-Key (RPA) Integration System** — ระบบคีย์เอกสารบัญชีเข้า Express ERP อัตโนมัติ
ผ่าน RPA พร้อม dashboard สำหรับสร้างงาน ติดตามคิว และตรวจงานที่ล้มเหลว

| ส่วน | Stack |
|---|---|
| `backend/` | Bun + Hono + Drizzle ORM + PostgreSQL |
| `frontend/` | Vite + React 19 + TanStack Router/Query/Table + shadcn/ui + Tailwind v4 |
| `worker/` | Python 3.12 + pywinauto (รันบนเครื่องที่ติดตั้ง Express ERP) |

เอกสารเพิ่มเติม: [ARCHITECTURE](docs/ARCHITECTURE.md) · [CHANGELOG](docs/CHANGELOG.md) · [ROLLBACK](docs/ROLLBACK.md) · [PRD](PRD.md)

---

## Quick start

ต้องมี **Bun** และ **PostgreSQL** ที่รันอยู่แล้ว (โปรเจกต์นี้ใช้ Bun เป็น runtime และ package manager — ไม่ใช้ npm/yarn/pnpm)

```bash
# 1) ตั้งค่า env
cd backend
cp .env.example .env
# แก้ DATABASE_URL ให้ตรงกับเครื่องคุณ แล้วใส่ SECRET_KEY (>= 32 ตัวอักษร):
#   openssl rand -base64 48

# 2) ติดตั้ง + สร้าง schema + seed
bun install
bun run db:push
bun run db:seed

# 3) terminal ที่ 1 — backend  (http://localhost:3000)
bun run dev
```

```bash
# 4) terminal ที่ 2 — frontend  (http://localhost:5173)
cd frontend
bun install
bun run dev
```

เปิด <http://localhost:5173> แล้วเข้าสู่ระบบด้วยบัญชีที่ seed ไว้:

| อีเมล | รหัสผ่าน |
|---|---|
| `admin@example.com` | `Admin123!` |

> เปลี่ยนรหัสผ่านทันทีหลังเข้าครั้งแรก และอย่าใช้ค่านี้นอกเครื่อง dev
> (ตั้งค่าอื่นได้ที่ `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD`)

API docs (dev เท่านั้น): <http://localhost:3000/docs>

---

## คำสั่งที่ใช้บ่อย

```bash
# backend
bun run dev          # bun --watch
bun run typecheck    # tsc --noEmit
bun run db:generate  # สร้าง migration จาก schema
bun run db:migrate   # รัน migration
bun run db:push      # push schema ตรง ๆ (ใช้ตอน dev)
bun run db:studio    # drizzle studio
bun run db:seed
bun test

# frontend
bun run dev
bun run build        # generate routeTree.gen.ts + build
bunx tsc -b --force  # typecheck (ต้อง build ก่อน)
```

`bun run typecheck` ต้องผ่านทั้งสองฝั่งก่อน commit — CI รันชุดเดียวกันนี้

---

## โครงสร้าง

```
hotel-express/
├── backend/
│   ├── src/
│   │   ├── index.ts          Bun.serve + lease reaper
│   │   ├── app.ts            Hono app + middleware chain + export type ApiRoutes
│   │   ├── openapi.ts        OpenAPI สำหรับ /docs (dev)
│   │   ├── db/               schema.ts, index.ts, seed.ts
│   │   ├── lib/              env, jwt, cookies, tokens, audit, email, recovery,
│   │   │                     password-reset, avatar, task-flow
│   │   ├── middleware/       auth, csrf, rate-limit
│   │   └── routes/           auth, users, audit-logs, tasks, workers, worker
│   └── .env.example
├── frontend/
│   └── src/
│       ├── lib/              api.ts (hc<ApiRoutes>), domain.ts, utils.ts
│       ├── components/       ui/ (shadcn), app-sidebar, site-header, nav-user,
│       │                     data-table, command-palette, create-task-dialog, theme-provider
│       └── routes/           __root, index, login, forgot-password, reset-password,
│                             dashboard/ (index, tasks, workers, users, audit-logs, settings)
├── worker/                   RPA worker (Python 3.12 — รันบนเครื่องที่มี Express)
├── docs/
└── .github/workflows/ci.yml
```

---

## ประเภทเอกสารที่รองรับ

| รหัส | เอกสาร | โมดูล |
|---|---|---|
| `RR` | ซื้อเงินเชื่อ | จัดซื้อ/เจ้าหนี้ |
| `GR` | ใบลดหนี้ / ส่งคืนสินค้า | จัดซื้อ/เจ้าหนี้ |
| `PS` | จ่ายชำระหนี้ | การเงิน |
| `OE` | ค่าใช้จ่ายอื่น ๆ (รองรับภาษีหัก ณ ที่จ่าย) | ค่าใช้จ่าย |
| `IV` | ขายเงินเชื่อ (รองรับเกณฑ์เงินสดสำหรับงานบริการ) | ขาย/ลูกหนี้ |
| `SR` | ใบลดหนี้ / รับคืนสินค้า | ขาย/ลูกหนี้ |
| `RE` | รับชำระหนี้ | การเงิน |

payload ของแต่ละประเภทถูก validate ด้วย zod ตาม business rule ใน [PRD §4](PRD.md)
กดปุ่ม "สร้างงานใหม่" บน dashboard จะได้ template ของแต่ละประเภทมาให้แก้

---

## ⚠️ ข้อควรระวังที่สำคัญที่สุด

**เอกสารบัญชีที่คีย์ซ้ำ แก้ย้อนหลังยากมาก** — เจ้าหนี้ซ้ำ สต็อกเพิ่มซ้ำ ภาษีซื้อซ้ำ กระทบงบทั้งเดือน

ระบบจึงตั้งใจ **ไม่ auto-retry** งานที่ล้มเหลวหลังกดบันทึก งานเหล่านั้นจะไปอยู่สถานะ
`NEEDS_REVIEW` ให้คนเปิด Express (หรืออ่านไฟล์ `.DBF` แบบ read-only) ยืนยันก่อนว่าเอกสาร
เข้าไปแล้วหรือยัง แล้วจึงเลือกเองว่าจะ "สั่งรันใหม่" หรือ "ปิดงานว่าสำเร็จ"

**ห้ามเขียนลง `.DBF` ตรง ๆ** เพราะจะข้าม cross-module validation ของ Express (AP / สต็อก / VAT / GL)

---

## ขั้นถัดไป

1. ต่อ `worker/express_rr_worker.py` เข้ากับ `/api/worker/*` (claim → heartbeat → complete/fail)
   ตอนนี้ยังเป็นสคริปต์ standalone ที่รับ payload จากไฟล์ JSON — ดูสัญญา endpoint ใน
   [ARCHITECTURE](docs/ARCHITECTURE.md#โปรโตคอลระหว่าง-api-กับ-worker)
2. เก็บ selector จริงของ Express ด้วย `worker/inspect_express_ui.py` ใส่ลง `express_elements.json`
3. ทำ flow ของเอกสารที่เหลือตามลำดับความเสี่ยง: `RR → IV → OE → GR → SR → PS → RE`
4. ตั้ง `WORKER_TOKEN` แล้ว deploy worker บน Windows VM ที่ dedicate ให้ robot อย่างเดียว
   (ห้ามล็อกหน้าจอ — UI automation ต้องการ desktop ที่ render จริง)
