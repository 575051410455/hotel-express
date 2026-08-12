# -*- coding: utf-8 -*-
"""
express_gr_worker.py
====================
RPA worker สำหรับ Express ERP: **ใบลดหนี้ / ส่งคืนสินค้า (GR)**

เมนู: การเงิน -> ข้อ 2 จ่ายเงิน -> ข้อ 3 ใบลดหนี้ ส่งคืนสินค้า
(คนละที่กับ RR ซึ่งอยู่ใต้เมนูซื้อ — อย่าจำสลับ)

ใช้เมื่อ: ส่งคืนของ / ของเสียหาย / ปรับราคาย้อนหลัง
GR จะไปหักกลบใบซื้อ (RR) ใบเดิม ลดยอด AP ลดภาษีซื้อ และ (ถ้าส่งคืนจริง) ตัดสต็อก

--------------------------------------------------------------------------
จุดที่อันตรายที่สุดของเอกสารชนิดนี้: ช่อง "ส่งคืนสินค้า" (Y/N)
    Y = ส่งของคืนจริง  -> Express **ตัดสต็อกออก** และคำนวณต้นทุน FIFO ใหม่
    N = ลดราคาอย่างเดียว -> **ไม่ตัดสต็อก** ใส่ส่วนลดต่อหน่วยแทน
ใส่ผิดตัวเดียว สต็อกกับต้นทุนเพี้ยนทั้งงวด และตามแก้ยากมาก
worker ตัวนี้จึง **บังคับให้ระบุ return_goods ทุกบรรทัด** ไม่มีค่า default
--------------------------------------------------------------------------

Python 3.12 | pywinauto | pip install -r requirements.txt
"""

from __future__ import annotations

import re
import sys
from typing import Any, Optional

from express_base import (
    ExpressError,
    ExpressWorkerBase,
    ValidationError,
    build_base_arg_parser,
    log as base_log,
    print_accessibility_insights_guide,
    run_worker_cli,
    to_amount,
)

log = base_log


# =============================================================================
# 1) ELEMENT CONFIGURATION (เฉพาะของ GR)
# =============================================================================
#
# login_window / main_window อยู่ใน express_base.BASE_ELEMENTS แล้ว
# ตรงนี้ merge ทับเฉพาะส่วนที่เป็นของ GR
#
# วิธีหาค่าจริง: python express_gr_worker.py --guide
# หรือ:          python inspect_express_ui.py --json tree.json
#
# ค่าทั้งหมดข้างล่างเป็น placeholder ยังไม่ผ่านการยืนยันกับ Express ตัวจริง
# override ได้จาก express_elements.json โดยไม่ต้องแก้โค้ด
# =============================================================================

GR_ELEMENTS: dict[str, Any] = {
    "gr_window": {
        # หน้าต่าง "ใบลดหนี้ / ส่งคืนสินค้า"
        "title_re": r".*(ใบลดหนี้|ส่งคืนสินค้า).*",
    },
    "menu_chain": {
        # ถ้า UIA มองเห็น menu item จริง ให้ไล่ตามลำดับนี้
        # ถ้าไม่เห็น worker จะ fallback ไปใช้ MENU_KEYS แทนอัตโนมัติ
        "items": ["menu_finance", "menu_payment", "menu_debit_note"],
        "menu_finance": {"name": "การเงิน", "control_type": "MenuItem"},
        "menu_payment": {"name_re": r".*จ่ายเงิน.*", "control_type": "MenuItem"},
        "menu_debit_note": {"name_re": r".*(ใบลดหนี้|ส่งคืน).*",
                            "control_type": "MenuItem"},
    },
    "header_fields": {
        "btn_add": {"name": "เพิ่ม", "control_type": "Button"},
        "txt_doc_no": {"auto_id": "txtDocNo", "control_type": "Edit"},
        "txt_date": {"auto_id": "txtDate", "control_type": "Edit"},
        "txt_supplier": {"auto_id": "txtSupplier", "control_type": "Edit"},
        # แว่นขยายค้นหาใบซื้อ (RR) ที่จะหักกลบ
        "btn_search_rr": {"auto_id": "btnSearchRR", "control_type": "Button"},
        # มูลค่าตามใบกำกับเดิม
        "txt_original_amount": {"auto_id": "txtOrgAmount", "control_type": "Edit"},
        # เลขที่ใบอนุมัติลดหนี้ของผู้ขาย (เช่น "07")
        "txt_debit_note_no": {"auto_id": "txtDebitNoteNo", "control_type": "Edit"},
        "txt_debit_note_date": {"auto_id": "txtDebitNoteDate", "control_type": "Edit"},
        "txt_remarks": {"auto_id": "txtRemarks", "control_type": "Edit"},
    },
    "rr_popup": {
        # หน้าต่างเลือกใบซื้อ (RR) ที่จะอ้างถึง
        "title_re": r".*(เลือก)?.*(ใบรับสินค้า|ใบกำกับ|ซื้อเงินเชื่อ).*",
        "grid": {"auto_id": "gridRR", "control_type": "Table"},
        "btn_ok": {"name": "ตกลง", "control_type": "Button"},
    },
    "item_grid": {
        "grid_area": {"auto_id": "gridItems", "control_type": "Table"},
        "btn_process": {"name": "ทำงาน", "control_type": "Button"},
    },
    "item_dialog": {
        # หน้าต่างแก้ไขรายการ (เปิดด้วยการ double-click แถว)
        "title_re": r".*(รายการ|สินค้า).*",
        # ช่อง "ส่งคืนสินค้า" Y/N  <-- ช่องที่อันตรายที่สุดของเอกสารนี้
        "txt_return_goods": {"auto_id": "txtReturnGoods", "control_type": "Edit"},
        "txt_qty": {"auto_id": "txtQty", "control_type": "Edit"},
        # ราคาต่อหน่วย (ใช้เมื่อ return_goods = Y)
        "txt_unit_price": {"auto_id": "txtUnitPrice", "control_type": "Edit"},
        # จำนวนเงิน/ส่วนลดต่อหน่วย (ใช้เมื่อ return_goods = N)
        "txt_amount": {"auto_id": "txtAmount", "control_type": "Edit"},
        "btn_ok": {"name": "ตกลง", "control_type": "Button"},
    },
    "settlement": {
        # แท็บการชำระ — ประเภทใบลดหนี้
        # default ของ Express = "เก็บไว้หักตอนจ่ายชำระหนี้"
        "cmb_type": {"auto_id": "cmbDebitNoteType", "control_type": "ComboBox"},
    },
    "footer_actions": {
        "btn_save": {"name": "บันทึก", "control_type": "Button"},
        "btn_cancel": {"name": "ยกเลิก", "control_type": "Button"},
    },
}


# ค่าที่ยอมรับได้ของช่อง "ส่งคืนสินค้า" — normalize ให้เหลือ Y / N เท่านั้น
_RETURN_YES = {"Y", "YES", "ใช่", "TRUE", "1", "ส่งคืน"}
_RETURN_NO = {"N", "NO", "ไม่", "FALSE", "0", "ลดราคา"}


# =============================================================================
# 2) WORKER
# =============================================================================


class ExpressGRWorker(ExpressWorkerBase):
    """
    สร้างใบลดหนี้ซื้อ / ส่งคืนสินค้า (GR)

        worker = ExpressGRWorker(username="ADMIN", password="1234", company="01")
        worker.start_application()
        worker.login()
        worker.navigate()
        gr_no = worker.create_debit_note_gr(data)
    """

    DOC_PREFIX = "GR"
    DOC_NAME = "ใบลดหนี้ / ส่งคืนสินค้า"
    # การเงิน -> ข้อ 2 จ่ายเงิน -> ข้อ 3 ใบลดหนี้ ส่งคืนสินค้า
    # NOTE: "%f" เป็นการเดา ยังไม่ยืนยันว่า Alt ของเมนู "การเงิน" คือตัวไหน
    #       แก้ได้จาก settings["menu_keys"] โดยไม่ต้องแตะโค้ด
    MENU_KEYS = ("%f", "2", "3")
    MENU_LABEL = "การเงิน -> ข้อ 2 จ่ายเงิน -> ข้อ 3 ใบลดหนี้ ส่งคืนสินค้า"
    WINDOW_KEY = "gr_window"
    ELEMENTS = GR_ELEMENTS

    # popup ที่เจอเฉพาะตอนทำใบลดหนี้
    EXTRA_DIALOG_RULES = [
        (r"จำนวนคืนมากกว่า|เกินจำนวนที่ซื้อ|เกินยอดคงเหลือ", "decline"),
        (r"ปรับปรุงต้นทุน|คำนวณต้นทุนใหม่", "accept"),
    ]

    # ------------------------------------------------------------ validation

    def validate(self, data: dict[str, Any]) -> None:
        """
        ตรวจให้ครบก่อนแตะ Express

        ใบลดหนี้ผิดพลาดแล้วแก้ยากกว่าใบซื้อ เพราะมันไปแตะทั้ง AP, สต็อก และ VAT
        พร้อมกัน จึงตรวจเข้มกว่าปกติ และ **ไม่เดาค่าให้เอง** สักช่อง
        """
        super().validate(data)

        if not data.get("supplier_code"):
            raise ValidationError("ต้องระบุ data['supplier_code']")

        # PRD กำหนดว่า GR ต้องอ้างใบซื้อเดิมเพื่อหักกลบ
        if not data.get("ref_rr_no"):
            raise ValidationError(
                "ต้องระบุ data['ref_rr_no'] = เลขที่ใบซื้อ (RR) ที่จะหักกลบ "
                "— ใบลดหนี้ที่ไม่อ้างใบซื้อจะหักยอด AP ไม่ถูกใบ"
            )

        items = data.get("items") or []
        if not items:
            raise ValidationError("ต้องมี data['items'] อย่างน้อย 1 รายการ")

        total = 0.0
        for idx, item in enumerate(items, start=1):
            where = f"items[{idx}] ({item.get('code', '?')})"

            if not item.get("code"):
                raise ValidationError(f"{where}: ต้องระบุ 'code'")

            # --- ช่องที่อันตรายที่สุด: ห้ามเดาแทนผู้ใช้เด็ดขาด ---
            flag = self.normalize_return_flag(item.get("return_goods"))
            if flag is None:
                raise ValidationError(
                    f"{where}: ต้องระบุ 'return_goods' ให้ชัดเจนเป็น 'Y' หรือ 'N' "
                    "— Y = ส่งของคืนจริง (Express ตัดสต็อก), "
                    "N = ลดราคาอย่างเดียว (ไม่ตัดสต็อก) "
                    "worker จะไม่เดาค่านี้ให้ เพราะใส่ผิดแล้วสต็อกเพี้ยนทั้งงวด"
                )
            item["_return_flag"] = flag

            qty = self._positive(item.get("qty"), f"{where}: qty")

            if flag == "Y":
                if item.get("unit_price") in (None, ""):
                    raise ValidationError(
                        f"{where}: return_goods='Y' ต้องระบุ 'unit_price' (ราคาต่อหน่วยที่คืน)")
                price = self._positive(item.get("unit_price"),
                                       f"{where}: unit_price", allow_zero=True)
            else:
                if item.get("discount_per_unit") in (None, ""):
                    raise ValidationError(
                        f"{where}: return_goods='N' ต้องระบุ 'discount_per_unit' "
                        "(ส่วนลดต่อหน่วย)")
                price = self._positive(item.get("discount_per_unit"),
                                       f"{where}: discount_per_unit", allow_zero=True)

            total += qty * price

        # ใบลดหนี้ที่มากกว่ามูลค่าใบซื้อเดิม = เกือบทุกครั้งคือกรอกผิด
        original = data.get("original_amount")
        if original not in (None, "") and not data.get("allow_exceed_original"):
            try:
                original_val = float(str(original).replace(",", ""))
            except ValueError as exc:
                raise ValidationError(
                    f"original_amount ไม่ใช่ตัวเลข: {original!r}") from exc
            if total > original_val + 0.005:   # เผื่อ floating point
                raise ValidationError(
                    f"ยอดใบลดหนี้รวม {total:,.2f} มากกว่ามูลค่าใบซื้อเดิม "
                    f"{original_val:,.2f} — ปกติแปลว่ากรอกผิด "
                    "ถ้ายืนยันว่าถูกต้องจริงให้ใส่ data['allow_exceed_original'] = True"
                )

        log.info("ตรวจข้อมูลผ่าน: %d รายการ ยอดลดรวม %.2f", len(items), total)

    @staticmethod
    def normalize_return_flag(value: Any) -> Optional[str]:
        """
        แปลงค่า return_goods เป็น "Y" / "N"

        คืน None ถ้าไม่ได้ระบุหรือระบุค่าที่ตีความไม่ได้ —
        ตัวเรียกต้อง raise ไม่ใช่เดาให้
        """
        if value is None:
            return None
        if isinstance(value, bool):
            return "Y" if value else "N"
        token = str(value).strip().upper()
        if token in _RETURN_YES:
            return "Y"
        if token in _RETURN_NO:
            return "N"
        return None

    @staticmethod
    def _positive(value: Any, label: str, *, allow_zero: bool = False) -> float:
        try:
            num = float(str(value).replace(",", "").strip())
        except (ValueError, AttributeError, TypeError) as exc:
            raise ValidationError(f"{label} ไม่ใช่ตัวเลข: {value!r}") from exc
        if num < 0 or (num == 0 and not allow_zero):
            raise ValidationError(f"{label} ต้องมากกว่า 0 (ได้ {num})")
        return num

    # ---------------------------------------------------------------- flow

    def create_debit_note_gr(self, data: dict[str, Any]) -> str:
        """
        สร้างใบลดหนี้ซื้อ 1 ใบ แล้วคืนเลขที่ GR

        data:
          date               วันที่คืนของ/ลดหนี้          (required)
          supplier_code      รหัส/ชื่อผู้จำหน่าย           (required)
          ref_rr_no          เลขที่ใบซื้อ RR ที่จะหักกลบ   (required)
          original_amount    มูลค่าตามใบกำกับเดิม          (optional แต่ควรมี)
          debit_note_no      เลขที่ใบอนุมัติลดหนี้ของผู้ขาย (optional)
          debit_note_date    วันที่ใบอนุมัติลดหนี้          (optional)
          remarks            หมายเหตุ (ตัดที่ 30 ตัว)      (optional)
          items              รายการที่ลด                   (required, >=1)
            code             รหัสสินค้า
            return_goods     "Y" = ส่งคืนจริง (ตัดสต็อก) | "N" = ลดราคา (ไม่ตัด)
                             **ต้องระบุเสมอ ไม่มีค่า default**
            qty              จำนวน
            unit_price       ราคาต่อหน่วย        (เมื่อ Y)
            discount_per_unit ส่วนลดต่อหน่วย     (เมื่อ N)
          allow_exceed_original  True = ยอมให้ยอดลดเกินมูลค่าใบเดิม
          idempotency_key    กันสร้างเอกสารซ้ำ            (ควรส่งเสมอ)
        """
        return self.create_document(data)

    def _header(self, data: dict[str, Any]) -> None:
        """ส่วนหัวใบลดหนี้ — ลำดับ field ตายตัว ห้ามสลับ"""
        log.info("STEP 4: กรอกส่วนหัวใบลดหนี้")
        self._focus_main()

        # 4.1 กดปุ่มเพิ่ม
        self._click("header_fields", "btn_add", fallback_keys="%a")
        self._pause("window")
        self.handle_dialogs(context="หลังกดเพิ่ม")

        # 4.2 เลขที่เอกสาร -> ข้าม ให้ระบบ run เลข GR เอง
        self._skip_field("เลขที่ใบลดหนี้ (ให้ระบบ run GR เอง)")

        # 4.3 วันที่คืนของ
        doc_date = self._date(data["date"])
        log.info("  [วันที่] %s", doc_date)
        self._fill_field("header_fields", "txt_date", doc_date, label="วันที่")

        # 4.4 ผู้จำหน่าย -> ENTER แล้วอาจมี popup
        supplier = str(data["supplier_code"])
        log.info("  [ผู้จำหน่าย] %s", supplier)
        self._fill_field("header_fields", "txt_supplier", supplier,
                         after="{ENTER}", label="ผู้จำหน่าย")
        self._pause("window")
        self.handle_dialogs(context="หลังกรอกผู้จำหน่าย")

        # 4.5 อ้างถึงใบซื้อ (RR) ที่จะหักกลบ
        self._select_reference_rr(str(data["ref_rr_no"]))

        # 4.6 มูลค่าตามใบกำกับเดิม
        if data.get("original_amount") not in (None, ""):
            amount = to_amount(data["original_amount"], label="มูลค่าใบกำกับเดิม")
            log.info("  [มูลค่าใบกำกับเดิม] %s", amount)
            self._fill_field("header_fields", "txt_original_amount", amount,
                             label="มูลค่าใบกำกับเดิม")
        else:
            self._skip_field("มูลค่าใบกำกับเดิม")

        # 4.7 เลขที่ใบอนุมัติลดหนี้ของผู้ขาย
        if data.get("debit_note_no"):
            log.info("  [เลขที่ใบอนุมัติลดหนี้] %s", data["debit_note_no"])
            self._fill_field("header_fields", "txt_debit_note_no",
                             str(data["debit_note_no"]), label="เลขที่ใบอนุมัติลดหนี้")
        else:
            self._skip_field("เลขที่ใบอนุมัติลดหนี้")

        # 4.8 วันที่ใบอนุมัติลดหนี้
        if data.get("debit_note_date"):
            note_date = self._date(data["debit_note_date"])
            log.info("  [วันที่ใบอนุมัติลดหนี้] %s", note_date)
            self._fill_field("header_fields", "txt_debit_note_date", note_date,
                             label="วันที่ใบอนุมัติลดหนี้")
        else:
            self._skip_field("วันที่ใบอนุมัติลดหนี้")

        # 4.9 ประเภทราคา -> ข้าม Express ตั้งตามใบ RR ที่อ้างถึงให้เอง
        #     (ปกติเป็น "ราคาไม่รวม VAT" ตามใบซื้อเดิม)
        self._skip_field("ประเภทราคา (ตามใบ RR ที่อ้างถึง)")

        # 4.10 หมายเหตุ (Express จำกัด 30 ตัว ตัดเองกันโดน truncate เงียบ ๆ)
        remarks_raw = str(data.get("remarks", ""))
        remarks = remarks_raw[:30]
        if remarks:
            if len(remarks_raw) > 30:
                log.warning("หมายเหตุยาวเกิน 30 ตัว ถูกตัดเป็น %r", remarks)
            log.info("  [หมายเหตุ] %s", remarks)
            self._fill_field("header_fields", "txt_remarks", remarks, label="หมายเหตุ")
        else:
            self._skip_field("หมายเหตุ")

        self.handle_dialogs(context="จบส่วนหัว")
        log.info("ส่วนหัวเสร็จ")

    def _select_reference_rr(self, rr_no: str) -> None:
        """เปิดหน้าต่างเลือกใบซื้อ แล้วเลือกใบ RR ที่จะหักกลบ"""
        log.info("  [อ้างถึงใบซื้อ] ค้นหา %s", rr_no)

        self._click("header_fields", "btn_search_rr",
                    fallback_keys="{F4}", required=False)
        self._pause("window", factor=2)

        popup = None
        try:
            candidate = self.app.window(
                title_re=self.elements["rr_popup"]["title_re"])
            candidate.wait("exists visible", timeout=self.settings["window_timeout"])
            popup = candidate.wrapper_object()
            log.info("  เปิดหน้าต่าง %r", popup.window_text())
        except Exception:
            log.warning("  ไม่เจอ window เลือกใบซื้อ — ลองโหมดพิมพ์เลข RR ตรง ๆ")

        selected = False
        if popup is not None:
            grid = self._find("rr_popup", "grid", parent=popup, required=False)
            selected = self._select_row_in_grid(grid, rr_no)

        if not selected:
            # fallback ที่ทำงานได้จริงกับ FoxPro: พิมพ์เลขแล้วให้ grid เลื่อนหา
            log.info("  fallback: พิมพ์เลข RR ในกริดเพื่อ incremental search")
            self._type_text(None, rr_no, label="เลขที่ RR")
            self._pause("field")

        self._click("rr_popup", "btn_ok", parent=popup,
                    fallback_keys="{ENTER}", required=False)
        self._pause("window")
        self.handle_dialogs(context="หลังเลือกใบซื้อ")
        log.info("  อ้างถึงใบซื้อ %s เรียบร้อย", rr_no)

    def _items(self, data: dict[str, Any]) -> None:
        """
        กรอกรายการที่ลดหนี้

        ต่างจาก RR ตรงที่ **ไม่มีปุ่ม "เลือกทุกรายการ"** เพราะใบลดหนี้เกือบทุกใบ
        เป็นการคืน/ลดเฉพาะบางรายการ ต้องเข้าไปตั้งค่าทีละบรรทัดเสมอ
        """
        items = data["items"]
        log.info("STEP 5: กรอกรายการลดหนี้ %d รายการ", len(items))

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

        for idx, item in enumerate(items, start=1):
            self._edit_item(grid, item, idx, len(items))

        self.handle_dialogs(context="หลังกรอกรายการ")

        log.info("  กดปุ่ม 'ทำงาน' เพื่อดึงรายการเข้าเอกสาร")
        self._click("item_grid", "btn_process", fallback_keys="%w")
        self._pause("save")
        self.handle_dialogs(context="หลังกดทำงาน")

        self._verify_return_flags(items)
        self._confirm_settlement_type(data)
        log.info("รายการลดหนี้เสร็จ")

    def _edit_item(self, grid: Any, item: dict[str, Any],
                   idx: int, total: int) -> None:
        """double-click รายการ -> ตั้ง ส่งคืนสินค้า Y/N -> จำนวน -> ราคา -> ตกลง"""
        code = str(item["code"])
        # _return_flag ถูกตั้งไว้แล้วตอน validate() จึงไม่มีทางเป็น None ตรงนี้
        flag = item["_return_flag"]
        qty = to_amount(item["qty"], label=f"{code}: จำนวน")

        if flag == "Y":
            price_label = "ราคาต่อหน่วย"
            price = to_amount(item["unit_price"], label=f"{code}: ราคาต่อหน่วย")
        else:
            price_label = "ส่วนลดต่อหน่วย"
            price = to_amount(item["discount_per_unit"],
                              label=f"{code}: ส่วนลดต่อหน่วย")

        log.info("  [%d/%d] %s | ส่งคืนสินค้า=%s | จำนวน=%s | %s=%s",
                 idx, total, code, flag, qty, price_label, price)
        if flag == "Y":
            log.warning("      -> Y: Express จะ **ตัดสต็อกออก** และคำนวณต้นทุนใหม่")
        else:
            log.info("      -> N: ลดราคาอย่างเดียว ไม่แตะสต็อก")

        # เปิดแถวสินค้า
        opened = self._select_row_in_grid(grid, code, double_click=True)
        if not opened:
            log.info("      fallback: พิมพ์รหัสสินค้าแล้ว ENTER เพื่อเปิดแถว")
            self._type_text(None, code, label=f"รหัสสินค้า {code}")
            self._keys("{ENTER}", kind="window")
        self._pause("window")

        dlg = None
        try:
            candidate = self.app.window(
                title_re=self.elements["item_dialog"]["title_re"])
            if candidate.exists(timeout=self.settings["dialog_timeout"]):
                dlg = candidate.wrapper_object()
        except Exception:
            log.debug("      ไม่เจอหน้าต่างแก้ไขรายการ — น่าจะแก้ในกริดโดยตรง")

        # หน้าต่างแก้ไขรายการเป็น "หน้าต่างงาน" ไม่ใช่ popup เตือน
        # ต้องกันไม่ให้ handle_dialogs() กด ENTER ปิดทิ้งกลางที่กำลังกรอก
        # แต่ยังต้องเคลียร์ popup จริง (เช่นเตือนต้นทุน FIFO) ที่เด้งทับมันได้
        with self.ignoring_window(dlg):
            # --- ช่อง "ส่งคืนสินค้า" ---
            ret_ctrl = self._find("item_dialog", "txt_return_goods",
                                  parent=dlg, required=False)
            if ret_ctrl is None:
                self._focus_main()
            self._type_text(ret_ctrl, flag, label=f"{code}: ส่งคืนสินค้า")
            self._keys("{TAB}", kind="field")
            self.handle_dialogs(context=f"หลังตั้งส่งคืนสินค้า {code}")

            # --- จำนวน ---
            qty_ctrl = self._find("item_dialog", "txt_qty", parent=dlg, required=False)
            if qty_ctrl is None:
                self._focus_main()
            self._type_text(qty_ctrl, qty, label=f"{code}: จำนวน")
            self._keys("{TAB}", kind="field")

            # --- ราคาต่อหน่วย (Y) หรือ ส่วนลดต่อหน่วย (N) ---
            price_key = "txt_unit_price" if flag == "Y" else "txt_amount"
            price_ctrl = self._find("item_dialog", price_key, parent=dlg,
                                    required=False)
            if price_ctrl is None:
                self._focus_main()
            self._type_text(price_ctrl, price, label=f"{code}: {price_label}")
            self._keys("{TAB}", kind="field")

            # --- ตกลง ---
            self._click("item_dialog", "btn_ok", parent=dlg,
                        fallback_keys="{ENTER}", required=False)
            self._pause("window")

        # popup ปรับต้นทุน FIFO มักโผล่ตรงนี้ตอน return_goods = Y
        self.handle_dialogs(context=f"หลังตกลงรายการ {code}")

    def _verify_return_flags(self, items: list[dict[str, Any]]) -> None:
        """
        ตรวจว่ากริดแสดง return = y/n ตรงกับที่สั่งไป

        ตรงไปตรงมา: ถ้า FoxPro วาดกริดเอง UIA จะอ่านไม่ได้ กรณีนั้นตรวจอัตโนมัติ
        ไม่ได้จริง ๆ เราจะเก็บ screenshot ไว้เป็นหลักฐานแล้วเตือนให้ชัด
        ไม่แกล้งบอกว่าตรวจผ่าน — ช่องนี้ผิดแล้วสต็อกเพี้ยน จึงห้ามเดา
        """
        log.info("  ตรวจค่า return = y/n ในกริด")
        grid = self._find("item_grid", "grid_area", required=False)
        if grid is None:
            log.warning("  ตรวจอัตโนมัติไม่ได้ (UIA ไม่เห็นกริด) "
                        "— เก็บ screenshot ไว้ตรวจย้อนหลัง")
            self._screenshot("items_return_flags.png")
            return

        try:
            rows = grid.children()
            blobs = []
            for row in rows:
                texts = [row.window_text()] + [c.window_text() for c in row.children()]
                blobs.append(" ".join(t for t in texts if t))
        except Exception as exc:
            log.warning("  อ่านกริดไม่สำเร็จ: %s — เก็บ screenshot แทน", exc)
            self._screenshot("items_return_flags.png")
            return

        mismatched: list[str] = []
        for item in items:
            code = str(item["code"])
            expected = item["_return_flag"].lower()
            row_text = next((b for b in blobs if code.lower() in b.lower()), None)
            if row_text is None:
                mismatched.append(f"{code}: ไม่เจอแถวในกริด")
                continue
            found = re.search(r"return\s*=?\s*([yn])", row_text, re.IGNORECASE)
            if found is None:
                mismatched.append(f"{code}: อ่านค่า return ไม่ได้จาก {row_text[:60]!r}")
            elif found.group(1).lower() != expected:
                mismatched.append(
                    f"{code}: กริดแสดง return={found.group(1).lower()} "
                    f"แต่สั่งไป {expected}")

        if mismatched:
            self._screenshot("items_return_flags.png")
            # ExpressError ไม่ใช่ ValidationError: ตรงนี้กรอกฟอร์มไปแล้ว
            # ไม่ใช่กรณี "payload ผิดตั้งแต่ยังไม่แตะ Express"
            raise ExpressError(
                "ค่า 'ส่งคืนสินค้า' ในกริดไม่ตรงกับที่สั่ง: " + " | ".join(mismatched) +
                " — หยุดก่อนบันทึก เพราะบันทึกไปแล้วสต็อกจะเพี้ยน"
            )
        log.info("  ค่า return ตรงกับที่สั่งครบ %d รายการ", len(items))

    def _confirm_settlement_type(self, data: dict[str, Any]) -> None:
        """
        แท็บการชำระ — ประเภทใบลดหนี้

        Express ตั้ง default เป็น "เก็บไว้หักตอนจ่ายชำระหนี้" อยู่แล้ว
        ปกติจึงไม่ต้องแตะ ถ้าจะเปลี่ยนต้องส่ง data['settlement_type'] มาชัด ๆ
        """
        wanted = data.get("settlement_type")
        if not wanted:
            log.info("  [ประเภทใบลดหนี้] ใช้ค่า default ของ Express "
                     "(เก็บไว้หักตอนจ่ายชำระหนี้)")
            return

        log.info("  [ประเภทใบลดหนี้] ตั้งเป็น %s", wanted)
        cmb = self._find("settlement", "cmb_type", required=False)
        if cmb is not None:
            try:
                cmb.select(str(wanted))
                self._pause("field")
                return
            except Exception as exc:
                log.warning("  เลือกจาก ComboBox ไม่สำเร็จ (%s) — พิมพ์แทน", exc)
        self._type_text(cmb, str(wanted), label="ประเภทใบลดหนี้")
        self._keys("{TAB}", kind="field")


# =============================================================================
# 3) MAIN
# =============================================================================


DUMMY_DATA: dict[str, Any] = {
    "date": "2026-08-12",                  # วันที่คืนของ (ค.ศ. -> แปลงเป็น พ.ศ. ให้)
    "supplier_code": "ดิจิตอล จำกัด",
    "ref_rr_no": "RR6808-0001",            # ใบซื้อเดิมที่จะหักกลบ (required)
    "original_amount": 10000,              # มูลค่าตามใบกำกับเดิม
    "debit_note_no": "07",                 # เลขที่ใบอนุมัติลดหนี้ของผู้ขาย
    "debit_note_date": "2026-08-12",
    "remarks": "คืนของชำรุด 2 ชิ้น ตามใบอนุมัติ 07",   # จะถูกตัดเหลือ 30 ตัว
    "items": [
        # ส่งคืนของจริง -> Express ตัดสต็อก ต้องมี unit_price
        {"code": "ITEM-001", "return_goods": "Y", "qty": 2, "unit_price": 500},
        # ลดราคาอย่างเดียว -> ไม่ตัดสต็อก ต้องมี discount_per_unit
        {"code": "ITEM-002", "return_goods": "N", "qty": 10, "discount_per_unit": 15},
    ],
    # "settlement_type": "เก็บไว้หักตอนจ่ายชำระหนี้",  # ไม่ใส่ = ใช้ default ของ Express
    # "allow_exceed_original": True,   # เปิดเฉพาะเมื่อยืนยันว่ายอดลดเกินใบเดิมจริง
    "idempotency_key": "GR-2026-08-12-RR6808-0001",
}


EPILOG = """ตัวอย่าง:
  python express_gr_worker.py --guide
  python express_gr_worker.py --dry-run --user ADMIN --password 1234 --company 01
  python express_gr_worker.py --strategy keyboard --data gr_payload.json
  python express_gr_worker.py --exe "C:\\EXPRESS\\Express.exe" --user ADMIN --password 1234

exit codes: 0 สำเร็จ | 1 ล้มเหลว | 2 เอกสารซ้ำ (ให้คนตรวจ) | 3 ข้อมูลไม่ผ่านการตรวจ
"""


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_base_arg_parser(
        "RPA worker: Express ERP ใบลดหนี้ / ส่งคืนสินค้า (GR)", EPILOG)
    args = parser.parse_args(argv)

    if args.guide:
        print_accessibility_insights_guide()
        return 0

    return run_worker_cli(ExpressGRWorker, args, DUMMY_DATA,
                          create_method="create_debit_note_gr")


if __name__ == "__main__":
    sys.exit(main())
