# -*- coding: utf-8 -*-
"""发运主体锁定行保护测试（移动行 / 导入模板）

覆盖两个隐患：
- ↑上移/↓下移 交换行后，锁定行的“不可编辑+灰底”必须保留
- 导入模板后，锁定代码必须存在且不可编辑；模板缺失时补回默认；
  模板含重复代码时取消导入且不破坏现有表格

用法：python tests/test_v29_entity_locked_guard.py
"""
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


from PyQt5.QtWidgets import (QApplication, QTableWidget, QTableWidgetItem,
                             QMessageBox, QFileDialog)
from PyQt5.QtGui import QColor
from PyQt5.QtCore import Qt

app = QApplication.instance() or QApplication(sys.argv)

log = []
QMessageBox.warning = lambda p, t, x, *a, **k: log.append(('warn', t, x)) or QMessageBox.Ok
QMessageBox.information = lambda p, t, x, *a, **k: log.append(('info', t, x)) or QMessageBox.Ok
QMessageBox.critical = lambda p, t, x, *a, **k: log.append(('crit', t, x)) or QMessageBox.Ok

from ui.main_window import MainWindow
from core.entity_config import EntityConfigManager

LOCKED = EntityConfigManager.LOCKED_CODES


def make_table():
    t = QTableWidget()
    t.setColumnCount(3)
    t.setHorizontalHeaderLabels(['代码', '名称', '说明'])
    rows = [('01', '机头', ''), ('98', '捆装发运类', '特殊'),
            ('00', '无序号特殊发运', '特殊')]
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


def locked_editable(t):
    return [(t.item(r, 0).text(), bool(t.item(r, 0).flags() & Qt.ItemIsEditable))
            for r in range(t.rowCount())
            if t.item(r, 0) and t.item(r, 0).text() in LOCKED]


def write_csv(text):
    f = tempfile.NamedTemporaryFile('w', suffix='.csv', delete=False,
                                    encoding='utf-8-sig')
    f.write(text)
    f.close()
    return f.name


w = MainWindow()

# ============ 1. 移动行保留锁定保护 ============
print("== 1. ↑上移/↓下移 后锁定行保护仍在 ==")
t = make_table()
t.selectRow(1)          # 选中 98 行，上移一位
w._move_entity_row(t, -1)
state = locked_editable(t)
check('移动后 98 仍存在', any(c == '98' for c, _ in state), state)
check('移动后锁定行全部不可编辑', all(not ed for _, ed in state), state)
check('移动未丢失行数', t.rowCount() == 3, t.rowCount())

# ============ 2. 导入模板：补回锁定代码并恢复保护 ============
print()
print("== 2. 导入模板后锁定代码补回且不可编辑 ==")
path = write_csv('代码,名称,说明\n01,机头,物理\n05,电缆槽组,\n')
QFileDialog.getOpenFileName = lambda *a, **k: (path, 'CSV文件 (*.csv)')
t2 = QTableWidget()
t2.setColumnCount(3)
w._import_entity_template(t2)
codes = [t2.item(r, 0).text() for r in range(t2.rowCount()) if t2.item(r, 0)]
check('导入的 05 在表格中', '05' in codes, codes)
check('模板缺失的锁定代码被补回', LOCKED.issubset(set(codes)), codes)
check('导入后锁定行均不可编辑',
      all(not ed for _, ed in locked_editable(t2)), locked_editable(t2))
os.unlink(path)

# ============ 3. 导入含重复代码：取消且不破坏原表格 ============
print()
print("== 3. 导入含重复代码时取消，原表格不变 ==")
path2 = write_csv('代码,名称,说明\n07,A,\n07,B,\n')
QFileDialog.getOpenFileName = lambda *a, **k: (path2, 'CSV文件 (*.csv)')
t3 = QTableWidget()
t3.setColumnCount(3)
t3.setRowCount(1)
t3.setItem(0, 0, QTableWidgetItem('保留行'))
log.clear()
w._import_entity_template(t3)
check('重复导入被取消，原行保留',
      t3.rowCount() == 1 and t3.item(0, 0).text() == '保留行',
      (t3.rowCount(), t3.item(0, 0).text() if t3.item(0, 0) else None))
check('弹出重复提示', any('重复' in x[2] for x in log), log)
os.unlink(path2)


print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(1 if failed else 0)
