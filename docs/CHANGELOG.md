# Changelog

รูปแบบตาม [Keep a Changelog](https://keepachangelog.com/), เวอร์ชันตาม [SemVer](https://semver.org/)

## [Unreleased]

### Added
- Backend: Bun + Hono + Drizzle + PostgreSQL — auth ครบชุด (JWT domain-separated,
  CSRF double-submit + sliding window, refresh rotation + reuse detection, login lockout,
  2FA ทางอีเมล, recovery codes, password reset, account expiry)
- Backend: rate limit 2 backend (memory / postgres) หลัง interface เดียว
- Domain: ตาราง `tasks`, `task_events`, `workers` — 7 ประเภทเอกสาร (RR, GR, PS, OE, IV, SR, RE),
  8 สถานะงาน, timeout ต่อประเภท, parent/child dependency
- Domain: zod schema ของ payload แยกตามประเภทเอกสาร ตรงตาม business rule ใน PRD §4
- Worker protocol: `claim` / `heartbeat` / `complete` / `fail` / `screenshot` / `lookup`
  ป้องกันเอกสารซ้ำ 3 ชั้น (unique key ที่ API, lookup ที่ worker, `NEEDS_REVIEW` แทน auto-retry)
- Frontend: React 19 + Vite 7 + TanStack Router/Query/Table + shadcn/ui + Tailwind v4
  — dashboard สรุปสถานะ, ตารางงาน, หน้ารายละเอียดงาน + timeline + ภาพหน้าจอ,
  หน้า worker, audit log, ผู้ใช้งาน, ตั้งค่าบัญชี, dark mode, command palette (Ctrl+K)
- Frontend: API client ที่ type ไหลมาจาก backend ผ่าน `hc<ApiRoutes>` + alias `@backend`
- CI: typecheck ทั้งสองฝั่ง (frontend ต้อง `vite build` ก่อนเพราะ `routeTree.gen.ts` ถูก generate ตอน build)
- Docs: ARCHITECTURE.md, ROLLBACK.md, README quick start

### Notes
- `worker/express_rr_worker.py` ที่มีอยู่เดิมยังเป็นสคริปต์ standalone — ยังไม่ได้ต่อเข้ากับ
  `/api/worker/*` (ดูหัวข้อ "ขั้นถัดไป" ใน README)
