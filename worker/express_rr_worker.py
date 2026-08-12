# -*- coding: utf-8 -*-
"""
express_rr_worker.py
====================
RPA worker สำหรับ Express ERP: **ซื้อเงินเชื่อ (RR)**

เมนู: ซื้อ -> ข้อ 4 ซื้อเงินเชื่อ
(อ้างอิงเอกสารหัวข้อ 3.3 — คนละเลขกับเลขข้อในเมนู Express)

โครงร่วม (login, ค้นหา control, popup, ทะเบียนกันเอกสารซ้ำ ฯลฯ) อยู่ใน
express_base.py ไฟล์นี้เหลือแค่ส่วนที่เป็นของเอกสาร RR จริง ๆ

Python 3.12 | pywinauto | pip install -r requirements.txt
"""

from __future__ import annotations

import sys
from typing import Any, Optional

from express_base import (
    BASE_ELEMENTS,
    BASE_SETTINGS,
    COMMON_DIALOG_RULES,
    ExpressError,
    ExpressWorkerBase,
    ValidationError,
    build_base_arg_parser,
    deep_merge,
    log as base_log,
    print_accessibility_insights_guide,
    resolve_path,
    run_worker_cli,
    setup_logging,
    to_express_date,
)

log = base_log


# =============================================================================
# 1) ELEMENT CONFIGURATION (เฉพาะของ RR)
# =============================================================================
#
# login_window / main_window อยู่ใน express_base.BASE_ELEMENTS แล้ว
#
# วิธีหาค่าจริง: python express_rr_worker.py --guide
# หรือ:          python inspect_express_ui.py --json tree.json
#
# ค่าทั้งหมดข้างล่างเป็น placeholder ยังไม่ผ่านการยืนยันกับ Express ตัวจริง
# override ได้จาก express_elements.json โดยไม่ต้องแก้โค้ด
# =============================================================================

RR_ELEMENTS: dict[str, Any] = {
    "rr_window": {
        # หน้าต่างหัวข้อสีน้ำเงิน "ซื้อเงินเชื่อ"
        "title_re": r".*ซื้อเงินเชื่อ.*",
    },
    "menu_chain": {
        "items": ["menu_purchase", "menu_rr"],
        "menu_purchase": {"name": "ซื้อ", "control_type": "MenuItem"},
        "menu_rr": {"name_re": r".*ซื้อเงินเชื่อ.*", "control_type": "MenuItem"},
    },
    "header_fields": {
        "btn_add": {"name": "เพิ่ม", "control_type": "Button"},
        "txt_department": {"auto_id": "txtDepartment", "control_type": "Edit"},
        "txt_doc_no": {"auto_id": "txtDocNo", "control_type": "Edit"},
        "txt_date": {"auto_id": "txtDate", "control_type": "Edit"},
        "txt_supplier": {"auto_id": "txtSupplier", "control_type": "Edit"},
        "btn_search_po": {"auto_id": "btnSearchPO", "control_type": "Button"},
        "txt_bill_no": {"auto_id": "txtBillNo", "control_type": "Edit"},
        "txt_bill_date": {"auto_id": "txtBillDate", "control_type": "Edit"},
        "txt_remarks": {"auto_id": "txtRemarks", "control_type": "Edit"},
    },
    "po_popup": {
        # หน้าต่าง "เลือกใบสั่งซื้อ"
        "title_re": r".*(เลือกใบสั่งซื้อ|ใบสั่งซื้อ).*",
        "grid": {"auto_id": "gridPO", "control_type": "Table"},
        "btn_ok": {"name": "ตกลง", "control_type": "Button"},
    },
    "item_grid": {
        "grid_area": {"auto_id": "gridItems", "control_type": "Table"},
        "btn_select_all": {"name": "เลือกทุกรายการ", "control_type": "Button"},
        "btn_process": {"name": "ทำงาน", "control_type": "Button"},
        # ช่องจำนวนรับ ในหน้าต่างแก้ไขรายการ (กรณีรับบางส่วน)
        "txt_qty": {"auto_id": "txtQty", "control_type": "Edit"},
        "btn_qty_ok": {"name": "ตกลง", "control_type": "Button"},
        "col_status_index": 0,
    },
    "item_dialog": {
        # หน้าต่างแก้ไขจำนวนรับ (เปิดด้วย double-click แถว)
        "title_re": r".*(รายการ|สินค้า|จำนวน).*",
    },
    "footer_actions": {
        "btn_save": {"name": "บันทึก", "control_type": "Button"},
        "btn_cancel": {"name": "ยกเลิก", "control_type": "Button"},
        "btn_print_yellow": {"name": "พิมพ์สีเหลือง", "control_type": "Button"},
    },
}


# --- ชื่อเดิมที่เอกสาร/สคริปต์อื่นอ้างถึง (คงไว้เพื่อไม่ให้ของที่มีอยู่พัง) ---
EXPRESS_ELEMENTS: dict[str, Any] = deep_merge(BASE_ELEMENTS, RR_ELEMENTS)
SETTINGS = BASE_SETTINGS
DIALOG_RULES = COMMON_DIALOG_RULES
ExpressRRError = ExpressError


# =============================================================================
# 2) WORKER
# =============================================================================


class ExpressRRWorker(ExpressWorkerBase):
    """
    สร้างเอกสารซื้อเงินเชื่อ (RR)

        worker = ExpressRRWorker(username="ADMIN", password="1234", company="01")
        worker.start_application()
        worker.login()
        worker.navigate()
        rr_no = worker.create_purchase_invoice_rr(data)
    """

    DOC_PREFIX = "RR"
    DOC_NAME = "ซื้อเงินเชื่อ"
    # ซื้อ -> ข้อ 4 ซื้อเงินเชื่อ
    # NOTE: "%p" เป็นการเดา แก้ได้จาก settings["menu_keys"] โดยไม่ต้องแตะโค้ด
    MENU_KEYS = ("%p", "4")
    MENU_LABEL = "ซื้อ -> ข้อ 4 ซื้อเงินเชื่อ"
    WINDOW_KEY = "rr_window"
    ELEMENTS = RR_ELEMENTS

    # ------------------------------------------------------------ validation

    def validate(self, data: dict[str, Any]) -> None:
        super().validate(data)
        if not data.get("supplier_code"):
            raise ValidationError("ต้องระบุ data['supplier_code']")

        mode = data.get("receipt_mode", "full")
        if mode not in ("full", "partial"):
            raise ValidationError(
                f"receipt_mode ต้องเป็น 'full' หรือ 'partial' (ได้ {mode!r})")

        if mode == "partial":
            items = data.get("items") or []
            if not items:
                raise ValidationError("receipt_mode='partial' แต่ไม่มี data['items']")
            for idx, item in enumerate(items, start=1):
                if not item.get("code"):
                    raise ValidationError(f"items[{idx}]: ต้องระบุ 'code'")
                try:
                    qty = float(str(item.get("qty", "")).replace(",", ""))
                except ValueError as exc:
                    raise ValidationError(
                        f"items[{idx}] ({item['code']}): qty ไม่ใช่ตัวเลข "
                        f"({item.get('qty')!r})") from exc
                if qty <= 0:
                    raise ValidationError(
                        f"items[{idx}] ({item['code']}): qty ต้องมากกว่า 0")

    # ---------------------------------------------------------------- flow

    def create_purchase_invoice_rr(self, data: dict[str, Any]) -> str:
        """
        สร้างเอกสารซื้อเงินเชื่อ 1 ใบ แล้วคืนเลขที่ RR ที่ระบบ gen ให้

        data:
          date            วันที่รับของ            (required)
          supplier_code   รหัส/ชื่อผู้จำหน่าย      (required)
          po_number       เลขที่ใบสั่งซื้อ         (optional)
          bill_no         เลขที่บิลผู้ขาย          (optional)
          bill_date       วันที่บิล                (optional)
          remarks         หมายเหตุ (ตัดที่ 30 ตัว) (optional)
          receipt_mode    "full" | "partial"       (default "full")
          items           [{"code":..,"qty":..}]   (ใช้เมื่อ partial)
          idempotency_key กันสร้างเอกสารซ้ำ        (ควรส่งเสมอ)
                          key เดียวกันจะถูกปฏิเสธถ้าเคยสำเร็จแล้ว
                          (ทะเบียนอยู่ที่ settings["ledger_file"])
        """
        return self.create_document(data)

    def _header(self, data: dict[str, Any]) -> None:
        """ส่วนหัวเอกสาร — ลำดับ field ตายตัว ห้ามสลับ"""
        log.info("STEP 4: กรอกส่วนหัวเอกสาร")
        self._focus_main()

        # 4.1 กดปุ่มเพิ่ม
        self._click("header_fields", "btn_add", fallback_keys="%a")
        self._pause("window")
        self.handle_dialogs(context="หลังกดเพิ่ม")

        # 4.2 แผนก -> ข้าม
        self._skip_field("แผนก")

        # 4.3 เลขที่ใบรับสินค้า -> ข้าม ให้ระบบ run เลข RR เอง
        self._skip_field("เลขที่ใบรับสินค้า (ให้ระบบ run RR เอง)")

        # 4.4 วันที่
        doc_date = self._date(data["date"])
        log.info("  [วันที่] %s", doc_date)
        self._fill_field("header_fields", "txt_date", doc_date, label="วันที่")

        # 4.5 ผู้จำหน่าย -> ENTER แล้วอาจมี popup ยืนยัน
        supplier = str(data["supplier_code"])
        log.info("  [ผู้จำหน่าย] %s", supplier)
        self._fill_field("header_fields", "txt_supplier", supplier,
                         after="{ENTER}", label="ผู้จำหน่าย")
        self._pause("window")
        self.handle_dialogs(context="หลังกรอกผู้จำหน่าย")

        # 4.6 อ้างถึงใบสั่งซื้อ
        po_number = data.get("po_number")
        if po_number:
            self._select_po(str(po_number))
        else:
            self._skip_field("อ้างถึงใบสั่งซื้อ (ไม่ระบุ PO)")

        # 4.7 เลขที่บิล
        if data.get("bill_no"):
            log.info("  [เลขที่บิล] %s", data["bill_no"])
            self._fill_field("header_fields", "txt_bill_no",
                             str(data["bill_no"]), label="เลขที่บิล")
        else:
            self._skip_field("เลขที่บิล")

        # 4.8 รวท. ลงวันที่
        if data.get("bill_date"):
            bill_date = self._date(data["bill_date"])
            log.info("  [รวท. ลงวันที่] %s", bill_date)
            self._fill_field("header_fields", "txt_bill_date",
                             bill_date, label="วันที่บิล")
        else:
            self._skip_field("รวท. ลงวันที่")

        # 4.9 หมายเหตุ (Express จำกัด 30 ตัว ตัดเองกันโดน truncate เงียบ ๆ)
        remarks_raw = str(data.get("remarks", ""))
        remarks = remarks_raw[:30]
        if remarks:
            if len(remarks_raw) > 30:
                log.warning("หมายเหตุยาวเกิน 30 ตัว ถูกตัดเป็น %r", remarks)
            log.info("  [หมายเหตุ] %s", remarks)
            self._fill_field("header_fields", "txt_remarks", remarks,
                             label="หมายเหตุ")
        else:
            self._skip_field("หมายเหตุ")

        # 4.10 เครดิต / ครบกำหนด -> ข้าม Express เติมจาก master ผู้จำหน่ายเอง
        self._skip_field("เครดิต/ครบกำหนด (Express เติมจาก master)", count=2)

        self.handle_dialogs(context="จบส่วนหัว")
        log.info("ส่วนหัวเสร็จ")

    def _select_po(self, po_number: str) -> None:
        """เปิดหน้าต่าง 'เลือกใบสั่งซื้อ' แล้วเลือกแถวที่ตรงกับ po_number"""
        log.info("  [อ้างถึงใบสั่งซื้อ] ค้นหา PO %s", po_number)

        # เปิด popup: ปุ่มแว่นขยาย หรือ F-key ของ Express
        self._click("header_fields", "btn_search_po",
                    fallback_keys="{F4}", required=False)
        self._pause("window", factor=2)

        popup = None
        try:
            candidate = self.app.window(
                title_re=self.elements["po_popup"]["title_re"])
            candidate.wait("exists visible", timeout=self.settings["window_timeout"])
            popup = candidate.wrapper_object()
            log.info("  เปิดหน้าต่าง %r", popup.window_text())
        except Exception:
            log.warning("  ไม่เจอ window 'เลือกใบสั่งซื้อ' — ลองโหมดพิมพ์เลข PO ตรง ๆ")

        selected = False
        if popup is not None:
            grid = self._find("po_popup", "grid", parent=popup, required=False)
            selected = self._select_row_in_grid(grid, po_number)

        if not selected:
            # fallback ที่ทำงานได้จริงกับ FoxPro: พิมพ์เลขแล้วให้ grid เลื่อนหา
            log.info("  fallback: พิมพ์เลข PO ในกริดเพื่อ incremental search")
            self._type_text(None, po_number, label="PO number")
            self._pause("field")

        self._click("po_popup", "btn_ok", parent=popup,
                    fallback_keys="{ENTER}", required=False)
        self._pause("window")
        self.handle_dialogs(context="หลังเลือก PO")
        log.info("  เลือก PO %s เรียบร้อย", po_number)

    def _items(self, data: dict[str, Any]) -> None:
        """เลือกสินค้าจากใบสั่งซื้อเข้าเอกสาร"""
        mode = data.get("receipt_mode", "full")
        log.info("STEP 5: เลือกรายการสินค้า (โหมด %s)", mode)

        grid = self._find("item_grid", "grid_area", required=False)
        if grid is not None:
            try:
                grid.click_input()
                log.info("  คลิกเข้ากริดสินค้าแล้ว")
                self._pause("click")
            except Exception as exc:
                log.warning("  คลิกกริดไม่สำเร็จ: %s", exc)
        else:
            log.info("  UIA ไม่เห็นกริด — ใช้ TAB เข้ากริดแทน")
            self._keys("{TAB}", kind="field")

        if mode == "full":
            log.info("  รับครบทุกรายการ -> กด 'เลือกทุกรายการ'")
            self._click("item_grid", "btn_select_all",
                        fallback_keys="%l", required=False)
            self._pause("window")
        else:
            for item in data["items"]:
                self._receive_partial_item(grid, item)

        self.handle_dialogs(context="หลังเลือกรายการ")
        self._verify_checkmarks(grid)

        log.info("  กดปุ่ม 'ทำงาน' เพื่อดึงรายการเข้าเอกสาร")
        self._click("item_grid", "btn_process", fallback_keys="%w")
        self._pause("save")
        self.handle_dialogs(context="หลังกดทำงาน")
        log.info("รายการสินค้าเสร็จ")

    def _receive_partial_item(self, grid: Any, item: dict[str, Any]) -> None:
        """รับบางส่วน: double-click แถว -> ใส่จำนวนที่รับจริง -> ตกลง"""
        code = str(item["code"])
        qty = str(item["qty"])
        log.info("  รับบางส่วน: %s จำนวน %s", code, qty)

        opened = self._select_row_in_grid(grid, code, double_click=True)
        if not opened:
            log.info("  fallback: พิมพ์รหัสสินค้าแล้ว ENTER เพื่อเปิดแถว")
            self._type_text(None, code, label=f"item {code}")
            self._keys("{ENTER}", kind="window")
        self._pause("window")

        dlg = None
        try:
            candidate = self.app.window(
                title_re=self.elements["item_dialog"]["title_re"])
            if candidate.exists(timeout=self.settings["dialog_timeout"]):
                dlg = candidate.wrapper_object()
        except Exception:
            log.debug("  ไม่เจอหน้าต่างแก้ไขจำนวน — น่าจะแก้ในกริดโดยตรง")

        # กัน handle_dialogs() เผลอกด ENTER ปิดหน้าต่างที่กำลังกรอกอยู่
        with self.ignoring_window(dlg):
            qty_ctrl = self._find("item_grid", "txt_qty", parent=dlg, required=False)
            if qty_ctrl is None:
                self._focus_main()
                self._keys(self.settings["clear_field_keys"])
            self._type_text(qty_ctrl, qty, label=f"จำนวน {code}")

            self._click("item_grid", "btn_qty_ok", parent=dlg,
                        fallback_keys="{ENTER}", required=False)
            self._pause("window")

        self.handle_dialogs(context=f"หลังใส่จำนวน {code}")

    def _verify_checkmarks(self, grid: Any) -> None:
        """
        ตรวจว่าแถวที่เลือกขึ้น 'ติ๊กถูกสีแดง'

        ตรงไปตรงมา: ถ้า Express วาดไอคอนนี้เอง UIA จะอ่านไม่เจอ ตรวจอัตโนมัติ
        ไม่ได้จริง ๆ กรณีนั้นเรา capture screenshot เก็บเป็นหลักฐานแทน
        แล้ว log เตือนไว้ชัด ๆ ไม่แกล้งบอกว่าตรวจผ่าน
        """
        if grid is None:
            log.warning("  ตรวจติ๊กถูกสีแดงอัตโนมัติไม่ได้ (UIA ไม่เห็นกริด) "
                        "— เก็บ screenshot ไว้ตรวจย้อนหลัง")
            self._screenshot("items_selected.png")
            return

        try:
            rows = grid.children()
            marked = 0
            for row in rows:
                blob = " ".join(
                    [row.window_text()] + [c.window_text() for c in row.children()]
                )
                if any(sym in blob for sym in ("\u2713", "\u2714", "*", "X", "x")):
                    marked += 1
            if marked:
                log.info("  พบแถวที่ถูกติ๊ก %d/%d แถว", marked, len(rows))
            else:
                log.warning("  อ่านกริดได้แต่ไม่พบสัญลักษณ์ติ๊ก — เก็บ screenshot ไว้")
                self._screenshot("items_selected.png")
        except Exception as exc:
            log.warning("  ตรวจติ๊กถูกไม่สำเร็จ: %s", exc)
            self._screenshot("items_selected.png")


# =============================================================================
# 3) MAIN
# =============================================================================


DUMMY_DATA: dict[str, Any] = {
    "date": "2026-08-12",              # วันที่รับของ (ค.ศ. -> แปลงเป็น พ.ศ. ให้)
    "supplier_code": "ดิจิตอล จำกัด",   # รหัสหรือชื่อผู้จำหน่าย
    "po_number": "PO Number 1",        # ใส่ None ถ้าไม่อ้างใบสั่งซื้อ
    "bill_no": "06/1225",              # เลขที่บิลผู้ขาย
    "bill_date": "2026-08-12",
    "remarks": "รับของตามใบสั่งซื้อ PO Number 1 ครบทุกรายการ",  # ตัดเหลือ 30 ตัว
    "receipt_mode": "full",            # "full" = เลือกทุกรายการ | "partial" = ระบุจำนวน
    "items": [                          # ใช้เฉพาะ receipt_mode="partial"
        {"code": "ITEM-001", "qty": 5},
        {"code": "ITEM-002", "qty": 2},
    ],
    "idempotency_key": "RR-2026-08-12-PO1",
}


EPILOG = """ตัวอย่าง:
  python express_rr_worker.py --guide
  python express_rr_worker.py --dry-run --user ADMIN --password 1234 --company 01
  python express_rr_worker.py --strategy keyboard --data rr_payload.json
  python express_rr_worker.py --exe "C:\\EXPRESS\\Express.exe" --user ADMIN --password 1234

exit codes: 0 สำเร็จ | 1 ล้มเหลว | 2 เอกสารซ้ำ (ให้คนตรวจ) | 3 ข้อมูลไม่ผ่านการตรวจ
"""


def build_arg_parser():
    return build_base_arg_parser(
        "RPA worker: Express ERP ซื้อเงินเชื่อ (RR)", EPILOG)


def main(argv: Optional[list[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)

    if args.guide:
        print_accessibility_insights_guide()
        return 0

    return run_worker_cli(ExpressRRWorker, args, DUMMY_DATA,
                          create_method="create_purchase_invoice_rr")


if __name__ == "__main__":
    sys.exit(main())
