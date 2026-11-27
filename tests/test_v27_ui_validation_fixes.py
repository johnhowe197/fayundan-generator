# -*- coding: utf-8 -*-
"""
v2.7 第三批-3 回归测试：C5 病理路径 / C10 工程治理 / C9 统一输入校验

覆盖 _workspace/01_architect_plan.md 第三批-3：
- C5：ensure_suffix 病理输入（目录/空名/仅点/尾点/版本号点段/多段后缀）
      与 4 个调用点的异常边界
- C10：主体模板公式注入防护（CSV 单引号 / Excel data_type='s'）、
       进度目录懒创建与显式保存路径、日志轮转与 FAYUNDAN_DEBUG
- C9：ConfigDialog、列编辑、快捷设置、F4、批量、拆分、粘贴、预览检验
      统一校验；A3/B6/B7/B8/C1/C4 交叉回归

用法（无显示环境）：
    QT_QPA_PLATFORM=offscreen python -X utf8 tests/test_v27_ui_validation_fixes.py
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
ROOT = Path(__file__).resolve().parent.parent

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


# ============ Qt 环境与对话框拦截 ============
from PyQt5.QtWidgets import (QApplication, QMessageBox, QFileDialog, QDialog,
                             QComboBox, QDoubleSpinBox, QTableWidget,
                             QTableWidgetItem)
from PyQt5.QtCore import Qt

app = QApplication.instance() or QApplication(sys.argv)

dialog_log = []
question_queue = []
file_behavior = {'open': ('', ''), 'save': ('', '')}


def _fake_information(parent, title, text, *args, **kwargs):
    dialog_log.append(('information', title, text))
    return QMessageBox.Ok


def _fake_warning(parent, title, text, *args, **kwargs):
    dialog_log.append(('warning', title, text))
    return QMessageBox.Ok


def _fake_question(parent, title, text, *args, **kwargs):
    dialog_log.append(('question', title, text))
    return question_queue.pop(0) if question_queue else QMessageBox.Yes


def _fake_critical(parent, title, text, *args, **kwargs):
    dialog_log.append(('critical', title, text))
    return QMessageBox.Ok


QMessageBox.information = _fake_information
QMessageBox.warning = _fake_warning
QMessageBox.question = _fake_question
QMessageBox.critical = _fake_critical
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: file_behavior['open'])
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: file_behavior['save'])

import openpyxl
import pandas as pd

from core.entity_config import EntityConfigManager
from core.exporter import FORMULA_PREFIXES, ShippingExporter
from core.progress_config import ProgressFileManager
from core.shipping_validation import (ALLOWED_METHODS, parse_entity_code,
                                      parse_method_code, validate_config_values,
                                      validate_shipping_config)
from models.bom_node import BOMNode
from ui.config_dialog import ConfigDialog
from ui.main_window import MainWindow
from utils.helpers import ensure_suffix


# ============ 公共构造工具 ============

def make_node(mid, level, parent=None, expand='否', entity='', method='',
              remark='', qty=1, weight=1):
    node = BOMNode(
        material_id=mid,
        parent_id=parent.material_id if parent else '',
        name=mid,
        level=level,
        quantity=qty,
        weight=weight,
        expand_status=expand,
        shipping_entity=entity,
        shipping_method=method,
        remark=remark,
    )
    if parent:
        parent.add_child(node)
    return node


def mount(w, root, nodes):
    w.tree_builder.root = root
    w.tree_builder.all_nodes = nodes
    w.refresh_tree()
    return w


def make_window():
    """ROOT(是) └── C(否, 01/A)"""
    w = MainWindow()
    root = make_node('ROOT', 0, expand='是')
    leaf = make_node('C', 1, root, expand='否', entity='01', method='A')
    mount(w, root, [root, leaf])
    return w, root, leaf


def find_item(w, uid):
    def walk(item):
        node = item.data(1, Qt.UserRole)
        if node and node.uid == uid:
            return item
        for i in range(item.childCount()):
            r = walk(item.child(i))
            if r:
                return r
        return None
    for i in range(w.tree_widget.topLevelItemCount()):
        r = walk(w.tree_widget.topLevelItem(i))
        if r:
            return r
    return None


def current_node(w, node):
    item = find_item(w, node.uid)
    w.tree_widget.setCurrentItem(item)
    return item


def last_dialog(kind=None):
    for entry in reversed(dialog_log):
        if kind is None or entry[0] == kind:
            return entry
    return None


def has_dialog(kind, needle):
    return any(t == kind and needle in txt for t, _, txt in dialog_log)


# ==================== C5 ensure_suffix 病理输入 ====================
print()
print("== C5 ensure_suffix 契约 ==")

check('C5-1 无后缀补 .xlsx', ensure_suffix('发运单', '.xlsx') == '发运单.xlsx',
      ensure_suffix('发运单', '.xlsx'))
check('C5-2 文档后缀替换', ensure_suffix('发运单.csv', '.xlsx') == '发运单.xlsx',
      ensure_suffix('发运单.csv', '.xlsx'))
check('C5-3 目标后缀大小写匹配保留原路径',
      ensure_suffix('发运单.XLSX', '.xlsx') == '发运单.XLSX',
      ensure_suffix('发运单.XLSX', '.xlsx'))
check('C5-4 多段后缀已匹配保留', ensure_suffix('a.b.csv', '.csv') == 'a.b.csv')
check('C5-5 尾点规范化', ensure_suffix('a.', '.xlsx') == 'a.xlsx',
      ensure_suffix('a.', '.xlsx'))
check('C5-5 双尾点规范化', ensure_suffix('a..', '.xlsx') == 'a.xlsx',
      ensure_suffix('a..', '.xlsx'))
check('C5-8 版本号点段追加而非替换',
      ensure_suffix('发运单 v2.3', '.xlsx') == '发运单 v2.3.xlsx',
      ensure_suffix('发运单 v2.3', '.xlsx'))
check('C5-9 多段后缀追加', ensure_suffix('a.tar.gz', '.xlsx') == 'a.tar.gz.xlsx',
      ensure_suffix('a.tar.gz', '.xlsx'))
check('C5-10 空路径返回空串', ensure_suffix('', '.csv') == '')
check('C5-10 无点号后缀可接受', ensure_suffix('a', 'csv') == 'a.csv',
      ensure_suffix('a', 'csv'))


def _value_error(path, suffix, keyword):
    try:
        ensure_suffix(path, suffix)
        return False, '未抛出异常'
    except ValueError as e:
        return (keyword in str(e)), str(e)


ok, detail = _value_error('.', '.xlsx', '目录')
check('C5-6 仅点路径抛“目录”', ok, detail)
ok, detail = _value_error('..', '.xlsx', '目录')
check('C5-6 双点路径抛“目录”', ok, detail)
ok, detail = _value_error('...', '.xlsx', '目录')
check('C5-6 三点路径抛“文件名/目录”', ok, detail)
ok, detail = _value_error('C:/dir/', '.xlsx', '目录')
check('C5-7 正斜杠目录抛“目录”', ok, detail)
ok, detail = _value_error('C:\\dir\\', '.xlsx', '目录')
check('C5-7 反斜杠目录抛“目录”', ok, detail)
ok, detail = _value_error('a/.', '.xlsx', '目录')
check('C5-7 末段为点抛“目录”', ok, detail)

with tempfile.TemporaryDirectory() as tmp:
    tmp_dir = Path(tmp)

    # C5-11 Excel 导出无后缀
    w_c5, _, _ = make_window()
    file_behavior['save'] = (str(tmp_dir / '导出无后缀'), '')
    question_queue[:] = [QMessageBox.No]     # 导出成功后不打开
    dialog_log.clear()
    w_c5.export_excel()
    xlsx_path = tmp_dir / '导出无后缀.xlsx'
    check('C5-11 无后缀实际生成 .xlsx', xlsx_path.exists())
    check('C5-11 不残留无后缀文件', not (tmp_dir / '导出无后缀').exists())
    try:
        openpyxl.load_workbook(xlsx_path)
        check('C5-11 .xlsx 可被 openpyxl 读取', True)
    except Exception as e:
        check('C5-11 .xlsx 可被 openpyxl 读取', False, str(e))

    # C5-12 CSV 导出 .xls → .csv（.xls 属已识别文档后缀）
    file_behavior['save'] = (str(tmp_dir / '导出.xls'), '')
    dialog_log.clear()
    w_c5.export_csv()
    csv_path = tmp_dir / '导出.csv'
    check('C5-12 .xls 替换为 .csv', csv_path.exists()
          and not (tmp_dir / '导出.xls').exists())
    try:
        pd.read_csv(csv_path)
        check('C5-12 .csv 可被 pandas 读取', True)
    except Exception as e:
        check('C5-12 .csv 可被 pandas 读取', False, str(e))

    # C5-13 Excel 导出目录路径
    file_behavior['save'] = (str(tmp_dir) + os.sep, '')
    dialog_log.clear()
    w_c5.export_excel()
    check('C5-13 目录路径提示导出失败',
          has_dialog('critical', '导出失败') and has_dialog('critical', '目录'),
          f"{dialog_log}")
    check('C5-13 不出现导出成功提示',
          not any(t == 'question' and '发运单已导出到' in txt
                  for t, _, txt in dialog_log), f"{dialog_log}")
    check('C5-13 不误报“文件已导出，但自动打开失败”',
          not has_dialog('warning', '文件已导出，但自动打开失败'))
    check('C5-13 状态栏为导出失败',
          w_c5.statusBar().currentMessage() == '导出失败',
          repr(w_c5.statusBar().currentMessage()))

    # C5-14 进度保存目录路径
    w_prog, _, _ = make_window()
    before_path = getattr(w_prog, '_last_progress_path', None)
    file_behavior['save'] = (str(tmp_dir) + os.sep, '')
    dialog_log.clear()
    ok = w_prog.save_progress()
    check('C5-14 目录路径保存返回 False', ok is False, repr(ok))
    check('C5-14 不缓存 _last_progress_path',
          getattr(w_prog, '_last_progress_path', None) is before_path,
          repr(getattr(w_prog, '_last_progress_path', None)))
    check('C5-14 提示保存失败', has_dialog('critical', '保存失败'),
          f"{dialog_log}")

    # C5-15 主体模板版本号点段追加
    table = QTableWidget(1, 3)
    table.setItem(0, 0, QTableWidgetItem('01'))
    table.setItem(0, 1, QTableWidgetItem('机头'))
    table.setItem(0, 2, QTableWidgetItem('物理分组'))
    file_behavior['save'] = (str(tmp_dir / '模板 v2.3'), 'Excel文件 (*.xlsx)')
    dialog_log.clear()
    w_tpl = MainWindow()
    w_tpl._export_entity_template(table)
    check('C5-15 生成 模板 v2.3.xlsx',
          (tmp_dir / '模板 v2.3.xlsx').exists())
    check('C5-15 不生成 模板 v2.xlsx',
          not (tmp_dir / '模板 v2.xlsx').exists())

    # C5-16 主体模板目录路径
    file_behavior['save'] = ('.', 'Excel文件 (*.xlsx)')
    dialog_log.clear()
    w_tpl._export_entity_template(table)
    check('C5-16 目录路径提示导出失败、无崩溃',
          has_dialog('critical', '导出失败'), f"{dialog_log}")
    check('C5-16 无导出成功提示',
          not has_dialog('information', '模板已导出到'), f"{dialog_log}")


# ==================== C9-1 规则层 ====================
print()
print("== C9-1 校验规则与解析函数 ==")

errors, warnings = validate_config_values('是', False, '01', 'A', '')
check('C9-1 叶子置是报错', any('叶子节点' in e for e in errors), f"{errors}")
errors, _ = validate_config_values(
    '否', False, 'ZZ', 'A', '', allowed_entities={'01'})
check('C9-1 未定义主体报错', any('未在发运主体定义中' in e for e in errors),
      f"{errors}")
errors, _ = validate_config_values('否', False, '01', 'X', '')
check('C9-1 非法方式报错', any('无效' in e for e in errors), f"{errors}")
errors, warnings = validate_config_values('否', True, '', '', '')
check('C9-1 缺失默认仅警告',
      errors == [] and any('缺少' in x for x in warnings),
      f"{errors}/{warnings}")
errors, warnings = validate_config_values(
    '否', False, '', '', '', require_complete=True)
check('C9-1 require_complete 缺失升级为错误',
      errors and '缺少' in errors[0] and warnings == [], f"{errors}/{warnings}")
check('C9-1 parse_method_code 合法', parse_method_code('b-打捆') == 'B',
      repr(parse_method_code('b-打捆')))
check('C9-1 parse_method_code 空值', parse_method_code('') == '')
check('C9-1 parse_method_code 非法', parse_method_code('X') is None)
check('C9-1 parse_entity_code 合法', parse_entity_code('01-机头', {'01'}) == '01')
check('C9-1 parse_entity_code 未定义', parse_entity_code('ZZ', {'01'}) is None)
check('C9-1 ALLOWED_METHODS', ALLOWED_METHODS == ('A', 'B', 'C', 'D'))

node_ok = make_node('C', 1, expand='否', entity='01', method='A')
node_leaf_yes = make_node('L', 1, expand='是')
errs, _ = validate_shipping_config(node_ok)
check('C9-1 validate_shipping_config 合法节点无错误', errs == [], f"{errs}")
errs, _ = validate_shipping_config(node_leaf_yes)
check('C9-1 validate_shipping_config 叶子置是报错',
      any('叶子节点' in e for e in errs), f"{errs}")


# ==================== C9-2 ConfigDialog ====================
print()
print("== C9-2 ConfigDialog 单节点入口 ==")

# C9-2 叶子选“是”被阻止
leaf = make_node('C', 1, expand='否', entity='', method='')
dlg = ConfigDialog(leaf)
dlg.combo_expand.setCurrentText('是')
dialog_log.clear()
dlg.accept()
check('C9-2 叶子置是 accept 被阻止',
      dlg.result() != QDialog.Accepted, repr(dlg.result()))
check('C9-2 警告含“叶子节点”', has_dialog('warning', '叶子节点'),
      f"{dialog_log}")
check('C9-2 节点三字段不变',
      leaf.shipping_entity == '' and leaf.shipping_method == ''
      and leaf.remark == '')
check('C9-2 节点展开仍为否', leaf.expand_status == '否', leaf.expand_status)

# C9-3 非叶子由否改是：自动清空备注并保留警告
root = make_node('R', 0, expand='否', entity='01', method='A', remark='旧备注')
child = make_node('C', 1, root, expand='否')
dlg = ConfigDialog(root)
dlg.combo_expand.setCurrentText('是')
check('C9-3 改是后备注输入框已清空', dlg.edit_remark.text() == '',
      repr(dlg.edit_remark.text()))
dialog_log.clear()
dlg.accept()
check('C9-3 非叶子置是 accept 通过', dlg.result() == QDialog.Accepted,
      repr(dlg.result()))
check('C9-3 节点配置已清空',
      root.shipping_entity == '' and root.shipping_method == ''
      and root.remark == '', f"{root.shipping_entity!r}/{root.shipping_method!r}/{root.remark!r}")
check('C9-3 节点展开为是', root.expand_status == '是')

# C9-4 未定义历史主体：显示“未定义”，accept 被阻止
leaf = make_node('C', 1, expand='否')
dlg = ConfigDialog(leaf)
dlg.combo_entity.addItem('ZZ-历史', 'ZZ')
dlg.combo_entity.setCurrentIndex(dlg.combo_entity.count() - 1)
dialog_log.clear()
dlg.accept()
check('C9-4 未定义主体 accept 被阻止',
      dlg.result() != QDialog.Accepted, repr(dlg.result()))
check('C9-4 警告含“未在发运主体定义中”',
      has_dialog('warning', '未在发运主体定义中'), f"{dialog_log}")
check('C9-4 节点主体未被写入', leaf.shipping_entity == '',
      repr(leaf.shipping_entity))

# C9-5 历史非法方式
leaf = make_node('C', 1, expand='否', method='X')
dlg = ConfigDialog(leaf)
dialog_log.clear()
dlg.accept()
check('C9-5 非法方式 accept 被阻止',
      dlg.result() != QDialog.Accepted, repr(dlg.result()))
check('C9-5 警告含“发运方式”', has_dialog('warning', '发运方式'),
      f"{dialog_log}")
check('C9-5 原方式不被静默改写', leaf.shipping_method == 'X',
      repr(leaf.shipping_method))

# C9-5 历史空展开值
leaf = make_node('C', 1, expand='')
dlg = ConfigDialog(leaf)
check('C9-5 空展开值显式显示（未设置）',
      '未设置' in dlg.combo_expand.currentText(),
      repr(dlg.combo_expand.currentText()))
dialog_log.clear()
dlg.accept()
check('C9-5 空展开值 accept 被阻止',
      dlg.result() != QDialog.Accepted, repr(dlg.result()))
check('C9-5 警告含“是否展开”', has_dialog('warning', '是否展开'),
      f"{dialog_log}")
check('C9-5 原展开值空不被静默改写', leaf.expand_status == '',
      repr(leaf.expand_status))

# C9-6 叶子清空配置 → 置否可提交
leaf = make_node('C', 1, expand='否', entity='01', method='A', remark='备注')
dlg = ConfigDialog(leaf)
dlg.clear_config()
check('C9-6 叶子清空后展开=否', dlg.combo_expand.currentText() == '否',
      dlg.combo_expand.currentText())
dialog_log.clear()
dlg.accept()
check('C9-6 叶子清空后 accept 通过', dlg.result() == QDialog.Accepted,
      repr(dlg.result()))
check('C9-6 节点配置为空',
      leaf.shipping_entity == '' and leaf.shipping_method == ''
      and leaf.remark == '' and leaf.expand_status == '否')


# ==================== C9-3 列编辑 ====================
print()
print("== C9-3 列编辑非法值恢复 ==")

w, root, leaf = make_window()
item = find_item(w, leaf.uid)
stack_before = len(w._undo_stack)
dialog_log.clear()
item.setText(7, 'ZZ-不存在')
check('C9-3 列编辑未定义主体被拒绝',
      has_dialog('warning', '未在发运主体定义中'), f"{dialog_log}")
check('C9-3 非法主体不写节点', leaf.shipping_entity == '01',
      repr(leaf.shipping_entity))
check('C9-3 非法主体恢复显示', item.text(7) == '01-机头', repr(item.text(7)))
check('C9-3 非法主体不压撤销栈', len(w._undo_stack) == stack_before,
      f"{len(w._undo_stack)}")

dialog_log.clear()
item.setText(8, 'X')
check('C9-3 列编辑非法方式被拒绝', has_dialog('warning', '发运方式无效'),
      f"{dialog_log}")
check('C9-3 非法方式不写节点', leaf.shipping_method == 'A',
      repr(leaf.shipping_method))
check('C9-3 非法方式恢复显示', item.text(8) == 'A-散装', repr(item.text(8)))
check('C9-3 非法方式不压撤销栈', len(w._undo_stack) == stack_before,
      f"{len(w._undo_stack)}")

# 合法列编辑仍生效
item.setText(8, 'D-特殊')
check('C9-3 合法方式写入节点', leaf.shipping_method == 'D',
      repr(leaf.shipping_method))
check('C9-3 合法方式压入撤销栈', len(w._undo_stack) == stack_before + 1,
      f"{len(w._undo_stack)}")


# ==================== C9-4 快捷设置 ====================
print()
print("== C9-4 快捷设置与守卫 ==")

w, root, leaf = make_window()
current_node(w, leaf)
dialog_log.clear()
w._quick_apply_entity('01', 'D')
check('C9-7 快捷设置显式使用 method_code',
      leaf.shipping_entity == '01' and leaf.shipping_method == 'D',
      f"{leaf.shipping_entity!r}/{leaf.shipping_method!r}")
check('C9-7 快捷设置状态栏包含 D',
      'D' in w.statusBar().currentMessage(),
      repr(w.statusBar().currentMessage()))

# F5/F6 既有自动规则仍正常
for entity, method in (('98', 'B'), ('99', 'C')):
    w, root, leaf = make_window()
    current_node(w, leaf)
    dialog_log.clear()
    w._quick_apply_entity(entity, method)
    check(f'C9-7 F5/F6 快捷设置 {entity}→{method} 正常',
          leaf.shipping_entity == entity and leaf.shipping_method == method,
          f"{leaf.shipping_entity!r}/{leaf.shipping_method!r}")

for entity, method, needle in (
        ('', 'B', '未在发运主体定义中'),
        ('01', 'X', '无效'),
        ('XX', 'B', '未在发运主体定义中')):
    w, root, leaf = make_window()
    current_node(w, leaf)
    before = (leaf.shipping_entity, leaf.shipping_method, leaf.expand_status)
    stack_before = len(w._undo_stack)
    dialog_log.clear()
    w._quick_apply_entity(entity, method)
    check(f'C9-8/9 非法快捷设置被拒绝（{entity!r},{method!r}）',
          has_dialog('warning', needle), f"{dialog_log}")
    check(f'C9-8/9 非法快捷设置不改节点（{entity!r},{method!r}）',
          (leaf.shipping_entity, leaf.shipping_method,
           leaf.expand_status) == before)
    check(f'C9-19 非法快捷设置不压撤销栈（{entity!r},{method!r}）',
          len(w._undo_stack) == stack_before, f"{len(w._undo_stack)}")

# C9-15 右键设置守卫
w, root, leaf = make_window()
stack_before = len(w._undo_stack)
dialog_log.clear()
w.set_node_entity(leaf, 'XX')
w.set_node_method(leaf, 'X')
check('C9-15 非法主体/方式均告警',
      has_dialog('warning', '未定义') and has_dialog('warning', '无效'),
      f"{dialog_log}")
check('C9-15 节点不变',
      leaf.shipping_entity == '01' and leaf.shipping_method == 'A')
check('C9-15 不压撤销栈', len(w._undo_stack) == stack_before,
      f"{len(w._undo_stack)}")


# ==================== C9-5 F4 ====================
print()
print("== C9-5 F4 自定义配置 ==")

w, root, leaf = make_window()
current_node(w, leaf)
w._custom_config = {'shipping_entity': '01', 'shipping_method': ''}
stack_before = len(w._undo_stack)
dialog_log.clear()
_real_exec = QDialog.exec_
QDialog.exec_ = lambda self: QDialog.Rejected   # 阻止 _edit_custom_config 重开
try:
    w._apply_custom_config()
finally:
    QDialog.exec_ = _real_exec
check('C9-10 F4 空方式被阻止（含重新编辑引导）',
      has_dialog('warning', '缺少: 发运方式'), f"{dialog_log}")
check('C9-10 F4 空方式不改节点',
      leaf.shipping_entity == '01' and leaf.shipping_method == 'A')
check('C9-10 F4 空方式不压撤销栈', len(w._undo_stack) == stack_before,
      f"{len(w._undo_stack)}")

w, root, leaf = make_window()
current_node(w, leaf)
w._custom_config = {'shipping_entity': '01', 'shipping_method': 'D'}
dialog_log.clear()
w._apply_custom_config()
check('C9-11 F4 合法配置写入节点',
      leaf.shipping_entity == '01' and leaf.shipping_method == 'D',
      f"{leaf.shipping_entity!r}/{leaf.shipping_method!r}")
check('C9-11 F4 成功提示包含 D',
      has_dialog('information', '发运方式: D'), f"{dialog_log}")


# ==================== C9-7 批量设置 ====================
print()
print("== C9-7 批量设置 ==")


def make_siblings():
    w = MainWindow()
    root = make_node('ROOT', 0, expand='是')
    a1 = make_node('A1', 1, root, expand='否')
    a2 = make_node('A2', 1, root, expand='否')
    mount(w, root, [root, a1, a2])
    find_item(w, a1.uid).setCheckState(0, Qt.Checked)
    find_item(w, a2.uid).setCheckState(0, Qt.Checked)
    return w, a1, a2


def _fake_batch_exec(method_text=None):
    def _fn(dlg):
        for combo in dlg.findChildren(QComboBox):
            items = [combo.itemText(i) for i in range(combo.count())]
            if method_text is not None and any('散装' in t for t in items):
                combo.setCurrentText(method_text)
        return QDialog.Accepted
    return _fn


w, a1, a2 = make_siblings()
before = [(n.shipping_entity, n.shipping_method, n.expand_status)
          for n in (a1, a2)]
stack_before = len(w._undo_stack)
dialog_log.clear()
QDialog.exec_ = _fake_batch_exec('X')
try:
    w.batch_config()
finally:
    QDialog.exec_ = _real_exec
check('C9-12 批量非法方式告警含跳过数与未修改',
      has_dialog('warning', '已跳过 2 个节点，未做任何修改'),
      f"{dialog_log}")
check('C9-12 批量非法方式整批中止',
      [(n.shipping_entity, n.shipping_method, n.expand_status)
       for n in (a1, a2)] == before)
check('C9-12 批量非法方式不压撤销栈',
      len(w._undo_stack) == stack_before, f"{len(w._undo_stack)}")

w, a1, a2 = make_siblings()
dialog_log.clear()
QDialog.exec_ = _fake_batch_exec('D-特殊')
try:
    w.batch_config()
finally:
    QDialog.exec_ = _real_exec
check('C9-13 批量方式 D-特殊 写入 D',
      a1.shipping_method == 'D' and a2.shipping_method == 'D',
      f"{a1.shipping_method!r}/{a2.shipping_method!r}")


# ==================== C9-6 粘贴格式 ====================
print()
print("== C9-6 粘贴格式校验 ==")

w, root, leaf = make_window()
w._clipboard_config = {'expand_status': '否', 'shipping_entity': '01',
                       'shipping_method': '', 'remark': ''}
find_item(w, leaf.uid).setCheckState(0, Qt.Checked)
before = (leaf.shipping_entity, leaf.shipping_method, leaf.expand_status)
stack_before = len(w._undo_stack)
dialog_log.clear()
w._paste_format_to_checked()
check('C9-14 粘贴不完整配置告警', has_dialog('warning', '不完整或含非法值'),
      f"{dialog_log}")
check('C9-14 粘贴中止不改节点',
      (leaf.shipping_entity, leaf.shipping_method,
       leaf.expand_status) == before)
check('C9-14 粘贴中止不压撤销栈', len(w._undo_stack) == stack_before,
      f"{len(w._undo_stack)}")


# ==================== C9-8 拆分 ====================
print()
print("== C9-8 拆分校验 ==")

w, root, leaf = make_window()
leaf.quantity = 2
item = find_item(w, leaf.uid)
before = (leaf.quantity, leaf.shipping_entity, leaf.shipping_method,
          leaf.expand_status)
nodes_before = list(w.tree_builder.all_nodes)
stack_before = len(w._undo_stack)


def _fake_split_exec_no_method(dlg):
    for combo in dlg.findChildren(QComboBox):
        items = [combo.itemText(i) for i in range(combo.count())]
        if (any(t.startswith('01-') for t in items)
                or any(t.startswith('02-') for t in items)):
            if not combo.currentText():
                for i in range(1, combo.count()):
                    if combo.itemText(i):
                        combo.setCurrentIndex(i)
                        break
    for spin in dlg.findChildren(QDoubleSpinBox):
        spin.setValue(1)
    return QDialog.Accepted


dialog_log.clear()
QDialog.exec_ = _fake_split_exec_no_method
try:
    w.split_material(leaf, item)
finally:
    QDialog.exec_ = _real_exec
check('C9-16 拆分缺方式告警', has_dialog('warning', '请选择有效的发运主体和发运方式'),
      f"{dialog_log}")
check('C9-16 拆分失败不改节点',
      (leaf.quantity, leaf.shipping_entity, leaf.shipping_method,
       leaf.expand_status) == before)
check('C9-16 拆分失败不新增节点',
      w.tree_builder.all_nodes == nodes_before,
      f"{len(w.tree_builder.all_nodes)}")
check('C9-16 拆分失败不压撤销栈', len(w._undo_stack) == stack_before,
      f"{len(w._undo_stack)}")


# ==================== C9-9 预览检验 ====================
print()
print("== C9-9 预览检验复用 ==")

w = MainWindow()
root = make_node('ROOT', 0, expand='是')
parent_no = make_node('P', 1, root, expand='否')
hidden = make_node('H', 2, parent_no, expand='否')
leaf_yes = make_node('LY', 1, root, expand='是')
bad_entity = make_node('BE', 1, root, expand='否', entity='ZZ_未定义',
                       method='A')
mount(w, root, [root, parent_no, hidden, leaf_yes, bad_entity])
dialog_log.clear()
w.validate_config()
warn = last_dialog('warning')
result_text = warn[2] if warn else ''
check('C9-17 叶子“是”出现在错误栏', '叶子节点不能设置' in result_text,
      result_text)
check('C9-17 未定义主体出现在错误栏',
      '未在发运主体定义中' in result_text, result_text)
check('C9-17 隐藏节点仍计数且被跳过',
      '已隐藏（不展开）: 1 个' in result_text, result_text)
check('C9-17 隐藏节点不产生配置告警',
      'H - H' not in result_text, result_text)


# ==================== C9-18 A3 交叉：导入不自动补方式 ====================
print()
print("== C9-18 A3 交叉：导入 98 不自动补 B ==")

with tempfile.TemporaryDirectory() as tmp:
    bom_path = Path(tmp) / 'bom_98.csv'
    pd.DataFrame([
        {'层号': 0, '子物料号': 'R', '父物料号': '', '名称': '根',
         '数量': 1, '子物料净重': 1, '发运主体': '', '发运方式': ''},
        {'层号': 1, '子物料号': 'C', '父物料号': 'R', '名称': '子',
         '数量': 2, '子物料净重': 1, '发运主体': '98', '发运方式': ''},
    ]).to_csv(bom_path, index=False, encoding='utf-8-sig')
    w_import = MainWindow()
    dialog_log.clear()
    w_import._do_import_bom(str(bom_path))
    node_c = [n for n in w_import.tree_builder.all_nodes
              if n.material_id == 'C'][0]
    check('C9-18 导入保留主体 98', node_c.shipping_entity == '98',
          repr(node_c.shipping_entity))
    check('C9-18 导入不自动补 98→B', node_c.shipping_method == '',
          repr(node_c.shipping_method))
    check('C9-18 导入无错误弹窗',
          not any(t == 'critical' for t, _, _ in dialog_log), f"{dialog_log}")


# ==================== C9-20 B7 交叉：快捷设置后保存配置 ====================
print()
print("== C9-20 B7 交叉：快捷设置后可保存配置 ==")

with tempfile.TemporaryDirectory() as tmp:
    w, root, leaf = make_window()
    current_node(w, leaf)
    w._quick_apply_entity('01', 'D')
    cfg_path = Path(tmp) / 'config.csv'
    file_behavior['save'] = (str(cfg_path), 'CSV文件 (*.csv)')
    dialog_log.clear()
    w.save_config()
    cfg_df = pd.read_csv(cfg_path, dtype=str, keep_default_na=False)
    check('C9-20 快捷设置节点写入配置 CSV',
          len(cfg_df) == 1
          and cfg_df.iloc[0]['物料号'] == 'C'
          and cfg_df.iloc[0]['发运主体'] == '01'
          and cfg_df.iloc[0]['发运方式'] == 'D',
          f"{cfg_df.to_dict('records')}")
    check('C9-20 未配置节点不出现', 'ROOT' not in set(cfg_df['物料号']))


# ==================== C1 交叉：快捷设置后计算口径不变 ====================
print()
print("== C1 交叉：快捷设置后净重加权平均口径不变 ==")

w_c1 = MainWindow()
root_c1 = make_node('R', 0, expand='是')
p1 = make_node('P', 1, root_c1, expand='是')
p2 = make_node('P', 1, root_c1, expand='是')
c1 = make_node('C', 2, p1, expand='否', entity='01', method='A', weight=2)
c2 = make_node('C', 2, p2, expand='否', entity='01', method='A', weight=4)
mount(w_c1, root_c1, [root_c1, p1, p2, c1, c2])
w_c1.get_checked_nodes = lambda: [c1, c2]
dialog_log.clear()
w_c1._quick_apply_entity('01', 'D')
check('C1 交叉 快捷设置两节点方式为 D',
      c1.shipping_method == 'D' and c2.shipping_method == 'D')
ok = w_c1.calculate(silent=True)
check('C1 交叉 静默计算成功', ok is True, repr(ok))
net_report = getattr(w_c1.calculator, 'net_weight_report', None)
check('C1 交叉 净重报告仍生成',
      net_report == {'varying_weight_groups': 1}, f"{net_report}")
check('C1 交叉 状态栏仍含加权平均口径',
      '净重' in w_c1.statusBar().currentMessage()
      and '加权平均' in w_c1.statusBar().currentMessage(),
      repr(w_c1.statusBar().currentMessage()))


# ==================== C10-1/2/3 主体模板导出防护 ====================
print()
print("== C10 主体模板导出防护 ==")

with tempfile.TemporaryDirectory() as tmp:
    tmp_dir = Path(tmp)
    table = QTableWidget(2, 3)
    for r, vals in enumerate([('01', '=1+1', '+x'), ('02', '-x', '@x')]):
        for c, v in enumerate(vals):
            table.setItem(r, c, QTableWidgetItem(v))
    w_tpl = MainWindow()

    xlsx_path = tmp_dir / '模板防护.xlsx'
    file_behavior['save'] = (str(xlsx_path), 'Excel文件 (*.xlsx)')
    dialog_log.clear()
    w_tpl._export_entity_template(table)
    ws = openpyxl.load_workbook(xlsx_path).active
    formulas = [ws.cell(2, 2), ws.cell(2, 3), ws.cell(3, 2), ws.cell(3, 3)]
    check('C10-1 Excel 公式前缀不是公式',
          all(cell.data_type != 'f' for cell in formulas),
          f"{[(c.value, c.data_type) for c in formulas]}")
    check('C10-1 Excel 保留原文',
          [str(c.value) for c in formulas] == ['=1+1', '+x', '-x', '@x'],
          f"{[c.value for c in formulas]}")
    check('C10-3 Excel 代码 01 读回为字符串',
          ws.cell(2, 1).value == '01'
          and isinstance(ws.cell(2, 1).value, str),
          repr(ws.cell(2, 1).value))

    csv_path = tmp_dir / '模板防护.csv'
    file_behavior['save'] = (str(csv_path), 'CSV文件 (*.csv)')
    dialog_log.clear()
    w_tpl._export_entity_template(table)
    raw_text = csv_path.read_text(encoding='utf-8-sig')
    check("C10-2 CSV '= 前缀转义", "'=1+1" in raw_text, raw_text)
    check("C10-2 CSV '+ 前缀转义", "'+x" in raw_text, raw_text)
    check("C10-2 CSV '- 前缀转义", "'-x" in raw_text, raw_text)
    check("C10-2 CSV '@ 前缀转义", "'@x" in raw_text, raw_text)


# ==================== C10-4/5/6 进度目录 ====================
print()
print("== C10 进度目录懒创建 ==")

with tempfile.TemporaryDirectory() as tmp:
    tmp_dir = Path(tmp)
    blocker = tmp_dir / 'blocker'
    blocker.write_text('not a dir', encoding='utf-8')

    try:
        mgr = ProgressFileManager(blocker)
        ctor_ok = True
    except Exception as e:
        mgr = None
        ctor_ok = False
        print(f"    构造异常: {type(e).__name__}: {e}")
    check('C10-4 只读/非法进度目录构造不抛异常', ctor_ok)
    check('C10-4 ensure_progress_dir 返回 False',
          mgr is not None and mgr.ensure_progress_dir() is False)
    check('C10-4 last_error 含“进度目录不可用”',
          mgr is not None and '进度目录不可用' in mgr.last_error,
          repr(getattr(mgr, 'last_error', '')))

    out_path = tmp_dir / 'out.xlsx'
    saved = mgr.save(
        str(out_path),
        [BOMNode(material_id='R', parent_id='', name='根',
                 level=0, quantity=1)],
        {'项目名称': '测试'})
    check('C10-5 显式路径保存不依赖默认进度目录',
          saved == (1, 1, 0) and out_path.exists(), f"{saved}")

    try:
        mgr.save(str(blocker / 'sub' / 'x.xlsx'), [], {})
        check('C10-6 非法父目录抛中文 OSError', False, '未抛出异常')
    except OSError as e:
        check('C10-6 非法父目录抛中文 OSError',
              '无法创建保存目录' in str(e), str(e))


# ==================== C10-7/8 日志轮转 ====================
print()
print("== C10 日志轮转与 DEBUG 开关 ==")

_PROBE = (
    "import logging, main\n"
    "root = logging.getLogger()\n"
    "fhs = [h for h in root.handlers"
    " if h.__class__.__name__ == 'RotatingFileHandler']\n"
    "chs = [h for h in root.handlers"
    " if h.__class__.__name__ == 'StreamHandler']\n"
    "fh = fhs[0] if fhs else None\n"
    "print('|'.join(str(v) for v in (len(fhs),"
    " getattr(fh, 'maxBytes', None), getattr(fh, 'backupCount', None),"
    " getattr(fh, 'level', None), (fh.formatter._fmt if fh else ''),"
    " root.level, (chs[0].level if chs else None))))\n"
)


def _run_main_probe(debug=None):
    env = os.environ.copy()
    env.pop('FAYUNDAN_DEBUG', None)
    if debug is not None:
        env['FAYUNDAN_DEBUG'] = debug
    env['QT_QPA_PLATFORM'] = 'offscreen'
    proc = subprocess.run(
        [sys.executable, '-X', 'utf8', '-c', _PROBE],
        cwd=str(ROOT), env=env, capture_output=True, text=True,
        encoding='utf-8', errors='replace')
    return proc


proc = _run_main_probe()
parts = (proc.stdout or '').strip().splitlines()
fields = parts[-1].split('|') if parts else []
check('C10-7 子进程 import main 成功', proc.returncode == 0,
      (proc.stdout or '') + (proc.stderr or ''))
check('C10-7 恰有 1 个 RotatingFileHandler',
      len(fields) == 7 and fields[0] == '1', f"{fields}")
if len(fields) == 7:
    check('C10-7 maxBytes=5MB', fields[1] == str(5 * 1024 * 1024), fields[1])
    check('C10-7 backupCount=3', fields[2] == '3', fields[2])
    check('C10-7 默认文件 handler 级别 INFO', fields[3] == '20', fields[3])
    check('C10-7 日志格式一致',
          fields[4] == '%(asctime)s - %(levelname)s - %(message)s', fields[4])
    check('C10-7 根日志级别 INFO', fields[5] == '20', fields[5])
    check('C10-7 控制台级别 INFO', fields[6] == '20', fields[6])

proc_debug = _run_main_probe('1')
parts_debug = (proc_debug.stdout or '').strip().splitlines()
fields_debug = parts_debug[-1].split('|') if parts_debug else []
check('C10-8 FAYUNDAN_DEBUG=1 子进程成功', proc_debug.returncode == 0,
      (proc_debug.stdout or '') + (proc_debug.stderr or ''))
check('C10-8 文件/控制台/根级别均为 DEBUG',
      len(fields_debug) == 7
      and fields_debug[3] == '10' and fields_debug[5] == '10'
      and fields_debug[6] == '10', f"{fields_debug}")


# ==================== C10-9 B6 交叉 ====================
print()
print("== C10-9 B6 交叉：CSV 转义口径不变 ==")

check('C10-9 FORMULA_PREFIXES 仍可导入且值不变',
      FORMULA_PREFIXES == ('=', '+', '-', '@'))
sanitize_df = pd.DataFrame({
    'v': ['=1+1', '+x', '-x', '@x', "'=done", 'plain', '', None],
})
sanitized = ShippingExporter()._sanitize_csv_text(sanitize_df)['v'].tolist()
check('C10-9 _sanitize_csv_text 前缀行为不变',
      sanitized[:6] == ["'=1+1", "'+x", "'-x", "'@x", "'=done", 'plain'],
      f"{sanitized}")

# C10-10 模板目录路径（C5×C10）
with tempfile.TemporaryDirectory() as tmp:
    table = QTableWidget(1, 3)
    table.setItem(0, 0, QTableWidgetItem('01'))
    table.setItem(0, 1, QTableWidgetItem('机头'))
    table.setItem(0, 2, QTableWidgetItem('物理分组'))
    file_behavior['save'] = ('.', 'Excel文件 (*.xlsx)')
    dialog_log.clear()
    MainWindow()._export_entity_template(table)
    check('C10-10 模板目录路径导出失败且无崩溃',
          has_dialog('critical', '导出失败'), f"{dialog_log}")
    check('C10-10 模板目录路径无成功提示',
          not has_dialog('information', '模板已导出到'), f"{dialog_log}")


print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(1 if failed else 0)
