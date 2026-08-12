# -*- coding: utf-8 -*-
"""
express_base.py
===============
โครงร่วมของ Express ERP RPA worker ทุก document type (RR, GR, PS, OE, IV, SR, RE)

ไฟล์นี้ไม่รู้จักเอกสารชนิดใดเป็นพิเศษ — มีแต่ของที่ทุกชนิดใช้เหมือนกัน:
  * เปิด/เชื่อมต่อ Express, login, ดึง focus
  * หา control ตาม selector พร้อม keyboard fallback (FoxPro มักไม่มี UIA element)
  * พิมพ์ข้อความไทย (type_keys ส่งไทยไม่ได้ ต้อง set_text หรือ clipboard)
  * แปลงวันที่ ค.ศ. -> พ.ศ.
  * เคลียร์ popup แบบมีเพดาน (FoxPro ยิง modal รัว ๆ ตอนบันทึก)
  * ทะเบียน idempotency กันสร้างเอกสารซ้ำ
  * abort / screenshot / verify จาก .DBF

worker ของแต่ละชนิดเอกสารสืบทอด ExpressWorkerBase แล้วเติมแค่ 4 อย่าง:
    DOC_PREFIX / DOC_NAME / MENU_KEYS / WINDOW_KEY
    _header(data)   -- ส่วนหัวเอกสาร
    _items(data)    -- รายการสินค้า
    (ถ้าต้องการ) extra_dialog_rules, validate(data)

Python 3.12 | pywinauto
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import re
import sys
import time
import traceback
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

try:
    from pywinauto import Application, Desktop
    from pywinauto import keyboard as pwa_keyboard
    from pywinauto.findwindows import ElementNotFoundError as PWAElementNotFound
    from pywinauto.timings import TimeoutError as PWATimeoutError
except ImportError:  # pragma: no cover - ให้ import ไฟล์นี้ได้แม้ยังไม่ลง pywinauto
    Application = Desktop = pwa_keyboard = None  # type: ignore[assignment]
    PWAElementNotFound = PWATimeoutError = Exception  # type: ignore[misc,assignment]

try:
    import pyperclip
except ImportError:  # pragma: no cover
    pyperclip = None  # type: ignore[assignment]


# =============================================================================
# EXCEPTIONS
# =============================================================================


class ExpressError(Exception):
    """error ทั่วไปของ worker"""


class ElementNotFound(ExpressError):
    """หา control ตาม selector ไม่เจอ"""


class DuplicateDocumentWarning(ExpressError):
    """เอกสารซ้ำ — ห้าม retry อัตโนมัติ ต้องให้คนตรวจ"""


class ValidationError(ExpressError):
    """ข้อมูลที่ส่งเข้ามาไม่ผ่านการตรวจก่อนแตะ Express"""


# =============================================================================
# SETTINGS ร่วม
# =============================================================================

BASE_SETTINGS: dict[str, Any] = {
    "exe_path": r"C:\Program Files\ExpressI\Express.exe",
    "work_dir": None,                 # cwd ตอน launch (None = โฟลเดอร์ของ exe)
    "launch_timeout": 60,
    "window_timeout": 30,
    "dialog_timeout": 5,

    # เวลารอตอน "ลองหา control ทีละตัว" — ต้องสั้น ไม่ใช่ window_timeout
    # เพราะใน strategy="auto" การหาไม่เจอคือเส้นทางปกติ (FoxPro ไม่มี AutomationId
    # ให้เกือบทั้งหมด) ถ้าใช้ 30 วินาทีต่อช่อง เอกสารใบเดียวที่มี ~12 ช่อง
    # จะเสียเวลารอ 6 นาทีก่อนได้เริ่มพิมพ์อะไรเลย และชน timeout ของ task ฝั่ง API
    "probe_timeout": 1.5,

    # --- delay: FoxPro วาดจอช้า ปรับขึ้นได้ถ้าเครื่องช้า/ต่อผ่าน RDP ---
    "delays": {
        "keystroke": 0.15,
        "field": 0.35,
        "click": 0.60,
        "window": 1.50,
        "menu": 1.00,
        "save": 3.00,                 # Express คำนวณต้นทุน FIFO ตอนบันทึก
    },
    "key_pause": 0.05,

    # เลือกข้อความเดิมในช่องก่อนพิมพ์ทับ
    # ตั้งใจไม่ใช้ ^a เพราะใน FoxPro อาจไปโดน menu accelerator แทน
    "clear_field_keys": "{HOME}+{END}",

    # --- กลยุทธ์การหา element ---
    #   "auto"     : ลอง selector ก่อน ไม่เจอค่อย fallback keyboard  (แนะนำ)
    #   "control"  : บังคับใช้ selector อย่างเดียว ไม่เจอ = error
    #   "keyboard" : ข้าม selector ทั้งหมด ใช้ TAB/ENTER ล้วน (FoxPro แท้)
    "strategy": "auto",

    # --- การพิมพ์ข้อความไทย ---
    #   "auto"      : set_text -> clipboard -> type_keys  (แนะนำ)
    #   "set_text"  : ลอง set_text ก่อน แล้ว fallback เหมือน auto
    #   "clipboard" : บังคับ paste (ปลอดภัยสุดกับภาษาไทย)
    #   "type_keys" : บังคับพิมพ์ทีละตัว (ASCII เท่านั้น)
    "text_input_method": "auto",

    "use_buddhist_era": True,         # Express ไทยใช้ พ.ศ.
    "date_format": "%d/%m/%Y",

    # path ทั้งหมด resolve เทียบ "โฟลเดอร์ของสคริปต์" ไม่ใช่ cwd
    "screenshot_dir": "logs",
    "log_file": "logs/express.log",
    "ledger_file": "logs/completed_keys.json",

    # True = ห้ามเปิด Express เอง ต้อง connect กับตัวที่เปิดค้างไว้เท่านั้น
    # ใช้ตอน calibrate: ถ้า title_re ยังไม่ตรงกับหน้าต่างจริง การ "เปิดใหม่"
    # จะได้ Express ตัวที่สองซ้อนขึ้นมา ซึ่งสับสนกว่าการหยุดแล้วบอกว่าหาไม่เจอ
    "attach_only": False,

    "dry_run": False,                 # True = ทำทุกอย่างยกเว้นกดบันทึก
    "esc_count": 5,
    "max_dialog_rounds": 12,
}


# ปุ่มที่ถือว่า "ยืนยัน" / "ปฏิเสธ" ใน popup
ACCEPT_BUTTON_NAMES = ["ตกลง", "OK", "Yes", "ใช่", "ยืนยัน", "&OK", "&Yes"]
DECLINE_BUTTON_NAMES = ["ยกเลิก", "Cancel", "No", "ไม่", "&No", "&Cancel"]

# กฎจัดการ popup ที่ใช้ได้กับทุกชนิดเอกสาร: (regex ของข้อความ, action)
#   accept  = กดตกลงแล้วไปต่อ
#   decline = กดปฏิเสธแล้วไปต่อ
#   abort   = กดตกลงปิด popup แล้ว "หยุดงานทั้งใบ"
# ตัวแรกที่ match ชนะ ถ้าไม่ match กฎไหนใช้ DEFAULT_DIALOG_ACTION
# NOTE: ข้อความจริงต้องเก็บจากหน้างานด้วย inspect_express_ui.py --watch-dialogs
#       ค่าที่อยู่ตอนนี้เป็นการเดาทั้งหมด
# [ยืนยันแล้ว] = มีที่มาใน docs/express-flows/  |  [เดา] = ยังไม่มีใครเห็นข้อความจริง
COMMON_DIALOG_RULES: list[tuple[str, str]] = [
    # เอกสารซ้ำต้องอยู่บนสุด — ถ้าตกไปเข้ากฎอื่นหรือ DEFAULT (accept)
    # จะกลายเป็นบันทึกเอกสารบัญชีซ้ำเข้าไปจริง [เดา — ข้อความจริงยังไม่มีใครเก็บมา]
    (r"ซ้ำ|มีอยู่แล้ว", "decline"),

    (r"ต้องการยกเลิก|ยกเลิกรายการ", "abort"),          # [เดา]
    (r"ปรับปรุงต้นทุน|FIFO|ต้นทุน", "accept"),          # [ยืนยันแล้ว] dev-gr.md §4.2
    (r"ยอดเงินไม่เรียบร้อย|ยอดไม่ตรง", "accept"),       # [ยืนยันแล้ว] dev-ps-re.md §4.1
    (r"บันทึกข้อมูล|ต้องการบันทึก", "accept"),          # [เดา]
    (r"เกินวงเงิน|เครดิต", "accept"),                   # [เดา]
]
DEFAULT_DIALOG_ACTION = "accept"

# action พิเศษ: "choose:<ข้อความตัวเลือก>" = เลือกตัวเลือกใน popup ก่อนกดตกลง
# ใช้กับ popup ที่ "ถามให้เลือก" ไม่ใช่ "ถามให้ยืนยัน" — กดตกลงเฉย ๆ จะได้ค่า default
CHOOSE_PREFIX = "choose:"


# selector ที่ทุกชนิดเอกสารใช้ร่วมกัน — worker แต่ละตัว merge ของตัวเองทับ
#
# กติกาของไฟล์นี้: **ห้ามใส่ selector ที่ยังไม่ได้ยืนยันกับ Express ตัวจริง**
# selector ที่หาไม่เจอไม่ได้ error เฉย ๆ แต่เสียเวลารอ probe_timeout ทุกช่อง
# ทุกครั้งที่รัน ส่วน key ที่ไม่มีค่าเลยจะ fallback ไป keyboard ทันทีโดยไม่รอ
# -> "ไม่ใส่" เร็วกว่าและปลอดภัยกว่า "ใส่ค่าเดา" เสมอ
# เหลือไว้ได้เฉพาะ title_re และปุ่มที่อ้างด้วยข้อความไทยบนหน้าจอจริง
BASE_ELEMENTS: dict[str, Any] = {
    "login_window": {
        "title_re": r".*(Express|ลงทะเบียน|เข้าใช้ระบบ).*",
        # txt_username / txt_password / cmb_company ถูกถอดออกโดยตั้งใจ
        # -> login() มี keyboard fallback ครบอยู่แล้ว (พิมพ์ช่องแรก แล้ว TAB ไล่ลงมา)
        # ใส่กลับได้จาก express_elements.json เมื่อยืนยันค่าจริงจากหน้างานแล้ว
        "btn_submit": {"name": "ตกลง", "control_type": "Button"},
    },
    "main_window": {
        "title_re": r".*Express.*",
        "menu_bar": {"control_type": "MenuBar"},
    },
}


# =============================================================================
# LOGGING / PATH
# =============================================================================


def resolve_path(value: str | os.PathLike[str]) -> Path:
    """
    ทำ path ให้เป็น absolute โดยอิงโฟลเดอร์ของสคริปต์ (ไม่ใช่ cwd)

    จำเป็นเพราะ worker ถูกเรียกจาก scheduler/queue ที่ cwd เป็นอะไรก็ได้
    ถ้าอิง cwd ไฟล์ log กับ screenshot จะกระจายไปคนละที่ทุกครั้งที่รัน
    """
    p = Path(value)
    return p if p.is_absolute() else (Path(__file__).parent / p)


def ensure_utf8_stdout() -> None:
    """
    บังคับ stdout/stderr เป็น UTF-8

    Windows console default เป็น cp874/cp1252 ซึ่ง encode ภาษาไทยไม่ได้ ->
    UnicodeEncodeError ทุกครั้งที่ log หรือ print ข้อความไทย
    เรียกตอน import module เลย เพราะทุก entry point ของ worker พิมพ์ไทยหมด
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
            except Exception:
                pass


ensure_utf8_stdout()


def setup_logging(log_file: Optional[str] = None,
                  level: int = logging.INFO) -> logging.Logger:
    """ตั้ง logger ให้พิมพ์ไทยได้บน Windows console"""
    ensure_utf8_stdout()

    logger = logging.getLogger("express")
    if logger.handlers:
        return logger
    logger.setLevel(level)

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(message)s", "%H:%M:%S"))
    logger.addHandler(sh)

    if log_file:
        log_path = resolve_path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setFormatter(logging.Formatter(
            "%(asctime)s | %(levelname)-7s | %(message)s", "%Y-%m-%d %H:%M:%S"))
        logger.addHandler(fh)

    return logger


log = logging.getLogger("express")


# =============================================================================
# HELPERS
# =============================================================================

# อักขระที่ type_keys ตีความเป็น syntax พิเศษ ต้อง escape ด้วยวงเล็บปีกกา
_TYPE_KEYS_SPECIAL = set("^+%~(){}[]")


def escape_type_keys(text: str) -> str:
    """escape ข้อความธรรมดาให้ type_keys ไม่ตีความเป็น modifier"""
    return "".join("{%s}" % ch if ch in _TYPE_KEYS_SPECIAL else ch for ch in text)


def is_ascii(text: str) -> bool:
    return all(ord(ch) < 128 for ch in text)


def to_express_date(value: Any, *, buddhist: bool, fmt: str) -> str:
    """
    แปลงวันที่เป็นรูปแบบที่ Express รับ

    รับได้: "2026-08-12" | "12/08/2026" | "12/08/2569" | date | datetime
    คืน:    "12/08/2569" (ถ้า buddhist=True)

    ระวัง: ถ้าเป็น string ที่ปีมากกว่า 2400 อยู่แล้ว ถือว่าเป็น พ.ศ. ไม่บวกซ้ำ
    """
    if isinstance(value, dt.datetime):
        d = value.date()
    elif isinstance(value, dt.date):
        d = value
    else:
        s = str(value).strip()
        parsed = None
        for pattern in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y"):
            try:
                parsed = dt.datetime.strptime(s, pattern)
                break
            except ValueError:
                continue
        if parsed is None:
            raise ValueError(
                f"อ่านวันที่ไม่ออก: {value!r} (รองรับ YYYY-MM-DD หรือ dd/mm/yyyy)")
        # ถ้าเป็น พ.ศ. มาอยู่แล้ว (ปี > 2400) แปลงกลับเป็น ค.ศ. ก่อน
        if parsed.year > 2400:
            parsed = parsed.replace(year=parsed.year - 543)
        d = parsed.date()

    year = d.year + 543 if buddhist else d.year
    try:
        return d.replace(year=year).strftime(fmt)
    except ValueError:
        # ปี พ.ศ. เกินช่วงที่ datetime รองรับในบาง platform -> ประกอบเอง
        return fmt.replace("%d", f"{d.day:02d}").replace("%m", f"{d.month:02d}") \
                  .replace("%Y", str(year)).replace("%y", str(year)[-2:])


def to_amount(value: Any, *, label: str = "จำนวนเงิน") -> str:
    """
    แปลงตัวเลขเป็นสตริงที่พิมพ์ลง Express ได้

    ตัด comma ออกและไม่ใส่สัญลักษณ์สกุลเงิน เพราะ FoxPro รับแต่ตัวเลขล้วน
    ปฏิเสธค่าติดลบ — ใบลดหนี้ใส่ "จำนวนที่ลด" เป็นเลขบวก ไม่ใช่ติดลบ
    """
    if value is None or value == "":
        raise ValidationError(f"{label} ว่าง")
    try:
        num = float(str(value).replace(",", "").strip())
    except ValueError as exc:
        raise ValidationError(f"{label} ไม่ใช่ตัวเลข: {value!r}") from exc
    if num < 0:
        raise ValidationError(
            f"{label} ติดลบ ({num}) — Express รับเลขบวก ใบลดหนี้ให้ใส่จำนวนที่ลดเป็นบวก")
    return f"{num:.2f}".rstrip("0").rstrip(".") if num % 1 else f"{num:.0f}"


def spec_to_kwargs(spec: dict[str, Any]) -> dict[str, Any]:
    """
    แปลง leaf ของ elements dict -> kwargs ของ child_window()
    ตัด key ที่ไม่ใช่ selector (เช่น col_status_index) ทิ้ง
    """
    allowed = {
        "auto_id", "name", "title", "title_re", "name_re", "control_type",
        "class_name", "class_name_re", "found_index", "depth", "visible_only",
        "enabled_only", "framework_id",
    }
    kwargs: dict[str, Any] = {}
    for key, val in spec.items():
        if key not in allowed or val in (None, ""):
            continue
        # pywinauto ใช้ title / title_re ไม่ใช่ name / name_re
        if key == "name":
            kwargs["title"] = val
        elif key == "name_re":
            kwargs["title_re"] = val
        else:
            kwargs[key] = val
    return kwargs


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """merge override ทับ base แบบลึก โดยไม่แก้ base เดิม"""
    result = json.loads(json.dumps(base))

    def merge(dst: dict[str, Any], src: dict[str, Any]) -> dict[str, Any]:
        for k, v in src.items():
            if isinstance(v, dict) and isinstance(dst.get(k), dict):
                merge(dst[k], v)
            else:
                dst[k] = v
        return dst

    return merge(result, override)


DOCUMENT_PREFIXES: tuple[str, ...] = ("RR", "GR", "PS", "OE", "IV", "SR", "RE")

FORMS_FILE = "express_forms.json"
_FORM_CACHE: Optional[dict[str, Any]] = None


def load_form_spec(doc_prefix: str, path: Optional[str | os.PathLike[str]] = None) -> dict[str, Any]:
    """โหลดลำดับ field + คีย์เมนูของเอกสารชนิดหนึ่งจาก express_forms.json

    แยกออกมาเป็นไฟล์เพราะสองค่านี้ (ลำดับ TAB, Alt hotkey ของเมนูไทย) เดาไม่ได้
    ต้องไปจดจากหน้าจอจริง — คนที่ไปหน้างานควรแก้ได้โดยไม่ต้องแตะ Python
    """
    global _FORM_CACHE
    if path is None and _FORM_CACHE is not None:
        return dict(_FORM_CACHE.get(doc_prefix) or {})

    target = Path(path) if path is not None else resolve_path(FORMS_FILE)
    data: dict[str, Any] = {}
    if target.exists():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            data = {k: v for k, v in raw.items() if not k.startswith("_")}
        except (json.JSONDecodeError, OSError) as exc:
            log.error("อ่าน %s ไม่ได้: %s", target, exc)

    if path is None:
        _FORM_CACHE = data
    return dict(data.get(doc_prefix) or {})


def load_element_overrides(path: str | os.PathLike[str],
                           base: dict[str, Any],
                           doc_prefix: Optional[str] = None) -> dict[str, Any]:
    """
    merge ไฟล์ JSON ทับ elements dict (deep merge)

    ไฟล์รองรับสองระดับ:

        {
          "login_window": {...},          <- ใช้ร่วมทุกชนิดเอกสาร
          "RR": {"header_fields": {...}}, <- ทับเฉพาะตอนรัน worker RR
          "GR": {"header_fields": {...}}
        }

    ต้องแยกระดับแบบนี้เพราะ group ชื่อเดียวกัน (`header_fields`, `item_grid`)
    หมายถึงคนละฟอร์มกันในแต่ละชนิดเอกสาร — ช่อง "วันที่" ของซื้อเงินเชื่อ
    ไม่ใช่ control ตัวเดียวกับช่อง "วันที่" ของใบลดหนี้ ถ้า merge รวมกัน
    การ calibrate RR จะไปพัง GR ทันที
    """
    p = Path(path)
    if not p.exists():
        return base

    raw = json.loads(p.read_text(encoding="utf-8"))
    # key ที่ขึ้นต้นด้วย _ เป็นคำอธิบายในไฟล์ ไม่ใช่ selector
    shared = {k: v for k, v in raw.items()
              if not k.startswith("_") and k not in DOCUMENT_PREFIXES}
    merged = deep_merge(base, shared)

    if doc_prefix:
        scoped = raw.get(doc_prefix)
        if isinstance(scoped, dict):
            merged = deep_merge(merged, scoped)
            log.info("ใช้ selector overrides เฉพาะของ %s", doc_prefix)

    log.info("โหลด selector overrides จาก %s", p)
    return merged


# =============================================================================
# WORKER BASE
# =============================================================================


class ExpressWorkerBase:
    """
    โครงร่วมของ worker ทุกชนิดเอกสาร

    subclass ต้องกำหนด:
        DOC_PREFIX   คำนำหน้าเลขเอกสาร เช่น "RR" / "GR"
        DOC_NAME     ชื่อไทยของเอกสาร ใช้ใน log
        MENU_KEYS    ลำดับคีย์เข้าเมนู เช่น ("%p", "4")
        WINDOW_KEY   ชื่อ group ใน elements ที่เก็บ title_re ของหน้าต่างเอกสาร
        ELEMENTS     selector เฉพาะของเอกสารนั้น (merge ทับ BASE_ELEMENTS)
    และ implement:
        _header(data)   ส่วนหัวเอกสาร
        _items(data)    รายการสินค้า
    """

    DOC_PREFIX: str = ""
    DOC_NAME: str = ""
    MENU_KEYS: Sequence[str] = ()
    MENU_LABEL: str = ""              # คำอธิบายเมนูใน log เช่น "ซื้อ -> ข้อ 4"
    WINDOW_KEY: str = "doc_window"
    ELEMENTS: dict[str, Any] = {}
    EXTRA_DIALOG_RULES: list[tuple[str, str]] = []

    def __init__(
        self,
        username: str = "",
        password: str = "",
        company: str = "",
        elements: Optional[dict[str, Any]] = None,
        settings: Optional[dict[str, Any]] = None,
    ) -> None:
        # ตั้งใจไม่เช็ค pywinauto ตรงนี้ — ไปเช็คตอน start_application() แทน
        # เพื่อให้ validate(payload) และ unit test รันได้บนเครื่องที่ไม่มี
        # pywinauto (เช่นเครื่อง dev / CI ที่ไม่ใช่เครื่องที่ลง Express)
        merged = deep_merge(BASE_ELEMENTS, self.ELEMENTS)
        self.elements = elements if elements is not None else merged
        self.settings = {**BASE_SETTINGS, **(settings or {})}
        # ลำดับ field และคีย์เมนูของเอกสารชนิดนี้ (ดู express_forms.json)
        self.forms = load_form_spec(self.DOC_PREFIX)

        # กฎจาก config มาก่อน เพราะเจาะจงกับเอกสารชนิดนั้นที่สุด
        # (กฎ "เอกสารซ้ำ" ไม่ได้พึ่งลำดับนี้ — handle_dialogs raise แยกต่างหาก
        #  หลังจัดการ popup เสร็จ ไม่ว่ากฎไหนจะ match ก่อนก็ตาม)
        self.dialog_rules = (
            self._config_dialog_rules()
            + list(self.EXTRA_DIALOG_RULES)
            + list(COMMON_DIALOG_RULES)
        )
        menu_keys = self.forms.get("menu_keys")
        if menu_keys and not self.settings.get("menu_keys"):
            self.settings["menu_keys"] = tuple(menu_keys)

        self.username = username
        self.password = password
        self.company = company

        self.app: Any = None            # Application(backend="uia")
        self.app_win32: Any = None      # Application(backend="win32") สำรอง
        self.main: Any = None           # window wrapper ที่กำลังทำงานด้วย
        self.pid: Optional[int] = None
        self.dialog_log: list[str] = []
        # handle ของหน้าต่างที่ "ไม่ใช่ popup" — main window เดิม + หน้าต่างเอกสาร
        # จำเป็นเพราะ navigate() ย้าย self.main ไปชี้หน้าต่างใหม่
        # ถ้าไม่จำไว้ หน้าต่างเดิมจะถูกนับเป็น popup แล้ว handle_dialogs() วนไม่จบ
        self.known_handles: set[int] = set()

    # ---------------------------------------------------------------- infra

    def _pause(self, kind: str = "field", factor: float = 1.0) -> None:
        """หน่วงตามชนิดของ action — FoxPro ต้องการเวลา render"""
        time.sleep(self.settings["delays"].get(kind, 0.3) * factor)

    def _keys(self, spec: str, *, kind: str = "keystroke", target: Any = None) -> None:
        """
        ส่งคีย์ไปยัง window ที่ focus อยู่

        spec ใช้ syntax ของ pywinauto: "{TAB}", "{ENTER}", "%a" (Alt+A), "{ESC 3}"
        """
        try:
            if target is not None:
                target.type_keys(spec, pause=self.settings["key_pause"],
                                 set_foreground=True)
            else:
                pwa_keyboard.send_keys(spec, pause=self.settings["key_pause"])
        except Exception as exc:
            raise ExpressError(f"ส่งคีย์ {spec!r} ไม่สำเร็จ: {exc}") from exc
        self._pause(kind)

    def _focus_main(self) -> Any:
        """ดึงหน้าต่างหลักขึ้นหน้าจอ — ทำก่อนพิมพ์ทุกครั้ง กัน keystroke หลุด"""
        if self.main is None:
            raise ExpressError("ยังไม่ได้ connect กับหน้าต่าง Express")
        try:
            self.main.set_focus()
        except Exception as exc:
            # FoxPro บางจังหวะปฏิเสธ SetForegroundWindow — restore แล้วลองใหม่
            log.debug("set_focus รอบแรกไม่สำเร็จ (%s) ลอง restore", exc)
            try:
                self.main.restore()
                self.main.set_focus()
            except Exception:
                log.warning("ดึง focus ไม่ได้ — keystroke อาจไปผิดหน้าต่าง")
        self._pause("keystroke")
        return self.main

    def _find(
        self,
        group: str,
        key: str,
        *,
        parent: Any = None,
        timeout: Optional[float] = None,
        required: bool = True,
    ) -> Any:
        """
        หา control จาก elements[group][key]

        คืน None ถ้าหาไม่เจอและ required=False หรือ strategy="keyboard"
        (ตัวเรียกต้องมี fallback ของตัวเองเสมอ)
        """
        if self.settings["strategy"] == "keyboard":
            return None

        spec = self.elements.get(group, {}).get(key)
        if not isinstance(spec, dict):
            if required and self.settings["strategy"] == "control":
                raise ElementNotFound(f"ไม่มี selector สำหรับ {group}.{key}")
            return None

        kwargs = spec_to_kwargs(spec)
        if not kwargs:
            return None

        scope = parent if parent is not None else self.main
        # probe_timeout ไม่ใช่ window_timeout — ดูคำอธิบายที่ BASE_SETTINGS
        timeout = timeout if timeout is not None else self.settings["probe_timeout"]

        try:
            ctrl = scope.child_window(**kwargs)
            ctrl.wait("exists ready", timeout=timeout)
            log.debug("เจอ %s.%s -> %s", group, key, kwargs)
            return ctrl.wrapper_object()
        except Exception as exc:
            msg = f"หา {group}.{key} ไม่เจอ ({kwargs}): {type(exc).__name__}"
            if self.settings["strategy"] == "control" and required:
                raise ElementNotFound(msg) from exc
            log.debug("%s — จะใช้ keyboard fallback", msg)
            return None

    def _click(
        self,
        group: str,
        key: str,
        *,
        parent: Any = None,
        fallback_keys: Optional[str] = None,
        required: bool = True,
    ) -> bool:
        """คลิกปุ่ม ถ้าหา control ไม่เจอให้ส่ง hotkey แทน"""
        ctrl = self._find(group, key, parent=parent, required=False)
        if ctrl is not None:
            try:
                ctrl.click_input()
                log.info("คลิกปุ่ม %s.%s", group, key)
                self._pause("click")
                return True
            except Exception as exc:
                log.warning("คลิก %s.%s ไม่สำเร็จ (%s) — ลอง hotkey", group, key, exc)

        if fallback_keys:
            log.info("ใช้ hotkey แทนปุ่ม %s.%s -> %s", group, key, fallback_keys)
            self._focus_main()
            self._keys(fallback_keys, kind="click")
            return True

        if required:
            raise ElementNotFound(f"คลิก {group}.{key} ไม่ได้ และไม่มี fallback key")
        return False

    def _type_text(self, ctrl: Any, text: str, *, label: str = "") -> None:
        """
        พิมพ์ข้อความลง field

        ลำดับความพยายาม:
          1. set_edit_text / set_text  (เร็วและรองรับไทย 100%)
          2. clipboard + Ctrl+V        (FoxPro รับ paste ได้)
          3. type_keys                 (ASCII เท่านั้น)
        """
        method = self.settings["text_input_method"]
        label = label or text

        if ctrl is not None and method in ("auto", "set_text"):
            for setter in ("set_edit_text", "set_text"):
                fn: Optional[Callable[..., Any]] = getattr(ctrl, setter, None)
                if fn is None:
                    continue
                try:
                    fn(text)
                    log.info("กรอก %s = %r (%s)", label, text, setter)
                    self._pause("field")
                    return
                except Exception as exc:
                    log.debug("%s ล้มเหลว: %s", setter, exc)

        # --- clipboard ---
        if method in ("auto", "set_text", "clipboard") or not is_ascii(text):
            if pyperclip is not None:
                try:
                    pyperclip.copy(text)
                    self._pause("keystroke")
                    if ctrl is not None:
                        try:
                            ctrl.click_input()
                        except Exception:
                            pass
                    self._keys(self.settings["clear_field_keys"])
                    self._keys("^v")
                    log.info("กรอก %s = %r (clipboard paste)", label, text)
                    self._pause("field")
                    return
                except Exception as exc:
                    log.debug("clipboard ล้มเหลว: %s", exc)
            elif not is_ascii(text):
                raise ExpressError(
                    f"ข้อความ {label!r} เป็นภาษาไทยแต่ไม่มี pyperclip — "
                    "pip install pyperclip (type_keys ส่งภาษาไทยไม่ได้)"
                )

        # --- type_keys ---
        if not is_ascii(text):
            raise ExpressError(f"พิมพ์ {label!r} ไม่ได้: type_keys ไม่รองรับภาษาไทย")
        self._keys(escape_type_keys(text), kind="field",
                   target=ctrl if ctrl is not None else None)
        log.info("กรอก %s = %r (type_keys)", label, text)

    def _fill_field(
        self,
        group: str,
        key: str,
        value: str,
        *,
        after: str = "{TAB}",
        label: str = "",
    ) -> None:
        """กรอก 1 field แล้วปิดท้ายด้วย TAB/ENTER — ใช้ pattern เดียวกันทุกช่อง"""
        ctrl = self._find(group, key, required=False)
        if ctrl is None:
            # keyboard mode: cursor อยู่ที่ช่องนี้อยู่แล้วจาก TAB ก่อนหน้า
            self._focus_main()
        self._type_text(ctrl, value, label=label or f"{group}.{key}")
        if after:
            self._keys(after, kind="field")

    def _skip_field(self, label: str, count: int = 1) -> None:
        """ข้าม field ด้วย TAB พร้อม log ว่าข้ามอะไร (ไล่ debug ลำดับ TAB ได้)"""
        log.info("  [%s] ข้าม (TAB x%d)", label, count)
        for _ in range(count):
            self._keys("{TAB}", kind="field")

    def _date(self, value: Any) -> str:
        """แปลงวันที่ตาม setting ของ worker"""
        return to_express_date(
            value,
            buddhist=self.settings["use_buddhist_era"],
            fmt=self.settings["date_format"],
        )

    def _screenshot(self, name: str = "error_screenshot.png") -> Optional[str]:
        """capture หน้าต่างที่ active อยู่ — ถ้า capture ไม่ได้ก็ไม่ให้พังซ้ำ"""
        out_dir = resolve_path(self.settings["screenshot_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        prefix = f"{self.DOC_PREFIX.lower()}_" if self.DOC_PREFIX else ""
        targets = [out_dir / f"{prefix}{name}",
                   out_dir / f"{prefix}{Path(name).stem}_{stamp}.png"]

        win = None
        for candidate in (self._active_dialog(), self.main):
            if candidate is not None:
                win = candidate
                break
        if win is None:
            log.warning("ไม่มีหน้าต่างให้ capture")
            return None

        try:
            img = win.capture_as_image()
            for path in targets:
                img.save(str(path))
            log.error("บันทึก screenshot -> %s", targets[0])
            return str(targets[0])
        except Exception as exc:
            log.warning("capture screenshot ไม่สำเร็จ: %s", exc)
            return None

    # -------------------------------------------------------------- dialogs

    def _top_level_windows(self) -> list[Any]:
        """
        รวบรวม top-level window ทั้งหมดของ process Express

        scan ทั้ง uia และ win32 เพราะ popup ของ FoxPro บางตัวโผล่ใน backend
        เดียวเท่านั้น (คลาส #32770 มักเห็นจาก win32)
        """
        found: list[Any] = []
        seen: set[int] = set()
        if self.pid is None:
            return found

        for backend in ("uia", "win32"):
            try:
                for win in Desktop(backend=backend).windows(process=self.pid,
                                                            visible_only=True):
                    try:
                        handle = win.handle
                    except Exception:
                        continue
                    if handle in seen:
                        continue
                    seen.add(handle)
                    found.append(win)
            except Exception as exc:
                log.debug("enumerate window (%s) ล้มเหลว: %s", backend, exc)
        return found

    def _remember_window(self, win: Any) -> None:
        """ขึ้นทะเบียนหน้าต่างว่าไม่ใช่ popup — กัน handle_dialogs() เข้าใจผิด"""
        try:
            self.known_handles.add(win.handle)
        except Exception:
            pass

    @contextmanager
    def ignoring_window(self, win: Any):
        """
        ระหว่างบล็อกนี้ ไม่นับ win เป็น popup แต่พอออกจากบล็อกก็นับตามปกติ

        ใช้กับ "หน้าต่างงาน" ที่เปิดค้างไว้ระหว่างกรอกข้อมูล เช่นหน้าต่างแก้ไข
        รายการสินค้า — ถ้าไม่กันไว้ handle_dialogs() จะเห็นมันเป็น popup แล้ว
        กด ENTER ปิดทิ้งกลางคัน แต่ก็ต้องไม่จำถาวร เพราะ Windows เอา handle
        กลับมาใช้ซ้ำได้ ถ้าจำถาวรอาจพลาด popup จริงที่มา handle เดียวกันทีหลัง
        """
        handle = None
        try:
            handle = win.handle if win is not None else None
        except Exception:
            handle = None

        added = handle is not None and handle not in self.known_handles
        if added:
            self.known_handles.add(handle)
        try:
            yield win
        finally:
            if added:
                self.known_handles.discard(handle)

    def _active_dialog(self) -> Optional[Any]:
        """หา popup ที่ยังเปิดอยู่ (window ของ Express ที่ไม่อยู่ในทะเบียน)"""
        skip = set(self.known_handles)
        try:
            if self.main is not None:
                skip.add(self.main.handle)
        except Exception:
            pass

        for win in self._top_level_windows():
            try:
                if win.handle in skip:
                    continue
                if not win.is_visible():
                    continue
                # หน้าต่างเปล่า/ซ่อน ไม่นับเป็น dialog
                rect = win.rectangle()
                if rect.width() < 60 or rect.height() < 40:
                    continue
                return win
            except Exception:
                continue
        return None

    @staticmethod
    def _read_dialog_text(dlg: Any) -> str:
        """ดึงข้อความทั้งหมดใน popup มาต่อกัน เพื่อ log และ match กับ dialog rules"""
        parts: list[str] = []
        try:
            title = dlg.window_text()
            if title:
                parts.append(title)
        except Exception:
            pass
        for kwargs in ({"control_type": "Text"}, {"class_name": "Static"}):
            try:
                for child in dlg.descendants(**kwargs):
                    try:
                        txt = child.window_text()
                    except Exception:
                        continue
                    if txt and txt not in parts:
                        parts.append(txt)
            except Exception:
                continue
        return " | ".join(parts).strip()

    def _decide_dialog_action(self, message: str) -> tuple[str, Optional[str]]:
        """คืน (action, keys) — keys คือคีย์ลัดสำรองที่ตั้งไว้ใน config ของกฎนั้น"""
        for rule in self.dialog_rules:
            pattern, action = rule[0], rule[1]
            keys = rule[2] if len(rule) > 2 else None
            if re.search(pattern, message, re.IGNORECASE):
                log.info("popup ตรงกฎ %r -> %s%s", pattern, action,
                         f" (คีย์สำรอง {keys!r})" if keys else "")
                return action, keys
        return DEFAULT_DIALOG_ACTION, None

    def _choose_in_dialog(self, dlg: Any, label: str,
                          keys: Optional[str] = None) -> bool:
        """เลือกตัวเลือกใน popup ที่ 'ถามให้เลือก' ไม่ใช่แค่ 'ถามให้ยืนยัน'

        เช่น ตอนเซฟใบขายบริการ Express จะถามประเภทภาษีขาย ซึ่งการกดตกลงเฉย ๆ
        จะได้ค่า default (เกณฑ์สิทธิ) แทนที่จะเป็นเกณฑ์เงินสด — ผิดทั้งใบและ
        ต้องไปแก้ที่ระบบภาษีทีหลัง จึงต้องเลือกให้ตรงก่อนค่อยกดตกลง

        คืน True เมื่อคลิกตัวเลือกได้จริง — คืน False ให้ผู้เรียกตัดสินใจต่อ
        เพราะการ 'เลือกไม่ได้แต่กดตกลงไปเลย' อันตรายกว่าการหยุด
        """
        for control_type in ("RadioButton", "ListItem", "Button", "CheckBox", "Text"):
            try:
                option = dlg.child_window(title_re=f".*{re.escape(label)}.*",
                                          control_type=control_type)
                if option.exists(timeout=0.5):
                    option.wrapper_object().click_input()
                    log.info("เลือก %r ใน popup (%s)", label, control_type)
                    self._pause("click")
                    return True
            except Exception:
                continue

        # UIA มองไม่เห็นตัวเลือก — เป็นเรื่องปกติของ FoxPro ที่วาด popup เอง
        # ใช้คีย์สำรองได้ แต่ต้องเป็นคีย์ที่ "คนไปจดมาจากหน้าจอจริง" แล้วใส่ไว้ใน
        # config เท่านั้น ไม่ใช่ให้โค้ดเดาลำดับตัวเลือกเอง เพราะเดาผิด = เลือกผิด
        # แบบเงียบ ๆ ซึ่งบนหน้าบริการแปลว่าลงบัญชีผิดเกณฑ์ภาษี
        if keys:
            log.warning("UIA ไม่เห็นตัวเลือก %r — ใช้คีย์สำรองจาก config: %r", label, keys)
            try:
                dlg.set_focus()
            except Exception:
                pass
            self._keys(keys, kind="click")
            self._pause("click")
            # ยืนยันไม่ได้ว่าเลือกถูกจริง จึงบันทึกไว้ให้ตรวจย้อนหลังได้เสมอ
            self.dialog_log.append(
                f"[choose-by-keys] {label!r} ด้วยคีย์ {keys!r} — ยังไม่ได้ยืนยันผลจากหน้าจอ"
            )
            return True

        log.error("หาตัวเลือก %r ใน popup ไม่เจอ และไม่มีคีย์สำรองใน config", label)
        return False

    def _press_dialog_button(self, dlg: Any, names: Iterable[str],
                             fallback_key: str) -> bool:
        """คลิกปุ่มใน popup ตามชื่อ ถ้าไม่เจอปุ่มก็ส่งคีย์แทน"""
        for name in names:
            try:
                btn = dlg.child_window(title=name, control_type="Button")
                if btn.exists(timeout=0.5):
                    btn.wrapper_object().click_input()
                    self._pause("click")
                    return True
            except Exception:
                continue
        # ไม่มีปุ่มที่ UIA มองเห็น -> FoxPro ปกติ ใช้คีย์
        try:
            dlg.set_focus()
        except Exception:
            pass
        self._keys(fallback_key, kind="click")
        return True

    def handle_dialogs(self, *, max_rounds: Optional[int] = None,
                       context: str = "") -> list[str]:
        """
        เคลียร์ popup ที่ค้างอยู่ทั้งหมด แบบวนซ้ำจนกว่าจะไม่มี

        คืน list ข้อความ popup ที่เจอ (เก็บไว้ audit ด้วย)
        วนแบบมีเพดานเสมอ — recursive ไม่จำกัดคือทางลัดสู่ infinite loop
        """
        max_rounds = max_rounds or self.settings["max_dialog_rounds"]
        messages: list[str] = []

        for round_no in range(1, max_rounds + 1):
            dlg = self._active_dialog()
            if dlg is None:
                if messages:
                    log.info("เคลียร์ popup ครบ %d ตัว%s", len(messages),
                             f" ({context})" if context else "")
                return messages

            message = self._read_dialog_text(dlg) or "(อ่านข้อความไม่ได้)"
            log.warning("POPUP #%d%s: %s", round_no,
                        f" [{context}]" if context else "", message)
            messages.append(message)
            self.dialog_log.append(message)

            action, keys = self._decide_dialog_action(message)
            if action.startswith(CHOOSE_PREFIX):
                label = action[len(CHOOSE_PREFIX):].strip()
                if not self._choose_in_dialog(dlg, label, keys):
                    # กดตกลงทั้งที่เลือกไม่ได้ = ยอมรับค่า default เงียบ ๆ
                    # ซึ่งสำหรับ popup ประเภทนี้แปลว่าเอกสารผิดประเภทไปแล้ว
                    raise ExpressError(
                        f"popup ขอให้เลือก {label!r} แต่หาตัวเลือกไม่เจอ: {message} "
                        "— หยุดงานนี้ ให้คนไปเลือกเอง ดีกว่าปล่อยให้ระบบใช้ค่า default "
                        "(ถ้ารู้คีย์ลัดของตัวเลือกแล้ว ใส่ \"keys\" ในกฎที่ express_forms.json)"
                    )
                self._press_dialog_button(dlg, ACCEPT_BUTTON_NAMES, "{ENTER}")
            elif action == "decline":
                self._press_dialog_button(dlg, DECLINE_BUTTON_NAMES, "{ESC}")
            else:
                self._press_dialog_button(dlg, ACCEPT_BUTTON_NAMES, "{ENTER}")

            self._pause("window")

            # "abort" = Express ถามยืนยันการยกเลิกรายการ ทั้งที่เราไม่ได้สั่งยกเลิก
            # แปลว่าโฟลว์หลุดไปแล้ว ปิด popup แล้วหยุด ไม่เดินต่อ
            # (ถ้าเดินต่อจะกรอกข้อมูลลงฟอร์มที่ถูกล้างไปแล้ว)
            if action == "abort":
                raise ExpressError(
                    f"Express ถามยืนยันการยกเลิกรายการกลางคัน: {message} "
                    "— หยุดงานนี้ ไม่เดินโฟลว์ต่อ"
                )

            # popup เรื่องเอกสารซ้ำ = อันตรายที่สุด หยุดทันที ห้าม retry
            if re.search(r"ซ้ำ|มีอยู่แล้ว|duplicate", message, re.IGNORECASE):
                raise DuplicateDocumentWarning(
                    f"Express แจ้งว่าเอกสารซ้ำ: {message} — "
                    "ต้องให้คนตรวจก่อน ห้าม retry อัตโนมัติ"
                )

        raise ExpressError(
            f"เคลียร์ popup ไม่จบใน {max_rounds} รอบ — น่าจะมี popup วนซ้ำ "
            f"(ข้อความล่าสุด: {messages[-1] if messages else 'N/A'})"
        )

    # ------------------------------------------------------------- lifecycle

    def start_application(self) -> Any:
        """
        ถ้า Express เปิดอยู่แล้ว -> connect + set_focus
        ถ้ายังไม่เปิด          -> launch จาก exe_path
        """
        if Application is None:
            raise ExpressError(
                "ยังไม่ได้ติดตั้ง pywinauto — รัน: pip install -r requirements.txt"
            )

        title_re = self.elements["main_window"]["title_re"]
        log.info("STEP 1: มองหาหน้าต่าง Express ที่เปิดอยู่ (title_re=%s)", title_re)

        try:
            existing = Desktop(backend="uia").window(title_re=title_re,
                                                     visible_only=True)
            if existing.exists(timeout=2):
                self.pid = existing.process_id()
                self.app = Application(backend="uia").connect(process=self.pid)
                log.info("เจอ Express ที่เปิดอยู่แล้ว (pid=%s) — connect", self.pid)
            else:
                raise PWAElementNotFound("no existing window")
        except Exception:
            if self.settings.get("attach_only"):
                raise ExpressError(
                    f"หาหน้าต่าง Express ที่ตรงกับ {title_re!r} ไม่เจอ "
                    "(โหมด attach-only จึงไม่เปิดโปรแกรมใหม่ให้)\n"
                    "  - เปิด Express แล้ว login ค้างไว้ก่อนรันสคริปต์\n"
                    "  - ถ้าเปิดอยู่แล้วแต่ยังหาไม่เจอ แปลว่า title_re ยังไม่ตรงกับ "
                    "ชื่อหน้าต่างจริง แก้ได้ที่ express_elements.json -> main_window.title_re"
                ) from None

            exe = self.settings["exe_path"]
            log.info("ไม่พบ Express ที่เปิดอยู่ — เปิดใหม่จาก %s", exe)
            if not Path(exe).exists():
                raise ExpressError(
                    f"ไม่พบไฟล์ {exe} — แก้ settings['exe_path'] ให้ตรงกับเครื่องนี้"
                )
            self.app = Application(backend="uia").start(
                f'"{exe}"',
                work_dir=self.settings["work_dir"] or str(Path(exe).parent),
                timeout=self.settings["launch_timeout"],
            )
            self.pid = self.app.process
            self._pause("window", factor=3)

        self.main = self.app.window(title_re=title_re)
        self.main.wait("exists visible ready", timeout=self.settings["window_timeout"])
        self.main = self.main.wrapper_object()

        try:
            self.app_win32 = Application(backend="win32").connect(process=self.pid)
        except Exception as exc:
            log.debug("connect backend win32 ไม่ได้ (%s) — ไม่เป็นไร", exc)

        self._remember_window(self.main)
        self._focus_main()
        try:
            self.main.maximize()
        except Exception:
            pass
        log.info("พร้อมใช้งาน: %r (pid=%s)", self.main.window_text(), self.pid)
        return self.main

    def login(self, *, skip_if_absent: bool = True) -> bool:
        """
        กรอก username / password / บริษัท แล้วกดตกลง

        คืน False ถ้าไม่เจอหน้า login (แปลว่า Express login ค้างไว้อยู่แล้ว)
        """
        cfg = self.elements["login_window"]
        log.info("STEP 2: ตรวจหาหน้าต่าง login")

        login_win = None
        try:
            candidate = Desktop(backend="uia").window(title_re=cfg["title_re"])
            if candidate.exists(timeout=self.settings["dialog_timeout"]):
                login_win = candidate.wrapper_object()
        except Exception:
            login_win = None

        if login_win is None:
            if skip_if_absent:
                log.info("ไม่พบหน้า login — ถือว่า login ค้างไว้แล้ว ข้ามขั้นตอนนี้")
                return False
            raise ElementNotFound("ไม่พบหน้าต่าง login")

        try:
            login_win.set_focus()
        except Exception:
            pass
        self._pause("window")

        # --- username ---
        user_ctrl = self._find("login_window", "txt_username",
                               parent=login_win, required=False)
        if user_ctrl is not None:
            self._type_text(user_ctrl, self.username, label="username")
        else:
            # keyboard fallback: cursor ปกติอยู่ช่องแรกอยู่แล้ว
            log.info("login แบบ keyboard: พิมพ์ username ที่ช่องแรก")
            self._keys(self.settings["clear_field_keys"])
            self._type_text(None, self.username, label="username")
        self._keys("{TAB}")

        # --- password ---
        pwd_ctrl = self._find("login_window", "txt_password",
                              parent=login_win, required=False)
        self._type_text(pwd_ctrl, self.password, label="password(***)")
        self._keys("{TAB}")

        # --- บริษัท/สาขา ---
        if self.company:
            cmb = self._find("login_window", "cmb_company",
                             parent=login_win, required=False)
            if cmb is not None:
                try:
                    cmb.select(self.company)
                    log.info("เลือกบริษัท %s", self.company)
                except Exception:
                    self._type_text(cmb, self.company, label="company")
            else:
                self._type_text(None, self.company, label="company")
            self._keys("{TAB}")

        log.info("กดปุ่มตกลงเพื่อเข้าระบบ")
        self._click("login_window", "btn_submit", parent=login_win,
                    fallback_keys="{ENTER}", required=False)
        self._pause("window", factor=3)
        self.handle_dialogs(context="หลัง login")

        # หลัง login หน้าต่างหลักอาจถูกสร้างใหม่ -> ผูก main window อีกรอบ
        self.main = self.app.window(
            title_re=self.elements["main_window"]["title_re"])
        self.main.wait("exists visible ready", timeout=self.settings["window_timeout"])
        self.main = self.main.wrapper_object()
        self._remember_window(self.main)
        self._focus_main()
        log.info("login สำเร็จ")
        return True

    def navigate(self) -> Any:
        """
        เข้าเมนูของเอกสารชนิดนี้ตาม MENU_KEYS

        ลองตามลำดับ: menu item ของ UIA -> ลำดับคีย์ Alt+เลขข้อ
        """
        # ลำดับคีย์เมนูเป็นค่าที่ต้องปรับหน้างานบ่อยที่สุด (Alt ของเมนูไทยเดายาก)
        # จึง override ได้จาก settings โดยไม่ต้องแก้โค้ด
        menu_keys = tuple(self.settings.get("menu_keys") or self.MENU_KEYS)
        if not menu_keys:
            raise ExpressError(f"{type(self).__name__} ไม่ได้กำหนด MENU_KEYS")

        log.info("STEP 3: เข้าเมนู %s (%s)", self.DOC_NAME,
                 self.MENU_LABEL or " -> ".join(menu_keys))
        self._focus_main()

        navigated = False

        # (1) menu item จริง ๆ ถ้า UIA มองเห็น
        chain = self.elements.get("menu_chain", {}).get("items")
        if chain:
            try:
                for spec_key in chain:
                    item = self._find("menu_chain", spec_key, required=False)
                    if item is None:
                        raise ElementNotFound(f"menu_chain.{spec_key}")
                    item.click_input()
                    self._pause("menu")
                navigated = True
                log.info("เข้าเมนูผ่าน menu item สำเร็จ")
            except Exception as exc:
                log.warning("คลิกเมนูไม่สำเร็จ (%s) — เปลี่ยนไปใช้ hotkey", exc)

        # (2) ลำดับคีย์ (วิธีหลักสำหรับ FoxPro)
        if not navigated:
            log.info("ใช้ keyboard: %s", " -> ".join(menu_keys))
            for key in menu_keys:
                self._keys(key, kind="menu")

        self._pause("window", factor=2)
        self.handle_dialogs(context=f"หลังเปิดเมนู {self.DOC_PREFIX}")

        # ยืนยันว่าหน้าต่างเอกสารขึ้นจริง
        title_re = self.elements.get(self.WINDOW_KEY, {}).get("title_re")
        if not title_re:
            return self.main
        try:
            win = self.app.window(title_re=title_re)
            win.wait("exists visible", timeout=self.settings["window_timeout"])
            self.main = win.wrapper_object()
            self._remember_window(self.main)
            self._focus_main()
            log.info("เปิดหน้าต่าง %r แล้ว", self.main.window_text())
        except Exception:
            # FoxPro มัก render หน้าจอนี้ใน window เดิม ไม่ได้เปิด window ใหม่
            log.warning(
                "ไม่เจอ window ชื่อตรงกับ %s — น่าจะวาดในหน้าต่างเดิม (ปกติของ FoxPro) "
                "ควร capture screenshot ยืนยันด้วยตาก่อนใช้งานจริง", title_re)
            self._screenshot(f"navigate_{self.DOC_PREFIX.lower()}.png")
        return self.main

    # ------------------------------------------------------------ main flow

    def validate(self, data: dict[str, Any]) -> None:
        """
        ตรวจข้อมูลก่อนแตะ Express — subclass override เพื่อเพิ่มกฎของตัวเอง

        ตรวจให้ครบ "ก่อน" เริ่มกรอก ดีกว่าไปพังกลางฟอร์มแล้วต้อง abort
        เพราะเอกสารที่กรอกค้างครึ่งใบคือสถานะที่กู้ยาก
        """
        if not data.get("date"):
            raise ValidationError("ต้องระบุ data['date']")

    def create_document(self, data: dict[str, Any]) -> str:
        """
        template method: ตรวจ -> ส่วนหัว -> รายการ -> บันทึก -> คืนเลขเอกสาร

        subclass ไม่ต้อง override ตัวนี้ ให้ implement _header / _items แทน
        """
        key = str(data.get("idempotency_key") or "-")
        log.info("=" * 70)
        log.info("เริ่มสร้างเอกสาร %s (%s) | key=%s", self.DOC_PREFIX, self.DOC_NAME, key)
        log.info("=" * 70)

        self.validate(data)
        self._ledger_check(key)

        try:
            self._header(data)
            self._items(data)
            doc_no = self._save_and_capture()
            self._ledger_record(key, doc_no, data)
            log.info("สำเร็จ: %s No = %s", self.DOC_PREFIX, doc_no)
            return doc_no
        except DuplicateDocumentWarning:
            self._screenshot("error_screenshot.png")
            self.abort_transaction()
            raise
        except Exception as exc:
            log.error("ล้มเหลว: %s: %s", type(exc).__name__, exc)
            log.error(traceback.format_exc())
            self._screenshot("error_screenshot.png")
            self.abort_transaction()
            raise

    # -----------------------------------------------------------------
    # ลำดับ field ของส่วนหัว — ขับด้วย config ไม่ใช่โค้ด
    # -----------------------------------------------------------------
    # ลำดับ TAB คือค่าที่ต้องไปนั่งจดจากหน้าจอจริง และเป็นจุดที่ผิดแล้วเงียบที่สุด
    # (ข้อมูลลงผิดช่องโดยไม่มี error) การเก็บไว้เป็น JSON แปลว่าคนที่ไปหน้างาน
    # แก้ลำดับได้เองโดยไม่ต้องแตะ Python และไม่ต้อง review โค้ดใหม่
    def _run_step(self, step: dict[str, Any], data: dict[str, Any]) -> None:
        action = step.get("do")
        group = step.get("group", "header_fields")
        label = step.get("label", step.get("key", action or "?"))

        if action == "skip":
            self._skip_field(label, count=int(step.get("count", 1)))
            return

        if action == "click":
            self._click(group, step["key"], fallback_keys=step.get("keys"))

        elif action == "fill":
            raw = data.get(step["from"]) if "from" in step else step.get("value")
            if raw in (None, ""):
                if step.get("required"):
                    raise ValidationError(f"ต้องมีค่า {step.get('from')} สำหรับช่อง {label}")
                self._skip_field(label)
                return

            value = self._format_value(raw, step, label)
            log.info("  [%s] %s", label, value)
            self._fill_field(group, step["key"], value,
                             after=step.get("after", "{TAB}"), label=label)

        elif action == "call":
            method = getattr(self, step["method"], None)
            if method is None:
                raise ExpressError(f"form config อ้างถึงเมธอดที่ไม่มี: {step['method']}")
            raw = data.get(step["from"]) if "from" in step else None
            if "from" in step and raw in (None, ""):
                if step.get("required"):
                    raise ValidationError(f"ต้องมีค่า {step['from']}")
                self._skip_field(step.get("else_skip", label))
                return
            method(str(raw)) if "from" in step else method()

        else:
            raise ExpressError(f"form config มี action ที่ไม่รู้จัก: {action!r}")

        if step.get("pause"):
            self._pause(str(step["pause"]))
        if step.get("dialogs"):
            self.handle_dialogs(context=str(step["dialogs"]))

    def _format_value(self, raw: Any, step: dict[str, Any], label: str) -> str:
        kind = step.get("as")
        if kind == "date":
            return self._date(raw)
        if kind == "amount":
            return to_amount(raw, label=label)

        text = str(raw)
        max_len = step.get("max_len")
        if max_len and len(text) > int(max_len):
            # Express ตัดให้เองแบบเงียบ ๆ — ตัดเองแล้ว log จะได้รู้ว่าอะไรหาย
            trimmed = text[: int(max_len)]
            log.warning("%s ยาวเกิน %s ตัว ถูกตัดเป็น %r", label, max_len, trimmed)
            return trimmed
        return text

    def _config_dialog_rules(self) -> list[tuple[str, str]]:
        """อ่านกฎ popup ของเอกสารชนิดนี้จาก express_forms.json

        เก็บไว้ใน config ด้วยเหตุผลเดียวกับลำดับ TAB — ข้อความ popup จริงต้องไปเก็บ
        จากหน้าจอ แล้วคนที่ไปหน้างานควรแก้ได้เองโดยไม่ต้องแตะ Python
        """
        rules: list[tuple[str, str, Optional[str]]] = []
        for entry in self.forms.get("dialog_rules") or []:
            if isinstance(entry, dict) and entry.get("match") and entry.get("action"):
                keys = entry.get("keys")
                rules.append((str(entry["match"]), str(entry["action"]),
                              str(keys) if keys else None))
            elif isinstance(entry, (list, tuple)) and len(entry) >= 2:
                keys = entry[2] if len(entry) > 2 else None
                rules.append((str(entry[0]), str(entry[1]), str(keys) if keys else None))
            else:
                log.warning("ข้าม dialog rule ที่รูปแบบไม่ถูก: %r", entry)
        return rules

    def header_steps(self) -> list[dict[str, Any]]:
        return list(self.forms.get("header") or [])

    def _header(self, data: dict[str, Any]) -> None:
        steps = self.header_steps()
        if not steps:
            raise NotImplementedError(
                f"ไม่มีลำดับ field ของ {self.DOC_PREFIX} — เพิ่มใน express_forms.json "
                "หรือ implement _header() เอง"
            )
        log.info("STEP 4: กรอกส่วนหัวเอกสาร (%d ขั้น จาก form config)", len(steps))
        self._focus_main()
        for index, step in enumerate(steps, 1):
            log.debug("  step %d/%d: %s", index, len(steps), step)
            self._run_step(step, data)
        self.handle_dialogs(context="จบส่วนหัว")
        log.info("ส่วนหัวเสร็จ")

    def _items(self, data: dict[str, Any]) -> None:
        raise NotImplementedError("subclass ต้อง implement _items()")

    def _select_row_in_grid(self, grid: Any, needle: str,
                            *, double_click: bool = False) -> bool:
        """
        หาแถวใน grid ที่มีข้อความ needle แล้วคลิก

        คืน False ถ้าอ่าน grid ไม่ได้ (FoxPro grid มักไม่โผล่ใน UIA) —
        ตัวเรียกต้องมี fallback แบบ keyboard เสมอ
        """
        if grid is None:
            return False
        try:
            rows = grid.children()
        except Exception as exc:
            log.debug("อ่านแถวใน grid ไม่ได้: %s", exc)
            return False

        for idx, row in enumerate(rows):
            try:
                texts = [row.window_text()] + [c.window_text() for c in row.children()]
            except Exception:
                continue
            blob = " ".join(t for t in texts if t)
            if needle.lower() in blob.lower():
                try:
                    if double_click:
                        row.double_click_input()
                    else:
                        row.click_input()
                    self._pause("click")
                    log.info("  เลือกแถวที่ %d: %s", idx, blob[:80])
                    return True
                except Exception as exc:
                    log.debug("คลิกแถว %d ไม่สำเร็จ: %s", idx, exc)
                    return False

        log.warning("  ไม่เจอแถวที่ตรงกับ %r ใน grid (%d แถว)", needle, len(rows))
        return False

    def _save_and_capture(self) -> str:
        """กดบันทึก เคลียร์ popup ทั้งหมด แล้วอ่านเลขเอกสารที่ระบบ gen"""
        log.info("STEP 6: บันทึกเอกสาร %s", self.DOC_PREFIX)

        if self.settings["dry_run"]:
            log.warning("dry_run=True — ข้ามการกดบันทึก ไม่มีเอกสารถูกสร้าง")
            self._screenshot("dry_run_before_save.png")
            return "DRY-RUN"

        self._focus_main()
        self._click("footer_actions", "btn_save", fallback_keys="{F9}")
        self._pause("save")

        messages = self.handle_dialogs(context="ตอนบันทึก")
        if messages:
            log.info("popup ระหว่างบันทึกทั้งหมด %d ตัว", len(messages))
        self._pause("save")

        doc_no = self._read_generated_doc_no()
        if not doc_no:
            # อ่านเลขไม่ได้ = **ห้ามสรุปว่าล้มเหลว** เอกสารอาจบันทึกไปแล้ว
            self._screenshot("saved_but_no_number.png")
            raise ExpressError(
                f"บันทึกแล้วแต่อ่านเลขที่ {self.DOC_PREFIX} ไม่ได้ — ห้าม retry อัตโนมัติ "
                "เพราะเอกสารอาจถูกสร้างไปแล้ว ให้ตรวจสอบจาก .DBF หรือหน้าจอ Express ก่อน"
            )
        return doc_no

    def _read_generated_doc_no(self) -> Optional[str]:
        """อ่านเลขเอกสารที่ Express run ให้ จากช่องเลขที่เอกสาร"""
        ctrl = self._find("header_fields", "txt_doc_no", required=False)
        raw = None
        if ctrl is not None:
            for getter in ("get_value", "window_text", "legacy_properties"):
                try:
                    fn = getattr(ctrl, getter, None)
                    if fn is None:
                        continue
                    val = fn()
                    if isinstance(val, dict):
                        val = val.get("Value")
                    if val:
                        raw = str(val).strip()
                        break
                except Exception:
                    continue

        if not raw:
            log.warning("อ่านเลขที่เอกสารจาก control ไม่ได้ "
                        "— แนะนำให้ verify จาก .DBF แทน (ดู verify_in_dbf)")
            return None

        prefix = self.DOC_PREFIX or r"[A-Z]{2}"
        match = re.search(rf"({prefix}[-\s]?\d+[-/]?\d*)", raw, re.IGNORECASE)
        doc_no = match.group(1) if match else raw
        log.info("อ่านเลขที่เอกสารได้: %s", doc_no)
        return doc_no

    # ------------------------------------------------------------- recovery

    def abort_transaction(self) -> None:
        """
        เคาะ ESC ออกจากรายการที่ค้าง เพื่อไม่ให้ Express ล็อกหน้าจอทิ้งไว้

        ต้องไม่ throw ซ้ำ — ถูกเรียกจาก except block เสมอ
        """
        log.warning("กำลัง abort: ส่ง ESC %d ครั้งเพื่อออกจากรายการ",
                    self.settings["esc_count"])
        try:
            self._focus_main()
            for i in range(self.settings["esc_count"]):
                try:
                    self._keys("{ESC}", kind="click")
                except Exception:
                    pass
                # Express มักถาม "ต้องการยกเลิกรายการนี้หรือไม่" -> ตอบตกลง
                try:
                    dlg = self._active_dialog()
                    if dlg is not None:
                        msg = self._read_dialog_text(dlg)
                        log.warning("  popup ตอน abort #%d: %s", i + 1, msg)
                        self._press_dialog_button(dlg, ACCEPT_BUTTON_NAMES, "{ENTER}")
                        self._pause("window")
                except Exception:
                    pass
            log.warning("abort เสร็จ — ตรวจหน้าจอ Express ด้วยตาก่อนรันงานถัดไป")
        except Exception as exc:
            log.error("abort ไม่สำเร็จ: %s (ต้องเข้าไปเคลียร์ด้วยมือ)", exc)

    def close(self, *, kill: bool = False) -> None:
        """ปิดการเชื่อมต่อ (default ไม่ปิด Express ทิ้ง)"""
        if kill and self.app is not None:
            try:
                self.app.kill(soft=True)
                log.info("ปิด Express แล้ว")
            except Exception as exc:
                log.warning("ปิด Express ไม่สำเร็จ: %s", exc)
        self.app = self.app_win32 = self.main = None

    # -------------------------------------------------------- idempotency

    # ทะเบียนนี้คือด่านกัน "เอกสารซ้ำ" ซึ่งเป็นความเสียหายที่แก้คืนยากที่สุด
    # ของงานนี้ (AP / สต็อก / VAT เบิ้ล) หลักการ: 1 key ต่อ 1 ชนิดเอกสาร =
    # 1 เอกสารตลอดกาล ถ้าเคยสำเร็จแล้ว ห้ามรันซ้ำไม่ว่ากรณีใด
    #
    # key ถูก namespace ด้วย DOC_PREFIX เพื่อให้ RR กับ GR ที่อ้าง PO/บิลเดียวกัน
    # ไม่ชนกันเอง
    #
    # ข้อจำกัดที่ต้องรู้: ทะเบียนเป็นไฟล์ในเครื่อง จึงกันซ้ำได้เฉพาะ worker
    # ตัวเดียวบนเครื่องเดียว ถ้าจะรันหลาย worker ต้องย้ายไป DB กลาง

    def _ledger_path(self) -> Path:
        return resolve_path(self.settings["ledger_file"])

    def _ledger_key(self, key: str) -> str:
        return f"{self.DOC_PREFIX}:{key}"

    def _ledger_load(self) -> dict[str, Any]:
        path = self._ledger_path()
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            # อ่านทะเบียนไม่ได้ = กันซ้ำไม่ได้ ต้องหยุด ไม่ใช่เดินต่อแบบไม่มีด่าน
            raise ExpressError(
                f"อ่านทะเบียน idempotency ({path}) ไม่ได้: {exc} "
                "— หยุดไว้ก่อน เพราะรันต่อโดยไม่มีด่านกันซ้ำเสี่ยงสร้างเอกสารซ้ำ"
            ) from exc

    def _ledger_check(self, key: str) -> None:
        """ตรวจว่า key นี้เคยสร้างเอกสารสำเร็จไปแล้วหรือยัง"""
        if not key or key == "-":
            log.warning("ไม่ได้ส่ง idempotency_key มา — ไม่มีด่านกันเอกสารซ้ำในรอบนี้")
            return
        existing = self._ledger_load().get(self._ledger_key(key))
        if existing:
            raise DuplicateDocumentWarning(
                f"idempotency_key {key!r} ({self.DOC_PREFIX}) เคยสร้างเอกสาร "
                f"{existing.get('doc_no')} ไปแล้วเมื่อ {existing.get('at')} "
                f"— ปฏิเสธการรันซ้ำ (ถ้ายืนยันว่าต้องสร้างใหม่จริง "
                f"ให้ลบ key นี้ออกจาก {self._ledger_path()})"
            )

    def _ledger_record(self, key: str, doc_no: str, data: dict[str, Any]) -> None:
        """บันทึกว่า key นี้สำเร็จแล้ว — เขียนแบบ atomic กันไฟล์พังกลางคัน"""
        if not key or key == "-" or doc_no == "DRY-RUN":
            return
        path = self._ledger_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        ledger = self._ledger_load()
        ledger[self._ledger_key(key)] = {
            "doc_type": self.DOC_PREFIX,
            "doc_no": doc_no,
            "at": dt.datetime.now().isoformat(timespec="seconds"),
            "supplier": data.get("supplier_code"),
            "ref_doc": data.get("po_number") or data.get("ref_rr_no"),
            "bill_no": data.get("bill_no") or data.get("debit_note_no"),
        }
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(ledger, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        tmp.replace(path)
        log.info("บันทึกทะเบียน idempotency: %s -> %s", self._ledger_key(key), doc_no)

    # ------------------------------------------------------- verification

    @staticmethod
    def verify_in_dbf(dbf_path: str, doc_no: str, field: str = "DOCNO") -> bool:
        """
        ตรวจว่าเอกสารถูกเขียนลง .DBF จริง (อ่านอย่างเดียว ไม่แตะไฟล์)

        นี่คือวิธียืนยันที่เชื่อถือได้กว่าการอ่านเลขจากหน้าจอ และเป็นด่านกัน
        เอกสารซ้ำก่อน retry ทุกครั้ง

        ต้อง pip install dbfread
        """
        try:
            from dbfread import DBF
        except ImportError as exc:
            raise ExpressError("ต้องติดตั้ง dbfread ก่อน: pip install dbfread") from exc

        table = DBF(dbf_path, encoding="cp874", load=False)
        needle = doc_no.strip().upper()
        for record in table:
            value = str(record.get(field, "")).strip().upper()
            if value == needle:
                log.info("verify_in_dbf: เจอ %s ใน %s", doc_no, dbf_path)
                return True
        log.warning("verify_in_dbf: ไม่เจอ %s ใน %s", doc_no, dbf_path)
        return False


# =============================================================================
# CLI ร่วม
# =============================================================================


def build_base_arg_parser(description: str, epilog: str = "") -> argparse.ArgumentParser:
    """argument ที่ worker ทุกตัวใช้เหมือนกัน"""
    p = argparse.ArgumentParser(
        description=description,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=epilog,
    )
    p.add_argument("--guide", action="store_true",
                   help="พิมพ์คู่มือหา selector ด้วย Accessibility Insights แล้วออก")
    p.add_argument("--user", default=os.environ.get("EXPRESS_USER", ""))
    p.add_argument("--password", default=os.environ.get("EXPRESS_PASSWORD", ""))
    p.add_argument("--company", default=os.environ.get("EXPRESS_COMPANY", ""))
    p.add_argument("--exe", default=None, help="path ของ Express.exe")
    p.add_argument("--data", default=None, help="ไฟล์ JSON ของข้อมูลเอกสาร")
    p.add_argument("--strategy", choices=["auto", "control", "keyboard"], default=None)
    p.add_argument("--dry-run", action="store_true",
                   help="ทำทุกขั้นตอนยกเว้นกดบันทึก (ซ้อมได้ปลอดภัย)")
    p.add_argument("--attach-only", action="store_true",
                   help="ห้ามเปิด Express เอง ต้องเปิด+login ค้างไว้ก่อน (แนะนำตอน calibrate)")
    p.add_argument("--verbose", action="store_true", help="log ระดับ DEBUG")
    return p


def settings_from_args(args: argparse.Namespace) -> dict[str, Any]:
    overrides: dict[str, Any] = {}
    if getattr(args, "exe", None):
        overrides["exe_path"] = args.exe
    if getattr(args, "strategy", None):
        overrides["strategy"] = args.strategy
    if getattr(args, "dry_run", False):
        overrides["dry_run"] = True
    if getattr(args, "attach_only", False):
        overrides["attach_only"] = True
    return overrides


def print_accessibility_insights_guide() -> None:
    """พิมพ์ขั้นตอนการหา selector จริงมาเติมใน elements dict"""
    print("""
================================================================================
  วิธีเติมค่าจริงลงใน elements dict  (Accessibility Insights for Windows)
================================================================================

 [1] ติดตั้ง Accessibility Insights for Windows
     https://accessibilityinsights.io/downloads/   (ฟรี จาก Microsoft)

 [2] เปิด Express ค้างไว้ที่หน้าจอที่จะ automate แล้วกด "เพิ่ม" ให้ฟอร์มพร้อมกรอก

 [3] เปิด Accessibility Insights -> โหมด Live Inspect
     กด Ctrl+Alt+H เพื่อ hover ทีละ control แล้วอ่าน panel ขวามือ

 [4] แมปค่าลง dict:

         Accessibility Insights          elements dict
         ------------------------        ------------------------------
         AutomationId .................. "auto_id"
         Name .......................... "name"
         ControlType ................... "control_type"   (Edit / Button / Table)
         ClassName ..................... "class_name"
         (ถ้าซ้ำหลายตัว) ............... "found_index": 0, 1, 2 ...

     ** ปุ่มใน Express มัก มี hotkey ต่อท้ายชื่อ **
     เช่น Name = "บันทึกข้อมูล [F9]" หรือ "เพิ่มข้อมูล (Alt+A)"
     ถ้าใช้ "name" จะเทียบแบบตรงตัวทั้งสตริงแล้วพลาด — ให้ใช้ name_re แทน:
         {"name_re": "^บันทึกข้อมูล.*", "control_type": "Button"}
     (calibrate.py --from-a11y แปลงให้อัตโนมัติ)

 [5] ให้ calibrate.py แปลงและตรวจให้ แทนการพิมพ์ JSON เอง
         ก๊อป property มาวางเป็นไฟล์ props.txt โดยขึ้นหัวข้อว่าเป็น key ไหน:

             # RR footer_actions.btn_save
             ControlType: Button
             Name: บันทึกข้อมูล [F9]

         แล้วรัน:
             python calibrate.py --from-a11y props.txt --write
             python calibrate.py --check

 [6] เป้าหมายที่คุ้มที่สุด 3 อย่าง (เรียงตามความสำคัญ)
       (ก) หน้าต่าง — title/ClassName ของหน้าต่างเอกสารแต่ละใบ
           ทำให้บอทดึงหน้าต่างถูกใบ ไม่สลับจอ
       (ข) popup — ข้อความ + ปุ่ม "ตกลง"/"ยกเลิก" ของกล่องเตือน
           พวกนี้มัก เป็น Standard Windows Dialog ที่ UIA เห็นชัด แม้ตัวฟอร์มจะไม่เห็น
           ได้มาแล้วบอทกดผ่าน popup ได้แม่นยำ ไม่ต้องเดาคีย์
       (ค) ปุ่มคำสั่ง — เพิ่ม / ทำงาน / บันทึก / เครื่องพิมพ์สีเหลือง-แดง

 [7] ลำดับ TAB — ใช้โหมด Tab Stops ของ Accessibility Insights
     กด Tab Stops -> Start recording แล้วไล่กด TAB ในฟอร์มจนครบ
     จะเห็นลำดับเป็นตัวเลขบนหน้าจอ จดแล้วใส่ลง express_forms.json
     (ไม่ต้องแก้ Python) แล้วตรวจด้วย:
         python calibrate.py --check-forms

     ลำดับ TAB ผิด = ข้อมูลลงผิดช่องแบบเงียบ ๆ ไม่มี error ให้เห็น
     จึงเป็นค่าที่ต้องยืนยันกับหน้าจอจริงมากที่สุดในระบบนี้

 [8] ถ้า Accessibility Insights มองไม่เห็นอะไรเลยนอกจากหน้าต่างใหญ่:
     ** นี่คือพฤติกรรมปกติของ Visual FoxPro ** ไม่ใช่ว่าคุณทำผิด
     ทางออก: ปล่อยให้ selector ว่างไว้ (strategy "auto" จะ fallback ไป keyboard เอง)
     สิ่งที่ต้องทำแทนคือทำข้อ [7] ให้แม่น

 [9] เก็บข้อความ popup จริง (สำคัญมาก)
     ทางหลัก: Accessibility Insights -> Event Recorder
       กด Start แล้วสลับไปกดบันทึกเอกสารด้วยมือ 1 ใบ popup ที่เด้งจะถูกบันทึก
     ทางเลือก (ถ้าเครื่องนั้นลง pywinauto ได้):
       python inspect_express_ui.py --watch-dialogs 120 > watch.log
     แล้วแปลงเป็นกฎ:
       python calibrate.py --from-dialogs watch.log
     เอาไปเติมใน COMMON_DIALOG_RULES / EXTRA_DIALOG_RULES แทนการเดา

================================================================================
  ก่อนรันจริง — เช็ค 3 ข้อนี้
================================================================================
  (1) ต่อกับ "บริษัททดลอง" เท่านั้น อย่ายิงใส่ฐานข้อมูลจริง
  (2) รันด้วย --dry-run ก่อนเสมอ (ทำทุกขั้นตอนยกเว้นกดบันทึก)
  (3) ถ้า error หลังกดบันทึก ห้าม retry อัตโนมัติ — เอกสารอาจถูกสร้างไปแล้ว
      ให้เช็ค .DBF ด้วย verify_in_dbf() ก่อนเสมอ
================================================================================
""")


def run_worker_cli(
    worker_cls: type,
    args: argparse.Namespace,
    dummy_data: dict[str, Any],
    create_method: str = "create_document",
) -> int:
    """
    ตัวรัน CLI ที่ worker ทุกตัวใช้ร่วมกัน — จัดการ exit code ให้เป็นมาตรฐาน

    exit codes: 0 สำเร็จ | 1 ล้มเหลว | 2 เอกสารซ้ำ (ต้องให้คนตรวจ) | 3 ข้อมูลไม่ผ่าน
    """
    global log
    log = setup_logging(BASE_SETTINGS["log_file"],
                        logging.DEBUG if args.verbose else logging.INFO)

    overrides = settings_from_args(args)
    data = dummy_data
    if args.data:
        data = json.loads(Path(args.data).read_text(encoding="utf-8"))

    if overrides.get("dry_run", BASE_SETTINGS["dry_run"]):
        log.warning(">>> DRY RUN: จะไม่มีการกดบันทึก เอกสารจะไม่ถูกสร้าง <<<")
    else:
        log.warning(">>> โหมดจริง: เอกสารจะถูกบันทึกเข้า Express <<<")
        log.warning(">>> ยืนยันว่ากำลังต่อกับ 'บริษัททดลอง' ไม่ใช่ฐานข้อมูลจริง <<<")

    worker = None
    try:
        worker = worker_cls(
            username=args.user,
            password=args.password,
            company=args.company,
            settings=overrides,
        )
        worker.elements = load_element_overrides(
            resolve_path("express_elements.json"), worker.elements,
            doc_prefix=getattr(worker_cls, "DOC_PREFIX", None))

        # ตรวจ payload ก่อนเปิด Express — payload พังไม่ควรทำให้ Express ถูกเปิด
        # และ navigate ไปค้างที่ฟอร์มเปล่า (create_document จะตรวจซ้ำอีกรอบ
        # สำหรับคนที่เรียก API ตรง ๆ ไม่ผ่าน CLI)
        worker.validate(data)
        log.info("payload ผ่านการตรวจเบื้องต้น")

        worker.start_application()
        worker.login()
        worker.navigate()
        doc_no = getattr(worker, create_method)(data)
        log.info("#" * 70)
        log.info("เสร็จสมบูรณ์ — เลขที่เอกสาร: %s", doc_no)
        log.info("#" * 70)
        return 0
    except DuplicateDocumentWarning as exc:
        log.error("เอกสารซ้ำ: %s", exc)
        log.error("-> ส่งงานนี้ไป NEEDS_REVIEW ให้คนตรวจ ห้าม retry")
        return 2
    except ValidationError as exc:
        log.error("ข้อมูลไม่ผ่านการตรวจ: %s", exc)
        log.error("-> แก้ payload แล้วค่อยรันใหม่ (ยังไม่ได้แตะ Express)")
        return 3
    except ExpressError as exc:
        log.error("งานล้มเหลว: %s", exc)
        return 1
    except Exception as exc:  # noqa: BLE001
        log.error("error ที่ไม่คาดคิด: %s", exc)
        log.error(traceback.format_exc())
        return 1
    finally:
        if worker is not None:
            worker.close()
