# Checklist: จูน worker กับ Express ตัวจริง

เอกสารนี้คือขั้นตอนที่ต้องทำ **บนเครื่องที่ติดตั้ง Express** เพื่อเปลี่ยนค่าที่โค้ดเดาไว้
ให้เป็นค่าจริง ทำครั้งเดียวต่อหนึ่งชนิดเอกสาร แล้วผลลัพธ์ใช้ซ้ำได้ตลอด

> **สถานะตอนเริ่ม:** selector ทั้ง 30 ตัวยังเป็นค่าเดา ยังไม่เคยรันกับ Express จริงเลยสักครั้ง
> ตรวจสถานะปัจจุบันได้ทุกเมื่อด้วย `python calibrate.py --inventory`

---

## เตรียมก่อนเริ่ม

| ข้อ | ทำไม |
|---|---|
| ต่อกับ **บริษัททดลอง** ไม่ใช่ฐานข้อมูลจริง | ทุกขั้นตอนหลังข้อ 4 มีโอกาสสร้างเอกสารจริง |
| Python **3.12** (`py -3.12`) | `pywinauto`/`comtypes` ยังไม่ผ่านการใช้งานจริงบน 3.13+ |
| `py -3.12 -m pip install -r requirements.txt` | ต้องมี `pyperclip` ไม่งั้นกรอกภาษาไทยไม่ได้เลย |
| **ห้ามล็อกหน้าจอ** ระหว่างทำ | desktop ที่ไม่ render = `set_focus` ล้ม, screenshot ดำ, keystroke หาย |
| ไม่มีใครใช้เครื่องนี้พร้อมกัน | RPA ต้องถือ focus ไว้ตลอด |

`calibrate.py` ไม่ต้องใช้ pywinauto และไม่แตะ Express — รันบนเครื่องไหนก็ได้
ส่วน `inspect_express_ui.py` ต้องรันบนเครื่องที่มี Express เท่านั้น

---

## ขั้นที่ 1 — ดูก่อนว่าต้องหาอะไรบ้าง

```bash
python calibrate.py --inventory
```

บอกทุก key ที่โค้ดจะไปเรียกหา พร้อมสถานะ `[ok]` ยืนยันแล้ว / `[??]` ยังเป็นค่าเดา / `[--]` ไม่มีค่า
และบอกด้วยว่าแต่ละ key ถูกใช้ที่ไฟล์ไหน บรรทัดไหน

**เป้าหมายไม่ใช่การทำให้ครบ 30 ตัว** — ถ้า UIA มองไม่เห็น control เลย (ซึ่งเป็นเรื่องปกติของ
FoxPro) การไม่ใส่ค่าเลยแล้วใช้ keyboard fallback ถือว่าถูกต้อง

---

## ขั้นที่ 2 — ส่องหน้าจอจริง

เปิด Express ค้างไว้ที่ฟอร์มที่จะจูน (เช่น ซื้อ → ข้อ 4 ซื้อเงินเชื่อ) แล้ว:

```bash
python inspect_express_ui.py --list-only          # มีหน้าต่างอะไรเปิดอยู่บ้าง
python inspect_express_ui.py --all-windows        # หาไม่เจอ? กวาดทั้ง desktop
python inspect_express_ui.py --index 0 --json tree_rr.json --screenshot rr.png
```

**ถ้า tree ออกมาว่างเปล่า — นั่นคือพฤติกรรมปกติ ไม่ใช่ความผิดพลาด**
FoxPro วาด UI ลง canvas เอง ไม่ได้ใช้ control มาตรฐานของ Windows
ถ้าเป็นแบบนั้น ให้ข้ามไปขั้นที่ 5 แล้วตั้ง `strategy="keyboard"` ไปเลย

---

## ขั้นที่ 3 — แปลง dump เป็น selector

```bash
python calibrate.py --from-tree tree_rr.json --doc RR
python calibrate.py --from-tree tree_rr.json --doc RR --write
```

`--doc` **จำเป็น** สำหรับ group อย่าง `header_fields` / `item_grid` เพราะชื่อ group ซ้ำกัน
แต่หมายถึงคนละฟอร์ม — ช่อง "วันที่" ของซื้อเงินเชื่อ ไม่ใช่ control ตัวเดียวกับ
ช่อง "วันที่" ของใบลดหนี้ ถ้าไม่ระบุ ค่าที่จูนให้ RR จะไปทับ GR ด้วย

ผลลัพธ์เขียนลง `express_elements.suggested.json` โครงหน้าตาแบบนี้:

```json
{
  "login_window": { "txt_username": {"auto_id": "Text1", "control_type": "Edit"} },
  "RR": { "header_fields": { "txt_supplier": {"auto_id": "Text3", "control_type": "Edit"} } },
  "GR": { "header_fields": { "txt_supplier": {"auto_id": "Text7", "control_type": "Edit"} } }
}
```

เครื่องมือจะ **ไม่เสนอ** ค่าที่ไม่มีหลักฐานจากชื่อ และจะเตือนเมื่อสอง key ชี้ไป element
เดียวกัน (`[!!]`) — กรณีนั้นต้องเลือกด้วยตาเอง อย่างน้อยหนึ่งตัวผิดแน่นอน

**ทุกบรรทัดยังเป็นแค่ข้อเสนอ** ยังไม่ผ่านการยืนยัน — merge เข้า `express_elements.json`
ด้วยมือ (อย่าเขียนทับทั้งไฟล์ ในนั้นมีของเอกสารชนิดอื่นอยู่)

---

## ขั้นที่ 4 — ตรวจไฟล์ก่อนเอาไปรัน

```bash
python calibrate.py --check
```

จับความผิดพลาดที่ **เงียบที่สุด** คือ key ที่พิมพ์ผิด — โค้ดจะไม่มีวันอ่านค่านั้น
แล้วจะดูเหมือน "ใส่ค่าไปแล้วแต่ยังใช้ keyboard fallback อยู่" โดยไม่มี error อะไรเลย

ตรวจให้: group/key ที่โค้ดไม่เคยอ่าน · spec ที่ค้นหาไม่ได้จริง · `found_index` เดี่ยว ๆ ·
field ที่สะกดผิด (`automation_id` แทน `auto_id`) · group per-doc ที่วางผิดระดับ

ต้องได้ exit code 0 ก่อนไปต่อ

---

## ขั้นที่ 5 — dry-run (ยังไม่สร้างเอกสาร)

```bash
py -3.12 express_rr_worker.py --dry-run --user ADMIN --password 1234 --company 01
```

`--dry-run` ทำทุกอย่างยกเว้น **กดบันทึก** ปลอดภัยที่จะรันซ้ำกี่รอบก็ได้

ทดสอบว่า selector ครบจริงไหม — โหมดนี้ไม่ fallback ไป keyboard หาไม่เจอจะ error ทันที:

```bash
py -3.12 express_rr_worker.py --dry-run --strategy control ...
```

ถ้าล้มที่ตัวไหน แปลว่า selector ตัวนั้นยังไม่ใช้ได้จริง — **ลบทิ้งดีกว่าเก็บไว้**
selector ที่หาไม่เจอไม่ได้ทำให้ระบบพัง แต่เสียเวลารอ `probe_timeout` ทุกครั้งที่ผ่านช่องนั้น

ถ้า UIA มองไม่เห็นอะไรเลย ให้ยอมรับแล้วใช้:

```bash
py -3.12 express_rr_worker.py --dry-run --strategy keyboard ...
```

---

## ขั้นที่ 6 — เก็บข้อความ popup จริง

```bash
python inspect_express_ui.py --watch-dialogs 120 > watch_rr.log
```

รันแล้ว **สลับไปกดบันทึกเอกสารด้วยมือหนึ่งใบ** popup ทุกตัวที่เด้งจะถูกบันทึก
จากนั้น:

```bash
python calibrate.py --from-dialogs watch_rr.log
```

ได้บรรทัด `DIALOG_RULES` พร้อมวาง โดยระบบเดา action ให้จากคำในข้อความ
(ป้ายปุ่มอย่าง "ตกลง" ถูกคัดออกอัตโนมัติ เพราะถ้าเอามาเป็นกฎจะไป match แทบทุก dialog)

> **ตรวจทุกบรรทัดก่อนใช้ โดยเฉพาะตัวที่เดาว่า `accept`**
> popup ที่ควรตอบ `decline` (เช่น "เอกสารซ้ำ") แต่ไปตอบ `accept`
> = บันทึกเอกสารบัญชีซ้ำเข้าไปจริง

ถ้า `--watch-dialogs` รายงาน `texts inside: (none)` แปลว่า FoxPro วาดข้อความเอง
UIA อ่านไม่ได้ ทางออกคือใช้ `--screenshot` อ่านด้วยตา แล้วแยกแยะ popup ด้วย
`title` / `class_name` แทนข้อความ

---

## ขั้นที่ 7 — รันจริงใบแรก

ทำเฉพาะเมื่อขั้นที่ 5 ผ่านหมดแล้ว และยืนยันว่าต่อกับบริษัททดลอง

```bash
py -3.12 express_rr_worker.py --user ADMIN --password 1234 --company 01 --data rr_payload.json
```

exit codes: `0` สำเร็จ · `1` ล้มเหลว · `2` เอกสารซ้ำ (ให้คนตรวจ ห้าม retry) · `3` payload ไม่ผ่าน

เสร็จแล้ว **ยืนยันกับไฟล์ข้อมูลจริง** อย่าเชื่อตัวเลขบนหน้าจอ:

```python
from express_base import ExpressWorkerBase
ExpressWorkerBase.verify_in_dbf(dbf_path, doc_no)
```

---

## ทำซ้ำต่อเอกสารชนิดถัดไป

ทำขั้น 2–7 ใหม่ทั้งชุดต่อหนึ่งชนิดเอกสาร โดยเปลี่ยน `--doc` และหน้าจอที่เปิดค้างไว้
ลำดับที่แนะนำเรียงตามความเสี่ยงจากน้อยไปมาก:

```
RR (ทำแล้ว) → IV → OE → GR (ทำแล้ว) → SR → PS → RE
```

PS และ RE ไว้ท้ายสุดเพราะมีลำดับ "กรอกเงินสด → กดบันทึก → ปิด popup ยอดไม่ตรง →
กรอกเช็ค → กดบันทึกอีกครั้ง" ซึ่งกดบันทึกสองรอบต่อเอกสารหนึ่งใบ — พลาดตรงนี้
คือจุดที่สร้างเอกสารซ้ำได้ง่ายที่สุด

---

## กฎที่ห้ามละเมิด

1. **ห้ามเขียนลง `.DBF` ตรง ๆ** — ข้าม cross-module validation ของ Express (AP/สต็อก/VAT/GL)
2. **ห้าม auto-retry เอกสารการเงิน** ที่ล้มหลังกดบันทึก → `NEEDS_REVIEW` ให้คนตรวจเสมอ
3. **ค่าเดาแย่กว่าไม่ใส่ค่า** — ลบ key ที่ยังไม่ยืนยันออกไปเลย
4. **ยืนยันผลจาก `.DBF` ไม่ใช่จากหน้าจอ**
