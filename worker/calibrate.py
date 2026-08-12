#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
calibrate.py — เครื่องมือเตรียม/ตรวจ selector และ popup rule ของ Express workers

ตัวนี้ **ไม่ import pywinauto และไม่แตะ Express** จึงรันได้ทุกเครื่อง ทุก Python 3.10+
รวมถึงเครื่องพัฒนาที่ไม่ได้ติดตั้ง Express — ใช้คู่กับ inspect_express_ui.py ที่ต้องรัน
บนเครื่องที่มี Express จริงเท่านั้น

แบ่งงานกันแบบนี้:

    เครื่องที่มี Express          เครื่องไหนก็ได้
    ------------------           ---------------
    inspect_express_ui.py   -->  calibrate.py --from-tree     -->  express_elements.json
      --json tree.json                                             (แล้วเอากลับไปวางที่เครื่อง Express)
    inspect_express_ui.py   -->  calibrate.py --from-dialogs  -->  DIALOG_RULES
      --watch-dialogs > watch.log

คำสั่ง
------
  python calibrate.py --inventory
      แสดง selector ทุกตัวที่โค้ดเรียกหา + สถานะว่ายืนยันแล้วหรือยังเป็นค่าเดา

  python calibrate.py --skeleton express_elements.new.json
      สร้างไฟล์เปล่าที่มีครบทุก key ให้ไปเติมค่าจริง

  python calibrate.py --check
      ตรวจ express_elements.json: key ที่พิมพ์ผิด, spec ที่ใช้ไม่ได้, ความคืบหน้า

  python calibrate.py --from-tree tree.json [--write]
      จับคู่ element ใน tree dump กับ key ที่โค้ดต้องการ แล้วเสนอ config ให้

  python calibrate.py --from-dialogs watch.log
      แปลงข้อความ popup ที่เก็บมาเป็นบรรทัด DIALOG_RULES

exit codes: 0 = ผ่าน | 1 = เจอปัญหาที่ต้องแก้ | 2 = อาร์กิวเมนต์/ไฟล์ผิด
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterator, Optional

HERE = Path(__file__).resolve().parent
ELEMENTS_FILE = HERE / "express_elements.json"

# ไฟล์ที่มีทั้ง "ค่า default ในโค้ด" และ "จุดที่เรียกใช้ selector" -> ใช้กับเอกสารชนิดไหน
FILE_OWNER = {
    "express_base.py": "shared",
    "express_rr_worker.py": "RR",
    "express_gr_worker.py": "GR",
}
SOURCE_FILES = list(FILE_OWNER)

# ชื่อตัวแปร dict ที่ถือ selector default -> ใช้กับเอกสารชนิดไหน
DICT_OWNER = {"BASE_ELEMENTS": "shared", "RR_ELEMENTS": "RR", "GR_ELEMENTS": "GR"}
ELEMENT_DICT_NAMES = tuple(DICT_OWNER)

# ชนิดเอกสารที่ใช้เป็นหัวข้อ scope ใน express_elements.json (ตรงกับ express_base.DOCUMENT_PREFIXES)
DOCUMENT_PREFIXES = ("RR", "GR", "PS", "OE", "IV", "SR", "RE")

# เมธอดที่รับ (group, key) เป็นสองอาร์กิวเมนต์แรก
LOOKUP_METHODS = ("_find", "_click", "_fill_field")

# key ที่เป็น metadata ของกลุ่ม ไม่ใช่ selector ของ control
GROUP_META_KEYS = {"title_re", "items", "col_status_index"}

RULE = "=" * 78
THIN = "-" * 78


# ---------------------------------------------------------------------------
# ค่าที่ "เดา" กับค่าที่ "ยืนยันแล้ว"
# ---------------------------------------------------------------------------
# auto_id แบบ camelCase (txtSupplier, btnSearchPO, gridPO) คือค่าที่เขียนไว้ตอนร่าง
# โค้ด ไม่ได้มาจากการส่องหน้าจอจริง — Express เป็น Visual FoxPro ซึ่งตามปกติจะไม่มี
# AutomationId ให้เลย ค่าพวกนี้จึงเกือบแน่นอนว่าใช้ไม่ได้
GUESSED_AUTO_ID = re.compile(r"^(txt|btn|grid|cmb|lst|chk)[A-Z]")


def looks_guessed(spec: dict[str, Any]) -> bool:
    auto_id = spec.get("auto_id")
    return isinstance(auto_id, str) and bool(GUESSED_AUTO_ID.match(auto_id))


# ---------------------------------------------------------------------------
# อ่านโค้ดโดยไม่ import (จะได้ไม่ต้องมี pywinauto)
# ---------------------------------------------------------------------------
def parse_source(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def extract_element_dicts(tree: ast.Module) -> dict[str, Any]:
    """ดึง dict ค่า default ออกมาจาก assignment ระดับ module"""
    found: dict[str, Any] = {}
    for node in tree.body:
        # ทั้งสองแบบต้องรับ: BASE_ELEMENTS = {...} (Assign)
        # และ RR_ELEMENTS: dict[str, Any] = {...} (AnnAssign — แบบที่โค้ดจริงใช้)
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue

        for target in targets:
            name = getattr(target, "id", None)
            if name not in ELEMENT_DICT_NAMES:
                continue
            try:
                found[name] = ast.literal_eval(value)
            except (ValueError, SyntaxError):
                # ค่าที่ประกอบจาก deep_merge(...) ข้ามไป — ต้นทางอยู่ในตัวที่ literal อยู่แล้ว
                pass
    return found


def extract_lookups(tree: ast.Module, source_name: str) -> list[tuple[str, str, int, str]]:
    """หา self._find("group", "key") ทุกจุด คืน (group, key, บรรทัด, ไฟล์)"""
    hits: list[tuple[str, str, int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute) or func.attr not in LOOKUP_METHODS:
            continue
        if len(node.args) < 2:
            continue
        group, key = node.args[0], node.args[1]
        if isinstance(group, ast.Constant) and isinstance(key, ast.Constant):
            if isinstance(group.value, str) and isinstance(key.value, str):
                hits.append((group.value, key.value, node.lineno, source_name))
    return hits


class Inventory:
    """ทุกอย่างที่รู้ได้จากโค้ด โดยไม่ต้องรัน"""

    def __init__(self) -> None:
        self.defaults: dict[str, dict[str, Any]] = {}
        self.lookups: list[tuple[str, str, int, str]] = []
        # group -> "shared" หรือชุด doc prefix ที่ประกาศ group นี้
        self.group_owners: dict[str, set[str]] = {}

    @classmethod
    def load(cls) -> "Inventory":
        inv = cls()
        for filename in SOURCE_FILES:
            path = HERE / filename
            if not path.exists():
                continue
            tree = parse_source(path)
            for dict_name, dict_value in extract_element_dicts(tree).items():
                merge_groups(inv.defaults, dict_value)
                owner = DICT_OWNER.get(dict_name, "shared")
                for group in dict_value:
                    inv.group_owners.setdefault(group, set()).add(owner)
            inv.lookups.extend(extract_lookups(tree, filename))
        return inv

    def scope_of(self, group: str) -> str:
        """คืน 'shared' ถ้า group นี้ใช้ค่าเดียวกันได้ทุกเอกสาร ไม่งั้นคืน 'per-doc'

        group อย่าง header_fields ถูกประกาศทั้งใน RR และ GR — ชื่อเดียวกันแต่คนละฟอร์ม
        จึงต้องแยก override ตามชนิดเอกสาร ไม่งั้น calibrate RR แล้วพัง GR
        """
        owners = self.group_owners.get(group, set())
        if owners == {"shared"} or not owners:
            return "shared"
        return "per-doc"

    def docs_for(self, group: str) -> list[str]:
        return sorted(o for o in self.group_owners.get(group, set()) if o != "shared")

    def required_for(self, doc: str) -> dict[str, set[str]]:
        """key ที่เอกสารชนิดนี้ใช้จริง = ที่ base ใช้ + ที่ worker ตัวนั้นใช้

        ไม่ใช่ทุก key ของ group — GR ใช้ item_dialog.txt_return_goods แต่ RR ไม่ใช้
        """
        needed: dict[str, set[str]] = {}
        for group, key, _, filename in self.lookups:
            owner = FILE_OWNER.get(filename, "shared")
            if owner in ("shared", doc):
                needed.setdefault(group, set()).add(key)
        return needed

    @property
    def required(self) -> dict[str, set[str]]:
        """group -> set(key) ที่โค้ดเรียกหาจริง"""
        needed: dict[str, set[str]] = {}
        for group, key, _, _ in self.lookups:
            needed.setdefault(group, set()).add(key)
        return needed

    def default_spec(self, group: str, key: str) -> Optional[dict[str, Any]]:
        spec = self.defaults.get(group, {}).get(key)
        return spec if isinstance(spec, dict) else None

    def sites(self, group: str, key: str) -> list[str]:
        return [f"{f}:{ln}" for g, k, ln, f in self.lookups if g == group and k == key]


def merge_groups(dst: dict[str, dict[str, Any]], src: dict[str, Any]) -> None:
    for group, body in src.items():
        if isinstance(body, dict):
            dst.setdefault(group, {}).update(body)


# ---------------------------------------------------------------------------
# express_elements.json
# ---------------------------------------------------------------------------
def load_raw(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    # key ที่ขึ้นต้นด้วย _ เป็นคำอธิบายในไฟล์ ไม่ใช่ selector
    return {k: v for k, v in raw.items() if not k.startswith("_")}


def split_sections(raw: dict[str, Any]) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """แยกส่วนที่ใช้ร่วม ออกจากส่วนที่ผูกกับชนิดเอกสาร — ให้ตรงกับ express_base"""
    shared = {k: v for k, v in raw.items() if k not in DOCUMENT_PREFIXES}
    scoped = {k: v for k, v in raw.items() if k in DOCUMENT_PREFIXES and isinstance(v, dict)}
    return shared, scoped


def flatten_for(raw: dict[str, Any], doc: Optional[str]) -> dict[str, Any]:
    """มุมมองรวมของ selector ที่ worker หนึ่งตัวจะเห็นจริง ๆ"""
    shared, scoped = split_sections(raw)
    merged: dict[str, Any] = {g: dict(b) for g, b in shared.items() if isinstance(b, dict)}
    if doc and doc in scoped:
        for group, body in scoped[doc].items():
            if isinstance(body, dict):
                merged.setdefault(group, {}).update(body)
    return merged


def spec_is_usable(spec: Any) -> tuple[bool, str]:
    """spec ต้องมีอย่างน้อยหนึ่ง field ที่ child_window() รู้จัก"""
    if not isinstance(spec, dict):
        return False, "ต้องเป็น object"
    known = {"auto_id", "name", "name_re", "control_type", "class_name", "found_index", "title", "title_re"}
    used = set(spec) & known
    if not used:
        return False, f"ไม่มี field ที่ใช้ค้นหาได้เลย (รู้จัก: {', '.join(sorted(known))})"
    if used == {"found_index"}:
        return False, "มีแต่ found_index — ต้องมีเงื่อนไขอื่นประกอบ ไม่งั้นจับ element ผิดตัว"
    unknown = set(spec) - known
    if unknown:
        return False, f"field ที่ไม่รู้จัก: {', '.join(sorted(unknown))}"
    return True, ""


# ---------------------------------------------------------------------------
# --inventory
# ---------------------------------------------------------------------------
def cmd_inventory(inv: Inventory, overrides: dict[str, Any]) -> int:
    print(RULE)
    print("SELECTOR INVENTORY — ทุก key ที่โค้ดเรียกหา")
    print(RULE)
    print("สถานะ:  [ok] ยืนยันแล้วใน express_elements.json")
    print("        [??] มีค่า default ในโค้ด แต่เป็นค่าเดา ยังไม่ได้ส่องหน้าจอจริง")
    print("        [--] ไม่มีค่าเลย -> ตกไปใช้ keyboard fallback (ไม่ใช่ error)")
    print()

    total = confirmed = guessed = missing = 0
    for group in sorted(inv.required):
        print(THIN)
        print(f"### {group}")
        for key in sorted(inv.required[group]):
            total += 1
            override = overrides.get(group, {}).get(key) if isinstance(overrides.get(group), dict) else None
            default = inv.default_spec(group, key)

            if isinstance(override, dict):
                confirmed += 1
                mark, detail = "ok", compact(override)
            elif default and looks_guessed(default):
                guessed += 1
                mark, detail = "??", f"{compact(default)}  <- ค่าเดา"
            elif default:
                guessed += 1
                mark, detail = "??", compact(default)
            else:
                missing += 1
                mark, detail = "--", "(ไม่มี)"

            print(f"  [{mark}] {key:<22} {detail}")
            for site in inv.sites(group, key):
                print(f"       ใช้ที่ {site}")

    print()
    print(RULE)
    print(f"รวม {total} key:  ยืนยันแล้ว {confirmed}  |  ยังเป็นค่าเดา {guessed}  |  ไม่มีค่า {missing}")
    print(RULE)
    if guessed:
        print()
        print("⚠ ค่าเดาที่ใช้ไม่ได้จริง 'แพงกว่า' การไม่ใส่ค่า")
        print(f"  แต่ละครั้งที่หา selector ไม่เจอ จะรอจนครบ probe_timeout ก่อนจึง fallback")
        print("  ถ้ายังไม่ได้ยืนยันกับ Express ตัวจริง แนะนำให้ลบ key นั้นออกจากโค้ด")
    return 0


def compact(spec: dict[str, Any]) -> str:
    return json.dumps(spec, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------------------
# --skeleton
# ---------------------------------------------------------------------------
def cmd_skeleton(inv: Inventory, out_path: Path) -> int:
    skeleton: dict[str, Any] = {
        "_README": [
            "ไฟล์นี้ merge ทับค่า default ในโค้ดตอน runtime — แก้ที่นี่ไม่ต้องแตะ Python",
            "",
            "วิธีเติม: รัน inspect_express_ui.py บนเครื่องที่มี Express แล้วเอาค่าจริงมาใส่",
            "   python inspect_express_ui.py --index 0 --json tree.json",
            "   python calibrate.py --from-tree tree.json",
            "",
            "key ไหนที่ยังไม่ได้ยืนยัน ให้ลบทิ้งไปเลย ดีกว่าใส่ค่าเดา",
            "เพราะ selector ที่หาไม่เจอจะเสียเวลารอ timeout ก่อน fallback ไป keyboard",
            "",
            "ตรวจไฟล์นี้ได้ด้วย: python calibrate.py --check",
        ],
    }

    def group_body(group: str, keys: set[str]) -> dict[str, Any]:
        body: dict[str, Any] = {}
        default_group = inv.defaults.get(group, {})
        if "title_re" in default_group:
            body["title_re"] = default_group["title_re"]
        for key in sorted(keys):
            body[key] = {"auto_id": "", "name": "", "control_type": ""}
        return body

    per_doc: dict[str, dict[str, Any]] = {}
    for group in sorted(inv.required):
        if inv.scope_of(group) == "shared":
            skeleton[group] = group_body(group, inv.required[group])
            continue
        for doc in inv.docs_for(group):
            keys = inv.required_for(doc).get(group)
            if keys:
                per_doc.setdefault(doc, {})[group] = group_body(group, keys)

    for doc in sorted(per_doc):
        skeleton[doc] = per_doc[doc]

    out_path.write_text(json.dumps(skeleton, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    total = sum(len(v) for v in inv.required.values())
    print(f"เขียน skeleton ครบ {total} key ลง {out_path}")
    print()
    print("ขั้นถัดไป: ลบ key ที่ยังไม่ได้ยืนยันออก แล้วเติมเฉพาะค่าที่ส่องมาจริง")
    print("           field ที่เว้นว่าง (\"\") จะถูก --check นับว่ายังไม่ได้เติม")
    return 0


# ---------------------------------------------------------------------------
# --check
# ---------------------------------------------------------------------------
def check_section(inv: Inventory, label: str, section: dict[str, Any],
                  problems: list[str], warnings: list[str]) -> int:
    """ตรวจ selector หนึ่งชุด คืนจำนวน key ที่ใช้งานได้จริง"""
    required = inv.required
    confirmed = 0

    for group, body in section.items():
        where = f"{label}{group}"
        if not isinstance(body, dict):
            problems.append(f"{where}: ต้องเป็น object")
            continue
        if group not in required and group not in inv.defaults:
            # พิมพ์ผิดตรงนี้คือความผิดพลาดที่เงียบที่สุด — โค้ดจะไม่มีวันอ่าน key นี้เลย
            problems.append(f"{where}: โค้ดไม่เคยอ่าน group นี้ (พิมพ์ผิด?)")
            continue
        if not label and inv.scope_of(group) == "per-doc":
            docs = "/".join(inv.docs_for(group)) or "แต่ละชนิดเอกสาร"
            problems.append(
                f"{where}: group นี้เป็นคนละฟอร์มกันในแต่ละชนิดเอกสาร "
                f"ต้องย้ายไปอยู่ใต้หัวข้อ {docs} ไม่ใช่ระดับบนสุด"
            )
            continue

        for key, spec in body.items():
            if key in GROUP_META_KEYS or key.startswith("_"):
                continue
            if key not in required.get(group, set()):
                problems.append(f"{where}.{key}: โค้ดไม่เคยอ่าน key นี้ (พิมพ์ผิด?)")
                continue

            if isinstance(spec, dict):
                filled = {k: v for k, v in spec.items() if v not in ("", None)}
                if not filled:
                    warnings.append(f"{where}.{key}: ยังเป็นช่องว่าง ยังไม่ได้เติม")
                    continue
                ok, reason = spec_is_usable(filled)
                if not ok:
                    problems.append(f"{where}.{key}: {reason}")
                else:
                    confirmed += 1
                    if looks_guessed(filled):
                        warnings.append(
                            f"{where}.{key}: auto_id {filled['auto_id']!r} หน้าตาเหมือนค่าเดา "
                            "— ยืนยันแล้วจริงหรือ?"
                        )
            else:
                problems.append(f"{where}.{key}: ต้องเป็น object")

    return confirmed


def cmd_check(inv: Inventory, raw: dict[str, Any], path: Path) -> int:
    print(RULE)
    print(f"CHECK — {path}")
    print(RULE)

    if not path.exists():
        print("ไม่พบไฟล์ — สร้างด้วย: python calibrate.py --skeleton express_elements.json")
        return 1

    problems: list[str] = []
    warnings: list[str] = []
    shared, scoped = split_sections(raw)

    confirmed = check_section(inv, "", shared, problems, warnings)
    for doc in sorted(scoped):
        confirmed += check_section(inv, f"{doc}.", scoped[doc], problems, warnings)

    total = sum(len(v) for v in inv.required.values())

    if problems:
        print()
        print(f"❌ ปัญหาที่ต้องแก้ ({len(problems)})")
        for item in problems:
            print(f"   - {item}")

    if warnings:
        print()
        print(f"⚠  ควรดู ({len(warnings)})")
        for item in warnings:
            print(f"   - {item}")

    print()
    print(THIN)
    pct = (confirmed / total * 100) if total else 0.0
    print(f"ยืนยันแล้ว {confirmed}/{total} key ({pct:.0f}%)")
    print(THIN)
    if not problems and not warnings:
        print("ไม่พบปัญหา")
    if confirmed == 0:
        print()
        print("ยังไม่ได้ยืนยัน selector สักตัว — ระบบจะทำงานด้วย keyboard fallback ล้วน")
        print("ตั้ง strategy=\"keyboard\" ไปเลยจะเร็วกว่า ไม่ต้องเสียเวลา probe ทีละช่อง")
    return 1 if problems else 0


# ---------------------------------------------------------------------------
# --from-tree
# ---------------------------------------------------------------------------
# คำใบ้ว่า key ไหนควรจับกับ element ที่มีข้อความแบบไหน
KEY_HINTS: dict[str, list[str]] = {
    "btn_add": ["เพิ่ม", "add"],
    "btn_save": ["บันทึก", "save"],
    "btn_ok": ["ตกลง", "ok"],
    "btn_qty_ok": ["ตกลง", "ok"],
    "btn_process": ["ทำงาน", "process"],
    "btn_select_all": ["เลือกทุกรายการ", "ทุกรายการ", "select all"],
    "btn_search_po": ["ใบสั่งซื้อ", "ค้นหา", "search"],
    "btn_search_rr": ["ใบซื้อ", "ค้นหา", "search"],
    "txt_date": ["วันที่"],
    "txt_supplier": ["ผู้จำหน่าย", "ผู้ขาย"],
    "txt_bill_no": ["เลขที่บิล", "เลขที่ใบกำกับ"],
    "txt_bill_date": ["ลงวันที่", "วันที่บิล"],
    "txt_doc_no": ["เลขที่"],
    "txt_remarks": ["หมายเหตุ"],
    "txt_qty": ["จำนวน"],
    "txt_return_goods": ["ส่งคืน", "รับคืน"],
    "txt_debit_note_no": ["ใบอนุมัติ", "ลดหนี้"],
    "txt_debit_note_date": ["ลงวันที่", "วันที่"],
    "txt_original_amount": ["มูลค่า", "จำนวนเงิน", "ยอด"],
    "cmb_type": ["ประเภท"],
    "cmb_company": ["บริษัท"],
    "grid": ["grid", "table", "list"],
    "grid_area": ["grid", "table", "list"],
}

TYPE_HINTS: dict[str, tuple[str, ...]] = {
    "txt": ("Edit", "Document", "ComboBox"),
    "btn": ("Button", "SplitButton"),
    "cmb": ("ComboBox",),
    "grid": ("Table", "DataGrid", "List", "Custom"),
}


def iter_tree(node: dict[str, Any]) -> Iterator[dict[str, Any]]:
    yield node
    for child in node.get("children", []) or []:
        yield from iter_tree(child)


def load_tree_nodes(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    roots = data if isinstance(data, list) else [data]
    nodes: list[dict[str, Any]] = []
    for root in roots:
        # ไฟล์อาจเป็น {"uia": {...}, "win32": {...}} ตาม backend
        if isinstance(root, dict) and "children" not in root and "name" not in root:
            for sub in root.values():
                if isinstance(sub, dict):
                    nodes.extend(iter_tree(sub))
        elif isinstance(root, dict):
            nodes.extend(iter_tree(root))
    return nodes


HINT_BONUS = 40
# ต้องมีหลักฐานจากชื่อเสมอ (HINT_BONUS) ไม่ใช่แค่ "ชนิด control ตรง + มี auto_id"
# ไม่งั้นทุก key ที่ขึ้นต้นด้วย txt_ จะไปเกาะ Edit ตัวแรกที่เจอเหมือนกันหมด
MIN_SCORE = HINT_BONUS + 25


def score_node(key: str, node: dict[str, Any]) -> int:
    prefix = key.split("_")[0]
    name = (node.get("name") or "").lower()
    auto_id = (node.get("auto_id") or "").lower()
    ctrl = node.get("control_type") or ""
    cls = node.get("class_name") or ""

    score = 0
    for hint in KEY_HINTS.get(key, []):
        hint_l = hint.lower()
        if hint_l and (hint_l in name or hint_l in auto_id):
            score += HINT_BONUS
            break
    wanted = TYPE_HINTS.get(prefix, ())
    if wanted and (ctrl in wanted or any(w.lower() in cls.lower() for w in wanted)):
        score += 25
    if node.get("auto_id"):
        score += 15
    if node.get("is_visible"):
        score += 5
    if node.get("is_enabled"):
        score += 5
    return score


def node_to_spec(node: dict[str, Any]) -> dict[str, Any]:
    spec: dict[str, Any] = {}
    if node.get("auto_id"):
        spec["auto_id"] = node["auto_id"]
    elif node.get("name"):
        spec["name"] = node["name"]
    if node.get("control_type"):
        spec["control_type"] = node["control_type"]
    elif node.get("class_name"):
        spec["class_name"] = node["class_name"]
    return spec


def cmd_from_tree(inv: Inventory, tree_path: Path, write: bool, doc: Optional[str]) -> int:
    if not tree_path.exists():
        print(f"ไม่พบไฟล์ {tree_path}", file=sys.stderr)
        return 2

    nodes = [n for n in load_tree_nodes(tree_path) if isinstance(n, dict)]
    print(RULE)
    print(f"FROM TREE — {tree_path}  ({len(nodes)} element)")
    print(RULE)

    if not nodes:
        print("tree ว่างเปล่า — เป็นพฤติกรรมปกติของ FoxPro ที่ UIA มองไม่เห็น child control")
        print("ถ้าเป็นแบบนั้น ให้ยอมรับว่าต้องใช้ strategy=\"keyboard\" ล้วน")
        return 0

    # ถ้าระบุชนิดเอกสารแล้ว อย่าไปเสนอ group ของเอกสารชนิดอื่น
    # (dump หนึ่งครั้งคือหนึ่งหน้าต่าง — rr_popup ไม่มีทางอยู่ในหน้าจอของ RR)
    required = inv.required_for(doc) if doc else inv.required

    proposal: dict[str, Any] = {}
    matched = 0
    contested: list[str] = []
    # element ตัวเดียวถูกเสนอให้หลาย key = อย่างน้อยหนึ่ง key ต้องผิด
    # เช็คข้าม group ด้วย เพราะทั้ง dump นี้คือหน้าต่างเดียวกัน
    claimed: dict[str, str] = {}

    for group in sorted(required):
        lines: list[str] = []

        for key in sorted(required[group]):
            ranked = sorted(((score_node(key, n), n) for n in nodes), key=lambda p: -p[0])
            best_score, best = ranked[0]
            if best_score < MIN_SCORE:
                lines.append(f"  [--] {key:<22} ไม่เจอตัวที่มั่นใจพอ")
                continue
            spec = node_to_spec(best)
            if not spec:
                lines.append(f"  [--] {key:<22} element ที่เจอไม่มีทั้ง auto_id และ name")
                continue

            fingerprint = compact(spec)
            if fingerprint in claimed:
                owner = claimed[fingerprint]
                contested.append(f"{owner} กับ {group}.{key} ชี้ไป element เดียวกัน {fingerprint}")
                lines.append(f"  [!!] {key:<22} ชนกับ {owner} — ต้องเลือกด้วยตาเองว่าตัวไหนคือตัวจริง")
                continue
            claimed[fingerprint] = f"{group}.{key}"

            matched += 1
            proposal.setdefault(group, {})[key] = spec
            runner_up = ranked[1][0] if len(ranked) > 1 else 0
            flag = "  ⚠ คะแนนใกล้ตัวรอง ตรวจด้วยตา" if best_score - runner_up < 15 else ""
            lines.append(f"  [{best_score:>3}] {key:<22} {compact(spec)}{flag}")

        if lines:
            print(THIN)
            print(f"### {group}")
            for line in lines:
                print(line)

    if contested:
        print()
        print(THIN)
        print(f"⚠ element ที่ถูกแย่งกัน {len(contested)} คู่ — ไม่ถูกเขียนลงไฟล์")
        for item in contested:
            print(f"   - {item}")

    total = sum(len(v) for v in required.values())
    print()
    print(RULE)
    print(f"จับคู่ได้ {matched}/{total} key" + (f" ของเอกสาร {doc}" if doc else ""))
    print(RULE)
    print()
    print("⚠ ทุกบรรทัดข้างบนเป็น 'ข้อเสนอ' ที่เดาจากชื่อ ไม่ใช่การยืนยัน")
    print("  ต้องเอาไปทดสอบด้วย --strategy control ทีละใบก่อนถือว่าใช้ได้จริง")

    # group ที่เป็นคนละฟอร์มกันในแต่ละเอกสาร ต้องเขียนใต้หัวข้อชนิดเอกสาร
    needs_doc = [g for g in proposal if inv.scope_of(g) == "per-doc"]
    if needs_doc and not doc:
        print()
        print(f"⚠ group ต่อไปนี้เป็นคนละฟอร์มกันในแต่ละชนิดเอกสาร: {', '.join(sorted(needs_doc))}")
        print("  ต้องระบุ --doc RR (หรือ GR ฯลฯ) ว่ากำลัง calibrate หน้าไหนอยู่")
        print("  ไม่งั้นค่าที่ได้จะไปทับเอกสารชนิดอื่นที่เป็นคนละฟอร์มด้วย")
        return 1

    scoped_proposal: dict[str, Any] = {}
    for group, body in proposal.items():
        if inv.scope_of(group) == "per-doc" and doc:
            scoped_proposal.setdefault(doc, {})[group] = body
        else:
            scoped_proposal[group] = body

    if write:
        out = HERE / "express_elements.suggested.json"
        out.write_text(json.dumps(scoped_proposal, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print()
        print(f"เขียนข้อเสนอลง {out}")
        print("ตรวจด้วยตา แล้ว merge เข้า express_elements.json (อย่าเขียนทับทั้งไฟล์ —")
        print("ในไฟล์จริงมีค่าของเอกสารชนิดอื่นอยู่ด้วย)")
    else:
        print("  เติม --write เพื่อเขียนลง express_elements.suggested.json")
    return 0


# ---------------------------------------------------------------------------
# --from-dialogs
# ---------------------------------------------------------------------------
TEXT_LINE = re.compile(r"^\s*-\s+'(?P<text>.+)'\s*$")
TITLE_LINE = re.compile(r"^\s*title\s*:\s*'(?P<text>.+)'\s*$")

# ป้ายปุ่มที่ปรากฏในแทบทุก popup — ไม่ใช่ข้อความที่ใช้แยกแยะ dialog ได้
BUTTON_LABELS = {
    "ตกลง", "ยกเลิก", "ใช่", "ไม่", "ยืนยัน", "ปิด", "ออก",
    "OK", "Cancel", "Yes", "No", "Close", "&OK", "&Yes", "&No", "&Cancel",
}
MIN_MESSAGE_LEN = 8

# คำที่บอกได้ว่า popup นี้ควรตอบยังไง
ACTION_HINTS: list[tuple[str, str, str]] = [
    (r"ซ้ำ|มีอยู่แล้ว|ซ้ำกัน", "decline", "เอกสารซ้ำ — ห้ามบันทึกทับ"),
    (r"ยกเลิก|ละทิ้ง|ไม่บันทึก", "abort", "ยืนยันตอนเรากด ESC เอง"),
    (r"ต้นทุน|FIFO|ปรับปรุง", "accept", "popup ปรับต้นทุน"),
    (r"เกินวงเงิน|เครดิต|วงเงิน", "accept", "เตือนวงเงินเจ้าหนี้"),
    (r"ยอดเงินไม่เรียบร้อย|ยอดไม่ตรง|ไม่เท่ากับ", "accept", "ยอดจ่ายยังไม่ครบ (ขั้นตอนปกติของ PS/RE)"),
    (r"บันทึก|ต้องการบันทึก", "accept", "ยืนยันการบันทึก"),
]


def suggest_action(text: str) -> tuple[str, str]:
    for pattern, action, why in ACTION_HINTS:
        if re.search(pattern, text):
            return action, why
    return "accept", "ยังไม่รู้จัก — ตรวจด้วยตาก่อนว่าตอบ accept ปลอดภัยจริง"


def cmd_from_dialogs(log_path: Path) -> int:
    if not log_path.exists():
        print(f"ไม่พบไฟล์ {log_path}", file=sys.stderr)
        return 2

    texts: list[str] = []
    titles: list[str] = []
    skipped: list[str] = []
    for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
        title_match = TITLE_LINE.match(line)
        if title_match:
            title = title_match.group("text").strip()
            if title and title not in titles:
                titles.append(title)
            continue

        text_match = TEXT_LINE.match(line)
        if not text_match:
            continue
        text = text_match.group("text").strip()
        if not text or text in texts or text in skipped:
            continue
        # ป้ายปุ่มไม่ใช่ข้อความของ popup — ถ้าเอามาเป็นกฎ ("ตกลง") จะไป match
        # แทบทุก dialog แล้วกลืนกฎที่เจาะจงกว่าที่อยู่ถัดไป
        if text in BUTTON_LABELS or len(text) < MIN_MESSAGE_LEN:
            skipped.append(text)
            continue
        texts.append(text)

    print(RULE)
    print(f"FROM DIALOGS — {log_path}  ({len(texts)} ข้อความ, ข้าม {len(skipped)})")
    print(RULE)

    if titles:
        print()
        print("title ของหน้าต่างที่เจอ (ใช้เป็น title_re แยกแยะ popup ได้ ไม่ใช่กฎ):")
        for title in titles:
            print(f"  - {title!r}")

    if skipped:
        print()
        print(f"ข้ามเพราะเป็นป้ายปุ่ม/ข้อความสั้นเกินไป: {', '.join(repr(s) for s in skipped)}")

    if not texts:
        print("ไม่พบข้อความ popup ในไฟล์นี้")
        print()
        print("ถ้า --watch-dialogs รายงานว่า 'texts inside: (none)' แปลว่า FoxPro วาดข้อความเอง")
        print("UIA จึงอ่านไม่ได้ ทางออกคือ:")
        print("  1. ใช้ --screenshot เก็บภาพ popup แล้วอ่านด้วยตา")
        print("  2. แยกแยะ popup ด้วย title / class_name / ขนาดหน้าต่างแทนข้อความ")
        return 0

    print()
    print("บรรทัดข้างล่างเอาไปวางใน COMMON_DIALOG_RULES (express_base.py)")
    print("หรือ DIALOG_RULES ของ worker แต่ละตัว — ตัวแรกที่ match ชนะ เรียงลำดับให้ดี")
    print()
    print("DIALOG_RULES = [")
    for text in texts:
        action, why = suggest_action(text)
        print(f"    (r{escape_regex(text)!r}, {action!r}),  # {why}")
    print("]")
    print()
    print("⚠ ตรวจทุกบรรทัดก่อนใช้ โดยเฉพาะตัวที่ระบบเดาว่า accept")
    print("  popup ที่ควรตอบ decline แต่ไปตอบ accept = บันทึกเอกสารซ้ำเข้าไปจริง")
    return 0


def escape_regex(text: str) -> str:
    """ตัดให้สั้นและ escape — ใช้ช่วงต้นของข้อความที่นิ่งที่สุดเป็น pattern

    ไม่ใช้ re.escape ตรง ๆ เพราะมัน escape ช่องว่างเป็น '\\ ' ด้วย (เผื่อ re.VERBOSE)
    ซึ่งอ่านยากโดยไม่ได้ประโยชน์ในกฎที่คนต้องมานั่งอ่าน
    """
    trimmed = text.strip().strip(".").strip()[:40]
    return "".join(ch if ch.isalnum() or ch.isspace() else re.escape(ch) for ch in trimmed)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="calibrate.py",
        description="เตรียม/ตรวจ selector และ popup rule ของ Express workers (ไม่ต้องมี pywinauto)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--inventory", action="store_true", help="แสดง selector ทุกตัวที่โค้ดเรียกหา + สถานะ")
    mode.add_argument("--skeleton", metavar="OUT.JSON", help="สร้างไฟล์เปล่าที่มีครบทุก key")
    mode.add_argument("--check", action="store_true", help="ตรวจ express_elements.json")
    mode.add_argument("--from-tree", metavar="TREE.JSON", help="เสนอ selector จาก tree dump")
    mode.add_argument("--from-dialogs", metavar="WATCH.LOG", help="แปลงข้อความ popup เป็น DIALOG_RULES")

    parser.add_argument("--elements", metavar="PATH", default=str(ELEMENTS_FILE),
                        help="ตำแหน่ง express_elements.json (default: ข้าง ๆ สคริปต์นี้)")
    parser.add_argument("--write", action="store_true",
                        help="ใช้กับ --from-tree: เขียนข้อเสนอลง express_elements.suggested.json")
    parser.add_argument("--doc", metavar="RR|GR|...", choices=DOCUMENT_PREFIXES, default=None,
                        help="ชนิดเอกสารที่กำลัง calibrate (จำเป็นสำหรับ group ที่เป็นคนละฟอร์มกัน)")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass

    args = build_parser().parse_args(argv)
    elements_path = Path(args.elements)

    if args.from_dialogs:
        return cmd_from_dialogs(Path(args.from_dialogs))

    inv = Inventory.load()
    if not inv.lookups:
        print("อ่านโค้ด worker ไม่เจอเลย — รันสคริปต์นี้จากโฟลเดอร์ worker/", file=sys.stderr)
        return 2

    raw = load_raw(elements_path)

    if args.inventory:
        return cmd_inventory(inv, flatten_for(raw, args.doc))
    if args.skeleton:
        return cmd_skeleton(inv, Path(args.skeleton))
    if args.check:
        return cmd_check(inv, raw, elements_path)
    if args.from_tree:
        return cmd_from_tree(inv, Path(args.from_tree), args.write, args.doc)
    return 2


if __name__ == "__main__":
    sys.exit(main())
