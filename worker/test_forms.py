#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
test_forms.py — ตรวจว่าลำดับ field ใน express_forms.json ทำงานตรงตามที่ตั้งใจ

รันได้บนเครื่องที่ **ไม่มี pywinauto และไม่มี Express** เพราะแทนที่คำสั่งที่แตะ GUI
ทั้งหมดด้วยตัวบันทึก แล้วดูว่าลำดับที่ออกมาถูกไหม

    python test_forms.py

ตัวนี้จับ regression ของ "ลำดับ TAB" ได้ ซึ่งเป็นความผิดพลาดที่เงียบที่สุดในระบบ
(ข้อมูลลงผิดช่องโดยไม่มี error) — แต่ยัง **ไม่ได้พิสูจน์ว่าลำดับตรงกับ Express จริง**
เรื่องนั้นต้องไปจดจากหน้าจอด้วย Accessibility Insights -> Tab Stops
"""

from __future__ import annotations

import sys
from typing import Any

import express_base
from express_base import ValidationError
from express_gr_worker import DUMMY_DATA as GR_DATA, ExpressGRWorker
from express_rr_worker import DUMMY_DATA as RR_DATA, ExpressRRWorker


def record(worker: Any) -> list[str]:
    """แทนที่ทุกอย่างที่แตะ GUI ด้วยการจดว่า 'จะทำอะไร'"""
    trace: list[str] = []

    worker._focus_main = lambda: None
    worker._pause = lambda kind="field", factor=1.0: None
    worker.handle_dialogs = lambda **kw: trace.append(f"dialogs({kw.get('context', '')})")
    worker._click = lambda group, key, **kw: trace.append(f"click({key})")
    worker._skip_field = lambda label, count=1: trace.append(f"tab x{count} [{label}]")
    worker._fill_field = lambda group, key, value, **kw: trace.append(
        f"fill({key}={value!r}, after={kw.get('after', '{TAB}')})"
    )
    worker._select_po = lambda po: trace.append(f"call(_select_po, {po!r})")
    worker._select_reference_rr = lambda rr: trace.append(f"call(_select_reference_rr, {rr!r})")
    return trace


def run_header(worker_cls: type, data: dict[str, Any]) -> list[str]:
    worker = worker_cls(username="u", password="p", company="01")
    trace = record(worker)
    worker._header(data)
    return trace


# ลำดับที่คาดไว้ = ลำดับเดิมตอนที่ _header ยัง hardcode อยู่ใน Python
EXPECTED_RR = [
    "click(btn_add)",
    "dialogs(หลังกดเพิ่ม)",
    "tab x1 [แผนก]",
    "tab x1 [เลขที่ใบรับสินค้า (ให้ระบบ run RR เอง)]",
    "fill(txt_date='12/08/2569', after={TAB})",
    "fill(txt_supplier='ดิจิตอล จำกัด', after={ENTER})",
    "dialogs(หลังกรอกผู้จำหน่าย)",
    "call(_select_po, 'PO Number 1')",
    "fill(txt_bill_no='06/1225', after={TAB})",
    "fill(txt_bill_date='12/08/2569', after={TAB})",
    # ถูกตัดเหลือ 30 ตัวตามที่ Express จำกัด
    "fill(txt_remarks='รับของตามใบสั่งซื้อ PO Number ', after={TAB})",
    "tab x2 [เครดิต/ครบกำหนด (Express เติมจาก master)]",
    "dialogs(จบส่วนหัว)",
]

EXPECTED_GR = [
    "click(btn_add)",
    "dialogs(หลังกดเพิ่ม)",
    "tab x1 [เลขที่ใบลดหนี้ (ให้ระบบ run GR เอง)]",
    "fill(txt_date='12/08/2569', after={TAB})",
    "fill(txt_supplier='ดิจิตอล จำกัด', after={ENTER})",
    "dialogs(หลังกรอกผู้จำหน่าย)",
    "call(_select_reference_rr, 'RR6808-0001')",
    "fill(txt_original_amount='10000', after={TAB})",
    "fill(txt_debit_note_no='07', after={TAB})",
    "fill(txt_debit_note_date='12/08/2569', after={TAB})",
    "tab x1 [ประเภทราคา (ตามใบ RR ที่อ้างถึง)]",
    "fill(txt_remarks='คืนของชำรุด 2 ชิ้น ตามใบอนุมัต', after={TAB})",
    "dialogs(จบส่วนหัว)",
]


def compare(name: str, actual: list[str], expected: list[str]) -> bool:
    if actual == expected:
        print(f"  ok   {name}: {len(actual)} ขั้น ตรงตามลำดับที่คาดไว้")
        return True
    print(f"  FAIL {name}")
    for i in range(max(len(actual), len(expected))):
        got = actual[i] if i < len(actual) else "(ไม่มี)"
        want = expected[i] if i < len(expected) else "(ไม่มี)"
        mark = " " if got == want else ">"
        print(f"   {mark} {i:>2} got={got}")
        if got != want:
            print(f"        want={want}")
    return False


def test_missing_optional_still_tabs() -> bool:
    """ช่องที่ payload ไม่มีค่า ต้องยัง 'กด TAB ผ่าน' ไม่ใช่ข้ามเฉย ๆ

    ถ้าเผลอไม่กด TAB ช่องถัดไปทั้งหมดจะเลื่อน แล้วข้อมูลลงผิดช่องแบบเงียบ ๆ
    """
    data = {**RR_DATA}
    data.pop("bill_no", None)
    data["remarks"] = ""
    trace = run_header(ExpressRRWorker, data)

    ok = "tab x1 [เลขที่บิล]" in trace and "tab x1 [หมายเหตุ]" in trace
    full = len(trace) == len(EXPECTED_RR)
    print(f"  {'ok  ' if ok and full else 'FAIL'} ช่องว่างยังกด TAB ผ่าน "
          f"(จำนวนขั้น {len(trace)} ต้องเท่าเดิม {len(EXPECTED_RR)})")
    return ok and full


def test_required_missing_raises() -> bool:
    """ค่าที่บังคับต้องพังตั้งแต่ยังไม่แตะ Express ไม่ใช่ไปพังกลางฟอร์ม"""
    data = {**RR_DATA}
    data.pop("supplier_code")
    try:
        run_header(ExpressRRWorker, data)
    except ValidationError:
        print("  ok   ไม่มีผู้จำหน่าย -> ValidationError ก่อนกรอกจริง")
        return True
    print("  FAIL ไม่มีผู้จำหน่าย แต่ไม่ raise")
    return False


def test_menu_keys_from_config() -> bool:
    rr = ExpressRRWorker(username="u", password="p", company="01")
    gr = ExpressGRWorker(username="u", password="p", company="01")
    ok = (tuple(rr.settings["menu_keys"]) == ("%p", "4")
          and tuple(gr.settings["menu_keys"]) == ("%f", "2", "3"))
    print(f"  {'ok  ' if ok else 'FAIL'} menu_keys มาจาก express_forms.json "
          f"(RR={tuple(rr.settings['menu_keys'])}, GR={tuple(gr.settings['menu_keys'])})")
    return ok


def test_explicit_settings_win() -> bool:
    """ค่าที่ส่งมาทาง settings ต้องชนะ config เสมอ (ใช้ทดลองหน้างานได้)"""
    rr = ExpressRRWorker(username="u", password="p", company="01",
                         settings={"menu_keys": ("%x", "9")})
    ok = tuple(rr.settings["menu_keys"]) == ("%x", "9")
    print(f"  {'ok  ' if ok else 'FAIL'} settings ชนะ config ({tuple(rr.settings['menu_keys'])})")
    return ok


# ---------------------------------------------------------------------------
# popup ที่ "ถามให้เลือก" ไม่ใช่ "ถามให้ยืนยัน"
# ---------------------------------------------------------------------------
class FakeCtrl:
    def __init__(self, ok=True):
        self.ok, self.clicked = ok, False

    def exists(self, timeout=0):
        return self.ok

    def wrapper_object(self):
        return self

    def click_input(self):
        self.clicked = True


class FakeDialog:
    """popup ปลอมที่มีตัวเลือกชื่อ options เท่านั้น"""

    def __init__(self, options):
        self.options, self.picked = options, []

    def child_window(self, **kw):
        title = kw.get("title") or kw.get("title_re") or ""
        for opt in self.options:
            if opt in str(title):
                ctrl = FakeCtrl(True)
                self.picked.append(opt)
                return ctrl
        return FakeCtrl(False)

    def set_focus(self):
        pass


def test_choose_picks_option() -> bool:
    worker = ExpressIVStub()
    dlg = FakeDialog(["เกณฑ์เงินสด", "เกณฑ์สิทธิ"])
    ok = worker._choose_in_dialog(dlg, "เกณฑ์เงินสด")
    print(f"  {'ok  ' if ok else 'FAIL'} เลือกตัวเลือกใน popup ได้ (picked={dlg.picked[:1]})")
    return ok


def test_choose_missing_option_fails_loudly() -> bool:
    """เลือกไม่ได้ต้องคืน False — ห้ามเงียบแล้วปล่อยให้กดตกลงเอาค่า default"""
    worker = ExpressIVStub()
    dlg = FakeDialog(["อย่างอื่น"])
    ok = worker._choose_in_dialog(dlg, "เกณฑ์เงินสด")
    print(f"  {'ok  ' if not ok else 'FAIL'} หาตัวเลือกไม่เจอ -> คืน False ไม่กดตกลงมั่ว")
    return not ok


def test_config_dialog_rules_loaded() -> bool:
    worker = ExpressIVStub()
    match = next((r[1] for r in worker.dialog_rules if "เกณฑ์เงินสด" in r[0]), None)
    ok = match == "choose:เกณฑ์เงินสด"
    print(f"  {'ok  ' if ok else 'FAIL'} กฎ choose: ของ IV มาจาก express_forms.json ({match})")
    # กฎจาก config ต้องมาก่อนกฎกลาง
    first = worker.dialog_rules[0][0]
    order_ok = "ประเภทภาษีขาย" in first
    print(f"  {'ok  ' if order_ok else 'FAIL'} กฎจาก config มาก่อนกฎกลาง ({first[:24]}…)")
    return ok and order_ok


class ExpressIVStub(express_base.ExpressWorkerBase):
    DOC_PREFIX = "IV"
    DOC_NAME = "ขายเงินเชื่อ"


def test_choose_falls_back_to_configured_keys() -> bool:
    """UIA หาตัวเลือกไม่เจอ แต่ config ระบุคีย์ลัดไว้ -> ต้องส่งคีย์นั้น ไม่ใช่หยุดงาน"""
    worker = ExpressIVStub()
    sent: list[str] = []
    worker._keys = lambda spec, **kw: sent.append(spec)
    worker._pause = lambda kind="field", factor=1.0: None

    dlg = FakeDialog(["อย่างอื่น"])
    ok = worker._choose_in_dialog(dlg, "เกณฑ์เงินสด", keys="{DOWN}{ENTER}")
    used = sent == ["{DOWN}{ENTER}"]
    logged = any("choose-by-keys" in entry for entry in worker.dialog_log)
    print(f"  {'ok  ' if ok and used else 'FAIL'} ใช้คีย์สำรองจาก config ({sent})")
    print(f"  {'ok  ' if logged else 'FAIL'} บันทึกไว้ว่ายังไม่ได้ยืนยันผล (ตรวจย้อนหลังได้)")
    return ok and used and logged


def test_choose_without_keys_still_stops() -> bool:
    """ไม่มีคีย์สำรอง = ยังต้องหยุด ไม่ใช่เดาลำดับตัวเลือกเอง"""
    worker = ExpressIVStub()
    worker._keys = lambda spec, **kw: None
    ok = worker._choose_in_dialog(FakeDialog(["อย่างอื่น"]), "เกณฑ์เงินสด", keys=None)
    print(f"  {'ok  ' if not ok else 'FAIL'} ไม่มี keys -> ยังหยุดเหมือนเดิม")
    return not ok


def test_rule_carries_keys() -> bool:
    """กฎที่มี keys ต้องส่ง keys ออกมาให้ handle_dialogs ใช้"""
    worker = ExpressIVStub()
    worker.dialog_rules = [("ประเภทภาษีขาย", "choose:เกณฑ์เงินสด", "%c")] + list(worker.dialog_rules)
    action, keys = worker._decide_dialog_action("กรุณาเลือกประเภทภาษีขาย")
    ok = action == "choose:เกณฑ์เงินสด" and keys == "%c"
    print(f"  {'ok  ' if ok else 'FAIL'} กฎส่ง keys ต่อให้ handle_dialogs ({action}, {keys})")
    return ok



def main() -> int:
    express_base.log = express_base.setup_logging(None, 40)  # เงียบ log ระหว่างเทส

    print("ลำดับส่วนหัวตรงกับตอนที่ยัง hardcode อยู่:")
    results = [
        compare("RR", run_header(ExpressRRWorker, RR_DATA), EXPECTED_RR),
        compare("GR", run_header(ExpressGRWorker, GR_DATA), EXPECTED_GR),
    ]
    print("\nพฤติกรรมของ config:")
    results += [
        test_missing_optional_still_tabs(),
        test_required_missing_raises(),
        test_menu_keys_from_config(),
        test_explicit_settings_win(),
    ]
    print("\npopup ที่ถามให้เลือก:")
    results += [
        test_choose_picks_option(),
        test_choose_missing_option_fails_loudly(),
        test_config_dialog_rules_loaded(),
        test_choose_falls_back_to_configured_keys(),
        test_choose_without_keys_still_stops(),
        test_rule_carries_keys(),
    ]

    passed = sum(1 for r in results if r)
    print(f"\n{passed}/{len(results)} ผ่าน")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
