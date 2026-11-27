# -*- coding: utf-8 -*-
"""
v2.7 第三批-2 C 类与 R 类修复测试

覆盖 _workspace/01_architect_plan.md 第三批-2 的 C1/C2/C3/C4/C5/C6/C8 + R4/R7：
- C1：聚合净重改为 总重 ÷ 取整前数量（加权平均）；0 数量/NaN 总重保留 first；
      多净重分组统计；UI 提示（静默只写状态栏）
- C2：撤销快照 root_key 以实际 root 为准，多根撤销后仍处理第一个根
- C3：CSV 编码读取统一（UTF-8-sig → GBK → GB18030），配置/实体模板/死代码复用
- C4：os.startfile 失败不误报“导出失败”
- C5：保存路径自动补全/替换后缀；进度缓存 .xls 迁移为 .xlsx
- C6：父物料号规范化 + (物料号, 层级) 索引替代全表回退；非拓扑序语义不变
- C8：节点相等性改为对象身份；批量删除按 id 集合一次重建
- R4：配置定义逐元素类型校验，损坏结构备份并回退默认值
- R7：备份失败提示“备份失败，原文件保留”，不谎报已备份

用法（无显示环境）：
    QT_QPA_PLATFORM=offscreen python -X utf8 tests/test_v27_c_class_fixes.py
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
                             QTableWidget, QTableWidgetItem)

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
import openpyxl

from core.bom_parser import BOMParser, read_csv_any_encoding
from core.calculator import ShippingCalculator
from core.entity_config import EntityConfigManager
from core.progress_config import ProgressFileManager
from core.tree_builder import TreeBuilder
from models.bom_node import BOMNode
from ui.main_window import MainWindow
from utils.helpers import ensure_suffix


# ============ 公共构造工具 ============

def make_order_window(children):
    """单根窗口：每项 children 为 dict（material_id/qty/weight/entity/method/remark）"""
    w = MainWindow()
    root = BOMNode(material_id='R', parent_id='', name='根',
                   level=0, quantity=1, expand_status='是')
    nodes = [root]
    for ch in children:
        node = BOMNode(
            material_id=ch.get('material_id', 'C'),
            parent_id='R',
            name=ch.get('name', '子'),
            level=1,
            quantity=ch.get('qty', 1),
            weight=ch.get('weight', 1),
            expand_status=ch.get('expand', '否'),
            shipping_entity=ch.get('entity', '01'),
            shipping_method=ch.get('method', 'A'),
            remark=ch.get('remark', ''),
        )
        root.add_child(node)
        nodes.append(node)
    w.tree_builder.root = root
    w.tree_builder.all_nodes = nodes
    w.refresh_tree()
    return w, root


def make_varying_weight_window():
    """两个同物料父实例，子节点同聚合键但净重不同（2 / 4）"""
    w = MainWindow()
    root = BOMNode(material_id='R', parent_id='', name='根',
                   level=0, quantity=1, expand_status='是')
    p1 = BOMNode(material_id='P', parent_id='R', name='父1',
                 level=1, quantity=1, expand_status='是')
    p2 = BOMNode(material_id='P', parent_id='R', name='父2',
                 level=1, quantity=1, expand_status='是')
    c1 = BOMNode(material_id='C', parent_id='P', name='子1',
                 level=2, quantity=1, weight=2, expand_status='否',
                 shipping_entity='01', shipping_method='A')
    c2 = BOMNode(material_id='C', parent_id='P', name='子2',
                 level=2, quantity=1, weight=4, expand_status='否',
                 shipping_entity='01', shipping_method='A')
    root.add_child(p1)
    root.add_child(p2)
    p1.add_child(c1)
    p2.add_child(c2)
    w.tree_builder.root = root
    w.tree_builder.all_nodes = [root, p1, p2, c1, c2]
    w.refresh_tree()
    return w


def agg_frame(rows):
    """构造 aggregate 直接输入：补全必需列"""
    defaults = {
        '聚合键': 'C|01|A|', '发运主体': '01', '发运方式': 'A', '备注': '',
        '数量': 1, '总重': 1, '物料号': 'C', '净重': 1,
        '图号': '', '规格': '', '名称': '子',
    }
    return pd.DataFrame([{**defaults, **r} for r in rows])


# ==================== C1 聚合加权平均净重 ====================
print()
print("== C1 聚合净重 = 总重 / 取整前数量 ==")

calc = ShippingCalculator(None)

agg = calc.aggregate(agg_frame([
    {'数量': 2, '净重': 3, '总重': 6},
]))
check('C1-1 单行净重不变', abs(agg['净重'].iloc[0] - 3) < 1e-9,
      f"{agg['净重'].iloc[0]}")
check('C1-1 单行无净重报告', calc.net_weight_report is None,
      f"{calc.net_weight_report}")

agg = calc.aggregate(agg_frame([
    {'数量': 1, '净重': 2, '总重': 2},
    {'数量': 3, '净重': 4, '总重': 12},
]))
check('C1-2 聚合数量=4', abs(agg['数量'].iloc[0] - 4) < 1e-9,
      f"{agg['数量'].iloc[0]}")
check('C1-2 总重=14（逐行求和不变）', abs(agg['总重'].iloc[0] - 14) < 1e-9,
      f"{agg['总重'].iloc[0]}")
check('C1-2 净重=总重/数量=3.5', abs(agg['净重'].iloc[0] - 3.5) < 1e-9,
      f"{agg['净重'].iloc[0]}")
check('C1-2 显示数量×净重≈总重',
      abs(agg['数量'].iloc[0] * agg['净重'].iloc[0] - agg['总重'].iloc[0]) < 1e-9)
check('C1-2 多净重分组计数=1',
      calc.net_weight_report == {'varying_weight_groups': 1},
      f"{calc.net_weight_report}")

agg = calc.aggregate(agg_frame([
    {'聚合键': 'A|01|A|', '物料号': 'A', '数量': 1, '净重': 2, '总重': 2},
    {'聚合键': 'A|01|A|', '物料号': 'A', '数量': 1, '净重': 4, '总重': 4},
    {'聚合键': 'B|01|A|', '物料号': 'B', '数量': 1, '净重': 1, '总重': 1},
    {'聚合键': 'B|01|A|', '物料号': 'B', '数量': 1, '净重': 3, '总重': 3},
    {'聚合键': 'D|01|A|', '物料号': 'D', '数量': 1, '净重': 5, '总重': 5},
]))
check('C1-3 两个多净重分组计数=2',
      calc.net_weight_report == {'varying_weight_groups': 2},
      f"{calc.net_weight_report}")
d_row = agg[agg['物料号'] == 'D'].iloc[0]
check('C1-3 单净重分组净重不变', abs(d_row['净重'] - 5) < 1e-9,
      f"{d_row['净重']}")

agg = calc.aggregate(agg_frame([
    {'数量': 0, '净重': 2, '总重': 0},
    {'数量': 0, '净重': 4, '总重': 0},
]))
check('C1-4 数量 0 不除零', abs(agg['净重'].iloc[0] - 2) < 1e-9,
      f"{agg['净重'].iloc[0]}")
check('C1-4 数量 0 保留首行净重且记录多净重',
      calc.net_weight_report == {'varying_weight_groups': 1},
      f"{calc.net_weight_report}")

agg = calc.aggregate(agg_frame([
    {'数量': 2, '净重': 5, '总重': float('nan')},
]))
check('C1-4b 总重 NaN 保留首行净重', abs(agg['净重'].iloc[0] - 5) < 1e-9,
      f"{agg['净重'].iloc[0]}")

try:
    calc.aggregate(agg_frame([{'数量': float('nan')}]))
    check('C1-5 空数量仍抛中文错误', False, '未抛出异常')
except ValueError as e:
    check('C1-5 空数量仍抛中文错误', '空数量' in str(e), str(e))

calc.aggregate(agg_frame([
    {'数量': 1, '净重': 2, '总重': 2},
    {'数量': 1, '净重': 4, '总重': 4},
]))
calc.aggregate(agg_frame([{'数量': 2, '净重': 3, '总重': 6}]))
check('C1-6 第二次单净重聚合报告被重置', calc.net_weight_report is None,
      f"{calc.net_weight_report}")


# C1-9 / C1-10 / C1-11：A1 交叉与总重口径
w_a1, _ = make_order_window([{'qty': 0.5, 'weight': 2}])
calc_a1 = ShippingCalculator(w_a1.tree_builder)
order = calc_a1.generate_shipping_order()
row = order.iloc[0]
check('C1-9 A1 取整后数量=1', int(row['数量']) == 1, f"{row['数量']}")
check('C1-9 净重按取整前数量=2', abs(row['净重'] - 2) < 1e-9, f"{row['净重']}")
check('C1-9 总重仍为未取整用量=1', abs(row['总重(kg)'] - 1) < 1e-9,
      f"{row['总重(kg)']}")
check('C1-9 A1 取整报告仍存在',
      calc_a1.rounding_report is not None,
      f"{calc_a1.rounding_report}")

w_a1_10, _ = make_order_window([
    {'qty': 0.5, 'weight': 2},
    {'qty': 1.0, 'weight': 4},
])
calc_a1_10 = ShippingCalculator(w_a1_10.tree_builder)
order = calc_a1_10.generate_shipping_order()
row = order.iloc[0]
check('C1-10 聚合取整后数量=2', int(row['数量']) == 2, f"{row['数量']}")
check('C1-10 净重=5/1.5=3.3333', abs(row['净重'] - 3.3333) < 1e-4,
      f"{row['净重']}")
check('C1-10 总重=5（未取整口径）', abs(row['总重(kg)'] - 5) < 1e-9,
      f"{row['总重(kg)']}")
check('C1-10 显示数量×净重≠总重（已锁定的取整口径）',
      abs(2 * 3.3333 - 5) > 1e-4)

check('C1-11 总重等于 Σ 节点 total_weight',
      abs(sum(n.total_weight for n in w_a1_10.tree_builder.all_nodes
              if n.is_shipping_unit) - 5) < 1e-9)


# C1-7 / C1-8：UI 提示（非静默弹窗、静默只写状态栏）
w_ui = make_varying_weight_window()
dialog_log.clear()
ret = w_ui.calculate()
check('C1-7 非静默计算成功', ret is True, repr(ret))
check('C1-7 状态栏含净重提示',
      '净重' in w_ui.statusBar().currentMessage(),
      repr(w_ui.statusBar().currentMessage()))
check('C1-7 成功弹窗含净重分组数',
      any(t == 'information' and '净重' in txt and '1 个聚合分组' in txt
          for t, _, txt in dialog_log),
      f"{dialog_log}")

dialog_log.clear()
ret_silent = w_ui.calculate(silent=True)
check('C1-8 静默计算成功', ret_silent is True, repr(ret_silent))
check('C1-8 静默计算不弹计算完成窗',
      not any(t == 'information' and '计算完成' in txt
              for t, _, txt in dialog_log),
      f"{dialog_log}")
check('C1-8 静默计算仍写状态栏净重提示',
      '净重' in w_ui.statusBar().currentMessage(),
      repr(w_ui.statusBar().currentMessage()))


# ==================== C2 撤销快照 root_key ====================
print()
print("== C2 多根撤销/恢复 root 保持第一个根 ==")


def make_multi_root_window():
    w = MainWindow()
    root1 = BOMNode(material_id='R1', parent_id='', name='根1',
                    level=0, quantity=1, expand_status='是')
    c1 = BOMNode(material_id='C1', parent_id='R1', name='子1', level=1,
                 quantity=1, expand_status='否',
                 shipping_entity='01', shipping_method='A')
    root2 = BOMNode(material_id='R2', parent_id='', name='根2',
                    level=0, quantity=1, expand_status='是')
    c2 = BOMNode(material_id='C2', parent_id='R2', name='子2', level=1,
                 quantity=1, expand_status='否',
                 shipping_entity='01', shipping_method='A')
    root1.add_child(c1)
    root2.add_child(c2)
    w.tree_builder.root = root1
    w.tree_builder.all_nodes = [root1, c1, root2, c2]
    w.refresh_tree()
    return w, root1, root2


w_c2, root1, root2 = make_multi_root_window()
snap = w_c2._save_state_snapshot()
check('C2-1 快照 root_key 为实际第一个根',
      snap['root_key'] == root1.uid and snap['root_key'] != root2.uid,
      f"{snap['root_key']} / {root1.uid} / {root2.uid}")

w_c2._save_state()
root2.shipping_entity = '98'
w_c2.undo()
check('C2-2 撤销后 root 仍为第一个根', w_c2.tree_builder.root is root1,
      f"{getattr(w_c2.tree_builder.root, 'material_id', None)}")
check('C2-2 第二个根仍在 all_nodes',
      any(n is root2 for n in w_c2.tree_builder.all_nodes))
check('C2-2 第二个根配置恢复',
      root2.shipping_entity == '', repr(root2.shipping_entity))

w_c2.redo()
check('C2-3 恢复后 root 仍为第一个根', w_c2.tree_builder.root is root1,
      f"{getattr(w_c2.tree_builder.root, 'material_id', None)}")
check('C2-3 恢复后第二个根配置为修改值',
      root2.shipping_entity == '98', repr(root2.shipping_entity))

w_c2_empty = MainWindow()
w_c2_empty.tree_builder.root = None
w_c2_empty.tree_builder.all_nodes = []
snap_empty = w_c2_empty._save_state_snapshot()
check('C2-4 空树快照 root_key 为 None', snap_empty['root_key'] is None,
      f"{snap_empty['root_key']}")
w_c2_empty._restore_state(snap_empty)
check('C2-4 空树恢复后 root 仍为 None', w_c2_empty.tree_builder.root is None)

snap_old = w_c2._save_state_snapshot()
snap_old['root_key'] = None
w_c2._restore_state(snap_old)
check('C2-5 旧快照无 root_key 时回退第一个 level=0 节点',
      w_c2.tree_builder.root is root1,
      f"{getattr(w_c2.tree_builder.root, 'material_id', None)}")

w_c2_single, root_single = make_order_window([{'qty': 1}])
snap_single = w_c2_single._save_state_snapshot()
w_c2_single._save_state()
w_c2_single.undo()
check('C2-6 单根树撤销后 root 不变',
      w_c2_single.tree_builder.root is root_single)


# ==================== C3 CSV 编码统一 ====================
print()
print("== C3 CSV 编码回退 ==")

with tempfile.TemporaryDirectory() as tmp:
    tmp_dir = Path(tmp)

    gbk_csv = tmp_dir / 'gbk.csv'
    gbk_csv.write_bytes('代码,名称,说明\n01,机头,物理分组\n'.encode('gbk'))
    df_module = read_csv_any_encoding(gbk_csv, dtype=str)
    check('C3-1 模块函数读取 GBK CSV', df_module.iloc[0]['名称'] == '机头',
          repr(df_module.iloc[0]['名称']))

    parser = BOMParser()
    df_method = parser._read_csv_any_encoding(gbk_csv, dtype=str)
    check('C3-2 BOMParser 方法委托结果一致', df_method.equals(df_module))

    # GBK 配置文件
    builder = TreeBuilder()
    builder.build_from_dataframe(pd.DataFrame({
        '子物料号': ['R', 'C'],
        '父物料号': ['', 'R'],
        '名称': ['根', '子'],
        '数量': [1, 2],
        '子物料净重': [1, 2],
        'level': [0, 1],
    }))
    node_c = [n for n in builder.all_nodes if n.material_id == 'C'][0]
    cfg = pd.DataFrame([{
        '父物料号': 'R', '物料号': 'C', '是否展开': '否',
        '发运主体': '01', '发运方式': 'A', '备注': '中文备注',
        'uid': node_c.uid,
    }])
    cfg_path = tmp_dir / 'cfg_gbk.csv'
    cfg_path.write_bytes(cfg.to_csv(index=False).encode('gbk'))
    builder.load_config(str(cfg_path))
    check('C3-3 GBK 配置不抛 UnicodeDecodeError 且配置生效',
          node_c.shipping_entity == '01'
          and node_c.shipping_method == 'A'
          and node_c.remark == '中文备注',
          f"{node_c.shipping_entity!r}/{node_c.shipping_method!r}/{node_c.remark!r}")
    check('C3-8 GBK 配置含 uid 时无多余告警',
          builder.config_load_warnings == [],
          f"{builder.config_load_warnings}")

    # GBK 实体模板导入
    tpl_gbk = tmp_dir / 'tpl_gbk.csv'
    tpl_gbk.write_bytes('代码,名称,说明\n01,机头,物理分组\n'.encode('gbk'))
    w_c3 = MainWindow()
    table = QTableWidget()
    table.setColumnCount(3)
    file_behavior['open'] = (str(tpl_gbk), '')
    dialog_log.clear()
    w_c3._import_entity_template(table)
    check('C3-4 GBK 实体模板导入行数正确', table.rowCount() == 1,
          f"{table.rowCount()}")
    check('C3-4 GBK 实体模板代码前导零保留',
          table.item(0, 0).text() == '01', repr(table.item(0, 0).text()))
    check('C3-4 GBK 实体模板中文名称正确',
          table.item(0, 1).text() == '机头', repr(table.item(0, 1).text()))

    # 死代码 load_from_file 复用共享读取
    bom_csv = tmp_dir / 'bom_gbk.csv'
    bom_csv.write_bytes(
        '层号,子物料号,父物料号,名称,数量,子物料净重\n'
        '0,R,,根,1,1\n1,C,R,子,2,2\n'.encode('gbk'))
    builder_dead = TreeBuilder()
    root_dead = builder_dead.load_from_file(str(bom_csv))
    check('C3-5 load_from_file 读取 GBK BOM 并建树',
          root_dead.material_id == 'R'
          and len(builder_dead.all_nodes) == 2,
          f"{getattr(root_dead, 'material_id', None)}/{len(builder_dead.all_nodes)}")

    # UTF-8-sig 与 UTF-8 无 BOM
    utf8_csv = tmp_dir / 'utf8.csv'
    utf8_csv.write_text('代码,名称,说明\n02,过渡槽,物理分组\n',
                        encoding='utf-8-sig')
    df_utf8 = read_csv_any_encoding(utf8_csv, dtype=str)
    check('C3-6 UTF-8-sig 读取正常', df_utf8.iloc[0]['代码'] == '02',
          repr(df_utf8.iloc[0]['代码']))
    utf8_plain = tmp_dir / 'utf8_plain.csv'
    utf8_plain.write_text('代码,名称,说明\n03,偏转槽,物理分组\n',
                          encoding='utf-8')
    df_plain = read_csv_any_encoding(utf8_plain, dtype=str)
    check('C3-6 UTF-8 无 BOM 读取正常', df_plain.iloc[0]['代码'] == '03',
          repr(df_plain.iloc[0]['代码']))

    # 三种编码均无法解码
    bad_csv = tmp_dir / 'bad.csv'
    bad_csv.write_bytes(b'\xff\xff\xff')
    try:
        read_csv_any_encoding(bad_csv)
        check('C3-7 无法识别编码时抛中文 ValueError', False, '未抛出异常')
    except ValueError as e:
        check('C3-7 无法识别编码时抛中文 ValueError',
              '无法识别CSV文件编码' in str(e) and 'bad.csv' in str(e), str(e))

    # GB18030 独有字符回退（不打印字符本身）
    gb18030_csv = tmp_dir / 'gb18030.csv'
    gb18030_csv.write_bytes('代码,名称,说明\n01,𠀀件,说明\n'.encode('gb18030'))
    df_gb18030 = read_csv_any_encoding(gb18030_csv, dtype=str)
    check('C3-9 GB18030 回退读取成功',
          df_gb18030.iloc[0]['名称'] == '𠀀件',
          f"len={len(df_gb18030.iloc[0]['名称'])}")


# ==================== C4 打开失败与导出失败分离 ====================
print()
print("== C4 os.startfile 失败不误报导出失败 ==")

with tempfile.TemporaryDirectory() as tmp:
    tmp_dir = Path(tmp)
    w_c4, _ = make_order_window([{'qty': 1}])
    target = tmp_dir / 'c4.xlsx'
    file_behavior['save'] = (str(target), 'Excel文件 (*.xlsx)')
    question_queue[:] = [QMessageBox.Yes]
    dialog_log.clear()

    import os as os_module
    orig_startfile = getattr(os_module, 'startfile', None)

    def _boom_startfile(path):
        raise OSError('无默认打开程序')

    os_module.startfile = _boom_startfile
    try:
        w_c4.export_excel()
    finally:
        if orig_startfile is not None:
            os_module.startfile = orig_startfile
        else:
            delattr(os_module, 'startfile')

    check('C4-1 文件仍成功导出', target.exists())
    check('C4-1 提示已导出但自动打开失败',
          any(t == 'warning' and '文件已导出，但自动打开失败' in txt
              for t, _, txt in dialog_log), f"{dialog_log}")
    check('C4-1 不误报导出失败',
          not any(t == 'critical' and '导出失败' in txt
                  for t, _, txt in dialog_log), f"{dialog_log}")
    check('C4-1 状态栏仍为导出成功',
          w_c4.statusBar().currentMessage().startswith('导出成功'),
          repr(w_c4.statusBar().currentMessage()))

    # 选择“否”：不调用 startfile、无 warning
    calls = []
    os_module.startfile = lambda path: calls.append(path)
    try:
        file_behavior['save'] = (str(tmp_dir / 'c4_no.xlsx'), '')
        question_queue[:] = [QMessageBox.No]
        dialog_log.clear()
        w_c4.export_excel()
    finally:
        os_module.startfile = orig_startfile
    check('C4-2 选择否不调用 startfile', calls == [], f"{calls}")
    check('C4-2 选择否无打开失败提示',
          not any(t == 'warning' for t, _, _ in dialog_log), f"{dialog_log}")

    # 写文件失败仍报“导出失败”
    from core.exporter import ShippingExporter
    orig_export = ShippingExporter.export_to_excel
    ShippingExporter.export_to_excel = lambda self, *a, **k: (_ for _ in ()).throw(
        RuntimeError('磁盘写入失败'))
    try:
        file_behavior['save'] = (str(tmp_dir / 'c4_fail.xlsx'), '')
        dialog_log.clear()
        w_c4.export_excel()
    finally:
        ShippingExporter.export_to_excel = orig_export
    check('C4-3 写文件失败仍提示导出失败',
          any(t == 'critical' and '导出失败' in txt
              for t, _, txt in dialog_log), f"{dialog_log}")
    check('C4-3 写文件失败状态栏为导出失败',
          w_c4.statusBar().currentMessage() == '导出失败',
          repr(w_c4.statusBar().currentMessage()))


# ==================== C5 保存路径后缀 ====================
print()
print("== C5 保存路径自动补全/替换后缀 ==")

check('C5-1 无后缀补 .xlsx', ensure_suffix('发运单', '.xlsx') == '发运单.xlsx',
      ensure_suffix('发运单', '.xlsx'))
check('C5-2 错误后缀替换为 .xlsx',
      ensure_suffix('发运单.csv', '.xlsx') == '发运单.xlsx',
      ensure_suffix('发运单.csv', '.xlsx'))
check('C5-3 大小写匹配保留原路径',
      ensure_suffix('发运单.XLSX', '.xlsx') == '发运单.XLSX',
      ensure_suffix('发运单.XLSX', '.xlsx'))
check('C5-4 多段后缀只替换最后一段',
      ensure_suffix('a.b.csv', '.csv') == 'a.b.csv')
check('C5-4 空路径返回空串', ensure_suffix('', '.csv') == '')
check('C5-4 无点号后缀可接受', ensure_suffix('a', 'csv') == 'a.csv',
      ensure_suffix('a', 'csv'))

with tempfile.TemporaryDirectory() as tmp:
    tmp_dir = Path(tmp)

    # Excel 导出：无后缀 → .xlsx
    w_c5, _ = make_order_window([{'qty': 1}])
    file_behavior['save'] = (str(tmp_dir / '导出无后缀'), '')
    question_queue[:] = [QMessageBox.No]
    dialog_log.clear()
    w_c5.export_excel()
    xlsx_path = tmp_dir / '导出无后缀.xlsx'
    check('C5-5 无后缀实际生成 .xlsx', xlsx_path.exists())
    check('C5-5 未生成无后缀文件', not (tmp_dir / '导出无后缀').exists())
    check('C5-5 成功提示使用最终路径',
          any(t == 'question' and '.xlsx' in txt for t, _, txt in dialog_log),
          f"{dialog_log}")
    try:
        openpyxl.load_workbook(xlsx_path)
        check('C5-5 生成的 .xlsx 可被 openpyxl 打开', True)
    except Exception as e:
        check('C5-5 生成的 .xlsx 可被 openpyxl 打开', False, str(e))

    # Excel 导出：.csv → .xlsx，不留下错误后缀文件
    file_behavior['save'] = (str(tmp_dir / '导出错后缀.csv'), '')
    question_queue[:] = [QMessageBox.No]
    w_c5.export_excel()
    check('C5-6 错误后缀替换为 .xlsx',
          (tmp_dir / '导出错后缀.xlsx').exists())
    check('C5-6 不生成 .csv 内容文件',
          not (tmp_dir / '导出错后缀.csv').exists())

    # CSV 导出：无后缀 → .csv
    file_behavior['save'] = (str(tmp_dir / 'CSV无后缀'), '')
    dialog_log.clear()
    w_c5.export_csv()
    csv_path = tmp_dir / 'CSV无后缀.csv'
    check('C5-7 CSV 无后缀实际生成 .csv', csv_path.exists())
    try:
        pd.read_csv(csv_path)
        check('C5-7 生成的 .csv 可被 pandas 读取', True)
    except Exception as e:
        check('C5-7 生成的 .csv 可被 pandas 读取', False, str(e))

    # CSV 导出：错误后缀 .xlsx → .csv
    file_behavior['save'] = (str(tmp_dir / 'CSV错后缀.xlsx'), '')
    w_c5.export_csv()
    check('C5-7 CSV 错误后缀替换为 .csv',
          (tmp_dir / 'CSV错后缀.csv').exists()
          and not (tmp_dir / 'CSV错后缀.xlsx').exists())

    # 实体模板导出的后缀规则（Q8）
    table = QTableWidget(1, 3)
    table.setItem(0, 0, QTableWidgetItem('01'))
    table.setItem(0, 1, QTableWidgetItem('机头'))
    table.setItem(0, 2, QTableWidgetItem('物理分组'))

    file_behavior['save'] = (str(tmp_dir / '模板CSV'), 'CSV文件 (*.csv)')
    w_c5._export_entity_template(table)
    tpl_csv = tmp_dir / '模板CSV.csv'
    check('C5-8 无后缀 + CSV 筛选器生成 .csv',
          tpl_csv.exists() and not (tmp_dir / '模板CSV').exists())
    tpl_csv_df = pd.read_csv(tpl_csv, dtype=str, keep_default_na=False)
    check('C5-8 .csv 内容为 CSV', tpl_csv_df.iloc[0]['代码'] == '01',
          repr(tpl_csv_df.iloc[0]['代码']))

    file_behavior['save'] = (str(tmp_dir / '模板Excel'), 'Excel文件 (*.xlsx)')
    w_c5._export_entity_template(table)
    tpl_xlsx = tmp_dir / '模板Excel.xlsx'
    check('C5-9 无后缀 + Excel 筛选器生成 .xlsx', tpl_xlsx.exists())
    try:
        openpyxl.load_workbook(tpl_xlsx)
        check('C5-9 .xlsx 可被 openpyxl 打开', True)
    except Exception as e:
        check('C5-9 .xlsx 可被 openpyxl 打开', False, str(e))

    file_behavior['save'] = (str(tmp_dir / '手输.csv'), 'Excel文件 (*.xlsx)')
    w_c5._export_entity_template(table)
    check('C5-10 手输 .csv 优先于 Excel 筛选器',
          (tmp_dir / '手输.csv').exists()
          and not (tmp_dir / '手输.xlsx').exists())

    # 进度保存：缓存 .xls 迁移为 .xlsx
    w_prog, _ = make_order_window([{'qty': 1}])
    old_path = tmp_dir / '旧进度.xls'
    w_prog._last_progress_path = str(old_path)
    dialog_log.clear()
    ok = w_prog.save_progress()
    new_path = tmp_dir / '旧进度.xlsx'
    check('C5-11 进度保存成功', ok is True, repr(ok))
    check('C5-11 缓存 .xls 迁移为 .xlsx',
          Path(w_prog._last_progress_path) == new_path,
          repr(w_prog._last_progress_path))
    check('C5-11 实际生成 .xlsx', new_path.exists())
    check('C5-11 不生成 .xls 文件', not old_path.exists())
    try:
        loaded = ProgressFileManager().load(str(new_path))
        check('C5-11 迁移后的进度文件可读回',
              len(loaded['dataframe']) == 2,
              f"{len(loaded['dataframe'])}")
    except Exception as e:
        check('C5-11 迁移后的进度文件可读回', False, str(e))

    # 进度缓存无后缀 → .xlsx
    w_prog._last_progress_path = str(tmp_dir / '无后缀进度')
    ok = w_prog.save_progress()
    check('C5-11b 无后缀进度路径补 .xlsx',
          ok is True
          and (tmp_dir / '无后缀进度.xlsx').exists()
          and not (tmp_dir / '无后缀进度').exists())


# ==================== C6 父匹配规范化与索引 ====================
print()
print("== C6 父物料号规范化 + (物料号, 层级) 索引 ==")

# C6-1：子行父号 '12345.0'，父行物料号 '12345'
df_c6_1 = pd.DataFrame({
    '子物料号': ['R', '12345', 'C'],
    '父物料号': ['', 'R', 12345.0],
    '名称': ['根', '父', '子'],
    '数量': [1, 1, 2],
    '子物料净重': [1, 1, 1],
    'level': [0, 1, 2],
}, dtype=object)
tb_c6_1 = TreeBuilder()
tb_c6_1.build_from_dataframe(df_c6_1)
c_node = [n for n in tb_c6_1.all_nodes if n.material_id == 'C'][0]
check('C6-1 数值型父号子节点正常挂载',
      c_node.parent is not None and c_node.parent.material_id == '12345',
      f"{getattr(c_node.parent, 'material_id', None)}")
check('C6-1 孤儿数为 0', tb_c6_1.orphan_nodes == [],
      f"{[n.material_id for n in tb_c6_1.orphan_nodes]}")

# C6-2：同物料两个父实例，子行父号 '12345.0' → 最近实例 P2
df_c6_2 = pd.DataFrame({
    '子物料号': ['R', '12345', 'Q', '12345', 'C'],
    '父物料号': ['', 'R', 'R', 'R', 12345.0],
    '名称': ['根', 'P1', 'Q', 'P2', '子'],
    '数量': [1, 1, 1, 1, 2],
    '子物料净重': [1, 1, 1, 1, 1],
    'level': [0, 1, 1, 1, 2],
}, dtype=object)
tb_c6_2 = TreeBuilder()
tb_c6_2.build_from_dataframe(df_c6_2)
p_instances = [n for n in tb_c6_2.all_nodes if n.material_id == '12345']
c_node_2 = [n for n in tb_c6_2.all_nodes if n.material_id == 'C'][0]
check('C6-2 同物料两个父实例均存在', len(p_instances) == 2,
      f"{len(p_instances)}")
check('C6-2 混合 .0 父号挂到最近父实例',
      c_node_2.parent is p_instances[1],
      f"{getattr(c_node_2.parent, 'name', None)}")
check('C6-2 孤儿数为 0', tb_c6_2.orphan_nodes == [],
      f"{[n.material_id for n in tb_c6_2.orphan_nodes]}")

# C6-3：拓扑序同物料多父交错，仍挂最近一次出现的父实例
df_c6_3 = pd.DataFrame({
    '子物料号': ['R', 'P', 'C', 'P', 'C'],
    '父物料号': ['', 'R', 'P', 'R', 'P'],
    '名称': ['根', '父1', '子1', '父2', '子2'],
    '数量': [1, 1, 1, 1, 1],
    '子物料净重': [1, 1, 1, 1, 1],
    'level': [0, 1, 2, 1, 2],
})
tb_c6_3 = TreeBuilder()
tb_c6_3.build_from_dataframe(df_c6_3)
p_nodes_3 = [n for n in tb_c6_3.all_nodes if n.material_id == 'P']
c_nodes_3 = [n for n in tb_c6_3.all_nodes if n.material_id == 'C']
check('C6-3 第一个子节点挂第一个父实例',
      c_nodes_3[0].parent is p_nodes_3[0])
check('C6-3 第二个子节点挂第二个父实例',
      c_nodes_3[1].parent is p_nodes_3[1])

# C6-4：多根仍取第一个，结构提示不变
df_c6_4 = pd.DataFrame({
    '子物料号': ['R1', 'R2'],
    '父物料号': ['', ''],
    '名称': ['根1', '根2'],
    '数量': [1, 1],
    '子物料净重': [1, 1],
    'level': [0, 0],
})
tb_c6_4 = TreeBuilder()
tb_c6_4.build_from_dataframe(df_c6_4)
check('C6-4 多根 root 仍为第一个',
      tb_c6_4.root is not None and tb_c6_4.root.material_id == 'R1',
      f"{getattr(tb_c6_4.root, 'material_id', None)}")
check('C6-4 结构问题含多顶级提示',
      any('顶级节点' in s for s in tb_c6_4.structure_issues),
      f"{tb_c6_4.structure_issues}")

# C6-5：循环引用检测仍有效（建树边只指向已创建节点，环用人工挂载验证）
cy_a = BOMNode(material_id='A', parent_id='B', level=1)
cy_b = BOMNode(material_id='B', parent_id='A', level=1)
cy_a.add_child(cy_b)
cy_b.add_child(cy_a)
tb_cycle = TreeBuilder()
tb_cycle.all_nodes = [cy_a, cy_b]
try:
    tb_cycle._raise_on_parent_cycles()
    check('C6-5 循环引用仍被检测', False, '未抛出异常')
except ValueError as e:
    check('C6-5 循环引用仍被检测', '循环引用' in str(e), str(e))

# C6-6：非拓扑序仍产生孤儿（A2-2 暂缓，C6 不改变行序语义）
df_c6_6 = pd.DataFrame({
    '子物料号': ['C', 'P', 'R'],
    '父物料号': ['P', 'R', ''],
    '名称': ['子', '父', '根'],
    '数量': [1, 1, 1],
    '子物料净重': [1, 1, 1],
    'level': [2, 1, 0],
})
tb_c6_6 = TreeBuilder()
tb_c6_6.build_from_dataframe(df_c6_6)
check('C6-6 非拓扑序仍产生孤儿（现状锁定）',
      len(tb_c6_6.orphan_nodes) == 2,
      f"{[n.material_id for n in tb_c6_6.orphan_nodes]}")
check('C6-6 root 仍为 R 且结构提示非空',
      tb_c6_6.root.material_id == 'R' and bool(tb_c6_6.structure_issues))

# C6-7：3000 行正常 BOM 建树结果与孤儿数
rows_large = {'子物料号': ['R'], '父物料号': [''], '名称': ['根'],
              '数量': [1], '子物料净重': [1], 'level': [0]}
for i in range(300):
    p = f'P{i}'
    rows_large['子物料号'].append(p)
    rows_large['父物料号'].append('R')
    rows_large['名称'].append(p)
    rows_large['数量'].append(1)
    rows_large['子物料净重'].append(1)
    rows_large['level'].append(1)
    for j in range(9):
        c = f'C{i}_{j}'
        rows_large['子物料号'].append(c)
        rows_large['父物料号'].append(p)
        rows_large['名称'].append(c)
        rows_large['数量'].append(1)
        rows_large['子物料净重'].append(1)
        rows_large['level'].append(2)
tb_large = TreeBuilder()
start = time.time()
tb_large.build_from_dataframe(pd.DataFrame(rows_large))
elapsed = time.time() - start
check('C6-7 3000+ 行建树节点数正确', len(tb_large.all_nodes) == 3001,
      f"{len(tb_large.all_nodes)}")
check('C6-7 3000 行建树孤儿数为 0', tb_large.orphan_nodes == [],
      f"{len(tb_large.orphan_nodes)}")
print(f"  [INFO] 3000 行建树耗时 {elapsed:.3f}s（不做硬性时间阈值）")


class _CountingDict(dict):
    """统计 items() 调用次数，用于验证父查找不再全表扫描"""

    def __init__(self):
        super().__init__()
        self.items_calls = 0

    def items(self):
        self.items_calls += 1
        return super().items()


# 非拓扑序数据会让每个子行进入旧实现的 self.nodes.items() 全表回退
rows_fallback = {'子物料号': ['R'], '父物料号': [''], '名称': ['根'],
                 '数量': [1], '子物料净重': [1], 'level': [0]}
for i in range(500):
    rows_fallback['子物料号'].append(f'X{i}')
    rows_fallback['父物料号'].append(f'P{i}')
    rows_fallback['名称'].append(f'X{i}')
    rows_fallback['数量'].append(1)
    rows_fallback['子物料净重'].append(1)
    rows_fallback['level'].append(2)

    rows_fallback['子物料号'].append(f'P{i}')
    rows_fallback['父物料号'].append('R')
    rows_fallback['名称'].append(f'P{i}')
    rows_fallback['数量'].append(1)
    rows_fallback['子物料净重'].append(1)
    rows_fallback['level'].append(1)

tb_fallback = TreeBuilder()
tb_fallback.nodes = _CountingDict()
tb_fallback.build_from_dataframe(pd.DataFrame(rows_fallback))
check('C6-7 大文件父查找不再全表扫描（items() 调用为 0）',
      tb_fallback.nodes.items_calls == 0,
      f"items() 调用 {tb_fallback.nodes.items_calls} 次")
check('C6-7 非拓扑序回退路径孤儿数符合现状',
      len(tb_fallback.orphan_nodes) == 500,
      f"{len(tb_fallback.orphan_nodes)}")


# ==================== C8 节点身份相等性与批量删除 ====================
print()
print("== C8 节点身份相等性与批量删除 ==")

a = BOMNode(material_id='C', parent_id='P', level=1, uid=900001)
b = BOMNode(material_id='C', parent_id='P', level=1, uid=900001)
check('C8-1 同字段同 uid 节点不相等', (a == b) is False)
check('C8-1 自身相等', (a == a) is True)
check('C8-1 节点可按身份哈希', isinstance(hash(a), int))

p1 = BOMNode(material_id='P1', parent_id='', level=0)
c1 = BOMNode(material_id='C1', parent_id='P1', level=1)
p1.add_child(c1)
p2 = BOMNode(material_id='P2', parent_id='', level=0)
c2 = BOMNode(material_id='C2', parent_id='P2', level=1)
p2.add_child(c2)
try:
    eq = (p1 == p2)
    check('C8-2 两棵父子树比较不触发 RecursionError',
          eq is False and isinstance(eq, bool), repr(eq))
except RecursionError:
    check('C8-2 两棵父子树比较不触发 RecursionError', False, 'RecursionError')

# C8-3：字段完全一致且 uid 相同的两兄弟，删除 a 不得误删 b
w_c8, _ = make_order_window([{'qty': 1}])
p_node = w_c8.tree_builder.root
a_node = BOMNode(material_id='S', parent_id='R', level=1,
                 name='同字段', quantity=1, uid=900002)
b_node = BOMNode(material_id='S', parent_id='R', level=1,
                 name='同字段', quantity=1, uid=900002)
a_node.parent = p_node
b_node.parent = p_node
p_node.children = [b_node, a_node]
w_c8.tree_builder.all_nodes = [p_node, b_node, a_node]
question_queue[:] = [QMessageBox.Yes]
w_c8.delete_material(a_node)
check('C8-3 按身份删除 a，不误删同字段兄弟 b',
      any(n is b_node for n in p_node.children)
      and any(n is b_node for n in w_c8.tree_builder.all_nodes)
      and all(n is not a_node for n in w_c8.tree_builder.all_nodes))

# C8-4/5：5000 节点批量删除
w_big = MainWindow()
big_root = BOMNode(material_id='ROOT', parent_id='', name='根',
                   level=0, quantity=1, expand_status='是')
big_nodes = [big_root]
for i in range(4999):
    n = BOMNode(material_id=f'M{i}', parent_id='ROOT', name=f'M{i}',
                level=1, quantity=1, expand_status='否')
    big_root.add_child(n)
    big_nodes.append(n)
w_big.tree_builder.root = big_root
w_big.tree_builder.all_nodes = big_nodes
# 仅测模型层删除，跳过 QTreeWidget 重建开销
w_big.refresh_tree = lambda *a, **k: None
w_big.update_status_bar = lambda *a, **k: None
selected = list(big_nodes[1:2501])
w_big.get_checked_nodes = lambda: selected
question_queue[:] = [QMessageBox.Yes]
start_big = time.time()
w_big.delete_checked_nodes()
elapsed_big = time.time() - start_big
remaining_ids = {id(n) for n in w_big.tree_builder.all_nodes}
check('C8-4 批量删除 5000 节点后剩余数正确',
      len(w_big.tree_builder.all_nodes) == 2500,
      f"{len(w_big.tree_builder.all_nodes)}")
check('C8-4 被勾选节点全部移除',
      all(id(n) not in remaining_ids for n in selected))
check('C8-4 未勾选节点全部保留',
      all(id(n) in remaining_ids for n in big_nodes[2501:]))
check('C8-4 父节点 children 同步过滤',
      len(big_root.children) == 2499, f"{len(big_root.children)}")
check('C8-4 root 未被误删', w_big.tree_builder.root is big_root)
print(f"  [INFO] 5000 节点批量删除耗时 {elapsed_big:.3f}s（不做硬性时间阈值）")

# C8-5：批量删除含 root
w_root_del = MainWindow()
rd_root = BOMNode(material_id='ROOT', parent_id='', name='根',
                  level=0, quantity=1, expand_status='是')
rd_child = BOMNode(material_id='C', parent_id='ROOT', name='子',
                   level=1, quantity=1, expand_status='否')
rd_root.add_child(rd_child)
w_root_del.tree_builder.root = rd_root
w_root_del.tree_builder.all_nodes = [rd_root, rd_child]
w_root_del.refresh_tree = lambda *a, **k: None
w_root_del.update_status_bar = lambda *a, **k: None
w_root_del.get_checked_nodes = lambda: [rd_root]
question_queue[:] = [QMessageBox.Yes]
w_root_del.delete_checked_nodes()
check('C8-5 批量删除含 root 后 root 清空',
      w_root_del.tree_builder.root is None)
check('C8-5 批量删除含 root 后 all_nodes 为空',
      w_root_del.tree_builder.all_nodes == [])

# C8-6：批量删除后撤销恢复（C8 × 撤销交叉）
w_root_del.undo()
check('C8-6 撤销后节点全部恢复',
      len(w_root_del.tree_builder.all_nodes) == 2,
      f"{len(w_root_del.tree_builder.all_nodes)}")
check('C8-6 撤销后 root 与父子关系恢复',
      w_root_del.tree_builder.root is not None
      and w_root_del.tree_builder.root.material_id == 'ROOT'
      and len(w_root_del.tree_builder.root.children) == 1)


# ==================== R4 配置定义逐元素校验 ====================
print()
print("== R4 配置定义逐元素校验 ==")

with tempfile.TemporaryDirectory() as tmp:
    cfg_dir = Path(tmp)
    mgr = EntityConfigManager(cfg_dir)

    bad_definitions = [
        ('code 为 list', [[], '名称', '说明']),
        ('name 为 None', [['01', None, '']]),
        ('code 为数值', [[1, 'x', '']]),
        ('desc 为 dict', [['01', {'a': 1}, '']]),
    ]
    for label, payload in bad_definitions:
        mgr._entity_file.write_text(
            json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        before = len(list(cfg_dir.glob('entity_definition.json.corrupt.*.bak')))
        try:
            defs = mgr.load_definitions()
            no_crash = True
        except Exception as e:
            defs = []
            no_crash = False
            print(f"    异常: {type(e).__name__}: {e}")
        after = len(list(cfg_dir.glob('entity_definition.json.corrupt.*.bak')))
        check(f'R4 {label} 不崩溃', no_crash)
        check(f'R4 {label} 返回默认定义',
              isinstance(defs, list)
              and ('01', '机头', '物理分组') in defs,
              f"{defs[:2]}")
        check(f'R4 {label} 记录 last_load_error', bool(mgr.last_load_error),
              repr(mgr.last_load_error))
        check(f'R4 {label} 生成备份', after == before + 1,
              f"{before} -> {after}")

    # 合法定义正常加载、不备份
    mgr._entity_file.write_text(
        json.dumps([['01', '机头', '物理分组'], ['77', '自定义', '']],
                   ensure_ascii=False), encoding='utf-8')
    before = len(list(cfg_dir.glob('entity_definition.json.corrupt.*.bak')))
    defs = mgr.load_definitions()
    after = len(list(cfg_dir.glob('entity_definition.json.corrupt.*.bak')))
    check('R4-3 合法定义逐项一致',
          defs[0] == ['01', '机头', '物理分组']
          and defs[1] == ['77', '自定义', ''],
          f"{defs[:2]}")
    check('R4-3 合法定义不记录错误', mgr.last_load_error == '',
          repr(mgr.last_load_error))
    check('R4-3 合法定义不备份', after == before, f"{before} -> {after}")


# ==================== R7 备份失败提示 ====================
print()
print("== R7 备份失败不得谎报已备份 ==")

with tempfile.TemporaryDirectory() as tmp:
    cfg_dir = Path(tmp)
    mgr = EntityConfigManager(cfg_dir)
    mgr._backup_corrupt_file = lambda path: None

    # 读取/解析失败路径
    mgr._entity_file.write_text('{invalid json', encoding='utf-8')
    mgr.load_definitions()
    check('R7-1 读取失败且备份失败提示真实',
          '备份失败，原文件保留' in mgr.last_load_error
          and '已备份' not in mgr.last_load_error,
          repr(mgr.last_load_error))
    check('R7-1 原文件仍保留', mgr._entity_file.exists())

    # 定义结构不正确路径
    mgr._entity_file.write_text(
        json.dumps([[], '名称', '说明'], ensure_ascii=False), encoding='utf-8')
    defs = mgr.load_definitions()
    check('R7-2 结构错误且备份失败提示真实',
          '备份失败，原文件保留' in mgr.last_load_error
          and '已备份' not in mgr.last_load_error,
          repr(mgr.last_load_error))
    check('R7-2 返回默认定义',
          isinstance(defs, list) and ('01', '机头', '物理分组') in defs)

    # 预设结构不正确路径
    mgr._preset_file.write_text('{"presets": []}', encoding='utf-8')
    presets = mgr.load_presets()
    check('R7-3 预设结构错误且备份失败提示真实',
          '备份失败，原文件保留' in mgr.last_load_error
          and '已备份' not in mgr.last_load_error,
          repr(mgr.last_load_error))
    check('R7-3 预设返回默认结构',
          isinstance(presets.get('presets'), dict))

with tempfile.TemporaryDirectory() as tmp:
    cfg_dir = Path(tmp)
    mgr_ok = EntityConfigManager(cfg_dir)
    mgr_ok._entity_file.write_text('{invalid json', encoding='utf-8')
    mgr_ok.load_definitions()
    backups = list(cfg_dir.glob('entity_definition.json.corrupt.*.bak'))
    check('R7-4 备份成功提示含备份文件名',
          len(backups) == 1
          and f'原文件已备份为 {backups[0].name}' in mgr_ok.last_load_error,
          repr(mgr_ok.last_load_error))
    check('R7-4 备份文件真实存在',
          len(backups) == 1 and backups[0].exists())


print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(1 if failed else 0)
