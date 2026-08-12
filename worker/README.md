# Express ERP RPA workers — RR (ซื้อเงินเชื่อ) และ GR (ใบลดหนี้ซื้อ)

## 0. โครงสร้างไฟล์

| ไฟล์ | หน้าที่ |
|---|---|
| `express_base.py` | โครงร่วมของ worker ทุกชนิดเอกสาร — login, หา control, พิมพ์ไทย, popup, ทะเบียนกันเอกสารซ้ำ, abort, verify DBF **ไม่ผูกกับเอกสารชนิดใด** |
| `express_rr_worker.py` | ซื้อเงินเชื่อ (`RR`) — เมนู ซื้อ → ข้อ 4 |
| `express_gr_worker.py` | ใบลดหนี้ / ส่งคืนสินค้า (`GR`) — เมนู การเงิน → ข้อ 2 จ่ายเงิน → ข้อ 3 |
| `calibrate.py` | ตรวจ/สร้าง/แปลง selector, ลำดับ TAB และ popup rule — **ไม่ต้องมี pywinauto รันที่ไหนก็ได้** |
| `express_elements.json` | override selector โดยไม่ต้องแก้โค้ด |
| `express_forms.json` | **ลำดับ TAB ของส่วนหัว + คีย์เข้าเมนู** ของแต่ละชนิดเอกสาร |
| `test_forms.py` | ตรวจว่าลำดับใน `express_forms.json` ทำงานถูก (รันได้โดยไม่ต้องมี Express) |
| `CALIBRATION.md` | checklist จูนกับ Express ตัวจริงด้วย **Accessibility Insights** |
| `inspect_express_ui.py` | (ทางเลือก) dump control tree ทั้งหน้าจอ — ต้องมี pywinauto บนเครื่องที่มี Express |

**เครื่องมือหลักในการเก็บค่าหน้างานคือ [Accessibility Insights for Windows](https://accessibilityinsights.io/downloads/)**
(ฟรี จาก Microsoft) — ไม่ต้องลง Python บนเครื่องบัญชี ใช้ Live Inspect เก็บ property,
Tab Stops จดลำดับ TAB, Event Recorder จับ popup แล้วเอามาแปลงด้วย `calibrate.py`

`express_forms.json` แยกออกมาเพราะ **ลำดับ TAB คือค่าที่ผิดแล้วเงียบที่สุด**
(ข้อมูลลงผิดช่องโดยไม่มี error) คนที่ไปหน้างานจึงต้องแก้ได้เองโดยไม่ต้องแตะ Python:

```bash
python calibrate.py --check-forms   # ตรวจลำดับ TAB + คีย์เมนู
python test_forms.py                # ตรวจว่ารันแล้วได้ลำดับตามที่เขียนไว้จริง
```

`express_elements.json` แยกสองระดับ: group ที่อยู่ระดับบนสุดใช้ร่วมทุกชนิดเอกสาร
(เช่น `login_window`) ส่วน group ที่เป็นคนละฟอร์มกัน (`header_fields`, `item_grid`)
ต้องอยู่ใต้หัวข้อชนิดเอกสาร — ช่อง "วันที่" ของ RR ไม่ใช่ control ตัวเดียวกับของ GR

```json
{
  "login_window": { "txt_username": {"auto_id": "Text1", "control_type": "Edit"} },
  "RR": { "header_fields": { "txt_date": {"auto_id": "Text1", "control_type": "Edit"} } },
  "GR": { "header_fields": { "txt_date": {"auto_id": "Text8", "control_type": "Edit"} } }
}
```

ตรวจไฟล์นี้ก่อนเอาไปรันเสมอ: `python calibrate.py --check`

worker แต่ละตัวสืบทอด `ExpressWorkerBase` แล้วกำหนดแค่ `DOC_PREFIX`, `DOC_NAME`,
`MENU_KEYS`, `WINDOW_KEY`, `ELEMENTS` และ implement `_header()` / `_items()` /
`validate()` ของตัวเอง — เอกสารชนิดถัดไป (PS, OE, IV, SR, RE) เพิ่มด้วยรูปแบบเดียวกัน

> รันจากโฟลเดอร์ `worker` เสมอ เพราะ worker ทั้งสองตัว `import express_base` แบบ flat

## 1. ไฟล์นี้คืออะไร

สคริปต์ Python ที่ขับหน้าจอ Express ERP ด้วย `pywinauto` เพื่อสร้างเอกสารหนึ่งใบต่อการรันหนึ่งครั้ง

flow ที่สคริปต์ทำ (ตรงกับ log `STEP 1` … `STEP 6` ในโค้ด):

| STEP | method | สิ่งที่ทำ |
|---|---|---|
| 1 | `start_application()` | หา Express ที่เปิดอยู่แล้ว → `connect` ถ้าไม่เจอจึง `start` จาก `exe_path` |
| 2 | `login()` | กรอก username / password / บริษัท แล้วกดตกลง (ถ้าไม่เจอหน้า login จะข้าม) |
| 3 | `navigate()` | เข้าเมนูตาม `MENU_KEYS` ของ worker ตัวนั้น |
| 4 | `_header()` | กด **เพิ่ม** แล้วกรอกส่วนหัว (รายละเอียดต่างกันตามชนิดเอกสาร) |
| 5 | `_items()` | กรอกรายการสินค้า แล้วกด **ทำงาน** |
| 6 | `_save_and_capture()` | กด **บันทึก**, เคลียร์ popup, แล้วอ่านเลขเอกสารที่ระบบ generate |

ลำดับนี้ถูกคุมโดย template method `create_document()` ใน `express_base.py`
ซึ่งจัดการ validate → ทะเบียนกันซ้ำ → error recovery → บันทึกทะเบียน ให้เหมือนกันทุกชนิดเอกสาร

สิ่งที่ต้องเข้าใจก่อนอย่างอื่นทั้งหมด: **Express ERP เขียนด้วย Visual FoxPro**
FoxPro วาด UI ของตัวเองลงบน canvas ไม่ได้ใช้ control มาตรฐานของ Windows ผลคือ `backend="uia"`
มักจะ **มองไม่เห็น child control เลยแม้แต่ตัวเดียว** เห็นแค่ window ตัวนอกสุด

ถ้าเปิด Accessibility Insights แล้วข้างในว่างเปล่า — **นั่นคือพฤติกรรมปกติ ไม่ใช่ความผิดพลาดของคุณ**
สคริปต์จึงออกแบบให้ selector เป็นของเสริม ไม่ใช่ของบังคับ ทุกขั้นตอนมี keyboard fallback
(TAB / ENTER / Alt hotkey) รองรับไว้ และสลับโหมดได้ที่ `SETTINGS["strategy"]`

| `strategy` | พฤติกรรม | ใช้เมื่อไหร่ |
|---|---|---|
| `auto` (default) | ลอง selector ก่อน หาไม่เจอค่อย fallback ไป keyboard | ค่าเริ่มต้น ปลอดภัยสุด |
| `control` | บังคับใช้ selector อย่างเดียว หาไม่เจอ = `ElementNotFound` | ใช้ทดสอบว่า selector ครบจริงไหม |
| `keyboard` | ข้าม selector ทั้งหมด ใช้ TAB / ENTER / Alt ล้วน | เมื่อ UIA ไม่เห็นอะไรเลย (กรณีปกติของ FoxPro) |

### สองเรื่องที่ต้องรู้ตั้งแต่ยังไม่รัน

**(ก) ภาษาไทยส่งด้วย `type_keys` ไม่ได้**
`pywinauto.type_keys()` ส่งอักขระไทยไม่ได้เลย สคริปต์จึงพยายามตามลำดับนี้ใน `_type_text()`:

```
set_edit_text / set_text  ->  clipboard paste (pyperclip + Ctrl+A, Ctrl+V)  ->  type_keys
```

ถ้าไม่ได้ติดตั้ง `pyperclip` และค่าที่จะกรอกมีอักขระไทย สคริปต์จะ **raise `ExpressRRError` ทันที**
ไม่พยายามกรอกเป็นตัวขยะ ค่า `supplier_code` และ `remarks` เป็นภาษาไทยแทบทุกครั้ง — จึงถือว่า
`pyperclip` เป็น dependency บังคับ ไม่ใช่ตัวเลือก

**(ข) idempotency คือความเสี่ยงที่ใหญ่ที่สุดของงานนี้**
ถ้าสคริปต์ล้ม **หลัง** กด บันทึก แต่ **ก่อน** อ่านเลขที่เอกสารได้ การ retry แบบมองไม่เห็นสถานะ
จะสร้าง **เอกสารบัญชีซ้ำ** — เจ้าหนี้ซ้ำ, สต็อกเพิ่มซ้ำ, ภาษีซื้อซ้ำ แก้ย้อนหลังยากและกระทบงบ

กฎที่ต้องยึด:

* เอกสารการเงิน **ห้าม auto-retry** เด็ดขาด ให้ส่งงานไปสถานะ `NEEDS_REVIEW` ให้คนตรวจ
* ก่อนจะรันซ้ำ ต้องยืนยันก่อนว่าเอกสารเข้าไปแล้วหรือยัง ด้วย
  `ExpressRRWorker.verify_in_dbf(dbf_path, doc_no)` ซึ่งเปิดไฟล์ `.DBF` แบบ **read-only** เท่านั้น
* การอ่าน `.DBF` เป็นวิธียืนยันที่เชื่อถือได้กว่าการอ่านตัวเลขจากหน้าจอ
* **ห้ามเขียนลง `.DBF` ตรง ๆ** เพราะจะข้าม cross-module validation ของ Express (AP / สต็อก / VAT / GL)
  ที่ปกติทำงานพร้อมกันตอนกดบันทึก

---

## 2. ข้อกำหนดสภาพแวดล้อม

| หัวข้อ | ค่าที่ต้องใช้ |
|---|---|
| OS | Windows (เครื่องเดียวกับที่ติดตั้ง Express ERP) |
| Python | **3.12 เท่านั้น** |
| session | ต้องเป็น interactive desktop session ที่ **ไม่ล็อกหน้าจอ** |
| สิทธิ์ | user เดียวกับที่ใช้เปิด Express เป็นปกติ |

**ทำไมต้อง Python 3.12** — `pywinauto` / `comtypes` ยังไม่มีการพิสูจน์บน 3.13 / 3.14
ส่วนที่เปราะที่สุดคือ COM + UIA glue และ 3.12 คือเวอร์ชันล่าสุดที่มีการใช้งานจริงกว้างพอ
`requirements.txt` pin `pywinauto==0.6.8` / `comtypes==1.4.8` / `pywin32==306` ไว้ตรงกับสมมติฐานนี้

**ทำไมต้องรันบนเครื่องที่มี Express** — สคริปต์ขับหน้าต่าง Visual FoxPro ที่วาดอยู่บน desktop นั้นจริง ๆ
ไม่มีการเรียก API หรือ remote protocol ใด ๆ session อื่นมองไม่เห็นและขับหน้าต่างของ session นี้ไม่ได้

**ห้ามล็อกหน้าจอ** — UI automation ต้องการ desktop ที่ render จริง เมื่อ Windows ล็อกหน้าจอ
(`Win+L`, screensaver ที่บังคับ sign-in, group policy) desktop จะหยุด render
ผลที่เห็นคือ `set_focus` ล้มเหลว, `capture_as_image()` ได้ภาพดำ, keystroke หายไปเฉย ๆ

**คำเตือนเรื่อง RDP** — ถ้าคุณต่อผ่าน Remote Desktop แล้ว **minimize หน้าต่าง RDP หรือปิดการเชื่อมต่อ**
Windows จะปล่อย session ให้กลายเป็นสถานะไม่มี console จริง แล้วงาน automation ที่รันค้างอยู่จะพังกลางคัน
ถ้าจำเป็นต้องใช้ RDP: อย่า minimize, ตั้ง console session ให้ค้างไว้, และปรับ `SETTINGS["delays"]` ขึ้น
เพราะการวาดจอผ่าน RDP ช้ากว่า local อย่างชัดเจน

---

## 3. การติดตั้ง

```powershell
cd I:\WebServer\hotel-express\worker

py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

ตรวจว่าได้ Python ถูกเวอร์ชันจริง:

```powershell
python --version          # ต้องขึ้น Python 3.12.x
python -c "import pywinauto, pyperclip, dbfread; print('ok')"
```

ถ้า `Activate.ps1` ถูก execution policy บล็อก:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
```

package ที่อยู่ใน `requirements.txt` และเหตุผล:

| package | ทำอะไร |
|---|---|
| `pywinauto` | หา window, เดิน control tree, ส่ง keyboard / mouse |
| `comtypes` | COM bridge ที่ backend `uia` ใช้ (บังคับ ไม่ใช่ optional) |
| `pywin32` | backend `win32`: HWND, enumerate window, focus, process lookup |
| `pyperclip` | clipboard paste — ทางเดียวที่กรอกภาษาไทยลง FoxPro ได้จริง |
| `Pillow` | `capture_as_image()` ของ pywinauto คืน PIL Image |
| `dbfread` | อ่าน `.DBF` แบบ read-only ใน `verify_in_dbf()` |

---

## 4. วิธีรัน

**เริ่มจาก `--guide` และ `--dry-run` เสมอ** อย่ารันโหมดจริงเป็นคำสั่งแรกของวัน

### 4.1 CLI flags ทั้งหมด

ทุก flag ในตารางนี้มีอยู่จริงใน `build_arg_parser()` — ไม่มีมากกว่านี้

| flag | default | ความหมาย |
|---|---|---|
| `--guide` | ปิด | พิมพ์คู่มือหา selector ด้วย Accessibility Insights แล้วจบโปรแกรม (exit 0) ไม่แตะ Express |
| `--user USER` | `$env:EXPRESS_USER` ถ้าไม่มีเป็น `""` | username สำหรับ login |
| `--password PASS` | `$env:EXPRESS_PASSWORD` ถ้าไม่มีเป็น `""` | password |
| `--company CODE` | `$env:EXPRESS_COMPANY` ถ้าไม่มีเป็น `""` | รหัสบริษัท/สาขา ถ้าเว้นว่างจะข้ามขั้นตอนเลือกบริษัท |
| `--exe PATH` | ไม่ระบุ → ใช้ `SETTINGS["exe_path"]` | path ของ `Express.exe` ใช้เฉพาะกรณีที่ยังไม่มี Express เปิดอยู่ |
| `--data FILE` | ไม่ระบุ → ใช้ `DUMMY_DATA` ในสคริปต์ | ไฟล์ JSON ของข้อมูลเอกสาร (แทนที่ `DUMMY_DATA` ทั้งก้อน) |
| `--strategy {auto,control,keyboard}` | ไม่ระบุ → ใช้ `SETTINGS["strategy"]` (`auto`) | กลยุทธ์การหา element |
| `--dry-run` | ปิด | ทำครบทุกขั้นตอน **ยกเว้นกดบันทึก** แล้วคืนค่า `"DRY-RUN"` แทนเลข RR |
| `--verbose` | ปิด | log ระดับ DEBUG |
| `-h`, `--help` | — | แสดง help |

ไม่มี flag สำหรับปิด dry-run — ถ้าไม่ใส่ `--dry-run` สคริปต์จะทำงานโหมดจริงตาม `SETTINGS["dry_run"]`
ซึ่ง default เป็น `False`

exit code ของ `main()`:

| code | ความหมาย | ควรทำอะไรต่อ |
|---|---|---|
| `0` | สำเร็จ | อ่านเลขเอกสารจากบรรทัด `เสร็จสมบูรณ์ — เลขที่เอกสาร:` |
| `1` | `ExpressError` หรือ error ที่ไม่คาดคิด | ดู log + screenshot ใน `logs/` **ห้าม retry จนกว่าจะยืนยันว่าเอกสารยังไม่ถูกสร้าง** |
| `2` | `DuplicateDocumentWarning` | ส่งไป `NEEDS_REVIEW` ให้คนตรวจ **ห้าม retry อัตโนมัติ** |
| `3` | `ValidationError` | payload ไม่ผ่านการตรวจ **ยังไม่ได้เปิด Express เลย** ปลอดภัยที่จะแก้แล้วรันใหม่ |

การตรวจ payload เกิดขึ้น **ก่อน** `start_application()` โดยตั้งใจ — payload พังไม่ควรทำให้
Express ถูกเปิดแล้ว navigate ไปค้างที่ฟอร์มเปล่า (`create_document()` ตรวจซ้ำอีกรอบ
สำหรับคนที่เรียก class ตรง ๆ ไม่ผ่าน CLI)

### 4.2 ตัวอย่างคำสั่ง

```powershell
# (1) อ่านคู่มือหา selector ก่อน ไม่แตะ Express ไม่ต้องเปิดโปรแกรมด้วยซ้ำ
cd I:\WebServer\hotel-express\worker
.\.venv\Scripts\Activate.ps1
python express_rr_worker.py --guide
```

```powershell
# (2) ส่องหน้าจอจริงว่า UIA เห็น control อะไรบ้าง (เปิด Express ค้างไว้ที่หน้าซื้อเงินเชื่อก่อน)
python inspect_express_ui.py --list-only
python inspect_express_ui.py --index 0 --json tree.json --screenshot form.png
```

```powershell
# (3) dry-run ครั้งแรก — ทำทุกขั้นตอนแต่ไม่กดบันทึก ใช้ DUMMY_DATA ในสคริปต์
$env:EXPRESS_USER     = "ADMIN"
$env:EXPRESS_PASSWORD = "1234"
$env:EXPRESS_COMPANY  = "01"
python express_rr_worker.py --dry-run --verbose
```

```powershell
# (4) dry-run ด้วยข้อมูลจริงจากไฟล์ + บังคับโหมด keyboard (กรณี UIA ไม่เห็น control)
python express_rr_worker.py --dry-run --strategy keyboard --data .\payload.json --verbose
```

```powershell
# (5) โหมดจริง — ทำเฉพาะเมื่อ dry-run ผ่าน และยืนยันแล้วว่าต่อกับบริษัททดลอง
python express_rr_worker.py --data .\payload.json --exe "C:\Program Files\ExpressI\Express.exe"
```

```powershell
# (6) ตรวจว่า selector ครบจริงไหม — โหมดนี้ไม่ fallback ไป keyboard หาไม่เจอจะ error ทันที
python express_rr_worker.py --dry-run --strategy control --verbose
```

### 4.3 SETTINGS ที่ปรับได้ (ต้องแก้ในโค้ด)

`express_elements.json` override ได้เฉพาะ **selector** เท่านั้น ค่าใน `SETTINGS` ต้องแก้ในไฟล์
`express_rr_worker.py` โดยตรง ยกเว้นสามตัวที่มี CLI flag (`--exe`, `--strategy`, `--dry-run`)

| key | default | ใช้ทำอะไร |
|---|---|---|
| `exe_path` | `C:\Program Files\ExpressI\Express.exe` | path ตอน launch Express |
| `work_dir` | `None` | cwd ตอน launch (`None` = โฟลเดอร์ของ exe) |
| `launch_timeout` | `60` | วินาที รอ Express เปิด |
| `window_timeout` | `30` | วินาที รอ window / control ปกติ |
| `dialog_timeout` | `5` | วินาที รอหน้าต่าง login และ popup |
| `delays.keystroke` | `0.15` | หน่วงหลังส่งคีย์แต่ละครั้ง |
| `delays.field` | `0.35` | หน่วงหลังจบ 1 field |
| `delays.click` | `0.60` | หน่วงหลังคลิกปุ่ม |
| `delays.window` | `1.50` | หน่วงหลังเปิด/ปิดหน้าต่าง |
| `delays.menu` | `1.00` | หน่วงหลังเลือกเมนู |
| `delays.save` | `3.00` | หน่วงหลังกดบันทึก (Express คำนวณต้นทุน FIFO) |
| `key_pause` | `0.05` | pause ภายใน `type_keys` |
| `strategy` | `auto` | `auto` / `control` / `keyboard` |
| `text_input_method` | `auto` | `auto` / `set_text` / `clipboard` / `type_keys` |
| `clear_field_keys` | `{HOME}+{END}` | คีย์ที่ใช้เลือกข้อความเดิมก่อนพิมพ์ทับ ตั้งใจไม่ใช้ `^a` เพราะใน FoxPro อาจไปโดน menu accelerator |
| `ledger_file` | `logs/completed_keys.json` | ทะเบียน `idempotency_key` ที่สำเร็จแล้ว — ด่านกันเอกสารซ้ำ key ถูก namespace เป็น `<DOC_PREFIX>:<key>` |
| `menu_keys` | ไม่ตั้ง | override ลำดับคีย์เข้าเมนูของ worker ตัวนั้น เช่น `("%k","2","3")` — Alt ของเมนูภาษาไทยเดายาก ตัวนี้จึงแก้ได้โดยไม่ต้องแตะโค้ด |
| `use_buddhist_era` | `True` | บวก 543 ให้ปีก่อนกรอกช่องวันที่ |
| `date_format` | `%d/%m/%Y` | รูปแบบวันที่ที่ส่งเข้า Express (ใส่ `%d/%m/%y` ถ้าฟอร์มรับปี 2 หลัก) |
| `screenshot_dir` | `logs` | โฟลเดอร์เก็บ screenshot |
| `log_file` | `logs/express_rr.log` | ไฟล์ log |
| `dry_run` | `False` | `True` = ทำทุกอย่างยกเว้นกดบันทึก |
| `esc_count` | `5` | จำนวนครั้งที่กด ESC ตอน `abort_transaction()` |
| `max_dialog_rounds` | `12` | เพดานรอบการเคลียร์ popup กัน infinite loop |

`screenshot_dir` และ `log_file` เป็น **relative path** จึงถูกสร้างเทียบกับ working directory ที่รันคำสั่ง
ไม่ใช่โฟลเดอร์ของสคริปต์ — ให้ `cd` เข้าโฟลเดอร์ `worker` ก่อนรันทุกครั้ง

ไฟล์ที่จะโผล่ใน `logs/`:

| ไฟล์ | เกิดตอนไหน |
|---|---|
| `express_rr.log` | ทุกครั้งที่รัน |
| `navigate_rr.png` | หา window "ซื้อเงินเชื่อ" ไม่เจอ (ปกติของ FoxPro) |
| `items_selected.png` | ตรวจติ๊กถูกสีแดงอัตโนมัติไม่ได้ |
| `dry_run_before_save.png` | โหมด `--dry-run` ก่อนถึงจุดกดบันทึก |
| `saved_but_no_number.png` | **กดบันทึกไปแล้วแต่อ่านเลข RR ไม่ได้ — ต้องให้คนตรวจ** |
| `error_screenshot.png` | มี exception ระหว่าง `create_purchase_invoice_rr()` |

---

## 5. โครงสร้าง `data` dict ของ RR

นี่คือ dict ที่ส่งเข้า `create_purchase_invoice_rr(data)` และเป็นหน้าตาของไฟล์ที่ส่งด้วย `--data`
(ของ GR อยู่หัวข้อ 5B)

| key | ชนิด | บังคับ | ตัวอย่าง | หมายเหตุ |
|---|---|---|---|---|
| `date` | `str` / `date` / `datetime` | **ใช่** | `"2026-08-12"` | วันที่รับของ ถ้าไม่มี key นี้จะ `KeyError` |
| `supplier_code` | `str` | **ใช่** | `"ดิจิตอล จำกัด"` | รหัสหรือชื่อผู้จำหน่าย ภาษาไทยได้ (ต้องมี `pyperclip`) กรอกแล้วปิดท้ายด้วย ENTER |
| `po_number` | `str` / `None` | ไม่ | `"PO Number 1"` | ถ้าไม่ใส่ จะกด TAB ข้ามช่องอ้างใบสั่งซื้อไปเลย |
| `bill_no` | `str` | ไม่ | `"06/1225"` | เลขที่บิล/ใบกำกับของผู้ขาย |
| `bill_date` | `str` / `date` / `datetime` | ไม่ | `"2026-08-12"` | แปลงรูปแบบเหมือน `date` |
| `remarks` | `str` | ไม่ | `"รับของตามใบสั่งซื้อ PO Number 1"` | **ถูกตัดที่ 30 ตัวอักษร** ถ้าเกินจะ log warning ให้เห็น |
| `receipt_mode` | `"full"` หรือ `"partial"` | ไม่ (default `"full"`) | `"full"` | `full` = กด "เลือกทุกรายการ" |
| `items` | `list[dict]` | เฉพาะเมื่อ `partial` | `[{"code": "ITEM-001", "qty": 5}]` | ถ้า `partial` แต่ `items` ว่างจะ raise `ExpressRRError` |
| `idempotency_key` | `str` | **ควรส่งเสมอ** | `"RR-2026-08-12-PO1"` | ด่านกันเอกสารซ้ำ ถ้า key นี้เคยสร้างเอกสารสำเร็จแล้วจะ raise `DuplicateDocumentWarning` ทันทีตั้งแต่ก่อนแตะ Express ทะเบียนเก็บที่ `SETTINGS["ledger_file"]` (default `logs/completed_keys.json`) ถ้าไม่ส่ง key จะได้แค่ log warning และ **ไม่มีด่านกันซ้ำในรอบนั้น** |

ตัวอย่าง `payload.json` (บันทึกเป็น UTF-8):

```json
{
  "date": "2026-08-12",
  "supplier_code": "ดิจิตอล จำกัด",
  "po_number": "PO Number 1",
  "bill_no": "06/1225",
  "bill_date": "2026-08-12",
  "remarks": "รับของตาม PO Number 1",
  "receipt_mode": "full",
  "idempotency_key": "RR-2026-08-12-PO1"
}
```

ตัวอย่างโหมดรับบางส่วน:

```json
{
  "date": "12/08/2026",
  "supplier_code": "ดิจิตอล จำกัด",
  "po_number": "PO Number 1",
  "receipt_mode": "partial",
  "items": [
    { "code": "ITEM-001", "qty": 5 },
    { "code": "ITEM-002", "qty": 2 }
  ]
}
```

### กติกาของวันที่ (`to_express_date`)

รูปแบบที่รับได้ (ลองตามลำดับนี้):

| รูปแบบ | ตัวอย่าง |
|---|---|
| `%Y-%m-%d` | `"2026-08-12"` |
| `%d/%m/%Y` | `"12/08/2026"` |
| `%d-%m-%Y` | `"12-08-2026"` |
| `%d/%m/%y` | `"12/08/26"` |

นอกจาก string แล้วยังรับ `datetime.date` และ `datetime.datetime` ตรง ๆ ได้
ถ้าอ่านไม่ออกจะ raise `ValueError: อ่านวันที่ไม่ออก: ...`

การแปลงเป็น พ.ศ.:

* เมื่อ `SETTINGS["use_buddhist_era"] = True` (ค่า default) สคริปต์จะ **บวก 543 ให้อัตโนมัติ**
  → `"2026-08-12"` กลายเป็น `12/08/2569`
* ถ้าค่าที่ส่งมาเป็น **พ.ศ. อยู่แล้ว** (ปี > 2400 เช่น `"12/08/2569"`) สคริปต์จะแปลงกลับเป็น ค.ศ. ก่อน
  แล้วค่อยบวกใหม่ — **จึงไม่บวกซ้ำ** ผลลัพธ์ยังเป็น `12/08/2569`
* รูปแบบผลลัพธ์กำหนดด้วย `SETTINGS["date_format"]` (default `%d/%m/%Y`)
  ถ้าฟอร์ม Express รับปี 2 หลัก ให้เปลี่ยนเป็น `%d/%m/%y`

---

## 5B. เอกสาร GR — ใบลดหนี้ / ส่งคืนสินค้า

`express_gr_worker.py` สร้างใบลดหนี้ซื้อ (เลขที่ขึ้นต้น `GR`) ที่ไปหักกลบใบซื้อ (RR) ใบเดิม
ผลกระทบ: ลดยอด AP, ลดภาษีซื้อ (ขึ้นเป็น VAT ติดลบในรายงาน) และ **ตัดสต็อกถ้าเป็นการส่งคืนจริง**

เมนูอยู่คนละที่กับ RR — **การเงิน → ข้อ 2 จ่ายเงิน → ข้อ 3 ใบลดหนี้ ส่งคืนสินค้า**
(ไม่ได้อยู่ใต้เมนูซื้อ)

```powershell
python express_gr_worker.py --guide
python express_gr_worker.py --dry-run --user ADMIN --password 1234 --company 01
python express_gr_worker.py --data gr_payload.json --strategy keyboard --dry-run
```

### ช่อง "ส่งคืนสินค้า" (Y/N) — จุดที่พังแล้วเจ็บที่สุด

| ค่า | Express ทำอะไร | ต้องใส่ราคาช่องไหน |
|---|---|---|
| `Y` | ส่งของคืนจริง → **ตัดสต็อกออก** และคำนวณต้นทุน FIFO ใหม่ | `unit_price` (ราคาต่อหน่วย) |
| `N` | ลดราคาอย่างเดียว → **ไม่แตะสต็อก** | `discount_per_unit` (ส่วนลดต่อหน่วย) |

ใส่ผิดตัวเดียว สต็อกกับต้นทุนเพี้ยนทั้งงวดและตามแก้ยากมาก
worker จึง **บังคับให้ระบุ `return_goods` ทุกบรรทัด ไม่มีค่า default และไม่เดาให้**
ถ้าไม่ระบุหรือใส่ค่าที่ตีความไม่ได้ จะ `ValidationError` ตั้งแต่ก่อนเปิด Express

ค่าที่รับได้: `Y` / `y` / `ใช่` / `True` / `1` — และ `N` / `n` / `ไม่` / `False` / `0`
ค่าอื่นทั้งหมด (รวม `None`, `""`, `"maybe"`) ถือว่า **ไม่ได้ระบุ**

### โครงสร้าง `data` dict ของ GR

| key | ชนิด | บังคับ | ตัวอย่าง | หมายเหตุ |
|---|---|---|---|---|
| `date` | `str`/`date` | **ใช่** | `"2026-08-12"` | วันที่คืนของ/ลดหนี้ |
| `supplier_code` | `str` | **ใช่** | `"ดิจิตอล จำกัด"` | ผู้จำหน่าย |
| `ref_rr_no` | `str` | **ใช่** | `"RR6808-0001"` | ใบซื้อเดิมที่จะหักกลบ — ไม่มี = `ValidationError` เพราะจะหักยอด AP ไม่ถูกใบ |
| `original_amount` | `number` | ไม่ (ควรมี) | `10000` | มูลค่าตามใบกำกับเดิม ใช้เป็นเพดานตรวจยอด |
| `debit_note_no` | `str` | ไม่ | `"07"` | เลขที่ใบอนุมัติลดหนี้ของผู้ขาย |
| `debit_note_date` | `str`/`date` | ไม่ | `"2026-08-12"` | |
| `remarks` | `str` | ไม่ | `"คืนของชำรุด 2 ชิ้น"` | ตัดที่ 30 ตัวอักษร |
| `items` | `list` | **ใช่** | ดูข้างล่าง | ต้องมีอย่างน้อย 1 รายการ |
| `settlement_type` | `str` | ไม่ | — | ไม่ใส่ = ใช้ default ของ Express (เก็บไว้หักตอนจ่ายชำระหนี้) |
| `allow_exceed_original` | `bool` | ไม่ | `True` | ปลดล็อกกรณียอดลดเกินมูลค่าใบเดิม |
| `idempotency_key` | `str` | ควรส่งเสมอ | `"GR-2026-08-12-RR6808-0001"` | ทะเบียนแยก namespace จาก RR แล้ว (`GR:<key>`) key เดียวกันจึงใช้กับคนละชนิดเอกสารได้ |

แต่ละรายการใน `items`:

| key | บังคับ | หมายเหตุ |
|---|---|---|
| `code` | **ใช่** | รหัสสินค้า |
| `return_goods` | **ใช่** | `"Y"` หรือ `"N"` — ไม่มีค่า default |
| `qty` | **ใช่** | ต้อง > 0 |
| `unit_price` | ใช่เมื่อ `Y` | ราคาต่อหน่วยที่คืน |
| `discount_per_unit` | ใช่เมื่อ `N` | ส่วนลดต่อหน่วย |

```json
{
  "date": "2026-08-12",
  "supplier_code": "ดิจิตอล จำกัด",
  "ref_rr_no": "RR6808-0001",
  "original_amount": 10000,
  "debit_note_no": "07",
  "debit_note_date": "2026-08-12",
  "remarks": "คืนของชำรุด 2 ชิ้น",
  "items": [
    {"code": "ITEM-001", "return_goods": "Y", "qty": 2,  "unit_price": 500},
    {"code": "ITEM-002", "return_goods": "N", "qty": 10, "discount_per_unit": 15}
  ],
  "idempotency_key": "GR-2026-08-12-RR6808-0001"
}
```

### ด่านตรวจของ GR (เข้มกว่า RR)

| ด่าน | เกิดตอนไหน | ทำอะไร |
|---|---|---|
| ต้องมี `ref_rr_no` | ก่อนเปิด Express | ใบลดหนี้ที่ไม่อ้างใบซื้อจะหักยอดผิดใบ |
| ต้องระบุ `return_goods` ทุกบรรทัด | ก่อนเปิด Express | ตัดสต็อก/ไม่ตัด ต้องมาจากคนตัดสินใจ ไม่ใช่ default |
| ยอดลดรวม ≤ `original_amount` | ก่อนเปิด Express | ยอดเกินใบเดิมเกือบทุกครั้งคือกรอกผิด ปลดล็อกด้วย `allow_exceed_original` |
| กริดต้องแสดง `return = y/n` ตรงกับที่สั่ง | หลังกด **ทำงาน** ก่อน **บันทึก** | ถ้าไม่ตรง → `ExpressError` หยุดก่อนบันทึก เพราะบันทึกไปแล้วสต็อกเพี้ยน |

ด่านสุดท้ายอ่านค่าจากกริดกลับมาเทียบ **ถ้า UIA อ่านกริดไม่ได้ (กรณีปกติของ FoxPro)
จะเก็บ screenshot `gr_items_return_flags.png` แล้ว log warning — ไม่ถือว่าตรวจผ่าน**
ต้องเปิดรูปดูเองก่อนใช้งานจริง

### popup เฉพาะของ GR

นอกจากกฎร่วมใน `COMMON_DIALOG_RULES` แล้ว `ExpressGRWorker.EXTRA_DIALOG_RULES` เพิ่มอีก 2 กฎ:

```python
(r"จำนวนคืนมากกว่า|เกินจำนวนที่ซื้อ|เกินยอดคงเหลือ", "decline"),   # คืนเกินที่ซื้อไว้ -> ไม่ยืนยัน
(r"ปรับปรุงต้นทุน|คำนวณต้นทุนใหม่", "accept"),                      # ปรับต้นทุนหลังคืนของ
```

---

## 6. Checklist setup selector ครั้งแรก

ทำครั้งเดียวต่อหนึ่งเครื่อง/หนึ่งเวอร์ชันของ Express แล้วเก็บผลไว้ใน `express_elements.json`

**ขั้นที่ 1 — เตรียมหน้าจอ**
เปิด Express ค้างไว้ที่หน้าจอเดียวกับตอนที่บอทจะทำงานจริง คือเมนู ซื้อ → ซื้อเงินเชื่อ
แล้วกด **เพิ่ม** ให้ฟอร์มพร้อมกรอก อย่า dump ตอนที่ฟอร์มยังไม่เปิด

**ขั้นที่ 2 — dump control tree**

```powershell
cd I:\WebServer\hotel-express\worker
.\.venv\Scripts\Activate.ps1

python inspect_express_ui.py --help
python inspect_express_ui.py --list-only
```

ถ้า `--list-only` ไม่เจอหน้าต่างเลย (ชื่อหน้าต่างจริงของ Express มักไม่มีคำว่า "Express"):

```powershell
python inspect_express_ui.py --all-windows
python inspect_express_ui.py --title-re ".*ระบบซื้อ.*" --list-only
```

เมื่อเจอแล้ว dump ตัวที่ต้องการ พร้อมเก็บ JSON และภาพไว้เทียบย้อนหลัง:

```powershell
python inspect_express_ui.py --index 0 --json tree.json --screenshot form.png
python inspect_express_ui.py --handle 0x000A12F4 --depth 12 --max-elements 8000
```

flags ที่มีจริงในเครื่องมือนี้: `--title-re`, `--index`, `--pid`, `--handle`, `--all-windows`,
`--list-only`, `--backend {both,uia,win32}`, `--depth`, `--max-elements`, `--json`, `--screenshot`,
`--watch-dialogs SECONDS`, `-v/--verbose`
(exit code: `0` = สำเร็จ, `1` = ไม่พบหน้าต่าง, `2` = อาร์กิวเมนต์/สภาพแวดล้อมผิด)

**ขั้นที่ 3 — อ่านผล แล้วแยกทางสองแพร่ง**

อ่านหัวข้อ `SELECTOR STUB` และ `VERDICT` ที่เครื่องมือพิมพ์ออกมา

* **เห็น control ที่มี `auto_id` หรือ `name` ชัดเจน** → ก๊อปบรรทัดจาก `SELECTOR STUB`
  ไปวางใน `express_elements.json` ตาม group ที่ตรงกัน (`header_fields`, `item_grid`, `footer_actions`, …)
  ไฟล์นี้ deep-merge ทับ `EXPRESS_ELEMENTS` ตอน runtime จึงแก้ selector ได้โดยไม่ต้องแตะ Python
  บรรทัดที่เครื่องมือพิมพ์ออกมามี comment ต่อท้าย — **ต้องตัด comment และ comma ทิ้งก่อนวางลง JSON**
  เพราะ JSON ไม่รองรับ comment ตัวอย่าง:

  ```json
  {
    "main_window":   { "title_re": ".*ระบบซื้อ.*" },
    "header_fields": { "txt_supplier": { "auto_id": "txtSupplier", "control_type": "Edit" } }
  }
  ```

  แมปชื่อ property: `AutomationId` → `auto_id`, `Name` → `name`, `ControlType` → `control_type`
  (ตัด `UIA_` และ `ControlTypeId` ออก เช่น `UIA_EditControlTypeId` → `Edit`),
  `ClassName` → `class_name`, ถ้าซ้ำหลายตัวใช้ `found_index` (0, 1, 2 …)

  **ค่าที่ยังไม่ได้ยืนยัน ให้ลบทิ้งไปเลย ดีกว่าใส่ค่าเดา** เพราะไม่มี selector สคริปต์จะ fallback
  ไป keyboard ให้เอง แต่ selector ที่ผิดจะพาไปคลิกผิดช่อง

  หมายเหตุ: `express_elements.json` ที่ให้มาในโฟลเดอร์นี้ยัง **ไม่มี selector ใช้งานจริงเลย**
  มีแค่ key `_README` (คำอธิบาย) กับ `_EXAMPLE_...` (ตัวอย่างที่ซ้อนอยู่ชั้นในจึงยังไม่มีผล)
  ทั้งสอง key ไม่ถูกอ่านโดย logic ใด ๆ แต่ก็ไม่ควรปล่อยไว้เมื่อเริ่มใส่ค่าจริง

* **เห็นแค่ window ตัวนอก ข้างในว่างเปล่า** → นี่คือกรณีปกติของ FoxPro ให้ตั้ง
  `SETTINGS["strategy"] = "keyboard"` (หรือรันด้วย `--strategy keyboard`) แล้วข้ามไปขั้นที่ 4

**ขั้นที่ 4 — นับจำนวน TAB จากการกรอกฟอร์มด้วยมือ 1 รอบ**

นี่คือขั้นที่สำคัญที่สุดของโหมด keyboard และเป็นขั้นที่ **ต้องทำด้วยมือเท่านั้น**

1. เปิดฟอร์มซื้อเงินเชื่อ กด **เพิ่ม**
2. กรอกทั้งใบด้วยมือหนึ่งรอบ โดยใช้ **TAB อย่างเดียว** ในการเลื่อนช่อง ห้ามใช้เมาส์คลิกข้ามช่อง
3. จดลำดับว่า TAB ครั้งที่เท่าไหร่ cursor ไปอยู่ช่องอะไร รวมถึงช่องที่ Express เติมค่าเองแล้ว
   skip โฟกัสไป (มีจริงในบางฟอร์ม)
4. เอาลำดับที่จดได้ไปเทียบกับ `_header()` แล้วแก้จำนวน `self._keys("{TAB}")` ให้ตรง

ลำดับที่โค้ดสมมติไว้ตอนนี้ใน `_header()` (คอมเมนต์ 4.1–4.10):

| # | ช่อง | สิ่งที่โค้ดทำ |
|---|---|---|
| 4.1 | ปุ่ม เพิ่ม | คลิก หรือ `%a` |
| 4.2 | แผนก | `{TAB}` ข้าม |
| 4.3 | เลขที่ใบรับสินค้า | `{TAB}` ข้าม (ให้ระบบ run เลข RR เอง) |
| 4.4 | วันที่ | พิมพ์ + `{TAB}` |
| 4.5 | ผู้จำหน่าย | พิมพ์ + `{ENTER}` แล้วเคลียร์ popup |
| 4.6 | อ้างถึงใบสั่งซื้อ | `_select_po()` ถ้ามี `po_number` ไม่งั้น `{TAB}` |
| 4.7 | เลขที่บิล | พิมพ์ + `{TAB}` หรือ `{TAB}` ถ้าไม่มีค่า |
| 4.8 | รวท. ลงวันที่ | พิมพ์ + `{TAB}` หรือ `{TAB}` ถ้าไม่มีค่า |
| 4.9 | หมายเหตุ | พิมพ์ (ตัด 30 ตัว) + `{TAB}` หรือ `{TAB}` ถ้าไม่มีค่า |
| 4.10 | เครดิต / ครบกำหนด | `{TAB}` สองครั้ง ข้าม ให้ Express เติมจาก master ผู้จำหน่าย |

**ขั้นที่ 5 — ยืนยัน Alt hotkey ของปุ่มแต่ละตัว**

ค่า fallback keys ในโค้ดตอนนี้เป็นการเดาทั้งหมด ให้กด Alt ค้างในหน้าจอจริงเพื่อดูว่าตัวอักษรไหนขีดเส้นใต้
แล้วแก้ในโค้ดให้ตรง

| ปุ่มบนจอ | selector key | fallback keys ปัจจุบัน | สถานะ |
|---|---|---|---|
| เมนู ซื้อ → ข้อ 4 | `main_window.menu_purchase` / `menu_rr` | `%p` แล้วตามด้วย `4` | เดา |
| เพิ่ม | `header_fields.btn_add` | `%a` | เดา |
| แว่นขยายค้นหา PO | `header_fields.btn_search_po` | `{F4}` | เดา |
| ตกลง (หน้าต่างเลือก PO) | `po_popup.btn_ok` | `{ENTER}` | น่าจะถูก |
| เลือกทุกรายการ | `item_grid.btn_select_all` | `%l` | เดา |
| ทำงาน | `item_grid.btn_process` | `%w` | เดา |
| บันทึก | `footer_actions.btn_save` | `{F9}` | เดา |

**ขั้นที่ 6 — ทดสอบวนซ้ำ**
รัน `--dry-run --verbose` ดู log ทีละ STEP จนกว่าลำดับจะถูกทั้งใบ ถึงค่อยพิจารณารันโหมดจริงกับบริษัททดลอง

---

## 7. เก็บข้อความ popup จริงมาเติม `DIALOG_RULES`

**ค่าที่อยู่ในสคริปต์ตอนนี้เป็นการเดาทั้งหมด** ยังไม่เคยเทียบกับข้อความจริงของ Express
ต้องเก็บของจริงจากหน้างานก่อนใช้ production ไม่อย่างนั้นสคริปต์จะไปตอบ popup ที่ไม่รู้จัก
ด้วย `DEFAULT_DIALOG_ACTION = "accept"` ซึ่งแปลว่า "กดตกลงมั่ว ๆ"

### วิธีเก็บ

```powershell
# รันคำสั่งนี้ แล้วสลับไปกดบันทึกเอกสารใน Express ด้วยมือ 1 ใบ
python inspect_express_ui.py --title-re ".*ระบบซื้อ.*" --watch-dialogs 120
```

โหมดนี้จะ poll หา window ใหม่ของ process Express แล้วพิมพ์ title + ข้อความข้างในทั้งหมด
ทันทีที่โผล่ — จับ popup ที่โผล่แล้วหายเร็วจนอ่านด้วยตาไม่ทันได้

เอาข้อความที่ได้ไปเขียนเป็น regex ใน `DIALOG_RULES`

### รูปแบบและ action

`DIALOG_RULES` เป็น `list[tuple[str, str]]` คือ `(regex, action)` เรียงตามลำดับความสำคัญ
สคริปต์ match ด้วย `re.search(..., re.IGNORECASE)` กับข้อความที่ดึงจาก popup (title + Text/Static ทั้งหมด)
**ตัวแรกที่ match ชนะ** ถ้าไม่ match กฎไหนเลยใช้ `DEFAULT_DIALOG_ACTION`

| action | สคริปต์ทำอะไร |
|---|---|
| `accept` | หาปุ่มจาก `ACCEPT_BUTTON_NAMES` (`ตกลง`, `OK`, `Yes`, `ใช่`, `ยืนยัน`, `&OK`, `&Yes`) แล้วคลิก ถ้าไม่เจอปุ่มส่ง `{ENTER}` |
| `decline` | หาปุ่มจาก `DECLINE_BUTTON_NAMES` (`ยกเลิก`, `Cancel`, `No`, `ไม่`, `&No`, `&Cancel`) แล้วคลิก ถ้าไม่เจอปุ่มส่ง `{ESC}` |
| `abort` | กดปุ่มเหมือน `accept` เพื่อปิด popup **แล้ว raise `ExpressRRError` หยุดงานทั้งใบ** ใช้กับ popup ที่แปลว่าโฟลว์หลุดไปแล้ว (เช่น Express ถามยืนยันยกเลิกรายการทั้งที่เราไม่ได้สั่ง) เพราะถ้าเดินต่อจะกรอกข้อมูลลงฟอร์มที่ถูกล้างไปแล้ว |

กฎที่ใส่ไว้ตอนนี้ (ทั้งหมดเป็นค่าเดา รอแทนที่ด้วยของจริง):

```python
DIALOG_RULES = [
    (r"ต้องการยกเลิก|ยกเลิกรายการ", "abort"),
    (r"ปรับปรุงต้นทุน|FIFO|ต้นทุน",  "accept"),
    (r"บันทึกข้อมูล|ต้องการบันทึก",   "accept"),
    (r"เกินวงเงิน|เครดิต",           "accept"),
    (r"ซ้ำ|มีอยู่แล้ว",              "decline"),
]
```

ระวังตอนเพิ่มกฎเอง: `abort` จะ**หยุดทั้งใบ** ส่วน `decline` แค่กดปฏิเสธแล้วเดินต่อ
ถ้าใส่ `abort` กับ popup ที่จริง ๆ แล้วไม่ร้ายแรง งานจะล้มโดยไม่จำเป็น

### กลไกพิเศษเรื่องเอกสารซ้ำ

นอกเหนือจาก `DIALOG_RULES` แล้ว `handle_dialogs()` ยังตรวจข้อความ popup ทุกตัวด้วย regex
`ซ้ำ|มีอยู่แล้ว|duplicate` ถ้า match จะ **raise `DuplicateDocumentWarning` ทันที** หลังกดปุ่มแล้ว
ทำให้ `main()` คืน exit code `2` — นี่คือด่านกันเอกสารซ้ำที่ต้องเก็บไว้ ห้ามถอดออก

`max_dialog_rounds` (default `12`) เป็นเพดานจำนวนรอบต่อการเรียกหนึ่งครั้ง เกินแล้ว raise `ExpressRRError`
เพราะการวน popup แบบไม่จำกัดคือทางลัดสู่ infinite loop

---

## 8. Troubleshooting

| อาการที่เห็น | สาเหตุ | วิธีแก้ |
|---|---|---|
| `ExpressRRError: ยังไม่ได้ติดตั้ง pywinauto` ตอนสร้าง worker | import `pywinauto` ไม่สำเร็จ (ลืม activate venv หรือใช้ Python ผิดเวอร์ชัน) | `.\.venv\Scripts\Activate.ps1` แล้ว `python -m pip install -r requirements.txt` และตรวจ `python --version` ว่าเป็น 3.12.x |
| `ExpressRRError: ไม่พบไฟล์ C:\Program Files\ExpressI\Express.exe` | Express ยังไม่เปิด และ `SETTINGS["exe_path"]` ไม่ตรงกับเครื่องนี้ | เปิด Express ค้างไว้ก่อนรัน หรือส่ง `--exe "C:\path\ที่ถูก\Express.exe"` |
| ค้างที่ `STEP 1` แล้ว timeout / หา window ไม่เจอ | `main_window.title_re` (`.*Express.*`) ไม่ตรงกับ title จริง ซึ่งมักเป็นภาษาไทย | `python inspect_express_ui.py --all-windows` เพื่อดูชื่อจริง แล้วใส่ `{"main_window": {"title_re": "..."}}` ใน `express_elements.json` |
| log ขึ้น `ดึง focus ไม่ได้ — keystroke อาจไปผิดหน้าต่าง` แล้วตัวอักษรไปโผล่ในโปรแกรมอื่น | `set_focus()` ล้มเหลว มีคนแตะเมาส์/คีย์บอร์ดระหว่างรัน, มีป็อปอัปของโปรแกรมอื่นแย่ง foreground, หรือ Windows ปฏิเสธ `SetForegroundWindow` | อย่าแตะเครื่องระหว่างรัน, ปิดโปรแกรมอื่นที่เด้งแจ้งเตือน, เพิ่ม `SETTINGS["delays"]["window"]` และ `["click"]`, ให้ Express maximize อยู่ตลอด |
| `set_focus` ล้มเหลวซ้ำ ๆ / `capture_as_image()` ได้ภาพดำ | หน้าจอถูกล็อก, screensaver ทำงาน, หรือหน้าต่าง RDP ถูก minimize จน session ไม่มี desktop จริง | ปลดล็อกหน้าจอและปิด screensaver/นโยบายล็อกอัตโนมัติ, ถ้าใช้ RDP ห้าม minimize หน้าต่าง, ให้รันบน console session ที่ค้างอยู่ |
| `ExpressRRError: ข้อความ ... เป็นภาษาไทยแต่ไม่มี pyperclip` | ไม่ได้ติดตั้ง `pyperclip` และค่าที่จะกรอกมีอักขระไทย | `python -m pip install pyperclip` (มีอยู่ใน `requirements.txt` แล้ว) |
| `ExpressRRError: พิมพ์ ... ไม่ได้: type_keys ไม่รองรับภาษาไทย` | `set_edit_text` ใช้ไม่ได้ (FoxPro control ไม่มี pattern นี้) และ clipboard ก็ล้ม | ตั้ง `SETTINGS["text_input_method"] = "clipboard"`, ตรวจว่าไม่มีโปรแกรม clipboard manager แย่ง clipboard, และตรวจว่า Express ยอมรับ Ctrl+V ในช่องนั้นด้วยการทดสอบวางด้วยมือ |
| ภาษาไทยเข้าไปแต่กลายเป็นตัวขยะ/สระลอย | ช่องนั้นรับ paste ไม่สมบูรณ์ หรือ Express อยู่โหมดที่แปลง keystroke | ทดลอง Ctrl+V ด้วยมือในช่องเดียวกันก่อน ถ้ามือก็ไม่ได้ แปลว่าต้องกรอกด้วยรหัส (ASCII) แทนชื่อไทย เช่น ใช้รหัสผู้จำหน่ายแทนชื่อบริษัท |
| `ExpressRRError: เคลียร์ popup ไม่จบใน 12 รอบ` | มี popup ที่ตอบแล้วเด้งกลับมาซ้ำ เพราะ `DEFAULT_DIALOG_ACTION = "accept"` ไปกดปุ่มผิดใน dialog ที่ยังไม่มีกฎ | เก็บข้อความจริงด้วย `python inspect_express_ui.py --watch-dialogs 120` แล้วเพิ่มกฎใน `DIALOG_RULES` ให้ตอบถูก ค่อยพิจารณาเพิ่ม `SETTINGS["max_dialog_rounds"]` ทีหลัง — การเพิ่มเพดานอย่างเดียวไม่ได้แก้ปัญหา |
| `ExpressRRError: บันทึกแล้วแต่อ่านเลขที่ RR ไม่ได้` | กดบันทึกไปแล้วจริง แต่ `header_fields.txt_doc_no` ไม่มี selector ที่ใช้ได้ (UIA อ่านช่องนั้นไม่เห็น) | **ห้าม retry** เปิด `logs\saved_but_no_number.png` ดูก่อน แล้วยืนยันด้วย `ExpressRRWorker.verify_in_dbf(r"<path ของไฟล์ .DBF ตารางเอกสารซื้อ>", "RRxxxxx")` ระยะยาวให้เติม selector `txt_doc_no` จาก `inspect_express_ui.py` |
| exit code `2` / `DuplicateDocumentWarning` | Express แจ้งว่ามีเอกสารซ้ำ | ส่งงานไป `NEEDS_REVIEW` ให้คนตรวจ **ห้าม retry อัตโนมัติ** ตรวจ `.DBF` ว่าใบก่อนหน้าเข้าไปแล้วหรือยัง |
| `UnicodeEncodeError: 'charmap' codec can't encode character` ตอน log ภาษาไทย | console codepage ของ Windows (cp874/cp1252) เขียนอักขระไทยไม่ได้ | ปกติไม่ควรเจอแล้ว — `express_base.py` เรียก `ensure_utf8_stdout()` ตอน import ทำให้ทุก entry point ปลอดภัย ถ้ายังเจอ (เช่นเรียกจาก wrapper ที่ยึด stdout ไว้ก่อน) ให้ตั้ง `$env:PYTHONIOENCODING = "utf-8"` ก่อนรัน (ไฟล์ log เขียนด้วย `encoding="utf-8"` อยู่แล้ว จึงอ่านจากไฟล์ได้เสมอ) |
| `ElementNotFound` เต็มไปหมดตอนใช้ `--strategy control` | โหมดนี้ไม่ fallback ไป keyboard โดยตั้งใจ — แปลว่า selector ยังไม่ครบ | ถ้ายังไม่พร้อม ให้กลับไปใช้ `--strategy auto` หรือ `--strategy keyboard` โหมด `control` มีไว้ตรวจความครบของ selector เท่านั้น |
| ลำดับช่องเพี้ยน ค่าไปลงผิดช่อง | จำนวน TAB ใน `_header()` ไม่ตรงกับฟอร์มจริงของ Express เวอร์ชันนี้ | ทำขั้นที่ 4 ในหัวข้อ 6: กรอกด้วยมือ 1 รอบโดยใช้ TAB อย่างเดียว จดลำดับ แล้วแก้ `_header()` ให้ตรง |
| log ขึ้น `ไม่เจอ window ชื่อตรงกับ .*ซื้อเงินเชื่อ.*` | FoxPro มัก render หน้าจอนี้ในหน้าต่างเดิม ไม่ได้เปิด window ใหม่ | เป็นพฤติกรรมปกติ ไม่ใช่ error — เปิด `logs\navigate_rr.png` ยืนยันด้วยตาว่าฟอร์มขึ้นถูกหน้า |
| หาไฟล์ log / screenshot ไม่เจอ | path ใน `SETTINGS` ถูก resolve เทียบ **โฟลเดอร์ของสคริปต์** ผ่าน `resolve_path()` ไม่ใช่ cwd | ดูที่ `I:\WebServer\hotel-express\worker\logs\` เสมอ ไม่ว่าจะรันจากที่ไหน |
| งานล้มทันทีตั้งแต่ยังไม่แตะ Express พร้อมข้อความ `idempotency_key ... เคยสร้างเอกสาร ... ไปแล้ว` | ด่านกันเอกสารซ้ำทำงาน — key นี้เคยสำเร็จแล้ว | **ถูกต้องแล้ว อย่า bypass** ตรวจก่อนว่าเอกสารเดิมมีจริงไหม ถ้ายืนยันว่าต้องสร้างใหม่จริงค่อยลบ key ออกจาก `logs\completed_keys.json` |
| งานล้มพร้อมข้อความ `อ่านทะเบียน idempotency ... ไม่ได้` | ไฟล์ `logs\completed_keys.json` เสียหาย | สคริปต์ตั้งใจหยุด ไม่เดินต่อแบบไม่มีด่านกันซ้ำ ให้ซ่อมหรือกู้ไฟล์ก่อน อย่าลบทิ้งถ้ายังไม่ได้ตรวจว่ามี key อะไรอยู่บ้าง |

---

## 9. ความปลอดภัยและข้อจำกัด

### 9.1 กฎที่ห้ามละเมิด

1. **ทดสอบกับบริษัททดลอง (test company) เท่านั้น** ห้ามชี้ไปฐานข้อมูลจริงจนกว่าจะผ่านการทดสอบครบทั้งใบ
   ขั้นตอนนี้ตรวจสอบด้วยตาก่อนกด Enter ทุกครั้ง เพราะสคริปต์ไม่มีทางรู้เองว่ากำลังต่อกับบริษัทไหน
2. **รัน `--dry-run` ก่อนเสมอ** โหมดนี้ทำครบทุกขั้นตอนยกเว้นกดบันทึก และคืนค่า `"DRY-RUN"` แทนเลข RR
3. **ห้าม auto-retry เอกสารการเงิน** ถ้าล้มหลังจุดกดบันทึก เอกสารอาจถูกสร้างไปแล้ว
   การรันซ้ำ = เจ้าหนี้ซ้ำ + สต็อกซ้ำ + ภาษีซื้อซ้ำ ให้ส่งไป `NEEDS_REVIEW` ให้คนตัดสินใจเท่านั้น
4. **ยืนยันด้วย `.DBF` ก่อนรันซ้ำทุกครั้ง** ใช้ `ExpressRRWorker.verify_in_dbf(dbf_path, doc_no, field="DOCNO")`
   ซึ่งเป็น `@staticmethod` เปิดไฟล์ด้วย `dbfread` แบบ read-only (`encoding="cp874"`)
   หมายเหตุ: เมธอดนี้ **ไม่ได้ถูกเรียกอัตโนมัติในโฟลว์** ต้องเรียกเองจากฝั่งที่ควบคุมงาน
5. **ห้ามเขียน `.DBF` ตรง ๆ** เพราะจะข้าม cross-module validation ของ Express
   (AP, สต็อก, ภาษีซื้อ, GL ถูก update พร้อมกันตอนกดบันทึกเท่านั้น) การเขียนเองทำให้ข้อมูลไม่สอดคล้องแบบเงียบ ๆ
6. **ห้ามแตะเมาส์/คีย์บอร์ดระหว่างสคริปต์ทำงาน** keystroke จะไปโผล่ผิดหน้าต่างทันที

### 9.2 credential

ใช้ environment variable เท่านั้น อย่า hardcode ลงในไฟล์:

```powershell
$env:EXPRESS_USER     = "ADMIN"
$env:EXPRESS_PASSWORD = "..."
$env:EXPRESS_COMPANY  = "01"
python express_rr_worker.py --dry-run
```

* `--user`, `--password`, `--company` มี default เป็น `EXPRESS_USER` / `EXPRESS_PASSWORD` / `EXPRESS_COMPANY`
  ตามลำดับ จึงไม่ต้องส่งผ่าน command line เลย
* การส่ง `--password` บน command line ทำให้รหัสผ่านไปโผล่ใน PowerShell history
  (`$env:APPDATA\Microsoft\Windows\PowerShell\PSReadline\ConsoleHost_history.txt`) และใน process list
  ให้ใช้ environment variable แทน
* **ห้าม commit credential ลง git** ไม่ว่าจะในไฟล์ `.env`, `payload.json`, ไฟล์ script,
  หรือ log ที่ติดมาโดยไม่ตั้งใจ — ให้ ignore `logs/`, `*.json` ที่มีข้อมูลจริง และไฟล์ env ทั้งหมด
* log เขียน password เป็น `password(***)` แต่ **screenshot ใน `logs/` อาจติดข้อมูลจริงบนหน้าจอ**
  ให้ปฏิบัติกับโฟลเดอร์ `logs/` เหมือนข้อมูลลับ

### 9.3 ข้อจำกัดที่ต้องรู้ — สถานะจริงของโค้ดชุดนี้

**ค่า selector, delay, จำนวน TAB และ Alt hotkey ทั้งหมดในสคริปต์ยังไม่เคยรันกับ Express ตัวจริง**
ทุกอย่างใน `EXPRESS_ELEMENTS`, `DIALOG_RULES` และลำดับคีย์ใน `_header()` เป็นค่าตั้งต้นที่เขียนจากเอกสาร
ไม่ใช่จากการวัดหน้างาน ให้ถือว่านี่เป็น **โครงที่ต้องปรับหน้างาน** ไม่ใช่ของที่พร้อมใช้

รายการที่ยังไม่ได้ทำ:

| หัวข้อ | สถานะ |
|---|---|
| selector ใน `EXPRESS_ELEMENTS` | placeholder ทั้งหมด ยังไม่ยืนยัน |
| `DIALOG_RULES` | เดาจากชื่อ popup ที่คาดว่าจะเจอ ต้องเก็บของจริงด้วย `--watch-dialogs` |
| จำนวน TAB ใน `_header()` | สมมติจากลำดับ field ในเอกสาร ต้องนับจากหน้างาน (RR และ GR แยกกัน ต้องนับทั้งคู่) |
| Alt hotkey (`%a`, `%l`, `%w`, `%p`, `{F4}`, `{F9}`) | เดาทั้งหมด |
| `MENU_KEYS` ของ GR = `("%f","2","3")` | **`%f` เดาล้วน** ยังไม่ยืนยันว่า Alt ของเมนู "การเงิน" คือตัวไหน แก้ได้ที่ `settings["menu_keys"]` |
| ช่อง "ส่งคืนสินค้า" ของ GR | โค้ดพิมพ์ `Y`/`N` ลง `item_dialog.txt_return_goods` — **ยังไม่ยืนยันว่าฟอร์มจริงเป็นช่องพิมพ์ หรือเป็น checkbox / radio** ถ้าเป็นอย่างหลังต้องแก้ `_edit_item()` |
| การตรวจ `return = y/n` กลับจากกริด | ทำแล้ว แต่ถ้า UIA อ่านกริดไม่ได้จะได้แค่ screenshot + warning ไม่ใช่การตรวจจริง |
| `idempotency_key` | ทำแล้ว แต่ทะเบียนเป็น**ไฟล์ในเครื่อง** จึงกันซ้ำได้เฉพาะ worker ตัวเดียวบนเครื่องเดียว ถ้าจะรันหลาย worker ต้องย้ายไป DB กลาง |
| การตรวจ "ติ๊กถูกสีแดง" ในกริดสินค้า | ถ้า UIA ไม่เห็นกริด จะ capture screenshot แล้ว log warning แทน — **ไม่ได้แปลว่าตรวจผ่าน** |
| `verify_in_dbf()` | มีเมธอดแล้วแต่ยังไม่ถูกเรียกอัตโนมัติ และ path ของ `.DBF` กับชื่อ field ยังไม่ยืนยัน (default `"DOCNO"`) |
| การทดสอบกับ Express ตัวจริง | **ยังไม่เคยทำ** |
