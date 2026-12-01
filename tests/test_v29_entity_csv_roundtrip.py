# -*- coding: utf-8 -*-
"""发运主体 CSV 导出->导入 round-trip 测试（公式前缀修复）

验证 CSV 导出为防公式注入加的前导单引号，导入时被正确剥离：
- '= + - @' 开头文本 round-trip 还原（不再变成 "'=..."）
- 用户真实以单引号开头的文本不被误剥

用法：python tests/test_v29_entity_csv_roundtrip.py
"""
import os
import shutil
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

app = QApplication.instance() or QApplication(sys.argv)
log = []
QMessageBox.information = lambda p, t, x, *a, **k: log.append(('info', x)) or QMessageBox.Ok
QMessageBox.warning = lambda p, t, x, *a, **k: log.append(('warn', x)) or QMessageBox.Ok
QMessageBox.critical = lambda p, t, x, *a, **k: log.append(('crit', x)) or QMessageBox.Ok

from ui.main_window import MainWindow

w = MainWindow()


def make_table(rows):
    t = QTableWidget()
    t.setColumnCount(3)
    t.setRowCount(len(rows))
    for i, (c, n, d) in enumerate(rows):
        t.setItem(i, 0, QTableWidgetItem(c))
        t.setItem(i, 1, QTableWidgetItem(n))
        t.setItem(i, 2, QTableWidgetItem(d))
    return t


rows = [
    ('01', '机头', '物理'),
    ('09', '=1+1', '公式'),
    ('10', '+x', ''),
    ('11', '-y', ''),
    ('12', '@z', ''),
    ('13', "'abc", '用户真单引号'),
]
t = make_table(rows)

tmpdir = tempfile.mkdtemp()
csv_path = os.path.join(tmpdir, 'ent.csv')
QFileDialog.getSaveFileName = lambda *a, p=csv_path, **k: (p, 'CSV文件 (*.csv)')
log.clear()
w._export_entity_template(t)
check('CSV 导出成功', os.path.exists(csv_path), log)

QFileDialog.getOpenFileName = lambda *a, p=csv_path, **k: (p, '')
t2 = QTableWidget()
t2.setColumnCount(3)
log.clear()
w._import_entity_template(t2)
m = {t2.item(r, 0).text(): t2.item(r, 1).text()
     for r in range(t2.rowCount()) if t2.item(r, 0)}

print("== CSV 公式前缀 round-trip ==")
check('= 开头还原', m.get('09') == '=1+1', m.get('09'))
check('+ 开头还原', m.get('10') == '+x', m.get('10'))
check('- 开头还原', m.get('11') == '-y', m.get('11'))
check('@ 开头还原', m.get('12') == '@z', m.get('12'))
check('用户真单引号文本不被误剥', m.get('13') == "'abc", m.get('13'))
check('普通名称不受影响', m.get('01') == '机头', m.get('01'))

shutil.rmtree(tmpdir, ignore_errors=True)

print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(1 if failed else 0)
