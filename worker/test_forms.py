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

    passed = sum(1 for r in results if r)
    print(f"\n{passed}/{len(results)} ผ่าน")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
