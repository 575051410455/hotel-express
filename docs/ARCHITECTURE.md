# สถาปัตยกรรม — Express ERP Auto-Key

## ภาพรวม

```
React 19 + Vite (SPA)          dashboard: สร้างงาน / ดูคิว / ดูภาพหน้าจอที่ล้มเหลว
        │  cookie session + CSRF
        ▼
Bun + Hono + Drizzle           API, คิวงาน, lease, audit log
        │  PostgreSQL
        ▼
Python RPA worker (pywinauto)  claim → คีย์เอกสาร → complete/fail
        │  GUI (focus, keystroke)
        ▼
Express ERP (Visual FoxPro)
        │
        ▼
ไฟล์ .DBF บน shared drive       อ่านเพื่อยืนยันเท่านั้น — ห้ามเขียนตรง
```

## การตัดสินใจที่ต่างจาก PRD

| PRD | ที่ทำจริง | เหตุผล |
|---|---|---|
| Redis + BullMQ | HTTP claim + lease + heartbeat บน PostgreSQL | BullMQ ไม่มี client ฝั่ง Python ที่เสถียร และ worker เป็น `concurrency: 1` โดยธรรมชาติอยู่แล้ว (GUI มี focus เดียว) การจ่ายงานผ่าน HTTP ตัด Redis ออกจาก stack ได้ทั้งตัว |
| status 4 สถานะ | 8 สถานะ | PRD แยกไม่ออกว่า "รองานแม่" กับ "รออยู่ในคิว" ต่างกัน และไม่มีสถานะสำหรับ "อาจบันทึกไปแล้ว ต้องให้คนตรวจ" |
| timeout 90 วินาทีเท่ากันหมด | timeout ต่อประเภทเอกสาร | PS/RE ต้องกดบันทึก → ปิด popup เตือนยอดไม่ตรง → กรอกเช็ค แล้วบันทึกอีกครั้ง ใช้เวลามากกว่า RR หลายเท่า |
| เอกสาร 6 ประเภท | 7 ประเภท (เพิ่ม SR) | PRD §4.3.2 อธิบายใบลดหนี้ฝั่งขาย (SR) ไว้ แต่ตกหล่นจาก enum ใน §3.1 |

## โปรโตคอลระหว่าง API กับ worker

ทุกเส้นใต้ `/api/worker/*` ใช้ `Authorization: Bearer $WORKER_TOKEN` ไม่ใช้ cookie
จึงไม่ต้องผ่าน CSRF (เป็น machine client ไม่ใช่ browser)

| ขั้น | endpoint | หมายเหตุ |
|---|---|---|
| 1 | `POST /api/worker/claim` | คืนงาน 1 ใบหรือ `null` — เลือกงานและตั้ง lease ใน UPDATE เดียวด้วย `FOR UPDATE SKIP LOCKED` |
| 2 | `GET /api/worker/lookup?idempotencyKey=…` | ตรวจก่อนคีย์ว่า key นี้เคยสำเร็จไปแล้วหรือยัง |
| 3 | `POST /api/worker/tasks/:id/heartbeat` | ต่ออายุ lease ระหว่างทำงาน ส่ง `step` มาด้วยได้ เพื่อให้ timeline บน dashboard เดินตาม |
| 4a | `POST /api/worker/tasks/:id/complete` | ส่ง `documentNo` ที่ Express generate มาให้ → ปลดล็อกงานลูก |
| 4b | `POST /api/worker/tasks/:id/fail` | `requiresReview: true` เมื่อ **กดบันทึกไปแล้ว** ก่อนล้ม |
| — | `POST /api/worker/tasks/:id/screenshot` | อัปโหลดภาพหน้าจอตอนล้มเหลว (multipart, field ชื่อ `file`) |

### กฎ idempotency (สำคัญที่สุดในระบบนี้)

เอกสารการเงินคีย์ซ้ำแล้วแก้ยาก — เจ้าหนี้ซ้ำ สต็อกเพิ่มซ้ำ ภาษีซื้อซ้ำ กระทบงบทั้งเดือน
ระบบจึงกันไว้ 3 ชั้น:

1. **ที่ API** — `idempotencyKey` เป็น unique index ยิงซ้ำได้งานเดิมคืนไป ไม่สร้างใบใหม่
2. **ที่ worker** — เรียก `/lookup` ก่อนเริ่ม และมี ledger ไฟล์ในตัว worker เอง
3. **ที่สถานะงาน** — ล้มหลังกดบันทึก → `NEEDS_REVIEW` เท่านั้น **ไม่มี auto-retry**
   คนต้องเปิด Express หรืออ่าน `.DBF` ยืนยันก่อน แล้วจึงกด "สั่งรันใหม่" หรือ "ปิดงานว่าสำเร็จ" เอง

lease ที่หมดอายุระหว่างทำงาน (worker ตาย/เครื่องดับ) ก็เข้ากฎเดียวกัน — ไป `NEEDS_REVIEW`
ไม่ใช่กลับเข้าคิว เพราะระบบไม่มีทางรู้ว่ากดบันทึกไปแล้วหรือยัง

## งานที่ต่อกันเป็นลำดับ (parent/child)

งานที่มี `parentTaskId` จะถูกสร้างเป็น `BLOCKED` เมื่องานแม่ `COMPLETED` ระบบจะ merge
`parent_document_no` และ `parent_result` เข้า payload ของงานลูก แล้วเปลี่ยนเป็น `QUEUED`
ใช้กับเคสอย่าง RR → PS (ต้องมีเลขที่ RR ก่อนจึงจ่ายชำระหนี้ได้) และ IV → RE

## Auth

- JWT access 15 นาที / refresh 7 วัน เก็บใน httpOnly cookie (`expk_access`, `expk_refresh`)
  รองรับ `Authorization: Bearer` เป็น fallback
- **แยก secret ด้วย domain separation** — `${SECRET_KEY}::access` และ `::refresh`
  refresh token จึงเอาไปใช้แทน access token ไม่ได้แม้จะเป็น JWT ที่ออกโดยเซิร์ฟเวอร์เดียวกัน
- **CSRF double-submit** — cookie `expk_csrf` (httpOnly=false) เทียบกับ header `x-csrf-token`
  ด้วย `timingSafeEqual` เช็คเฉพาะ method ที่ไม่ปลอดภัย และเฉพาะเมื่อ request มี auth cookie
  (request ที่ใช้ Bearer ไม่ได้ขับด้วย cookie จึงโจมตีแบบ CSRF ไม่ได้)
- **sliding window** — ต่ออายุ CSRF cookie ทุก authenticated request session ที่เปิดค้างทั้งวัน
  จึงไม่เจอ token หมดอายุกลางคัน
- **refresh rotation + reuse detection** — เก็บ hash ลง DB หมุนทุกครั้งที่ refresh
  ถ้ามีคนเอา token ที่ revoke แล้วมาใช้ = token รั่ว ระบบ revoke ทุก session ของ user นั้นทันที
- login lockout 5 ครั้ง / 15 นาที, 2FA ทางอีเมล, recovery code (เก็บ hash ใช้ครั้งเดียว),
  password reset ผ่าน token hash + expiry + usedAt, account expiry → 403 `ACCOUNT_EXPIRED`

## Rate limit

interface `RateLimitStore` เดียว 2 backend:

- **memory** — `Map` + cleanup interval ที่ `unref()` ไว้ (ไม่ค้าง process ตอนปิด)
- **postgres** — UPSERT atomic ตาราง `rate_limit_buckets` reset window ในคำสั่งเดียวกับที่ increment

เลือกด้วย `RATE_LIMIT_BACKEND` (ว่าง = memory ใน dev, postgres ใน production)
**ถ้า deploy หลาย instance ต้องบังคับ `postgres`** เพราะ memory store ไม่แชร์ข้ามเครื่อง

## Type safety ข้าม workspace

`vite.config.ts` ตั้ง alias `@backend` → `../backend` และ `frontend/src/lib/api.ts` ใช้
`hc<ApiRoutes>` โดย `ApiRoutes` import มาจาก `@backend/src/app` ตรง ๆ
route ฝั่ง backend จึงต้องต่อกันแบบ chain (`app.basePath("/api").route(...).route(...)`)
ไม่งั้น type จะไม่ไหลมาถึง frontend

ผลคือถ้าเปลี่ยน shape ของ endpoint แล้วลืมแก้ frontend `bunx tsc -b` จะฟ้องทันที
ไม่ต้องเขียน type ของ API ซ้ำสองที่
