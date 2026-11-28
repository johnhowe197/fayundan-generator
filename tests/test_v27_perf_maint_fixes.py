# -*- coding: utf-8 -*-
"""
v2.7 第四批 C7 / C11（附带 C9 显示形态规范化）回归测试

覆盖 _workspace/01_architect_plan.md 第四批方案：
- C7：行级背景数据角色（setBackground 0 次）、节点重建/刷新次数、
      树显示/展开/隐藏/勾选/预览/统计/导出不变量
- C11：死代码删除、重复入口删除、项目编号单一实现、
      实体定义缓存 mtime 失效与双源优先级
- C9：显示形态（01-机头 / B-打捆 / 98-捆装发运类）校验通过并写入纯代码；
      A3 导入仍不自动补 98→B；批量设置方式留空仍不修改

用法（无显示环境）：
    QT_QPA_PLATFORM=offscreen python -X utf8 tests/test_v27_perf_maint_fixes.py
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import json
import sys
import tempfile
import time
from pathlib import Path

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


# ============ Qt 环境与对话框拦截 ============
from PyQt5.QtWidgets import (QApplication, QMessageBox, QFileDialog,
                             QDialog, QComboBox, QTreeWidgetItem)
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

import pandas as pd

import utils.helpers as helpers
from core.bom_parser import BOMParser
from core.entity_config import EntityConfigManager
from core.exporter import ShippingExporter
from core.shipping_validation import validate_config_values
from core.tree_builder import TreeBuilder
from models.bom_node import BOMNode
from ui.config_dialog import ConfigDialog
from ui.main_window import MainWindow
from ui.progress_mixin import ProgressMixin
from ui.tree_mixin import _TreeItem


# ============ 公共构造工具 ============

def make_node(mid, level, expand, parent=None, entity='', method='',
              remark='', qty=1, weight=1):
    """构造节点并通过 add_child 建立父子关系"""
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
    """挂载树数据并刷新"""
    w.tree_builder.root = root
    w.tree_builder.all_nodes = nodes
    w.refresh_tree()
    return w


def find_item_by_uid(w, uid):
    """按节点 uid 查找树项（含隐藏项）"""
    result = []

    def walk(item):
        node = item.data(1, Qt.UserRole)
        if node and node.uid == uid:
            result.append(item)
        for i in range(item.childCount()):
            walk(item.child(i))

    for i in range(w.tree_widget.topLevelItemCount()):
        walk(w.tree_widget.topLevelItem(i))
    return result[0] if result else None


def bg_name(item, column):
    """取单元格背景颜色名；无背景返回 None"""
    brush = item.background(column)
    return brush.color().name() if brush.style() != Qt.NoBrush else None


def make_simple_window():
    """单根窗口：ROOT(是) → LEAF(否, 01/A, 数量 1)"""
    w = MainWindow()
    root = make_node('ROOT', 0, '是')
    leaf = make_node('LEAF', 1, '否', root, entity='01', method='A')
    mount(w, root, [root, leaf])
    return w, root, leaf


# C7 计数钩子：只在进程内安装一次并始终委托原始实现，
# 避免反复还原 SIP 包装方法导致 Qt 崩溃
style_counts = {'bg': 0, 'bg_data': 0, 'text10': 0}
_orig_set_background = QTreeWidgetItem.setBackground
_orig_set_data = QTreeWidgetItem.setData
_orig_set_text = QTreeWidgetItem.setText


def _counting_set_background(self, col, brush):
    style_counts['bg'] += 1
    return _orig_set_background(self, col, brush)


def _counting_set_data(self, col, role, value):
    if role == Qt.BackgroundRole:
        style_counts['bg_data'] += 1
    return _orig_set_data(self, col, role, value)


def _counting_set_text(self, col, text):
    if col == 10:
        style_counts['text10'] += 1
    return _orig_set_text(self, col, text)


QTreeWidgetItem.setBackground = _counting_set_background
QTreeWidgetItem.setData = _counting_set_data
QTreeWidgetItem.setText = _counting_set_text


# ==================== C7 确定性指标 ====================
print()
print("== C7 5000 节点基线指标（不依赖时间阈值）==")

w_big = MainWindow()
big_root = make_node('ROOT', 0, '是')
big_children = []
for i in range(4999):
    child = make_node(f'M{i}', 1, '否')
    big_root.add_child(child)
    big_children.append(child)
w_big.tree_builder.root = big_root
w_big.tree_builder.all_nodes = [big_root] + big_children

counts = {'bg': 0, 'bg_data': 0, 'text10': 0, 'add': 0, 'refresh': 0}
style_counts['bg'] = style_counts['bg_data'] = style_counts['text10'] = 0
orig_add = w_big._add_tree_item


def counting_add(parent, node):
    counts['add'] += 1
    return orig_add(parent, node)


w_big._add_tree_item = counting_add

orig_refresh = w_big.refresh_tree


def counting_refresh(*args, **kwargs):
    counts['refresh'] += 1
    return orig_refresh(*args, **kwargs)


w_big.refresh_tree = counting_refresh
w_big.refresh_tree()

counts['bg'] = style_counts['bg']
counts['bg_data'] = style_counts['bg_data']
counts['text10'] = style_counts['text10']

check('C7-1 setBackground 调用为 0 次', counts['bg'] == 0,
      f"实际 {counts['bg']} 次（旧基线 55000）")
check('C7-1 逐列 setData(BackgroundRole) 为 0 次', counts['bg_data'] == 0,
      f"实际 {counts['bg_data']} 次")
check('C7-2 节点重建 5000 次', counts['add'] == 5000,
      f"实际 {counts['add']} 次")
check('C7-2 状态文本写入 5000 次', counts['text10'] == 5000,
      f"实际 {counts['text10']} 次")
check('C7-2 refresh_tree 调用 1 次', counts['refresh'] == 1,
      f"实际 {counts['refresh']} 次")

top_item = w_big.tree_widget.topLevelItem(0)
child_item = top_item.child(0)
check('C7 树项类型为 _TreeItem', isinstance(top_item, _TreeItem))
check('C7 展开节点状态文案', top_item.text(10) == '展开节点',
      repr(top_item.text(10)))
check('C7 边界节点状态文案', child_item.text(10) == '边界节点',
      repr(child_item.text(10)))
check('C7 展开节点整行白色',
      all(bg_name(top_item, col) == '#ffffff' for col in range(11)),
      [bg_name(top_item, col) for col in range(11)])
check('C7 边界节点整行米黄',
      all(bg_name(child_item, col) == '#fdf6e3' for col in range(11)),
      [bg_name(child_item, col) for col in range(11)])
check('C7 UserRole/CheckState 未被 data 覆盖影响',
      top_item.data(1, Qt.UserRole) is big_root
      and top_item.checkState(0) == Qt.Unchecked)


# ==================== C7 视觉与单节点状态变化 ====================
print()
print("== C7 视觉状态与既有项背景更新 ==")

w_s, root_s, leaf_s = make_simple_window()
root_item = find_item_by_uid(w_s, root_s.uid)
leaf_item = find_item_by_uid(w_s, leaf_s.uid)
check('C7 发运单元整行绿色',
      all(bg_name(leaf_item, col) == '#4caf50' for col in range(11)),
      [bg_name(leaf_item, col) for col in range(11)])
check('C7 发运单元状态文案', leaf_item.text(10) == '发运单元',
      repr(leaf_item.text(10)))

# 既有项由发运单元改回展开节点：背景无残留
style_counts['bg'] = style_counts['bg_data'] = 0
leaf_s.shipping_entity = ''
leaf_s.shipping_method = ''
leaf_s.expand_status = '是'
w_s._update_item_style(leaf_item, leaf_s)
check('C7 既有项状态变化后背景更新为白色',
      all(bg_name(leaf_item, col) == '#ffffff' for col in range(11)),
      [bg_name(leaf_item, col) for col in range(11)])
check('C7 既有项状态变化仍无 setBackground/setData 背景写入',
      style_counts['bg'] == 0 and style_counts['bg_data'] == 0,
      f"bg={style_counts['bg']}, bg_data={style_counts['bg_data']}")

# 子孙批量更新：_update_children_display 一次汇总
w_cd = MainWindow()
cd_root = make_node('ROOT', 0, '是')
cd_child = make_node('C1', 1, '否', cd_root, entity='01', method='A')
mount(w_cd, cd_root, [cd_root, cd_child])
cd_root_item = find_item_by_uid(w_cd, cd_root.uid)
cd_child_item = find_item_by_uid(w_cd, cd_child.uid)
cd_child.shipping_entity = ''
cd_child.shipping_method = ''
cd_child.expand_status = '是'
w_cd._update_children_display(cd_root_item)
check('C7 _update_children_display 更新子项背景',
      bg_name(cd_child_item, 0) == '#ffffff',
      bg_name(cd_child_item, 0))
check('C7 _update_children_display 更新子项状态文案',
      cd_child_item.text(10) == '展开节点', repr(cd_child_item.text(10)))


# ==================== C7 刷新契约（单值 / 非法输入） ====================
print()
print("== C7 刷新契约：单值 1 次，C9 非法 0 次 ==")

w_r, root_r, leaf_r = make_simple_window()
refresh_count = {'n': 0}
orig_refresh_r = w_r.refresh_tree


def counting_refresh_r(*args, **kwargs):
    refresh_count['n'] += 1
    return orig_refresh_r(*args, **kwargs)


w_r.refresh_tree = counting_refresh_r
w_r.set_node_entity(leaf_r, '02')
check('C7-3 set_node_entity 合法值 refresh_tree 1 次',
      refresh_count['n'] == 1, f"实际 {refresh_count['n']}")
check('C7-3 set_node_entity 结果生效', leaf_r.shipping_entity == '02',
      repr(leaf_r.shipping_entity))
w_r.set_node_method(leaf_r, 'B')
check('C7-3 set_node_method 合法值 refresh_tree 再 1 次',
      refresh_count['n'] == 2, f"实际 {refresh_count['n']}")
check('C7-3 set_node_method 结果生效', leaf_r.shipping_method == 'B',
      repr(leaf_r.shipping_method))

before_entity = leaf_r.shipping_entity
before_method = leaf_r.shipping_method
dialog_log.clear()
w_r.set_node_entity(leaf_r, 'XX')
w_r.set_node_method(leaf_r, 'X')
check('C7-4 非法主体/方式 refresh_tree 仍为 2 次',
      refresh_count['n'] == 2, f"实际 {refresh_count['n']}")
check('C7-4 非法主体/方式不改节点',
      leaf_r.shipping_entity == before_entity
      and leaf_r.shipping_method == before_method,
      f"{leaf_r.shipping_entity!r}/{leaf_r.shipping_method!r}")
check('C7-4 非法主体/方式弹警告',
      any(t == 'warning' for t, _, _ in dialog_log), f"{dialog_log}")

# 发运单元背景保持绿色
w_r.refresh_tree()
leaf_item_r = find_item_by_uid(w_r, leaf_r.uid)
check('C7-3 合法写入后仍为发运单元绿色',
      bg_name(leaf_item_r, 0) == '#4caf50', bg_name(leaf_item_r, 0))


# ==================== C7 展开/隐藏/勾选/撤销 ====================
print()
print("== C7 展开、隐藏、勾选与撤销后状态一致 ==")

w_e = MainWindow()
e_root = make_node('ROOT', 0, '是')
e_a = make_node('A', 1, '是', e_root)
e_a1 = make_node('A1', 2, '否', e_a, entity='01', method='A')
e_b = make_node('B', 1, '否', e_root)
e_b1 = make_node('B1', 2, '否', e_b)
mount(w_e, e_root, [e_root, e_a, e_a1, e_b, e_b1])

item_a = find_item_by_uid(w_e, e_a.uid)
w_e.tree_widget.expandItem(item_a)
w_e.refresh_tree()
item_a_after = find_item_by_uid(w_e, e_a.uid)
check('C7-6 刷新后按 uid 保留展开状态', item_a_after.isExpanded())
check('C7-6 “否”边界子孙仍隐藏',
      find_item_by_uid(w_e, e_b1.uid).isHidden())
check('C7-6 “否”边界隐藏展开箭头',
      find_item_by_uid(w_e, e_b.uid).childIndicatorPolicy()
      == QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)

# 勾选状态随快照恢复
item_a1 = find_item_by_uid(w_e, e_a1.uid)
item_a1.setCheckState(0, Qt.Checked)
snap = w_e._save_state_snapshot()
check('C7-7 快照记录勾选 uid', e_a1.uid in snap['checked_uids'],
      f"{snap['checked_uids']}")
e_a1.shipping_entity = ''
w_e._restore_state(snap)
check('C7-7 恢复后勾选按 uid 还原',
      find_item_by_uid(w_e, e_a1.uid).checkState(0) == Qt.Checked)
check('C7-7 恢复后节点配置还原', e_a1.shipping_entity == '01',
      repr(e_a1.shipping_entity))


# ==================== C7 预览/统计/导出不变量 ====================
print()
print("== C7 预览/统计/导出在刷新前后一致 ==")

w_i = MainWindow()
i_root = make_node('ROOT', 0, '是')
i_ship1 = make_node('S1', 1, '否', i_root, entity='01', method='A',
                    qty=2, weight=3)
i_ship2 = make_node('S2', 1, '否', i_root, entity='98', method='B',
                    qty=1, weight=5)
mount(w_i, i_root, [i_root, i_ship1, i_ship2])
ok_calc = w_i.calculate(silent=True)
check('C7-5 计算成功', ok_calc is True, repr(ok_calc))
order_before = w_i.current_shipping_order.copy(deep=True)
labels_before = (w_i.lbl_data_count.text(), w_i.lbl_config_count.text(),
                 w_i.lbl_shipping_units.text())

with tempfile.TemporaryDirectory() as tmp:
    tmp_dir = Path(tmp)
    csv_before = tmp_dir / 'before.csv'
    csv_after = tmp_dir / 'after.csv'
    exporter = ShippingExporter()
    exporter.export_to_csv(order_before, str(csv_before))
    w_i.refresh_tree()
    exporter.export_to_csv(w_i.current_shipping_order, str(csv_after))
    check('C7-5 刷新后发运单内容一致',
          w_i.current_shipping_order.equals(order_before))
    check('C7-5 刷新前后 CSV 字节一致',
          csv_before.read_bytes() == csv_after.read_bytes())
    labels_after = (w_i.lbl_data_count.text(), w_i.lbl_config_count.text(),
                    w_i.lbl_shipping_units.text())
    check('C7-5 刷新前后状态栏统计一致',
          labels_after == labels_before, f"{labels_before} -> {labels_after}")


# ==================== C7 B8 导入一次刷新 / B1 取消计算 ====================
print()
print("== C7 交叉：B8 导入刷新 1 次、B1 取消不刷新 ==")

with tempfile.TemporaryDirectory() as tmp:
    bom_path = Path(tmp) / 'bom.csv'
    pd.DataFrame([
        {'层号': 0, '子物料号': 'R', '父物料号': '', '名称': '根',
         '数量': 1, '子物料净重': 1},
        {'层号': 1, '子物料号': 'C', '父物料号': 'R', '名称': '子',
         '数量': 2, '子物料净重': 1},
    ]).to_csv(bom_path, index=False, encoding='utf-8-sig')

    w_imp = MainWindow()
    imp_refresh = {'n': 0}
    orig_imp_refresh = w_imp.refresh_tree

    def counting_imp_refresh(*args, **kwargs):
        imp_refresh['n'] += 1
        return orig_imp_refresh(*args, **kwargs)

    w_imp.refresh_tree = counting_imp_refresh
    dialog_log.clear()
    w_imp._do_import_bom(str(bom_path))
    check('C7-8 B8 导入成功后 refresh_tree 恰好 1 次',
          imp_refresh['n'] == 1, f"实际 {imp_refresh['n']}")
    check('C7-8 导入后节点与当前文件更新',
          len(w_imp.tree_builder.all_nodes) == 2
          and w_imp._current_file == str(bom_path))

# B1：多顶级结构异常，选择“否”取消计算
w_cancel = MainWindow()
c_root1 = make_node('R1', 0, '是')
c_root2 = make_node('R2', 0, '是')
mount(w_cancel, c_root1, [c_root1, c_root2])
cancel_refresh = {'n': 0}
orig_cancel_refresh = w_cancel.refresh_tree


def counting_cancel_refresh(*args, **kwargs):
    cancel_refresh['n'] += 1
    return orig_cancel_refresh(*args, **kwargs)


w_cancel.refresh_tree = counting_cancel_refresh
question_queue[:] = [QMessageBox.No]
dialog_log.clear()
ret_cancel = w_cancel.calculate()
check('C7-9 B1 取消计算返回 False', ret_cancel is False, repr(ret_cancel))
check('C7-9 取消计算不刷新树', cancel_refresh['n'] == 0,
      f"实际 {cancel_refresh['n']}")
check('C7-9 取消计算无发运单', w_cancel.current_shipping_order is None)
check('C7-9 取消计算不导出（无导出成功提示）',
      not any(t == 'information' and '导出' in txt for t, _, txt in dialog_log),
      f"{dialog_log}")


# ==================== C7 C1 取整提示 ====================
print()
print("== C7 交叉：C1 取整提示仍在 ==")

w_round = MainWindow()
r_root = make_node('ROOT', 0, '是')
r_leaf = make_node('L', 1, '否', r_root, entity='01', method='A',
                   qty=0.5, weight=2)
mount(w_round, r_root, [r_root, r_leaf])
ok_round = w_round.calculate(silent=True)
check('C7-10 小数用量计算成功', ok_round is True, repr(ok_round))
check('C7-10 状态栏仍含数量取整提示',
      '数量取整' in w_round.statusBar().currentMessage(),
      repr(w_round.statusBar().currentMessage()))
row_round = w_round.current_shipping_order.iloc[0]
check('C7-10 数量取整为 1', int(row_round['数量']) == 1,
      f"{row_round['数量']}")
check('C7-10 净重仍按取整前口径=2',
      abs(row_round['净重'] - 2) < 1e-9, f"{row_round['净重']}")


# ==================== C11 死代码与重复入口 ====================
print()
print("== C11 死代码/重复入口删除 ==")

check('C11-2 ShippingExporter 无 export_to_pdf',
      not hasattr(ShippingExporter, 'export_to_pdf'))
check('C11-2 ShippingExporter 无 export_with_grouping',
      not hasattr(ShippingExporter, 'export_with_grouping'))
check('C11-2 ShippingExporter 保留 export_to_excel/export_to_csv',
      hasattr(ShippingExporter, 'export_to_excel')
      and hasattr(ShippingExporter, 'export_to_csv'))
check('C11-3 TreeBuilder 无 load_from_file',
      not hasattr(TreeBuilder, 'load_from_file'))
check('C11-3 TreeBuilder 保留 load_config/save_config',
      hasattr(TreeBuilder, 'load_config')
      and hasattr(TreeBuilder, 'save_config'))
check('C11-4 ProgressMixin 无 import_config',
      not hasattr(ProgressMixin, 'import_config'))
check('C11-4 MainWindow 无 import_config 悬空入口',
      not hasattr(MainWindow, 'import_config'))
check('C11-4 MainWindow 保留 load_config/save_config',
      hasattr(MainWindow, 'load_config')
      and hasattr(MainWindow, 'save_config'))

root_dir = Path(__file__).resolve().parent.parent
dead_names = ('export_with_grouping', 'export_to_pdf',
              'load_from_file', 'import_config')
prod_files = list((root_dir / 'core').rglob('*.py'))
prod_files += list((root_dir / 'ui').rglob('*.py'))
prod_files += [root_dir / 'main.py', root_dir / 'pre_commit_verify.py']
hits = []
for path in prod_files:
    text = path.read_text(encoding='utf-8', errors='replace')
    for name in dead_names:
        if name in text:
            hits.append(f'{path.relative_to(root_dir)}:{name}')
check('C11-1 生产代码无死代码符号', hits == [], f"{hits}")

c_class_text = (root_dir / 'tests' / 'test_v27_c_class_fixes.py').read_text(
    encoding='utf-8')
check('C11-1 C3-5 死代码用例已删除',
      'load_from_file' not in c_class_text)


# ==================== C11 项目编号单一实现 ====================
print()
print("== C11 项目编号提取单一实现 ==")

parser_id = BOMParser()
id_cases = [
    ('LS123_bom.xlsx', 'LS123'),
    ('ls123_bom.xlsx', 'LS123'),
    ('AB123_bom.xlsx', 'AB123'),
]
for filename, expected in id_cases:
    helper_value = helpers.get_project_id_from_filename(filename)
    parser_value = parser_id._extract_project_id(filename)
    check(f'C11-5 项目编号一致 {filename}',
          helper_value == expected and parser_value == expected,
          f"helper={helper_value!r}, parser={parser_value!r}")

for filename in ('bom.xlsx', '', '123.xlsx'):
    helper_value = helpers.get_project_id_from_filename(filename)
    parser_value = parser_id._extract_project_id(filename)
    check(f'C11-5 无编号默认值 {filename!r}',
          helper_value is None and parser_value == 'UNKNOWN',
          f"helper={helper_value!r}, parser={parser_value!r}")

with tempfile.TemporaryDirectory() as tmp:
    bom_id_path = Path(tmp) / 'LS123_bom.csv'
    pd.DataFrame([
        {'层号': 0, '子物料号': 'R', '父物料号': '', '名称': '根',
         '数量': 1, '子物料净重': 1},
    ]).to_csv(bom_id_path, index=False, encoding='utf-8-sig')
    df_parse = BOMParser().parse(str(bom_id_path))
    check('C11-5 parse 路径使用同一项目编号',
          df_parse['项目编号'].iloc[0] == 'LS123',
          repr(df_parse['项目编号'].iloc[0]))


# ==================== C11 实体配置缓存 mtime 与双源 ====================
print()
print("== C11 实体缓存 mtime 失效与双源优先级 ==")


def reset_entity_cache():
    EntityConfigManager._cached_entity_map = None
    EntityConfigManager._cached_entity_map_mtime_ns = None


with tempfile.TemporaryDirectory() as tmp:
    tmp_dir = Path(tmp)
    cfg_dir = tmp_dir / 'config'
    cfg_dir.mkdir(parents=True)
    entity_path = cfg_dir / 'entity_definition.json'
    preset_path = cfg_dir / 'shipping_presets.json'
    entity_path.write_text(
        json.dumps([['01', '定义甲', '']], ensure_ascii=False),
        encoding='utf-8')

    orig_writable = helpers.get_writable_app_dir
    helpers.get_writable_app_dir = lambda: tmp_dir
    reset_entity_cache()
    try:
        check('C11-6 首次读取缓存值',
              EntityConfigManager.get_static_entity_map().get('01') == '定义甲')

        # 外部修改 + 强制 mtime 前进，避免文件系统粒度导致偶发漏检
        entity_path.write_text(
            json.dumps([['01', '定义乙', '']], ensure_ascii=False),
            encoding='utf-8')
        future_ns = time.time_ns() + 10 ** 10
        os.utime(entity_path, ns=(future_ns, future_ns))
        check('C11-6 外部修改后运行期生效',
              EntityConfigManager.get_static_entity_map().get('01') == '定义乙',
              f"{EntityConfigManager.get_static_entity_map().get('01')!r}")
        check('C11-6 显示名同步变化',
              EntityConfigManager.get_entity_display_name('01') == '01-定义乙',
              repr(EntityConfigManager.get_entity_display_name('01')))

        mgr = EntityConfigManager()
        check('C11-7 save_definitions 成功',
              mgr.save_definitions([('01', '保存丙', '')]) is True,
              repr(mgr.last_error))

        # 缓存命中：若发生重载，打桩的 load_definitions 会抛错
        orig_load = EntityConfigManager.load_definitions

        def _load_should_not_run(self):
            raise RuntimeError('缓存未命中，load_definitions 被调用')

        EntityConfigManager.load_definitions = _load_should_not_run
        try:
            cached = EntityConfigManager.get_static_entity_map()
            check('C11-7 保存后再次读取命中缓存',
                  cached.get('01') == '保存丙',
                  f"{cached.get('01')!r}")
        finally:
            EntityConfigManager.load_definitions = orig_load

        # 双源优先级：定义文件优先，预设不参与运行期
        preset_path.write_text(json.dumps({
            'presets': {
                'P': {'description': '测试', 'entities': {'01': '预设名'}}
            },
            'current_preset': 'P',
        }, ensure_ascii=False), encoding='utf-8')
        entity_path.write_text(
            json.dumps([['01', '定义名', '']], ensure_ascii=False),
            encoding='utf-8')
        os.utime(entity_path, ns=(future_ns + 10 ** 9, future_ns + 10 ** 9))
        check('C11-8 运行期以 entity_definition.json 为准',
              EntityConfigManager.get_static_entity_map().get('01') == '定义名',
              f"{EntityConfigManager.get_static_entity_map().get('01')!r}")
        check('C11-8 get_entity_map 同样读取定义文件',
              EntityConfigManager().get_entity_map().get('01') == '01-定义名',
              repr(EntityConfigManager().get_entity_map().get('01')))
        preset_saved = json.loads(preset_path.read_text(encoding='utf-8'))
        check('C11-8 预设文件内容未被改写',
              preset_saved['presets']['P']['entities']['01'] == '预设名',
              f"{preset_saved}")
    finally:
        helpers.get_writable_app_dir = orig_writable
        reset_entity_cache()


# ==================== C9 显示形态规范化 ====================
print()
print("== C9 显示形态规范化（附带小修）==")

errors, _ = validate_config_values(
    '否', False, '01-机头', 'B-打捆', '',
    allowed_entities={'01'})
check('C9 显示形态 01-机头/B-打捆 通过校验', errors == [], f"{errors}")

errors, _ = validate_config_values(
    '否', False, '98-捆装发运类', 'B-打捆', '',
    allowed_entities={'98'})
check('C9 显示形态 98-捆装发运类 通过校验', errors == [], f"{errors}")

errors, _ = validate_config_values(
    '否', False, 'ZZ-未定义', 'B-打捆', '',
    allowed_entities={'01'})
check('C9 未定义主体仍被拦截',
      any('未在发运主体定义中' in e for e in errors), f"{errors}")

node_display = BOMNode(
    material_id='C', parent_id='R', level=1, quantity=1,
    expand_status='否', shipping_entity='01-机头', shipping_method='B-打捆')
dlg_display = ConfigDialog(node_display)
check('C9 ConfigDialog 选中规范化代码',
      dlg_display.combo_entity.currentData() == '01'
      and dlg_display.combo_method.currentData() == 'B',
      f"{dlg_display.combo_entity.currentData()!r}/"
      f"{dlg_display.combo_method.currentData()!r}")
dialog_log.clear()
dlg_display.accept()
check('C9 ConfigDialog 写入纯代码',
      node_display.shipping_entity == '01'
      and node_display.shipping_method == 'B',
      f"{node_display.shipping_entity!r}/{node_display.shipping_method!r}")
check('C9 ConfigDialog 无校验告警',
      not any(t == 'warning' for t, _, _ in dialog_log), f"{dialog_log}")

# 粘贴格式：校验通过并写入纯代码
w_paste, root_paste, leaf_paste = make_simple_window()
# P2-12：初始值与粘贴目标不同，禁用规范化导致粘贴中止时断言必然失败
alt_entity = next(
    (c for c in sorted(EntityConfigManager().get_entity_map()) if c != '01'),
    '01')
leaf_paste.shipping_entity = alt_entity
leaf_paste.shipping_method = 'C'
paste_item = find_item_by_uid(w_paste, leaf_paste.uid)
paste_item.setCheckState(0, Qt.Checked)
w_paste._clipboard_config = {
    'expand_status': '否',
    'shipping_entity': '01-机头',
    'shipping_method': 'b-打捆',
    'remark': '显示形态',
}
dialog_log.clear()
w_paste._paste_format_to_checked()
check('C9 粘贴写入规范化主体',
      leaf_paste.shipping_entity == '01', repr(leaf_paste.shipping_entity))
check('C9 粘贴写入规范化方式',
      leaf_paste.shipping_method == 'B', repr(leaf_paste.shipping_method))
check('C9 粘贴保留备注', leaf_paste.remark == '显示形态',
      repr(leaf_paste.remark))

# A3：导入 98 不自动补 B（显示形态兼容不影响导入链路）
with tempfile.TemporaryDirectory() as tmp:
    a3_path = Path(tmp) / 'bom_98.csv'
    pd.DataFrame([
        {'层号': 0, '子物料号': 'R', '父物料号': '', '名称': '根',
         '数量': 1, '子物料净重': 1, '发运主体': '', '发运方式': ''},
        {'层号': 1, '子物料号': 'C', '父物料号': 'R', '名称': '子',
         '数量': 2, '子物料净重': 1, '发运主体': '98', '发运方式': ''},
    ]).to_csv(a3_path, index=False, encoding='utf-8-sig')
    w_a3 = MainWindow()
    dialog_log.clear()
    w_a3._do_import_bom(str(a3_path))
    node_a3 = [n for n in w_a3.tree_builder.all_nodes
               if n.material_id == 'C'][0]
    check('C9 A3 导入保留主体 98', node_a3.shipping_entity == '98',
          repr(node_a3.shipping_entity))
    check('C9 A3 导入仍不自动补 98→B', node_a3.shipping_method == '',
          repr(node_a3.shipping_method))

# 批量设置：方式留空 = 不修改
w_batch = MainWindow()
b_root = make_node('ROOT', 0, '是')
b1 = make_node('A1', 1, '否', b_root, method='A')
b2 = make_node('A2', 1, '否', b_root, method='A')
mount(w_batch, b_root, [b_root, b1, b2])
find_item_by_uid(w_batch, b1.uid).setCheckState(0, Qt.Checked)
find_item_by_uid(w_batch, b2.uid).setCheckState(0, Qt.Checked)
real_exec = QDialog.exec_


def _fake_batch_exec(dlg):
    """主体选 01，方式与展开留空"""
    for combo in dlg.findChildren(QComboBox):
        items = [combo.itemText(i) for i in range(combo.count())]
        if 'A-散装' in items:
            combo.setCurrentText('')
        elif any(text.startswith('01-') for text in items):
            combo.setCurrentText(next(
                text for text in items if text.startswith('01-')))
        else:
            combo.setCurrentText('')
    return QDialog.Accepted


dialog_log.clear()
QDialog.exec_ = _fake_batch_exec
try:
    w_batch.batch_config()
finally:
    QDialog.exec_ = real_exec
check('C9 批量方式留空不修改原方式',
      b1.shipping_method == 'A' and b2.shipping_method == 'A',
      f"{b1.shipping_method!r}/{b2.shipping_method!r}")
check('C9 批量主体正常写入',
      b1.shipping_entity == '01' and b2.shipping_entity == '01',
      f"{b1.shipping_entity!r}/{b2.shipping_entity!r}")


# ==================== 汇总 ====================
print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(1 if failed else 0)
