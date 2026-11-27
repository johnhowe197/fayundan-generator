# -*- coding: utf-8 -*-
"""
v2.7 第二批 B3/B4/B5 缺陷修复测试

覆盖 _workspace/01_architect_plan.md 第 6.1/6.2 节用例：
- B3-1：分组顺序 01→98→90-97→99→00→未知；组内 B→A→C→D；
        有备注在前；同条件按物料号
- B3-2：预览与导出行顺序一致
- B4-1：calculator 输出 + 预览 + CSV/Excel 数据行序号连续、
        标题行序号为空、三处一致
- B5-1：CSV 与 Excel 数据体均为 10 列 + 分组标题行，
        行数/顺序/序号一致

用法（无显示环境）：
    QT_QPA_PLATFORM=offscreen python -X utf8 tests/test_v27_sort_export_fixes.py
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


# ============ Qt 环境 ============
from PyQt5.QtWidgets import QApplication

app = QApplication.instance() or QApplication(sys.argv)

import pandas as pd

from core.shipping_sort import (
    EXPORT_COLUMNS, PREVIEW_COLUMNS, GROUP_TITLE_MATERIAL,
    normalize_entity_code, normalize_method_code, sort_shipping_frame,
    build_grouped_frame)
from core.calculator import ShippingCalculator
from core.entity_config import EntityConfigManager
from core.exporter import ShippingExporter
from models.bom_node import BOMNode
from ui.main_window import MainWindow


class _FakeBuilder:
    """只提供 calculator 需要的两个接口"""

    def __init__(self, units):
        self._units = units
        self.all_nodes = units

    def get_all_shipping_units(self):
        return self._units


def make_unit(mid, entity, method, remark='', qty=1, weight=1):
    """构造指定发运配置的发运单元（模拟 aggregate 前的节点）"""
    node = BOMNode(
        material_id=mid,
        parent_id='',
        name=mid,
        level=1,
        expand_status='否',
        shipping_entity=entity,
        shipping_method=method,
        remark=remark,
        quantity=1,
        weight=weight,
    )
    node.final_quantity = qty
    node.total_weight = qty * weight
    return node


# ==================== 规范化函数 ====================
print()
print("== B3 实体/方式代码规范化 ==")
check("normalize_entity_code('01-机头')=='01'",
      normalize_entity_code('01-机头') == '01')
check("normalize_entity_code('97.0')=='97'",
      normalize_entity_code('97.0') == '97')
check("normalize_entity_code('1.0')=='01'",
      normalize_entity_code('1.0') == '01')
check("normalize_entity_code(1)=='01'",
      normalize_entity_code(1) == '01')
check("normalize_entity_code(None)==''",
      normalize_entity_code(None) == '')
check("normalize_entity_code(nan)==''",
      normalize_entity_code(float('nan')) == '')
check("normalize_method_code('B-打捆')=='B'",
      normalize_method_code('B-打捆') == 'B')
check("normalize_method_code(' a ')=='A'",
      normalize_method_code(' a ') == 'A')
check("normalize_method_code('X')=='X'",
      normalize_method_code('X') == 'X')
check("normalize_method_code(None)==''",
      normalize_method_code(None) == '')


# ==================== B3-1 排序规则 ====================
print()
print("== B3-1 分组顺序 / 组内顺序 / 备注 / 物料号 ==")

raw = pd.DataFrame([
    {'物料号': 'B2', '发运主体': '01-机头', '发运方式': 'B', '备注': ''},
    {'物料号': 'A1', '发运主体': '01-机头', '发运方式': 'A', '备注': ''},
    {'物料号': 'B1', '发运主体': '01-机头', '发运方式': 'B', '备注': '备注'},
    {'物料号': 'X1', '发运主体': '99-整合装箱类', '发运方式': 'C', '备注': ''},
    {'物料号': 'N1', '发运主体': '98-捆装发运类', '发运方式': 'B', '备注': ''},
    {'物料号': 'S1', '发运主体': '97.0', '发运方式': 'A', '备注': ''},
])
sorted_df = sort_shipping_frame(raw)
check('B3-1 分组 01→98→90-97→99，组内 B(备注优先)→B→A，同条件按物料号',
      list(sorted_df['物料号']) == ['B1', 'B2', 'A1', 'N1', 'S1', 'X1'],
      f"{list(sorted_df['物料号'])}")
check('B3-1 稳定排序后索引重置',
      list(sorted_df.index) == list(range(len(sorted_df))))

# 通过 calculator 覆盖 00 与未知实体
units = [
    make_unit('M01', '01', 'A'),
    make_unit('M02', '01', 'B'),
    make_unit('M03', '01', 'B', remark='优先'),
    make_unit('M00', '01', 'A'),
    make_unit('M04', '98', 'B'),
    make_unit('M05', '90', 'C'),
    make_unit('M06', '97', 'A'),
    make_unit('M07', '99', 'C'),
    make_unit('M08', '00', 'D'),
    make_unit('M09', 'ZZ', 'A'),
]
calc = ShippingCalculator(_FakeBuilder(units))
order = calc.generate_shipping_order()
expected_materials = ['M03', 'M02', 'M00', 'M01',
                      'M04', 'M05', 'M06', 'M07', 'M08', 'M09']
check('B3-1 calculator 分组/组内/备注/物料号顺序',
      list(order['物料号']) == expected_materials,
      f"{list(order['物料号'])}")
expected_entities = [
    EntityConfigManager.get_entity_display_name(code)
    for code in ('01', '98', '90', '97', '99', '00', 'ZZ')
]
check('B3-1 发运主体为显示名',
      list(order['发运主体'].unique()) == expected_entities,
      f"{list(order['发运主体'].unique())}")


# ==================== B4-1 序号唯一来源 ====================
print()
print("== B4-1 calculator 序号连续 ==")
calc_seqs = [int(v) for v in order['序号']]
check('B4-1 calculator 数据序号 1..N 连续',
      calc_seqs == list(range(1, len(order) + 1)), f"{calc_seqs}")


# ==================== build_grouped_frame 帧结构 ====================
print()
print("== B4/B5 分组帧：标题行序号为空、列数正确、幂等 ==")
frame10 = build_grouped_frame(order, include_entity=False)
frame11 = build_grouped_frame(order, include_entity=True)
check('B5-1 导出帧 10 列', list(frame10.columns) == EXPORT_COLUMNS,
      f"{list(frame10.columns)}")
check('B5-1 预览帧 11 列', list(frame11.columns) == PREVIEW_COLUMNS,
      f"{list(frame11.columns)}")
title10 = frame10[frame10['物料号'] == GROUP_TITLE_MATERIAL]
check('B4-1 导出帧标题行数=7（不含未知实体合并）', len(title10) == 7,
      f"{len(title10)}")
check('B4-1 导出帧标题行序号为空',
      all(v == '' for v in title10['序号']),
      f"{list(title10['序号'])}")
check('B4-1 导出帧数据行序号与 calculator 一致',
      [int(v) for v in frame10[frame10['物料号'] != GROUP_TITLE_MATERIAL]['序号']]
      == calc_seqs)
check('B4-1 导出帧标题行发运类型为空',
      all(v == '' for v in title10['发运类型']),
      f"{list(title10['发运类型'])}")
idempotent = build_grouped_frame(frame10, include_entity=False)
check('分组帧幂等：二次构建不重复标题行',
      len(idempotent) == len(frame10)
      and list(idempotent.columns) == EXPORT_COLUMNS,
      f"{len(idempotent)} vs {len(frame10)}")


# ==================== B5-1 CSV 与 Excel 同构 ====================
print()
print("== B5-1 CSV/Excel 10 列 + 标题行、行序与序号 ==")
with tempfile.TemporaryDirectory() as tmp:
    csv_path = Path(tmp) / 'out.csv'
    xlsx_path = Path(tmp) / 'out.xlsx'
    total_weight = float(order['总重(kg)'].sum())
    ShippingExporter().export_to_csv(order, str(csv_path))
    ShippingExporter().export_to_excel(
        order, str(xlsx_path), total_weight=total_weight)

    csv_df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    check('B5-1 CSV 数据体 10 列', list(csv_df.columns) == EXPORT_COLUMNS,
          f"{list(csv_df.columns)}")
    csv_titles = csv_df[csv_df['物料号'] == GROUP_TITLE_MATERIAL]
    csv_data = csv_df[csv_df['物料号'] != GROUP_TITLE_MATERIAL]
    check('B5-1 CSV 有 7 个分组标题行', len(csv_titles) == 7,
          f"{len(csv_titles)}")
    check('B3-2 CSV 行顺序与 calculator 一致',
          list(csv_data['物料号']) == expected_materials,
          f"{list(csv_data['物料号'])}")
    check('B4-1 CSV 标题行序号为空',
          all(v == '' for v in csv_titles['序号']),
          f"{list(csv_titles['序号'])}")
    check('B4-1 CSV 数据行序号 1..N 连续',
          [int(v) for v in csv_data['序号']] == calc_seqs,
          f"{list(csv_data['序号'])}")
    check('B5-1 CSV 标题行显示名正确',
          list(csv_titles['图号']) == expected_entities,
          f"{list(csv_titles['图号'])}")

    import openpyxl
    ws = openpyxl.load_workbook(xlsx_path)['发运单']
    check('B5-1 Excel 数据体 10 列', ws.max_column == 10,
          f"max_column={ws.max_column}")
    body = [[ws.cell(r, c).value for c in range(1, 11)]
            for r in range(6, ws.max_row + 1)]
    xlsx_titles = [row for row in body if row[1] == GROUP_TITLE_MATERIAL]
    xlsx_data = [row for row in body if row[1] != GROUP_TITLE_MATERIAL]
    check('B5-1 Excel 与 CSV 总行数一致', len(body) == len(csv_df),
          f"{len(body)} vs {len(csv_df)}")
    check('B5-1 Excel 与 CSV 数据行数一致',
          len(xlsx_data) == len(csv_data),
          f"{len(xlsx_data)} vs {len(csv_data)}")
    check('B3-2 Excel 行顺序与 CSV 一致',
          [row[1] for row in xlsx_data] == list(csv_data['物料号']),
          f"{[row[1] for row in xlsx_data]}")
    check('B4-1 Excel 标题行序号为空',
          all(row[0] in (None, '') for row in xlsx_titles),
          f"{[row[0] for row in xlsx_titles]}")
    check('B4-1 Excel 数据行序号 1..N 连续',
          [int(row[0]) for row in xlsx_data] == calc_seqs,
          f"{[row[0] for row in xlsx_data]}")
    check('B4-1 三处序号一致（calculator/CSV/Excel）',
          calc_seqs == [int(v) for v in csv_data['序号']]
          == [int(row[0]) for row in xlsx_data])


# ==================== B3-2/B4-1 预览 ====================
print()
print("== B3-2/B4-1 预览与导出同源 ==")
w = MainWindow()
w.current_shipping_order = order
w.refresh_table()
check('预览表格仍为 11 列', w.table_widget.columnCount() == 11,
      f"{w.table_widget.columnCount()}")

preview_materials = []
preview_seqs = []
preview_title_seqs = []
for r in range(w.table_widget.rowCount()):
    material_item = w.table_widget.item(r, 1)
    material = material_item.text() if material_item else ''
    seq_item = w.table_widget.item(r, 0)
    seq_text = seq_item.text() if seq_item else ''
    if material == GROUP_TITLE_MATERIAL:
        preview_title_seqs.append(seq_text)
    else:
        preview_materials.append(material)
        preview_seqs.append(int(seq_text))

check('B3-2 预览行顺序与 CSV 导出一致',
      preview_materials == list(csv_data['物料号']),
      f"{preview_materials}")
check('B4-1 预览数据行序号 1..N 连续',
      preview_seqs == calc_seqs, f"{preview_seqs}")
check('B4-1 预览标题行序号为空',
      all(v == '' for v in preview_title_seqs), f"{preview_title_seqs}")
check('B4-1 预览标题行数与导出一致',
      len(preview_title_seqs) == len(csv_titles),
      f"{len(preview_title_seqs)} vs {len(csv_titles)}")
check('B4-1 三处序号一致（calculator/预览/导出）',
      calc_seqs == preview_seqs
      == [int(v) for v in csv_data['序号']])
check('预览统计条数不含标题行',
      w.lbl_stats.text() == f"共 {len(csv_data)} 条记录",
      w.lbl_stats.text())


print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(1 if failed else 0)
