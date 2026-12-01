# -*- coding: utf-8 -*-
"""发运主体 JSON 导入/导出测试

验证：
- 导出为与 config/entity_definition.json 同构的 list 结构，保留前导零/中文/= 开头文本
- 导出->导入 round-trip 正确，导入后补回锁定代码且不可编辑
- 重复代码 JSON 取消导入、原表格不变
- 兼容 {"entities": {code: name}} 结构

用法：python tests/test_v29_entity_json_io.py
"""
import json
import os
import sys
import tempfile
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


from PyQt5.QtWidgets import (QApplication, QMessageBox, QTableWidget,
                             QTableWidgetItem, QFileDialog)
from PyQt5.QtGui import QColor
from PyQt5.QtCore import Qt

app = QApplication.instance() or QApplication(sys.argv)

log = []
QMessageBox.information = lambda p, t, x, *a, **k: log.append(('info', x)) or QMessageBox.Ok
QMessageBox.warning = lambda p, t, x, *a, **k: log.append(('warn', x)) or QMessageBox.Ok
QMessageBox.critical = lambda p, t, x, *a, **k: log.append(('crit', x)) or QMessageBox.Ok

from ui.main_window import MainWindow
from core.entity_config import EntityConfigManager

LOCKED = EntityConfigManager.LOCKED_CODES
w = MainWindow()


def make_table(rows):
    t = QTableWidget()
    t.setColumnCount(3)
    t.setRowCount(len(rows))
    for i, (c, n, d) in enumerate(rows):
        a, b, cc = QTableWidgetItem(c), QTableWidgetItem(n), QTableWidgetItem(d)
        if c in LOCKED:
            for it in (a, b, cc):
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                it.setBackground(QColor(240, 240, 240))
        t.setItem(i, 0, a)
        t.setItem(i, 1, b)
        t.setItem(i, 2, cc)
    return t


def read_table(t):
    return [(t.item(r, 0).text() if t.item(r, 0) else '',
             t.item(r, 1).text() if t.item(r, 1) else '',
             t.item(r, 2).text() if t.item(r, 2) else '')
            for r in range(t.rowCount())]


rows = [('01', '机头', '物理分组'), ('05', '电缆槽', ''),
        ('ZZ', '自定义', '说明'), ('98', '捆装发运类', '特殊'),
        ('09', '=1+1', '公式开头')]
t = make_table(rows)
tmpdir = tempfile.mkdtemp()

# ============ 1. 导出 JSON ============
print("== 1. 导出 JSON 结构正确 ==")
json_path = os.path.join(tmpdir, 'ent.json')
QFileDialog.getSaveFileName = lambda *a, p=json_path, **k: (p, 'JSON文件 (*.json)')
log.clear()
w._export_entity_json(t)
check('导出文件存在', os.path.exists(json_path), log)
data = json.load(open(json_path, encoding='utf-8'))
check('导出为 list 结构', isinstance(data, list), type(data))
check('导出行数与表格一致', len(data) == len(rows), len(data))
check('导出保留前导零 01', data[0][0] == '01', data[0])
check('导出保留锁定行 98', any(r[0] == '98' for r in data), data)
check('导出 = 开头文本原样', any(r[1] == '=1+1' for r in data), data)

# ============ 2. 导出->导入 round-trip ============
print()
print("== 2. 导出->导入 round-trip ==")
QFileDialog.getOpenFileName = lambda *a, p=json_path, **k: (p, '')
t2 = QTableWidget()
t2.setColumnCount(3)
log.clear()
w._import_entity_json(t2)
after = read_table(t2)
check('导入成功提示', any('已导入' in x for _, x in log), log)
check('保留前导零 01', ('01', '机头', '物理分组') in after, after)
check('保留非数字代码 ZZ', any(r[0] == 'ZZ' and r[1] == '自定义' for r in after), after)
check('保留 = 开头文本', any(r[0] == '09' and r[1] == '=1+1' for r in after), after)
check('补回缺失锁定代码', LOCKED.issubset({r[0] for r in after}), after)
check('导入后锁定行不可编辑',
      all(not (t2.item(r, 0).flags() & Qt.ItemIsEditable)
          for r in range(t2.rowCount())
          if t2.item(r, 0) and t2.item(r, 0).text() in LOCKED),
      [(t2.item(r, 0).text(), bool(t2.item(r, 0).flags() & Qt.ItemIsEditable))
       for r in range(t2.rowCount())
       if t2.item(r, 0) and t2.item(r, 0).text() in LOCKED])

# ============ 3. 重复 JSON 取消导入 ============
print()
print("== 3. 重复代码 JSON 取消导入，原表格不变 ==")
dup_path = os.path.join(tmpdir, 'dup.json')
with open(dup_path, 'w', encoding='utf-8') as f:
    json.dump([['07', 'A', ''], ['07', 'B', '']], f, ensure_ascii=False)
QFileDialog.getOpenFileName = lambda *a, p=dup_path, **k: (p, '')
t3 = QTableWidget()
t3.setColumnCount(3)
t3.setRowCount(1)
t3.setItem(0, 0, QTableWidgetItem('保留行'))
before = read_table(t3)
log.clear()
w._import_entity_json(t3)
check('重复导入被取消，原表格不变', read_table(t3) == before, read_table(t3))
check('弹出重复提示', any('重复' in x for _, x in log), log)

# ============ 4. 兼容 {"entities": {...}} ============
print()
print("== 4. 兼容 entities 字典结构 ==")
ent_path = os.path.join(tmpdir, 'ent_dict.json')
with open(ent_path, 'w', encoding='utf-8') as f:
    json.dump({'entities': {'01': '机头', '05': '电缆槽'}}, f, ensure_ascii=False)
QFileDialog.getOpenFileName = lambda *a, p=ent_path, **k: (p, '')
t4 = QTableWidget()
t4.setColumnCount(3)
log.clear()
w._import_entity_json(t4)
after4 = read_table(t4)
check('entities 字典可导入', any(r[0] == '05' and r[1] == '电缆槽' for r in after4), after4)

import shutil
shutil.rmtree(tmpdir, ignore_errors=True)

print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(1 if failed else 0)
