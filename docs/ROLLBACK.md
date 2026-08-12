# Rollback

## หลักการ

ระบบนี้ **เขียนข้อมูลจริงเข้าโปรแกรมบัญชี** การ rollback จึงมี 2 ชั้นที่ต้องแยกกันคิด:

1. **ชั้นแอป** (โค้ด + PostgreSQL ของเรา) — ย้อนได้ตามปกติ
2. **ชั้น Express ERP** (เอกสารที่คีย์เข้าไปแล้ว) — **ย้อนอัตโนมัติไม่ได้**
   ต้องยกเลิก/แก้เอกสารในตัว Express เอง เพราะการบันทึกหนึ่งครั้งกระทบ AP/AR, สต็อก, VAT และ GL พร้อมกัน

> ก่อน rollback ทุกครั้ง: **หยุด worker ก่อน** ไม่งั้นงานที่ค้างในคิวจะถูกคีย์ต่อระหว่างที่กำลังย้อนระบบ

## หยุด worker

```powershell
# บนเครื่องที่รัน RPA
Get-Process python -ErrorAction SilentlyContinue | Stop-Process -Force
```

หรือปลอดภัยกว่า: ลบ/เปลี่ยน `WORKER_TOKEN` ฝั่ง backend แล้วรีสตาร์ท — worker จะ claim งานไม่ได้ (401)
ส่วนงานที่กำลังทำอยู่จะทำจนจบแล้วรายงานผลไม่ได้ → lease หมดอายุ → เข้า `NEEDS_REVIEW` ให้คนตรวจ

## rollback โค้ด

```bash
git log --oneline -10
git revert <commit>          # ทางเลือกแรก: ประวัติยังอยู่ครบ
# หรือกรณีฉุกเฉินบน branch ที่ยังไม่มีใครใช้ต่อ
git reset --hard <commit>
```

หลัง revert ต้อง `bun install` ทั้งสองฝั่งใหม่ ถ้า lockfile เปลี่ยน

## rollback ฐานข้อมูล

drizzle-kit ไม่มี `down` migration — วิธีที่ใช้ได้จริงคือ restore จาก dump

```bash
# ก่อน migrate ทุกครั้ง
pg_dump -Fc "$DATABASE_URL" -f backup-$(date +%Y%m%d-%H%M).dump

# ย้อนกลับ
pg_restore -c -d "$DATABASE_URL" backup-YYYYMMDD-HHMM.dump
```

ถ้าเป็นการเพิ่มคอลัมน์/ตารางเฉย ๆ (ไม่ทำลายข้อมูลเดิม) มักย้อนโค้ดอย่างเดียวก็พอ
schema ที่เกินมาไม่กระทบเวอร์ชันเก่า

## จัดการงานที่ค้างหลัง rollback

| สถานะ | ทำอะไร |
|---|---|
| `QUEUED` / `BLOCKED` | กด "ยกเลิกงาน" บน dashboard ถ้ายังไม่อยากให้คีย์ |
| `PROCESSING` | รอ lease หมดอายุ ระบบจะย้ายไป `NEEDS_REVIEW` เอง |
| `NEEDS_REVIEW` | **ต้องตรวจด้วยคน** — เปิด Express หรืออ่าน `.DBF` ว่าเอกสารเข้าไปแล้วหรือยัง |
| `COMPLETED` | เอกสารอยู่ใน Express แล้ว ถ้าต้องยกเลิกให้ทำในตัว Express ไม่ใช่ที่ระบบนี้ |

## ตรวจว่าเอกสารเข้า Express ไปแล้วจริงไหม

อ่านจากไฟล์ `.DBF` แบบ read-only เชื่อถือได้กว่าอ่านตัวเลขจากหน้าจอ:

```python
from express_rr_worker import ExpressRRWorker
ExpressRRWorker.verify_in_dbf(dbf_path, doc_no)
```

**ห้ามเขียนลง `.DBF` ตรง ๆ ไม่ว่ากรณีใด** — จะข้าม cross-module validation ของ Express
(AP / สต็อก / VAT / GL) ที่ทำงานพร้อมกันตอนกดบันทึก และทำให้ข้อมูลบัญชีไม่ตรงกันข้ามโมดูล
