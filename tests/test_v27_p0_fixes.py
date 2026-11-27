# -*- coding: utf-8 -*-
"""
v2.7 第一批 P0 缺陷修复测试

覆盖 _workspace/01_architect_plan.md 第 6.1/6.2 节 A1/A2/A3/A4 用例：
- A1：Decimal ROUND_HALF_UP 取整、rounding_report、总重口径不变
- A2：建树入口重置派生状态、无根数据明确报错、多根取第一个
- A3：解析保留备注/发运主体/发运方式/扩展列，建树映射配置列
- A4：UI 安全格式化数量，空数量导入不崩溃、计算时中文 fail-loud

用法（无显示环境）：
    QT_QPA_PLATFORM=offscreen python -X utf8 tests/test_v27_p0_fixes.py
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import sys
import tempfile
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
from PyQt5.QtWidgets import QApplication, QMessageBox
from PyQt5.QtCore import Qt

app = QApplication.instance() or QApplication(sys.argv)

dialog_log = []
file_behavior = {'open': ('', '')}


def _fake_information(parent, title, text, *args, **kwargs):
    dialog_log.append(('information', title, text))
    return QMessageBox.Ok


def _fake_warning(parent, title, text, *args, **kwargs):
    dialog_log.append(('warning', title, text))
    return QMessageBox.Ok


def _fake_question(parent, title, text, *args, **kwargs):
    dialog_log.append(('question', title, text))
    return QMessageBox.Yes


def _fake_critical(parent, title, text, *args, **kwargs):
    dialog_log.append(('critical', title, text))
    return QMessageBox.Ok


QMessageBox.information = _fake_information
QMessageBox.warning = _fake_warning
QMessageBox.question = _fake_question
QMessageBox.critical = _fake_critical
from PyQt5.QtWidgets import QFileDialog

QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: file_behavior['open'])

import pandas as pd

from core.bom_parser import BOMParser
from core.tree_builder import TreeBuilder
from core.calculator import ShippingCalculator, _round_half_up_int
from models.bom_node import BOMNode
from utils.helpers import format_quantity
from ui.main_window import MainWindow


def find_item(w, uid):
    """按节点 uid 查找树控件项（含隐藏项）"""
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


def make_units(items):
    """构造带指定最终数量的发运单元（items: [(material_id, qty, weight), ...]）"""
    units = []
    for mid, qty, weight in items:
        node = BOMNode(
            material_id=mid,
            parent_id='',
            name=mid,
            level=1,
            expand_status='否',
            shipping_entity='01',
            shipping_method='A',
            quantity=1,
            weight=weight,
        )
        # 直接覆盖计算结果，模拟 aggregate 前的值
        node.final_quantity = qty
        node.total_weight = qty * weight
        units.append(node)
    return units


class _FakeBuilder:
    """只提供 calculator 需要的两个接口"""

    def __init__(self, units):
        self._units = units
        self.all_nodes = units

    def get_all_shipping_units(self):
        return self._units


# ==================== A1 Decimal ROUND_HALF_UP ====================
print()
print("== A1 四舍五入取整与取整报告 ==")

check('_round_half_up_int(0.5)==1', _round_half_up_int(0.5) == 1)
check('_round_half_up_int(2.5)==3', _round_half_up_int(2.5) == 3)
check('_round_half_up_int(3.5)==4', _round_half_up_int(3.5) == 4)
check('_round_half_up_int(1.4)==1', _round_half_up_int(1.4) == 1)

# 6.2 额外验证负数/极大数（Decimal 可处理）
check('_round_half_up_int(-2.5)==-3', _round_half_up_int(-2.5) == -3)
check('_round_half_up_int 极大数精确',
      _round_half_up_int('1234567890123456.5') == 1234567890123457)

try:
    _round_half_up_int(float('nan'))
    nan_raised = False
except ValueError as e:
    nan_raised = '非有限' in str(e)
check('非有限数量取整抛中文 ValueError', nan_raised)

# A1-1：聚合后数量 [0.5, 2.5, 3.5, 1.4]
calc = ShippingCalculator(_FakeBuilder(make_units([
    ('M1', 0.5, 1), ('M2', 2.5, 1), ('M3', 3.5, 1), ('M4', 1.4, 1),
])))
out = calc.generate_shipping_order()
qty_map = dict(zip(out['物料号'], out['数量']))
check('A1-1 取整结果 [1, 3, 4, 1]',
      [qty_map.get(m) for m in ('M1', 'M2', 'M3', 'M4')] == [1, 3, 4, 1],
      f"{qty_map}")
check('A1-1 rounding_report 记录 4 条受影响行',
      calc.rounding_report is not None
      and calc.rounding_report['affected_rows'] == 4,
      f"{calc.rounding_report}")

# A1-2：数量 0.5、净重 2 → 显示 1，总重仍 1.0（未取整口径）
calc2 = ShippingCalculator(_FakeBuilder(make_units([('M1', 0.5, 2)])))
out2 = calc2.generate_shipping_order()
check('A1-2 显示数量为 1', int(out2['数量'].iloc[0]) == 1,
      f"{out2['数量'].iloc[0]}")
check('A1-2 总重仍为 1.0（不是 2.0）',
      abs(float(out2['总重(kg)'].iloc[0]) - 1.0) < 1e-9,
      f"{out2['总重(kg)'].iloc[0]}")
check('A1-2 affected_rows > 0',
      calc2.rounding_report is not None
      and calc2.rounding_report['affected_rows'] > 0)

# 入口重置：第二次全整数计算不得残留上一次报告
calc3 = ShippingCalculator(_FakeBuilder(make_units([('M1', 0.5, 1)])))
calc3.generate_shipping_order()
check('首次小数计算有报告', calc3.rounding_report is not None)
calc3.tree_builder = _FakeBuilder(make_units([('M1', 2, 1), ('M2', 3, 1)]))
calc3.generate_shipping_order()
check('第二次全整数计算清空报告', calc3.rounding_report is None,
      f"{calc3.rounding_report}")


# ==================== A2 建树派生状态重置 ====================
print()
print("== A2 无根数据不沿用旧树 ==")

builder = TreeBuilder()
root_a = builder.build_from_dataframe(pd.DataFrame({
    '子物料号': ['RA', 'CA'],
    '父物料号': ['', 'RA'],
    '名称': ['旧根', '旧子'],
    '数量': [1, 2],
    '子物料净重': [1, 1],
    'level': [0, 1],
}))
check('前置：旧树建树成功', builder.root is not None and root_a.material_id == 'RA')

bad_df = pd.DataFrame({
    '子物料号': ['X1'],
    '父物料号': ['NOPE'],
    '名称': ['无根节点'],
    '数量': [1],
    '子物料净重': [1],
    'level': [1],
})
raised = None
try:
    builder.build_from_dataframe(bad_df)
except ValueError as e:
    raised = e
check('A2-1 无根数据抛中文 ValueError',
      raised is not None and '找不到顶级节点' in str(raised),
      repr(raised))
check('A2-1 root 被重置为 None', builder.root is None)
check('A2-1 all_nodes 不含旧树节点',
      all(n.material_id != 'RA' for n in builder.all_nodes),
      f"{[n.material_id for n in builder.all_nodes]}")
check('A2-1 get_all_shipping_units 为空', builder.get_all_shipping_units() == [])
check('A2-1 结构问题可供界面展示', len(builder.structure_issues) > 0,
      f"{builder.structure_issues}")

# A2-2：连续两次无根导入
raised2 = None
try:
    builder.build_from_dataframe(bad_df)
except ValueError as e:
    raised2 = e
check('A2-2 第二次无根导入仍抛错',
      raised2 is not None and '找不到顶级节点' in str(raised2),
      repr(raised2))
check('A2-2 第二次后 root 仍为 None', builder.root is None)
check('A2-2 第二次后不含旧节点/旧根',
      all(n.material_id not in ('RA', 'CA') for n in builder.all_nodes),
      f"{[n.material_id for n in builder.all_nodes]}")

# 6.2 额外：多根仍取第一个，且结构问题含“多个顶级节点”
builder_multi = TreeBuilder()
root_multi = builder_multi.build_from_dataframe(pd.DataFrame({
    '子物料号': ['MR1', 'MR2'],
    '父物料号': ['', ''],
    '名称': ['根1', '根2'],
    '数量': [1, 1],
    '子物料净重': [1, 1],
    'level': [0, 0],
}))
check('多根时取第一个根', root_multi is not None and root_multi.material_id == 'MR1',
      f"root={getattr(root_multi, 'material_id', None)}")
check('多根时 structure_issues 含多个顶级节点',
      any('顶级节点' in s and '仅处理第一个' in s
          for s in builder_multi.structure_issues),
      f"{builder_multi.structure_issues}")


# ==================== A3 保留配置列并映射到节点 ====================
print()
print("== A3 解析保留列 + 建树映射配置列 ==")

rows = [
    (0, 'R', '', '根', 1, 1, '', '', ''),
    (1, 'C', 'R', '子', 2, 1, '测试备注', '98', 'B'),
]
df_cfg = pd.DataFrame(
    rows,
    columns=['层号', '子物料号', '父物料号', '名称', '数量', '子物料净重',
             '备注', '发运主体', '发运方式'])
cleaned = BOMParser()._clean_data(df_cfg.copy())
check('A3-1 cleaned_data 保留备注列', '备注' in cleaned.columns)
check('A3-1 cleaned_data 保留发运主体列', '发运主体' in cleaned.columns)
check('A3-1 cleaned_data 保留发运方式列', '发运方式' in cleaned.columns)

builder_cfg = TreeBuilder()
builder_cfg.build_from_dataframe(cleaned)
node_c = [n for n in builder_cfg.all_nodes if n.material_id == 'C'][0]
check('A3-1 节点备注有值', node_c.remark == '测试备注', repr(node_c.remark))
check('A3-1 节点发运主体有值', node_c.shipping_entity == '98',
      repr(node_c.shipping_entity))
check('A3-1 节点发运方式有值', node_c.shipping_method == 'B',
      repr(node_c.shipping_method))
check('A3-1 节点成为发运单元', node_c.is_shipping_unit is True)

# A3-2：ERP 扩展列既不被删除也不报错
df_extra = pd.DataFrame(
    [(0, 'R', '', '根', 1, 1, '工序A'),
     (1, 'C', 'R', '子', 2, 1, '工序B')],
    columns=['层号', '子物料号', '父物料号', '名称', '数量', '子物料净重', '工艺路线'])
cleaned_extra = BOMParser()._clean_data(df_extra.copy())
check('A3-2 扩展列保留在 cleaned_data', '工艺路线' in cleaned_extra.columns)
check('A3-2 扩展列内容保留',
      list(cleaned_extra['工艺路线']) == ['工序A', '工序B'],
      f"{list(cleaned_extra['工艺路线'])}")
builder_extra = TreeBuilder()
builder_extra.build_from_dataframe(cleaned_extra)
check('A3-2 含扩展列仍可正常建树', builder_extra.root is not None)

# 6.2 额外：主体 '97.0'→'97'、方式 'B-打捆'→'B'
df_norm = pd.DataFrame(
    [(0, 'R', '', '根', 1, 1, '', '97.0', 'B-打捆'),
     (1, 'C', 'R', '子', 2, 1, '', '97.0', 'B-打捆')],
    columns=['层号', '子物料号', '父物料号', '名称', '数量', '子物料净重',
             '备注', '发运主体', '发运方式'])
builder_norm = TreeBuilder()
builder_norm.build_from_dataframe(BOMParser()._clean_data(df_norm.copy()))
node_norm = [n for n in builder_norm.all_nodes if n.material_id == 'C'][0]
check("主体 '97.0' 规范化为 '97'", node_norm.shipping_entity == '97',
      repr(node_norm.shipping_entity))
check("方式 'B-打捆' 规范化为 'B'", node_norm.shipping_method == 'B',
      repr(node_norm.shipping_method))


# ==================== A4 UI 安全格式化 ====================
print()
print("== A4 format_quantity 与空数量导入/计算 ==")

check("format_quantity(None)==''", format_quantity(None) == '')
check("format_quantity(nan)==''", format_quantity(float('nan')) == '')
check("format_quantity(inf)==''", format_quantity(float('inf')) == '')
check("format_quantity(3.0)=='3'", format_quantity(3.0) == '3')
check("format_quantity(3.5)=='3.5'", format_quantity(3.5) == '3.5')
check("format_quantity('abc')=='abc'", format_quantity('abc') == 'abc')

# A4-1：空数量 BOM 经真实导入路径不崩溃
with tempfile.TemporaryDirectory() as tmp:
    bom_path = Path(tmp) / 'empty_qty.csv'
    pd.DataFrame([
        {'层号': '0', '子物料号': 'R', '父物料号': '', '名称': '根',
         '数量': 1, '子物料净重': 1},
        {'层号': '1', '子物料号': 'C', '父物料号': 'R', '名称': '子',
         '数量': '', '子物料净重': 1},
    ]).to_csv(bom_path, index=False, encoding='utf-8-sig')

    w = MainWindow()
    dialog_log.clear()
    w._do_import_bom(str(bom_path))
    check('A4-1 空数量导入不弹错误',
          not any(t == 'critical' for t, _, _ in dialog_log), f"{dialog_log}")

    node_c = [n for n in w.tree_builder.all_nodes if n.material_id == 'C'][0]
    item_c = find_item(w, node_c.uid)
    check('A4-1 树数量列显示空串',
          item_c is not None and item_c.text(5) == '',
          repr(item_c.text(5) if item_c else None))
    check('A4-1 导入后标题文件已更新',
          w._current_file == str(bom_path), repr(w._current_file))
    check('A4-1 导入后标记未保存', w._dirty is True)
    check('A4-1 撤销/恢复栈为空',
          len(w._undo_stack) == 0 and len(w._redo_stack) == 0,
          f"undo={len(w._undo_stack)}, redo={len(w._redo_stack)}")

    # A4-2：空数量进入计算时中文 fail-loud，界面不崩溃
    for node in w.tree_builder.all_nodes:
        if node.material_id != 'R':
            node.expand_status = '否'
            node.shipping_entity = '01'
            node.shipping_method = 'A'

    calc_msg = ''
    try:
        ShippingCalculator(w.tree_builder).generate_shipping_order()
    except ValueError as e:
        calc_msg = str(e)
    check('A4-2 计算抛中文 ValueError 且包含空数量',
          '空数量' in calc_msg, calc_msg)

    dialog_log.clear()
    w.calculate()
    check('A4-2 UI 计算失败弹错误且不崩溃',
          any(t == 'critical' and '空数量' in txt for t, _, txt in dialog_log),
          f"{dialog_log}")
    check('A4-2 UI 计算失败后发运单为空', w.current_shipping_order is None)


print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(1 if failed else 0)
