#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
inspect_express_ui.py -- เครื่องมือส่องโครงสร้าง UI ของโปรแกรม Express ERP (Visual FoxPro)

ทำไมต้องมีเครื่องมือนี้
-----------------------
Express ERP เขียนด้วย Visual FoxPro ซึ่ง "วาดหน้าจอเอง" ไม่ได้ใช้ control มาตรฐานของ Windows
ผลคือหลายหน้าจอจะ **ไม่มี child control ให้เห็นเลย** ทั้งฝั่ง UIA และ Win32
(เห็นแค่ window ตัวนอกสุดอันเดียว แล้วข้างในว่างเปล่า)

ดังนั้นก่อนจะเขียน selector ใด ๆ ลงไฟล์ express_elements.json ต้อง "พิสูจน์ด้วยของจริง" ก่อนว่า
เครื่องนี้ + Express เวอร์ชันนี้ มองเห็นอะไรบ้าง เครื่องมือนี้ทำหน้าที่นั้น:
ดัมพ์ control tree ด้วย backend ทั้งสองตัว (uia และ win32) พร้อมกัน วางเทียบกัน
แล้วสรุปให้ชัดว่าจะใช้กลยุทธ์ไหนได้จริง

  * เจอ control ที่มีชื่อ/auto_id เยอะ  -> ใช้ pywinauto แบบอ้างอิง control ได้ (control-based)
  * เจอแค่ window ตัวนอก ไม่มีลูก      -> ต้องใช้ keyboard macro แบบ deterministic (TAB/ENTER)
                                          selector จะใช้ไม่ได้เลย

ขั้นตอนการใช้งาน 3 ขั้น
------------------------
  1) เปิดโปรแกรม Express ERP บนเครื่องนี้ แล้วเปิดหน้าจอที่ต้องการทำ RPA ค้างไว้
     (เช่น หน้าซื้อ / ใบรับสินค้า) ให้หน้าจออยู่ในสถานะเดียวกับตอนที่บอทจะทำงานจริง
  2) รันเครื่องมือนี้ เช่น
        python inspect_express_ui.py --json tree.json --screenshot shot.png
     อ่านหัวข้อ "SELECTOR STUB" ที่พิมพ์ออกมา -- นั่นคือของที่เอาไปใช้ต่อได้ทันที
  3) ก๊อป element ที่ต้องการจาก SELECTOR STUB ไปวางใน express_elements.json
     (ไฟล์นี้จะ override ค่า EXPRESS_ELEMENTS ที่ฝังอยู่ใน express_rr_worker.py)

โหมดพิเศษที่มีประโยชน์มาก: --watch-dialogs
------------------------------------------
Express ชอบเด้ง modal popup (เช่น ปรับต้นทุน FIFO, ยืนยันการบันทึก) ที่โผล่แล้วหายเร็วมาก
จนจับดูด้วยมือไม่ทัน โหมดนี้จะคอย poll หา window ใหม่ของ process Express แล้วพิมพ์
title + ข้อความข้างในทั้งหมดทันทีที่โผล่ ทำให้เอา "ข้อความจริง" ไปใส่ dialog rule
ในสคริปต์หลักได้ถูกต้อง

ข้อกำหนด: Python 3.12, ใช้เฉพาะ standard library + pywinauto เท่านั้น
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from typing import Any, Callable, Iterator, Optional

# --------------------------------------------------------------------------------------
# pywinauto ถูก import แบบ soft เพื่อให้ไฟล์นี้ยัง parse/`--help` ได้บนเครื่องที่ยังไม่ติดตั้ง
# --------------------------------------------------------------------------------------
try:  # pragma: no cover - environment dependent
    import pywinauto
    from pywinauto import Desktop, findwindows

    PYWINAUTO_ERROR: Optional[str] = None
except Exception as _exc:  # pragma: no cover - environment dependent
    pywinauto = None  # type: ignore[assignment]
    Desktop = None  # type: ignore[assignment]
    findwindows = None  # type: ignore[assignment]
    PYWINAUTO_ERROR = f"{type(_exc).__name__}: {_exc}"


LOG = logging.getLogger("inspect_express_ui")

# exit codes ตามสเปก
EXIT_OK = 0
EXIT_NOTHING_FOUND = 1
EXIT_BAD_ARGS = 2

BACKENDS: tuple[str, ...] = ("uia", "win32")
DEFAULT_TITLE_RE = r".*Express.*"
RULE = "=" * 100
THIN_RULE = "-" * 100

# control_type (UIA) ที่ถือว่า "น่าจะกรอกข้อมูล/กดได้" -> เอาขึ้น selector stub หลัก
PRIMARY_CONTROL_TYPES = frozenset(
    {
        "Edit",
        "Button",
        "ComboBox",
        "CheckBox",
        "RadioButton",
        "List",
        "ListItem",
        "Table",
        "DataGrid",
        "DataItem",
        "Tree",
        "TreeItem",
        "Tab",
        "TabItem",
        "Spinner",
        "Slider",
        "Hyperlink",
        "Document",
    }
)

# control_type ที่ "อาจ" มีประโยชน์ แต่ปกติเป็นแค่ label/เมนู -> เอาไว้ท้าย stub
SECONDARY_CONTROL_TYPES = frozenset(
    {"Text", "MenuItem", "Menu", "MenuBar", "ToolBar", "StatusBar", "Group", "Header", "HeaderItem"}
)

# class_name (Win32) ที่แปลว่าเป็น control กรอก/กดได้ -- เทียบแบบ substring ตัวพิมพ์เล็ก
PRIMARY_CLASS_HINTS: tuple[str, ...] = (
    "edit",
    "button",
    "combobox",
    "combolbox",
    "listbox",
    "syslistview32",
    "systreeview32",
    "systabcontrol32",
    "sysdatetimepick",
    "sysmonthcal",
    "richedit",
    "msftedit",
    "thunderrt6",  # VB6 controls
    "textbox",
    "grid",
)

SECONDARY_CLASS_HINTS: tuple[str, ...] = ("static", "msctls_statusbar", "toolbarwindow32", "#32770")

# ร่องรอยที่บอกว่านี่คือแอป FoxPro จริง ๆ (เอาไปใช้ในย่อหน้าสรุป verdict)
FOXPRO_HINTS: tuple[str, ...] = ("fox", "vfp", "visual foxpro")


# ======================================================================================
# utilities
# ======================================================================================
def force_utf8_streams() -> None:
    """บังคับ stdout/stderr เป็น UTF-8 -- ถ้าไม่ทำ console codepage ของ Windows จะโยน
    UnicodeEncodeError ทันทีที่เจอชื่อ control ภาษาไทย แล้ว dump ทั้งก้อนจะพังกลางคัน"""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:  # pragma: no cover - defensive
                pass


def safe(getter: Callable[[], Any], default: Any = None) -> Any:
    """เรียก getter แบบไม่ให้ระเบิด -- element ของ FoxPro พังเป็นราย ๆ ได้บ่อยมาก"""
    try:
        return getter()
    except Exception:
        return default


def rect_tuple(rect: Any) -> Optional[tuple[int, int, int, int]]:
    try:
        return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    except Exception:
        return None


def fmt_rect(rect: Optional[tuple[int, int, int, int]]) -> str:
    if not rect:
        return "(?)"
    return "({}, {}, {}, {})".format(*rect)


def int_auto(text: str) -> int:
    """รับได้ทั้ง 12345 และ 0x1A2B (handle มักถูกก๊อปมาเป็นเลขฐาน 16)"""
    try:
        return int(text, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an integer: {text!r}") from exc


def yn(value: Any) -> str:
    if value is True:
        return "Y"
    if value is False:
        return "N"
    return "?"


def looks_foxpro(*values: Any) -> bool:
    blob = " ".join(str(v) for v in values if v).lower()
    return any(hint in blob for hint in FOXPRO_HINTS)


# ======================================================================================
# window discovery
# ======================================================================================
def _elements_for_backend(backend: str, pid: Optional[int]) -> list[Any]:
    """ดึง top-level window ที่มองเห็นได้ ของ backend ที่ระบุ"""
    if findwindows is None:
        return []
    kwargs: dict[str, Any] = {
        "backend": backend,
        "top_level_only": True,
        "visible_only": True,
    }
    if pid is not None:
        kwargs["process"] = pid
    try:
        return list(findwindows.find_elements(**kwargs))
    except Exception as exc:
        LOG.warning("top-level enumeration failed for backend=%s: %s", backend, exc)
        return []


def describe_window(elem: Any) -> dict[str, Any]:
    handle = safe(lambda: elem.handle)
    return {
        "handle": handle,
        "handle_hex": hex(handle) if isinstance(handle, int) else None,
        "title": safe(lambda: elem.name, "") or "",
        "class_name": safe(lambda: elem.class_name, "") or "",
        "process_id": safe(lambda: elem.process_id),
        "rectangle": rect_tuple(safe(lambda: elem.rectangle)),
        "control_type": safe(lambda: getattr(elem, "control_type", None)),
        "framework_id": safe(lambda: getattr(elem, "framework_id", None)),
        "_elem": elem,
    }


def enumerate_top_level(pid: Optional[int] = None) -> list[dict[str, Any]]:
    """รวมผลจากทั้งสอง backend แล้ว dedupe ด้วย handle
    (บาง window โผล่เฉพาะฝั่ง uia หรือเฉพาะฝั่ง win32 -- เอาให้ครบไว้ก่อน)"""
    merged: dict[Any, dict[str, Any]] = {}
    ordered: list[dict[str, Any]] = []
    for backend in ("win32", "uia"):
        for elem in _elements_for_backend(backend, pid):
            info = describe_window(elem)
            key = info["handle"]
            if key is None:
                key = ("no-handle", info["title"], info["class_name"], info["rectangle"])
            existing = merged.get(key)
            if existing is None:
                info["seen_in"] = [backend]
                merged[key] = info
                ordered.append(info)
            else:
                if backend not in existing["seen_in"]:
                    existing["seen_in"].append(backend)
                # เติมข้อมูลที่ backend แรกไม่มี (เช่น control_type ที่มีแต่ฝั่ง uia)
                for field in ("control_type", "framework_id"):
                    if not existing.get(field) and info.get(field):
                        existing[field] = info[field]
    return ordered


def filter_windows(
    windows: list[dict[str, Any]],
    title_pattern: Optional[re.Pattern[str]],
    pid: Optional[int],
    handle: Optional[int],
) -> list[dict[str, Any]]:
    out = []
    for win in windows:
        if handle is not None and win["handle"] != handle:
            continue
        if pid is not None and win["process_id"] != pid:
            continue
        if title_pattern is not None and not title_pattern.search(win["title"] or ""):
            continue
        out.append(win)
    return out


def print_window_table(windows: list[dict[str, Any]], heading: str) -> None:
    print()
    print(RULE)
    print(heading)
    print(RULE)
    if not windows:
        print("  (none)")
        return
    print(
        "  {:>3}  {:>10}  {:>7}  {:<26}  {:<24}  {}".format(
            "#", "HANDLE", "PID", "CLASS_NAME", "RECT (L,T,R,B)", "TITLE"
        )
    )
    print("  " + THIN_RULE)
    for idx, win in enumerate(windows):
        print(
            "  {:>3}  {:>10}  {:>7}  {:<26}  {:<24}  {}".format(
                idx,
                win["handle_hex"] or "?",
                win["process_id"] if win["process_id"] is not None else "?",
                (win["class_name"] or "")[:26],
                fmt_rect(win["rectangle"]),
                (win["title"] or "<no title>")[:70],
            )
        )
        extra = []
        if win.get("control_type"):
            extra.append(f"control_type={win['control_type']}")
        if win.get("framework_id"):
            extra.append(f"framework_id={win['framework_id']}")
        extra.append("seen_in=" + "+".join(win.get("seen_in", [])))
        print("       " + "  ".join(extra))


# ======================================================================================
# tree walking
# ======================================================================================
def get_root(handle: int, backend: str) -> tuple[Optional[Any], Optional[Any], Optional[str]]:
    """คืน (element_info, wrapper, error) ของ window ตัวนอกสุด สำหรับ backend ที่ระบุ"""
    if Desktop is None:
        return None, None, "pywinauto not available"
    try:
        wrapper = Desktop(backend=backend).window(handle=handle).wrapper_object()
        return wrapper.element_info, wrapper, None
    except Exception as exc:
        first_error = f"{type(exc).__name__}: {exc}"
    # fallback: สร้าง ElementInfo ตรง ๆ (บางทีตัว wrapper factory พังแต่ element ยังอ่านได้)
    try:
        if backend == "win32":
            from pywinauto.win32_element_info import HwndElementInfo

            return HwndElementInfo(handle), None, None
        from pywinauto.uia_element_info import UIAElementInfo

        return UIAElementInfo(handle), None, None
    except Exception as exc:
        return None, None, f"{first_error} / fallback: {type(exc).__name__}: {exc}"


def read_element(elem: Any, depth: int) -> dict[str, Any]:
    """อ่าน property ทั้งหมดของ element หนึ่งตัวแบบกันพัง (ห้ามให้ตัวเดียวล้มทั้ง dump)"""
    name = safe(lambda: elem.name, "") or ""
    if not name:
        name = safe(lambda: elem.rich_text, "") or ""

    auto_id = safe(lambda: getattr(elem, "automation_id", None), None)
    if not auto_id:
        ctrl_id = safe(lambda: getattr(elem, "control_id", None), None)
        # win32 คืน control_id เป็น int -- 0 แปลว่า "ไม่มี" ไม่ใช่ id จริง
        if isinstance(ctrl_id, int) and ctrl_id != 0:
            auto_id = str(ctrl_id)
        elif isinstance(ctrl_id, str) and ctrl_id:
            auto_id = ctrl_id
    auto_id = auto_id or ""

    handle = safe(lambda: getattr(elem, "handle", None))
    return {
        "depth": depth,
        "control_type": safe(lambda: getattr(elem, "control_type", None)) or "",
        "name": name,
        "auto_id": str(auto_id),
        "class_name": safe(lambda: elem.class_name, "") or "",
        "rectangle": rect_tuple(safe(lambda: elem.rectangle)),
        "is_visible": safe(lambda: bool(elem.visible)),
        "is_enabled": safe(lambda: bool(elem.enabled)),
        "handle": handle,
        "handle_hex": hex(handle) if isinstance(handle, int) else None,
        "framework_id": safe(lambda: getattr(elem, "framework_id", None)) or "",
        "children": [],
    }


def walk_element(elem: Any, depth: int, max_depth: int, state: dict[str, int]) -> dict[str, Any]:
    node = read_element(elem, depth)
    state["count"] += 1

    if depth >= max_depth:
        node["truncated"] = "max-depth"
        return node
    if state["count"] >= state["max_elements"]:
        node["truncated"] = "max-elements"
        return node

    try:
        children = list(elem.children())
    except Exception as exc:
        node["error"] = f"children() failed: {type(exc).__name__}: {exc}"
        return node

    for child in children:
        if state["count"] >= state["max_elements"]:
            node["truncated"] = "max-elements"
            break
        try:
            node["children"].append(walk_element(child, depth + 1, max_depth, state))
        except Exception as exc:  # element เดี่ยวพัง -> บันทึกไว้แล้วเดินต่อ
            node["children"].append(
                {
                    "depth": depth + 1,
                    "control_type": "",
                    "name": "",
                    "auto_id": "",
                    "class_name": "",
                    "rectangle": None,
                    "is_visible": None,
                    "is_enabled": None,
                    "handle": None,
                    "handle_hex": None,
                    "framework_id": "",
                    "children": [],
                    "error": f"walk failed: {type(exc).__name__}: {exc}",
                }
            )
    return node


def iter_nodes(node: dict[str, Any], skip_root: bool = False) -> Iterator[dict[str, Any]]:
    if not skip_root:
        yield node
    for child in node.get("children", []):
        yield from iter_nodes(child, skip_root=False)


def strip_private(node: dict[str, Any]) -> dict[str, Any]:
    clean = {k: v for k, v in node.items() if k != "children"}
    clean["children"] = [strip_private(c) for c in node.get("children", [])]
    return clean


# ======================================================================================
# tree printing
# ======================================================================================
def type_label(node: dict[str, Any]) -> str:
    """control_type ถ้ามี ไม่งั้นใช้ class name แบบอ่านง่ายแทน"""
    return node.get("control_type") or node.get("class_name") or "<unknown>"


def print_tree(node: dict[str, Any], backend: str) -> None:
    print()
    print(THIN_RULE)
    print(f"CONTROL TREE -- backend={backend}")
    print(THIN_RULE)
    for item in iter_nodes(node):
        indent = "  " * item["depth"]
        line = (
            f"{indent}[d{item['depth']}] {type_label(item):<20} "
            f"name={item['name']!r}  auto_id={item['auto_id']!r}  "
            f"class={item['class_name']!r}  rect={fmt_rect(item['rectangle'])}  "
            f"vis={yn(item['is_visible'])}  en={yn(item['is_enabled'])}"
        )
        print(line)
        if item.get("error"):
            print(f"{indent}      !! {item['error']}")
        if item.get("truncated"):
            print(f"{indent}      ... truncated ({item['truncated']})")


# ======================================================================================
# selector stub  (ผลลัพธ์ที่มีค่าที่สุดของเครื่องมือนี้)
# ======================================================================================
def classify_node(node: dict[str, Any]) -> Optional[str]:
    """คืน 'primary' / 'secondary' / None ว่า element นี้ควรขึ้น stub ระดับไหน"""
    ctype = (node.get("control_type") or "").strip()
    cname = (node.get("class_name") or "").strip().lower()

    if ctype in PRIMARY_CONTROL_TYPES:
        return "primary"
    if any(hint in cname for hint in PRIMARY_CLASS_HINTS):
        return "primary"
    if ctype in SECONDARY_CONTROL_TYPES:
        return "secondary"
    if any(hint in cname for hint in SECONDARY_CLASS_HINTS):
        return "secondary"
    return None


def stub_candidates(root: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    primary: list[dict[str, Any]] = []
    secondary: list[dict[str, Any]] = []
    for node in iter_nodes(root, skip_root=True):
        has_key = bool(node.get("auto_id")) or bool(node.get("name"))
        if not has_key:
            continue
        bucket = classify_node(node)
        if bucket == "primary":
            primary.append(node)
        elif bucket == "secondary":
            secondary.append(node)
    return primary, secondary


def stub_line(node: dict[str, Any], duplicate_count: int) -> str:
    """สร้างบรรทัดในรูปแบบ dict-leaf ที่ express_rr_worker.py กินได้ตรง ๆ"""
    ctype = node.get("control_type") or node.get("class_name") or ""
    name = node.get("name") or ""
    auto_id = node.get("auto_id") or ""
    if auto_id:
        leaf = {"auto_id": auto_id, "control_type": ctype}
        comment = f"name={name!r}"
    else:
        leaf = {"name": name, "control_type": ctype}
        comment = f"auto_id={auto_id!r}"

    body = json.dumps(leaf, ensure_ascii=False)
    line = f'{body},  # {comment} rect={fmt_rect(node["rectangle"])}'
    if duplicate_count > 1:
        line += f"  <-- WARNING: not unique ({duplicate_count} matches), add found_index"
    if node.get("is_visible") is False:
        line += "  <-- hidden"
    if node.get("is_enabled") is False:
        line += "  <-- disabled"
    return line


def dedupe_key(node: dict[str, Any]) -> tuple[str, str, str]:
    ctype = node.get("control_type") or node.get("class_name") or ""
    if node.get("auto_id"):
        return ("auto_id", node["auto_id"], ctype)
    return ("name", node.get("name", ""), ctype)


def print_selector_stub(trees: dict[str, dict[str, Any]]) -> int:
    """พิมพ์ stub ของทุก backend คืนจำนวน primary candidate รวม"""
    print()
    print(RULE)
    print("SELECTOR STUB -- ก๊อปบรรทัดที่ต้องการไปวางใน express_elements.json ได้เลย")
    print(RULE)
    print("รูปแบบไฟล์ express_elements.json:")
    print('  { "header_fields": { "txt_supplier": <บรรทัดข้างล่างอันใดอันหนึ่ง> } }')
    print("(ตัด comment ท้ายบรรทัดและ comma ออกก่อนวางลง JSON -- JSON ไม่รองรับ comment)")
    print("ใส่เฉพาะค่าที่ยืนยันกับ Express ตัวจริงแล้วเท่านั้น -- ค่าเดาแย่กว่าไม่ใส่")

    total_primary = 0
    for backend, root in trees.items():
        primary, secondary = stub_candidates(root)
        total_primary += len(primary)

        counts: dict[tuple[str, str, str], int] = {}
        for node in primary + secondary:
            key = dedupe_key(node)
            counts[key] = counts.get(key, 0) + 1

        print()
        print(THIN_RULE)
        print(f"### backend={backend}  -- {len(primary)} primary, {len(secondary)} secondary")
        print(THIN_RULE)
        if backend == "win32":
            # win32 ไม่มี control_type จริง ๆ ค่าที่เห็นคือ class_name ที่ถูกเติมแทน
            print('# หมายเหตุ: backend=win32 ไม่มี control_type -- ค่าที่แสดงคือ class_name')
            print('#   ชื่อพื้นฐาน (Edit/Button/ComboBox) ใช้เป็น control_type ได้ตรง ๆ')
            print('#   แต่ชื่อแบบ SysListView32 / SysTreeView32 ต้องเปลี่ยน key เป็น "class_name"')

        if not primary and not secondary:
            print("  (ไม่พบ element ที่อ้างอิงได้เลยใน backend นี้)")
            continue

        emitted: set[str] = set()
        if primary:
            print("# --- input / button / grid (ใช้ได้จริง) ---")
            for node in primary:
                line = stub_line(node, counts[dedupe_key(node)])
                if line in emitted:
                    continue
                emitted.add(line)
                print("  " + line)

        if secondary:
            print()
            print("# --- label / menu / toolbar (ส่วนใหญ่ใช้เป็นจุดอ้างอิงตำแหน่ง ไม่ใช่ที่กรอก) ---")
            shown = 0
            for node in secondary:
                line = stub_line(node, counts[dedupe_key(node)])
                if line in emitted:
                    continue
                emitted.add(line)
                print("  " + line)
                shown += 1
                if shown >= 60:
                    print(f"  ... (ตัดออก {len(secondary) - shown} รายการ ดูทั้งหมดได้ใน --json)")
                    break
    return total_primary


# ======================================================================================
# verdict
# ======================================================================================
def print_verdict(stats: dict[str, dict[str, Any]], root_hint: str) -> None:
    print()
    print(RULE)
    print("VERDICT -- กลยุทธ์อัตโนมัติที่ใช้ได้จริงกับหน้าจอนี้")
    print(RULE)

    for backend in BACKENDS:
        st = stats.get(backend)
        if st is None:
            continue
        if st.get("error"):
            print(f"  {backend:<6}: FAILED -- {st['error']}")
            continue
        print(
            f"  {backend:<6}: {st['windows']} window, {st['descendants']} descendants, "
            f"{st['named']} named, {st['primary']} usable selectors"
        )

    ok = {b: s for b, s in stats.items() if not s.get("error")}
    best_primary = max((s["primary"] for s in ok.values()), default=0)
    best_desc = max((s["descendants"] for s in ok.values()), default=0)
    best_backend = max(ok, key=lambda b: (ok[b]["primary"], ok[b]["descendants"]), default=None)

    print()
    if best_primary >= 5:
        print(
            f"  >>> ใช้ pywinauto แบบอ้างอิง control ได้ (control-based) -- ใช้ backend=\"{best_backend}\"\n"
            f"      พบ control ที่มี auto_id หรือชื่อชัดเจน {best_primary} ตัว\n"
            f"      ทำต่อ: ก๊อป SELECTOR STUB ข้างบนไปใส่ express_elements.json แล้วทดสอบทีละช่อง\n"
            f"      ระวัง: ถ้าบรรทัดไหนขึ้น 'not unique' ต้องเพิ่ม found_index หรือหา auto_id ที่นิ่งกว่า"
        )
    elif best_primary >= 1 or best_desc >= 1:
        print(
            f"  >>> ได้แค่บางส่วน (hybrid) -- backend=\"{best_backend}\" เห็นลูก {best_desc} ตัว\n"
            f"      แต่อ้างอิงได้จริงเพียง {best_primary} ตัว ซึ่งไม่พอสำหรับกรอกทั้งฟอร์ม\n"
            f"      แนะนำ: ใช้ keyboard macro (TAB/ENTER) กรอกฟอร์มหลัก\n"
            f"      แล้วใช้ selector เฉพาะกับ modal dialog / ปุ่มยืนยัน ที่เป็น control มาตรฐานจริง ๆ"
        )
    else:
        print(
            "  >>> ไม่มี child control เลยทั้งสอง backend -- selector ใช้ไม่ได้\n"
            "      ต้องทำเป็น deterministic keyboard macro ล้วน ๆ:\n"
            "        - โฟกัสหน้าต่างด้วย handle แล้วส่งลำดับปุ่มตายตัว (TAB xN, ENTER, F-keys)\n"
            "        - วางข้อความไทยด้วย clipboard (pyperclip) + Ctrl+V เพราะ type_keys ส่งภาษาไทยไม่ได้\n"
            "        - หน่วงเวลาระหว่างขั้นตอนให้พอ และห้าม retry ทั้ง flow ซ้ำ (เสี่ยงสร้างเอกสารซ้ำ)\n"
            "        - ยืนยันผลจริงด้วยการอ่านไฟล์ .DBF (dbfread) ไม่ใช่ดูจากหน้าจอ\n"
            "      ใช้ --watch-dialogs เพื่อเก็บ title/ข้อความของ popup ที่เด้งระหว่างบันทึก"
        )

    if root_hint:
        print()
        print(f"  หมายเหตุ: {root_hint}")


# ======================================================================================
# screenshot
# ======================================================================================
def take_screenshot(wrappers: dict[str, Any], path: str) -> bool:
    """FoxPro บางหน้าจอ capture ไม่ได้ -> ห้ามให้ล้มทั้งโปรแกรม"""
    for backend, wrapper in wrappers.items():
        if wrapper is None:
            continue
        try:
            image = wrapper.capture_as_image()
            if image is None:
                raise RuntimeError("capture_as_image() returned None")
            image.save(path)
            print(f"\n[screenshot] saved via backend={backend} -> {path}")
            LOG.info("screenshot saved to %s (backend=%s)", path, backend)
            return True
        except Exception as exc:
            LOG.warning("screenshot failed on backend=%s: %s", backend, exc)
    print(f"\n[screenshot] FAILED -- ไม่สามารถ capture หน้าต่างนี้ได้ (พบบ่อยกับ FoxPro) -> {path}")
    return False


# ======================================================================================
# live dialog watch
# ======================================================================================
def collect_dialog_text(elem: Any, max_depth: int = 6, max_items: int = 200) -> list[str]:
    """ดึงข้อความทั้งหมดที่อยู่ใน dialog เพื่อเอาไปทำ dialog rule ในสคริปต์หลัก"""
    state = {"count": 0, "max_elements": max_items}
    try:
        root = walk_element(elem, 0, max_depth, state)
    except Exception as exc:
        return [f"<walk failed: {type(exc).__name__}: {exc}>"]

    texts: list[str] = []
    for node in iter_nodes(root, skip_root=True):
        text = (node.get("name") or "").strip()
        if text and text not in texts:
            texts.append(text)
    return texts


def watch_dialogs(pid: Optional[int], seconds: float, poll: float = 0.4) -> int:
    print()
    print(RULE)
    print(f"WATCH DIALOGS -- pid={pid if pid is not None else 'ANY'}  duration={seconds:.1f}s  poll={poll}s")
    print(RULE)
    print("ตอนนี้ให้ไปกดบันทึกใน Express ด้วยมือ -- popup ทุกตัวที่เด้งขึ้นมาจะถูกบันทึกที่นี่")
    print("กด Ctrl+C เพื่อหยุดก่อนเวลา")
    print()

    # prime: window ที่เปิดอยู่แล้วไม่ใช่ของใหม่ ไม่ต้องรายงาน
    baseline = {w["handle"] for w in enumerate_top_level(pid)}
    LOG.info("watch baseline: %d existing window(s)", len(baseline))

    seen = set(baseline)
    found = 0
    deadline = time.monotonic() + seconds
    try:
        while time.monotonic() < deadline:
            for win in enumerate_top_level(pid):
                handle = win["handle"]
                if handle in seen:
                    continue
                seen.add(handle)
                found += 1
                stamp = time.strftime("%H:%M:%S")
                print(THIN_RULE)
                print(f"[{stamp}] NEW WINDOW #{found}")
                print(f"  title      : {win['title']!r}")
                print(f"  class_name : {win['class_name']!r}")
                print(f"  handle     : {win['handle_hex']}   pid={win['process_id']}")
                print(f"  rect       : {fmt_rect(win['rectangle'])}")
                texts = collect_dialog_text(win["_elem"])
                if texts:
                    print("  texts inside:")
                    for text in texts:
                        print(f"    - {text!r}")
                else:
                    print("  texts inside: (none -- FoxPro วาดข้อความเอง อ่านไม่ได้ ให้ดูจาก --screenshot แทน)")
                print()
            time.sleep(poll)
    except KeyboardInterrupt:
        print()
        print("[watch] stopped by user (Ctrl+C)")

    print(THIN_RULE)
    print(f"[watch] done -- captured {found} new window(s)")
    return found


# ======================================================================================
# CLI
# ======================================================================================
EPILOG = r"""
ตัวอย่างการใช้งาน
-----------------
  # 1) ดูว่ามีหน้าต่าง Express อะไรเปิดอยู่บ้าง (ยังไม่ dump)
  python inspect_express_ui.py --list-only

  # 2) หาไม่เจอ? กวาดทุกหน้าต่างบนเดสก์ท็อป (ชื่อหน้าต่างจริงมักไม่ใช่คำว่า Express)
  python inspect_express_ui.py --all-windows

  # 3) dump หน้าต่างที่ต้องการ พร้อมเซฟ JSON และภาพหน้าจอ
  python inspect_express_ui.py --index 0 --json tree.json --screenshot form.png

  # 4) เจาะจงด้วย handle หรือ pid และเพิ่มความลึกของ tree
  python inspect_express_ui.py --handle 0x000A12F4 --depth 12 --max-elements 8000

  # 5) จับ modal popup ตอนกดบันทึก (รัน แล้วสลับไปกดบันทึกใน Express ด้วยมือ)
  python inspect_express_ui.py --title-re ".*ระบบซื้อ.*" --watch-dialogs 60

exit codes: 0 = สำเร็จ, 1 = ไม่พบหน้าต่าง, 2 = อาร์กิวเมนต์/สภาพแวดล้อมผิด
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="inspect_express_ui.py",
        description=(
            "ดัมพ์ control tree ของหน้าต่าง Express ERP ด้วย backend uia และ win32 พร้อมกัน "
            "แล้วสรุปว่าจะใช้ selector ได้หรือต้องใช้ keyboard macro"
        ),
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    disc = parser.add_argument_group("window discovery")
    disc.add_argument(
        "--title-re",
        default=DEFAULT_TITLE_RE,
        help=f"regex สำหรับกรอง title ของ top-level window (default: {DEFAULT_TITLE_RE!r})",
    )
    disc.add_argument("--index", type=int, default=None, help="เลือกหน้าต่างลำดับที่ N จากรายการที่พิมพ์ออกมา")
    disc.add_argument("--pid", type=int, default=None, help="เจาะจง process id ของ Express")
    disc.add_argument("--handle", type=int_auto, default=None, help="เจาะจง window handle (รับทั้ง 12345 และ 0x3039)")
    disc.add_argument(
        "--all-windows",
        action="store_true",
        help="แสดงทุก top-level window ที่มองเห็นบนเดสก์ท็อป (ไม่กรองด้วย --title-re) รวม modal dialog",
    )
    disc.add_argument("--list-only", action="store_true", help="แสดงรายการหน้าต่างแล้วจบ ไม่ต้อง dump tree")

    dump = parser.add_argument_group("tree dump")
    dump.add_argument(
        "--backend",
        choices=["both", "uia", "win32"],
        default="both",
        help="backend ที่จะใช้ dump (default: both -- แนะนำให้ใช้ both เสมอในรอบแรก)",
    )
    dump.add_argument("--depth", type=int, default=8, help="ความลึกสูงสุดของ tree (default: 8)")
    dump.add_argument(
        "--max-elements", type=int, default=3000, help="จำนวน element สูงสุดต่อ backend (default: 3000)"
    )
    dump.add_argument("--json", dest="json_path", metavar="OUT.JSON", help="เขียน tree เป็น JSON ซ้อนชั้นลงไฟล์")
    dump.add_argument(
        "--screenshot", dest="screenshot_path", metavar="OUT.PNG", help="จับภาพหน้าต่างที่เลือก (อาจล้มเหลวกับ FoxPro)"
    )

    watch = parser.add_argument_group("live dialog watch")
    watch.add_argument(
        "--watch-dialogs",
        type=float,
        metavar="SECONDS",
        default=None,
        help="เฝ้าดู window ใหม่ของ process นี้เป็นเวลา N วินาที แล้วพิมพ์ title + ข้อความข้างใน",
    )

    parser.add_argument("-v", "--verbose", action="store_true", help="log ระดับ DEBUG")
    return parser


def validate_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> re.Pattern[str] | None:
    if args.depth < 1:
        parser.error("--depth must be >= 1")
    if args.max_elements < 1:
        parser.error("--max-elements must be >= 1")
    if args.index is not None and args.index < 0:
        parser.error("--index must be >= 0")
    if args.watch_dialogs is not None and args.watch_dialogs <= 0:
        parser.error("--watch-dialogs must be > 0 seconds")
    if args.all_windows:
        return None
    try:
        return re.compile(args.title_re, re.IGNORECASE)
    except re.error as exc:
        parser.error(f"--title-re is not a valid regex: {exc}")
        return None  # unreachable, parser.error exits


def main(argv: Optional[list[str]] = None) -> int:
    force_utf8_streams()
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )

    # ตรวจอาร์กิวเมนต์ก่อนเช็ค dependency เพื่อให้ error message ตรงกับปัญหาจริง
    title_pattern = validate_args(parser, args)

    if pywinauto is None:
        print("ERROR: import pywinauto ไม่สำเร็จ -- " + (PYWINAUTO_ERROR or "unknown"))
        print("ติดตั้งด้วย:  py -3.12 -m pip install -r requirements.txt")
        print("(ต้องรันบนเครื่อง Windows ที่ติดตั้ง Express ERP และต้องใช้ Python 3.12)")
        return EXIT_BAD_ARGS

    # ---------------------------------------------------------------- discovery
    LOG.info("enumerating visible top-level windows ...")
    all_windows = enumerate_top_level(None)
    LOG.info("found %d visible top-level window(s) on the desktop", len(all_windows))

    if args.all_windows:
        print_window_table(all_windows, "ALL VISIBLE TOP-LEVEL WINDOWS")
        candidates = filter_windows(all_windows, None, args.pid, args.handle)
    else:
        candidates = filter_windows(all_windows, title_pattern, args.pid, args.handle)
        print_window_table(candidates, f"MATCHING WINDOWS  (title-re={args.title_re!r})")

    if not candidates:
        print()
        print(
            "ไม่พบหน้าต่างที่ตรงกับเงื่อนไข "
            f"(title-re={args.title_re!r}, pid={args.pid}, handle={args.handle})"
        )
        print("  - Express ERP เปิดอยู่จริงหรือเปล่า?")
        print("  - ลอง:  python inspect_express_ui.py --all-windows   เพื่อดูรายชื่อหน้าต่างทั้งหมด")
        print('  - หรือกำหนด regex เอง เช่น:  --title-re ".*ระบบ.*"')
        return EXIT_NOTHING_FOUND

    # โหมด list อย่างเดียว: --list-only หรือ --all-windows ที่ไม่ได้ระบุตัวเลือกใด ๆ
    selection_given = args.index is not None or args.handle is not None or args.pid is not None
    if args.list_only or (args.all_windows and not selection_given and args.watch_dialogs is None):
        print()
        print("เลือกหน้าต่างด้วย --index N (หรือ --handle / --pid) แล้วรันซ้ำเพื่อ dump tree")
        return EXIT_OK

    index = args.index if args.index is not None else 0
    if index >= len(candidates):
        print()
        print(f"--index {index} เกินจำนวนหน้าต่างที่พบ ({len(candidates)} รายการ, ใช้ได้ 0..{len(candidates) - 1})")
        return EXIT_NOTHING_FOUND
    if args.index is None and len(candidates) > 1:
        LOG.warning(
            "matched %d windows but no --index given -- defaulting to index 0 (%r)",
            len(candidates),
            candidates[0]["title"],
        )

    target = candidates[index]
    handle = target["handle"]
    if handle is None:
        print("\nหน้าต่างที่เลือกไม่มี window handle -- ไม่สามารถ dump ได้")
        return EXIT_NOTHING_FOUND

    print()
    print(RULE)
    print("TARGET WINDOW")
    print(RULE)
    print(f"  title      : {target['title']!r}")
    print(f"  handle     : {target['handle_hex']} ({handle})")
    print(f"  class_name : {target['class_name']!r}")
    print(f"  pid        : {target['process_id']}")
    print(f"  rect       : {fmt_rect(target['rectangle'])}")
    print(f"  framework  : {target.get('framework_id') or '?'}")
    print(f"  seen_in    : {'+'.join(target.get('seen_in', []))}")

    # ---------------------------------------------------------------- watch-only mode
    if args.watch_dialogs is not None:
        found = watch_dialogs(target["process_id"], args.watch_dialogs)
        return EXIT_OK if found >= 0 else EXIT_NOTHING_FOUND

    # ---------------------------------------------------------------- dual-backend dump
    backends = BACKENDS if args.backend == "both" else (args.backend,)
    trees: dict[str, dict[str, Any]] = {}
    wrappers: dict[str, Any] = {}
    stats: dict[str, dict[str, Any]] = {}

    for backend in backends:
        LOG.info("dumping control tree with backend=%s ...", backend)
        root_elem, wrapper, error = get_root(handle, backend)
        wrappers[backend] = wrapper
        if root_elem is None:
            stats[backend] = {"error": error or "unknown", "windows": 0, "descendants": 0, "named": 0, "primary": 0}
            print(f"\n[{backend}] ไม่สามารถเข้าถึงหน้าต่างนี้ได้: {error}")
            continue

        state = {"count": 0, "max_elements": args.max_elements}
        started = time.monotonic()
        root = walk_element(root_elem, 0, args.depth, state)
        elapsed = time.monotonic() - started
        trees[backend] = root

        descendants = sum(1 for _ in iter_nodes(root, skip_root=True))
        named = sum(
            1 for n in iter_nodes(root, skip_root=True) if (n.get("name") or n.get("auto_id"))
        )
        primary, _secondary = stub_candidates(root)
        stats[backend] = {
            "error": None,
            "windows": 1,
            "descendants": descendants,
            "named": named,
            "primary": len(primary),
        }
        LOG.info(
            "backend=%s: %d descendants in %.2fs (%d named)", backend, descendants, elapsed, named
        )
        print_tree(root, backend)
        if state["count"] >= args.max_elements:
            print(
                f"\n[{backend}] !! ชน --max-elements ({args.max_elements}) tree อาจไม่ครบ "
                f"-- เพิ่มค่าด้วย --max-elements"
            )

    if not trees:
        print("\nเข้าถึงหน้าต่างไม่ได้เลยทั้งสอง backend -- ลองรันด้วยสิทธิ์ Administrator")
        print("(Express อาจรันแบบ elevated ทำให้ process สิทธิ์ต่ำอ่าน UI ไม่ได้)")
        return EXIT_NOTHING_FOUND

    # ---------------------------------------------------------------- side-by-side summary
    print()
    print(RULE)
    print("BACKEND COMPARISON")
    print(RULE)
    for backend in backends:
        st = stats.get(backend, {})
        if st.get("error"):
            print(f"  {backend:<6}: ERROR -- {st['error']}")
        else:
            print(
                f"  {backend:<6}: {st.get('windows', 0)} window, {st.get('descendants', 0)} descendants, "
                f"{st.get('named', 0)} with name/auto_id, {st.get('primary', 0)} usable as selectors"
            )

    total_primary = print_selector_stub(trees)

    root_hint = ""
    if looks_foxpro(target["class_name"], target.get("framework_id"), target["title"]):
        root_hint = (
            "class/framework ของหน้าต่างนี้บ่งชี้ว่าเป็น Visual FoxPro จริง -- "
            "คาดหวังได้เลยว่า control ภายในจะโผล่ไม่ครบหรือไม่โผล่เลย"
        )
    print_verdict(stats, root_hint)

    # ---------------------------------------------------------------- artifacts
    if args.json_path:
        payload = {
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "target": {k: v for k, v in target.items() if k != "_elem"},
            "options": {
                "depth": args.depth,
                "max_elements": args.max_elements,
                "title_re": args.title_re,
                "backend": args.backend,
            },
            "stats": stats,
            "trees": {b: strip_private(t) for b, t in trees.items()},
        }
        try:
            with open(args.json_path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
            print(f"\n[json] wrote {args.json_path}")
            LOG.info("json tree written to %s", args.json_path)
        except OSError as exc:
            print(f"\n[json] FAILED to write {args.json_path}: {exc}")

    if args.screenshot_path:
        take_screenshot(wrappers, args.screenshot_path)

    print()
    print(RULE)
    print(
        f"DONE -- usable selector candidates: {total_primary}. "
        "ขั้นต่อไป: วาง selector ที่เลือกไว้ลงใน express_elements.json"
    )
    print(RULE)
    return EXIT_OK


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\ninterrupted by user")
        sys.exit(EXIT_OK)
