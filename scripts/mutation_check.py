#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""变异自证：证明测试真能抓住回归，不是恒绿。

A 相：原样跑 pytest 全过。
B 相：依次注入 3 个变异（每次只改一处，跑完立即恢复并核对 SHA256）：
  M1 关掉批量跳过（if 判断改 False），预期 test_batch_skip_existing_no_duplicates 失败；
  M2 关掉关闭时段的取消写入，预期 test_close_cancels_two_confirmed_bookings 失败；
  M3 关掉手机号打码（直接返回完整号码），预期 test_list_masks_phone_no_full_number 失败。
任一相不符合预期即 exit 1；全部符合打印 MUTATION CHECK: PASS。
用法：python3 scripts/mutation_check.py [pytest解释器]
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "src" / "visit_slots.py"

MUTANTS = [
    (
        "M1-disable-batch-skip",
        "                if key in existing_keys:",
        "                if False:  # MUTATED: batch skip disabled",
        ["tests/test_visit_slots.py::test_batch_skip_existing_no_duplicates"],
    ),
    (
        "M2-disable-close-cancel",
        '            booking.status = "cancelled"',
        '            pass  # MUTATED: close cancel removed',
        ["tests/test_visit_slots.py::test_close_cancels_two_confirmed_bookings"],
    ),
    (
        "M3-disable-phone-mask",
        '    return "****" + phone[-4:]',
        "    return phone  # MUTATED: phone mask disabled",
        ["tests/test_visit_slots.py::test_list_masks_phone_no_full_number"],
    ),
]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(py: str, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [py, "-m", "pytest", "-q", *args],
        cwd=ROOT, capture_output=True, text=True, timeout=600,
    )


def main() -> int:
    py = sys.argv[1] if len(sys.argv) > 1 else sys.executable
    original = TARGET.read_text(encoding="utf-8")
    sha_before = sha(TARGET)

    a = run(py, ["tests/"])
    last = a.stdout.strip().splitlines()[-1] if a.stdout.strip() else ""
    print("A-phase:", last)
    if a.returncode != 0:
        print("MUTATION CHECK: FAIL (A phase did not pass)")
        print(a.stdout[-2000:], a.stderr[-2000:])
        return 1

    caught = 0
    for name, anchor, mutated, tests in MUTANTS:
        assert anchor in original, "mutation anchor not found: %s" % name
        TARGET.write_text(original.replace(anchor, mutated, 1),
                          encoding="utf-8")
        try:
            b = run(py, tests)
        finally:
            TARGET.write_text(original, encoding="utf-8")
        ok = b.returncode != 0 and sha(TARGET) == sha_before
        print("%s: returncode=%s restored_sha_ok=%s" % (name, b.returncode, sha(TARGET) == sha_before))
        if ok:
            caught += 1
        else:
            print(b.stdout[-1500:], b.stderr[-1500:])

    print("caught %d/%d mutants" % (caught, len(MUTANTS)))
    if caught != len(MUTANTS):
        print("MUTATION CHECK: FAIL")
        return 1
    if sha(TARGET) != sha_before:
        print("MUTATION CHECK: FAIL (target not restored)")
        return 1
    print("MUTATION CHECK: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
