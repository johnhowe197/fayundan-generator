# -*- coding: utf-8 -*-
"""发运主体重复代码保存拦截测试

覆盖缺陷：新增行填入已存在（含锁定）代码并保存时，靠后的新行会覆盖
靠前的固定定义（固定行名称被冲掉）。修复后保存前拦截重复代码。

验证点：
- 重复代码能被识别（含 1.0 与 01 规范化后重复）
- 空代码行被跳过
- 重复代码列表去重且保持首次出现顺序

用法：python tests/test_v29_entity_duplicate_guard.py
"""
import os
import sys
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

passed = 0
failed = 0


def check(name, cond, detail=''):
    global passed, failed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}  {detail}")


from PyQt5.QtWidgets import QApplication, QTableWidget, QTableWidgetItem

app = QApplication.instance() or QApplication(sys.argv)

from ui.entity_mixin import _collect_entity_rows, _duplicate_codes


def make_table(rows):
    t = QTableWidget()
    t.setColumnCount(3)
    t.setRowCount(len(rows))
    for i, (code, name, desc) in enumerate(rows):
        t.setItem(i, 0, QTableWidgetItem(code))
        t.setItem(i, 1, QTableWidgetItem(name))
        t.setItem(i, 2, QTableWidgetItem(desc))
    return t


# ============ 1. 无重复 ============
print("== 1. 无重复代码 ==")
rows, dups = _collect_entity_rows(
    make_table([('98', '捆装发运类', '特殊'), ('01', '机头', '物理分组')]))
check('无重复时 dups 为空', dups == [], dups)
check('收集到 2 行', len(rows) == 2, rows)

# ============ 2. 重复锁定代码 ============
print()
print("== 2. 新增行填入重复锁定代码 98 ==")
rows, dups = _collect_entity_rows(
    make_table([('98', '捆装发运类', '特殊'), ('01', '机头', ''),
                ('98', '我的新名称', '')]))
check('重复 98 被识别', dups == ['98'], dups)
check('拦截前仍保留两行（由保存层拒绝）', len(rows) == 3, len(rows))

# ============ 3. 空代码跳过 ============
print()
print("== 3. 空代码行被跳过 ==")
rows, dups = _collect_entity_rows(
    make_table([('98', '捆装', ''), ('', '', ''), ('99', '装箱', '')]))
check('空代码行不计入', len(rows) == 2, rows)
check('空代码不产生误报重复', dups == [], dups)

# ============ 4. 规范化后重复（01 与 1.0） ============
print()
print("== 4. 规范化后重复：01 与 1.0 ==")
rows, dups = _collect_entity_rows(
    make_table([('01', '机头', ''), ('1.0', '重复', '')]))
check('01 与 1.0 判为重复', dups == ['01'], (rows, dups))

# ============ 5. 去重保序 ============
print()
print("== 5. 重复列表去重并保持首次出现顺序 ==")
check('_duplicate_codes 去重保序',
      _duplicate_codes(['a', 'b', 'a', 'b', 'a']) == ['a', 'b'],
      _duplicate_codes(['a', 'b', 'a', 'b', 'a']))


print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(1 if failed else 0)
