# -*- coding: utf-8 -*-
"""
v2.7 第三批-1 健壮性修复测试

覆盖 _workspace/01_architect_plan.md 中 B1/B2/B6/B7/B8 用例：
- B1：计算前按 validate_structure() 的全部 issues 确认；取消时返回 False，
      预览/Export 不继续使用旧发运单
- B2：加载进度前复用“保存/放弃/取消”确认
- B6：Excel 信息行与数据区 = + - @ 公式注入防护；CSV 前缀口径一致
- B7：配置只保存实际配置节点、uid 优先匹配、旧文件行序回退
- B8：导入/加载事务化，失败保留旧树/旧文件/旧撤销栈/旧标题/旧发运单

用法（无显示环境）：
    QT_QPA_PLATFORM=offscreen python -X utf8 tests/test_v27_robustness_fixes.py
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
from PyQt5.QtWidgets import QApplication, QMessageBox, QFileDialog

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

from core.exporter import ShippingExporter, FORMULA_PREFIXES
from core.progress_config import ProgressFileManager
from core.tree_builder import TreeBuilder
from models.bom_node import BOMNode
from ui.main_window import MainWindow


def _node(mid, level, expand, parent=None, entity='', method='',
          remark='', qty=1):
    """构造节点并通过 add_child 建立父子关系"""
    node = BOMNode(
        material_id=mid,
        parent_id=parent.material_id if parent else '',
        name=mid,
        level=level,
        expand_status=expand,
        shipping_entity=entity,
        shipping_method=method,
        remark=remark,
        quantity=qty,
    )
    if parent:
        parent.add_child(node)
    return node


def make_normal_window():
    """结构正常且可算出结果的窗口（ROOT → A → A1 / B）"""
    w = MainWindow()
    root = _node('ROOT', 0, '是', qty=1)
    a = _node('A', 1, '是', root, qty=2)
    a1 = _node('A1', 2, '否', a, entity='01', method='A', qty=3)
    b = _node('B', 1, '否', root, entity='01', method='A', qty=1)
    w.tree_builder.root = root
    w.tree_builder.all_nodes = [root, a, a1, b]
    w.refresh_tree()
    return w, {'root': root, 'a': a, 'a1': a1, 'b': b}


def save_progress_file(directory, nodes, name='progress.xlsx',
                       project_name='测试进度'):
    """把节点保存为进度文件，返回路径"""
    path = Path(directory) / name
    ProgressFileManager(Path(directory)).save(
        str(path), nodes, {'项目名称': project_name},
        hidden_checker=lambda n: False)
    return path


def write_bom(path, rows):
    """写出 ERP 风格 BOM CSV"""
    pd.DataFrame(
        rows,
        columns=['层号', '子物料号', '父物料号', '名称', '数量', '子物料净重']
    ).to_csv(path, index=False, encoding='utf-8-sig')


# ==================== B1 计算前按 issues 确认 ====================
print()
print("== B1 结构问题按 issues 确认与导出中止 ==")

# 真实异常多根：P level=-1 无父；A level=0 且父号=P。
# A 被挂载进 P 后 level 变 0，roots=[P, A]，但无孤儿。
anomaly_builder = TreeBuilder()
anomaly_builder.build_from_dataframe(pd.DataFrame({
    '子物料号': ['P', 'A'],
    '父物料号': ['', 'P'],
    '名称': ['根', '子'],
    '数量': [1, 2],
    '子物料净重': [1, 1],
    'level': [-1, 0],
}))
check('B1-1 前置：异常多根但无孤儿',
      anomaly_builder.orphan_nodes == [],
      f"{[n.material_id for n in anomaly_builder.orphan_nodes]}")
check('B1-1 前置：结构问题含多个顶级节点',
      any('顶级节点' in s for s in anomaly_builder.structure_issues),
      f"{anomaly_builder.structure_issues}")

p_node = [n for n in anomaly_builder.all_nodes if n.material_id == 'P'][0]
a_node = [n for n in anomaly_builder.all_nodes if n.material_id == 'A'][0]
p_node.expand_status = '是'
a_node.expand_status = '否'
a_node.shipping_entity = '01'
a_node.shipping_method = 'A'

w = MainWindow()
w.tree_builder = anomaly_builder
w.refresh_tree()

question_queue[:] = [QMessageBox.No]
dialog_log.clear()
ret = w.calculate()
check('B1-1 无孤儿但存在结构问题时仍弹确认',
      any(t == 'question' and title == '结构异常' for t, title, _ in dialog_log),
      f"{dialog_log}")
check('B1-1 取消时 calculate 返回 False', ret is False, repr(ret))
check('B1-1 取消时不生成发运单', w.current_shipping_order is None)
check('B1-1 取消后无计算完成提示',
      not any(t == 'information' and '计算完成' in txt
              for t, _, txt in dialog_log))

question_queue[:] = [QMessageBox.Yes]
dialog_log.clear()
ret_yes = w.calculate()
check('B1-1 确认继续时 calculate 返回 True', ret_yes is True, repr(ret_yes))
check('B1-1 确认继续后正常产出运单',
      w.current_shipping_order is not None
      and not w.current_shipping_order.empty)

# 取消时三个入口必须中止，不得使用窗口里已有的旧发运单
export_calls = []
orig_excel = ShippingExporter.export_to_excel
orig_csv = ShippingExporter.export_to_csv
ShippingExporter.export_to_excel = lambda self, *a, **k: export_calls.append('excel')
ShippingExporter.export_to_csv = lambda self, *a, **k: export_calls.append('csv')
try:
    question_queue[:] = [QMessageBox.No]
    file_behavior['save'] = ('不应写入.xlsx', '')
    w.export_excel()
    question_queue[:] = [QMessageBox.No]
    w.export_csv()
finally:
    ShippingExporter.export_to_excel = orig_excel
    ShippingExporter.export_to_csv = orig_csv
check('B1-1 取消计算后 export_excel/export_csv 不调用导出器',
      export_calls == [], f"{export_calls}")

w.preview_group.setVisible(False)
question_queue[:] = [QMessageBox.No]
dialog_log.clear()
w.show_preview()
check('B1-1 取消计算后 show_preview 不继续刷新/显示',
      w.preview_group.isHidden() is True)

w_ok, _ = make_normal_window()
dialog_log.clear()
ret_ok = w_ok.calculate()
check('B1-2 结构正常时不弹结构确认',
      not any(t == 'question' for t, _, _ in dialog_log), f"{dialog_log}")
check('B1-2 结构正常时 calculate 返回 True', ret_ok is True, repr(ret_ok))


# ==================== B2 加载进度前确认未保存 ====================
print()
print("== B2 加载进度前保存/放弃/取消确认 ==")

with tempfile.TemporaryDirectory() as tmp:
    src_w, _ = make_normal_window()
    prog_file = save_progress_file(tmp, src_w.tree_builder.all_nodes)

    # 取消：不加载，旧树/旧文件/旧 dirty 不变
    w_cancel, _ = make_normal_window()
    w_cancel._current_file = '旧BOM.xlsx'
    w_cancel._dirty = True
    tb_before = w_cancel.tree_builder
    load_calls = []
    orig_load = ProgressFileManager.load
    ProgressFileManager.load = lambda self, path: load_calls.append(path)
    try:
        question_queue[:] = [QMessageBox.Cancel]
        dialog_log.clear()
        file_behavior['open'] = (str(prog_file), '')
        w_cancel.load_progress()
    finally:
        ProgressFileManager.load = orig_load
    check('B2-1 有数据时加载进度会弹保存确认',
          any(t == 'question' and title == '确认加载'
              for t, title, _ in dialog_log), f"{dialog_log}")
    check('B2-1 选择取消后不调用进度加载', load_calls == [], f"{load_calls}")
    check('B2-1 取消后旧树不变', w_cancel.tree_builder is tb_before)
    check('B2-1 取消后旧文件不变', w_cancel._current_file == '旧BOM.xlsx')
    check('B2-1 取消后 dirty 不变', w_cancel._dirty is True)

    # 选“是”但保存失败，二次确认选“否”：不加载
    w_fail, _ = make_normal_window()
    w_fail.save_progress = lambda: False
    load_calls = []
    ProgressFileManager.load = lambda self, path: load_calls.append(path)
    try:
        question_queue[:] = [QMessageBox.Yes, QMessageBox.No]
        dialog_log.clear()
        file_behavior['open'] = (str(prog_file), '')
        w_fail.load_progress()
    finally:
        ProgressFileManager.load = orig_load
    check('B2-2 保存失败时弹出二次确认',
          any(t == 'question' and '未保存' in txt
              for t, _, txt in dialog_log), f"{dialog_log}")
    check('B2-2 二次确认选否不加载', load_calls == [], f"{load_calls}")

    # 选“是”保存失败、二次确认选“是”：继续加载
    w_go, _ = make_normal_window()
    w_go.save_progress = lambda: False
    question_queue[:] = [QMessageBox.Yes, QMessageBox.Yes]
    dialog_log.clear()
    file_behavior['open'] = (str(prog_file), '')
    w_go.load_progress()
    check('B2-3 保存失败后确认继续可加载',
          w_go._current_file == str(prog_file), repr(w_go._current_file))
    check('B2-3 加载后 dirty=False', w_go._dirty is False)

    # 直接选“否”（放弃当前进度）也继续加载
    w_discard, _ = make_normal_window()
    question_queue[:] = [QMessageBox.No]
    file_behavior['open'] = (str(prog_file), '')
    w_discard.load_progress()
    check('B2-4 直接放弃当前进度可加载',
          w_discard._current_file == str(prog_file), repr(w_discard._current_file))

    # 空窗口不弹确认（兼容既有自动重算用例）
    w_empty = MainWindow()
    dialog_log.clear()
    file_behavior['open'] = (str(prog_file), '')
    w_empty.load_progress()
    check('B2-5 空窗口加载不弹确认',
          not any(t == 'question' for t, _, _ in dialog_log), f"{dialog_log}")
    check('B2-5 空窗口加载成功',
          w_empty.tree_builder.root is not None
          and w_empty._current_file == str(prog_file))


# ==================== B6 Excel/CSV 公式注入防护 ====================
print()
print("== B6 信息行与数据区 = + - @ 注入防护 ==")

inject_df = pd.DataFrame([{
    '序号': 1, '物料号': 'M1', '图号': '=1+1', '规格': '+x',
    '名称': '-x', '数量': 1, '净重': 1, '总重(kg)': 1,
    '发运类型': 'A', '发运主体': '01-机头', '备注': '@x',
}])
info_values = {
    'C3': '=1+1',
    'E3': '+x',
    'G3': '-x',
    'C4': '@x',
    'E4': '=HYPERLINK("http://example.com")',
}

with tempfile.TemporaryDirectory() as tmp:
    xlsx = Path(tmp) / 'inject.xlsx'
    ShippingExporter().export_to_excel(
        inject_df, str(xlsx),
        project_name=info_values['C3'],
        project_drawing=info_values['E3'],
        construction_no=info_values['G3'],
        author=info_values['C4'],
        reviewer=info_values['E4'],
        total_weight=1)
    ws = openpyxl.load_workbook(xlsx)['发运单']

    for coord, expected in info_values.items():
        cell = ws[coord]
        check(f'B6-1 信息行 {coord} 保留原文', str(cell.value) == expected,
              repr(cell.value))
        check(f'B6-1 信息行 {coord} 不是公式', cell.data_type != 'f',
              f"data_type={cell.data_type}")

    data_row = None
    for r in range(6, ws.max_row + 1):
        if ws.cell(r, 2).value == 'M1':
            data_row = r
            break
    check('B6-2 能定位数据行', data_row is not None)
    if data_row is not None:
        expected_cells = {
            3: ('图号', '=1+1'),
            4: ('规格', '+x'),
            5: ('名称', '-x'),
            10: ('备注', '@x'),
        }
        for col, (label, expected) in expected_cells.items():
            cell = ws.cell(data_row, col)
            check(f'B6-2 数据区{label}保留原文', str(cell.value) == expected,
                  repr(cell.value))
            check(f'B6-2 数据区{label}不是公式', cell.data_type != 'f',
                  f"data_type={cell.data_type}")

    check('B6-3 导出帧仍为 10 列', ws.max_column == 10,
          f"max_column={ws.max_column}")
    title_row = None
    for r in range(6, ws.max_row + 1):
        if ws.cell(r, 2).value == '发运主体':
            title_row = r
            break
    check('B6-3 分组标题行仍存在', title_row is not None)
    if title_row is not None:
        check('B6-3 标题行序号为空',
              ws.cell(title_row, 1).value in (None, ''),
              repr(ws.cell(title_row, 1).value))

    csv_path = Path(tmp) / 'inject.csv'
    ShippingExporter().export_to_csv(inject_df, str(csv_path))
    csv_df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    csv_data = csv_df[csv_df['物料号'] != '发运主体'].reset_index(drop=True)
    check("B6-4 CSV 图号 '= 前缀转义",
          csv_data['图号'].iloc[0].startswith("'="), repr(csv_data['图号'].iloc[0]))
    check("B6-4 CSV 规格 '+ 前缀转义",
          csv_data['规格'].iloc[0].startswith("'+"), repr(csv_data['规格'].iloc[0]))
    check("B6-4 CSV 名称 '- 前缀转义",
          csv_data['名称'].iloc[0].startswith("'-"), repr(csv_data['名称'].iloc[0]))
    check("B6-4 CSV 备注 '@ 前缀转义",
          csv_data['备注'].iloc[0].startswith("'@"), repr(csv_data['备注'].iloc[0]))
    check('B6-5 CSV 与 Excel 前缀常量一致',
          FORMULA_PREFIXES == ('=', '+', '-', '@'))

    empty_xlsx = Path(tmp) / 'empty_info.xlsx'
    ShippingExporter().export_to_excel(inject_df, str(empty_xlsx), total_weight=1)
    ws_empty = openpyxl.load_workbook(empty_xlsx)['发运单']
    for coord in ('C3', 'E3', 'G3', 'C4', 'E4'):
        cell = ws_empty[coord]
        check(f'B6-6 空信息行 {coord} 值为空', cell.value in (None, ''),
              repr(cell.value))
        check(f'B6-6 空信息行 {coord} 不是公式', cell.data_type != 'f',
              f"data_type={cell.data_type}")


# ==================== B7 配置保存/加载匹配 ====================
print()
print("== B7 默认节点过滤与 uid 优先匹配 ==")

bom_rows = {
    '子物料号': ['R', 'C'],
    '父物料号': ['', 'R'],
    '名称': ['根', '子'],
    '数量': [1, 2],
    '子物料净重': [1, 1],
    'level': [0, 1],
}

# B7-1 默认树保存：0 行 + 固定表头含 uid
builder_default = TreeBuilder()
builder_default.build_from_dataframe(pd.DataFrame(bom_rows))
with tempfile.TemporaryDirectory() as tmp:
    cfg = Path(tmp) / 'default_cfg.xlsx'
    builder_default.save_config(str(cfg))
    cfg_df = pd.read_excel(cfg)
    check('B7-1 默认树只写 0 行配置', len(cfg_df) == 0, f"{len(cfg_df)}")
    check('B7-1 空配置仍写固定表头', list(cfg_df.columns) == [
        '项目编号', '父物料号', '物料号', '名称', '是否展开',
        '发运主体', '发运方式', '备注', 'uid',
    ], f"{list(cfg_df.columns)}")

# 配置节点保存：只写实际配置节点，uid 与节点一致
builder_cfg = TreeBuilder()
builder_cfg.build_from_dataframe(pd.DataFrame(bom_rows))
nodes_cfg = {n.material_id: n for n in builder_cfg.all_nodes}
nodes_cfg['R'].shipping_entity = '98'
nodes_cfg['R'].shipping_method = 'B'
nodes_cfg['C'].shipping_entity = '01'
nodes_cfg['C'].shipping_method = 'A'
with tempfile.TemporaryDirectory() as tmp:
    cfg = Path(tmp) / 'cfg.xlsx'
    builder_cfg.save_config(str(cfg))
    cfg_df = pd.read_excel(cfg)
    check('B7-1 只保存实际配置过的节点', len(cfg_df) == 2, f"{len(cfg_df)}")
    check('B7-1 配置行 uid 与节点一致',
          set(int(v) for v in cfg_df['uid']) == {
              nodes_cfg['R'].uid, nodes_cfg['C'].uid},
          f"{list(cfg_df['uid'])}")

# B7-2 同父同物料两实例：人工删除第一行后加载不错配
df_two = pd.DataFrame({
    '子物料号': ['R', 'C', 'C'],
    '父物料号': ['', 'R', 'R'],
    '名称': ['根', '拆分1', '拆分2'],
    '数量': [1, 2, 3],
    '子物料净重': [1, 1, 1],
    'level': [0, 1, 1],
})
builder_two = TreeBuilder()
builder_two.build_from_dataframe(df_two)
instances = [n for n in builder_two.all_nodes if n.material_id == 'C']
instances[0].shipping_entity = '01'
instances[0].shipping_method = 'A'
instances[1].shipping_entity = '98'
instances[1].shipping_method = 'B'
with tempfile.TemporaryDirectory() as tmp:
    cfg = Path(tmp) / 'two_cfg.xlsx'
    builder_two.save_config(str(cfg))
    wb = openpyxl.load_workbook(cfg)
    wb.active.delete_rows(2)  # 删除第一实例的配置行
    wb.save(cfg)

    for node in instances:
        node.shipping_entity = ''
        node.shipping_method = ''
        node.expand_status = '否'
    builder_two.load_config(str(cfg))
    check('B7-2 删除首行后第二实例按 uid 恢复',
          instances[1].shipping_entity == '98'
          and instances[1].shipping_method == 'B',
          f"{instances[1].shipping_entity!r}/{instances[1].shipping_method!r}")
    check('B7-2 第一实例保持默认（未被错写）',
          instances[0].shipping_entity == ''
          and instances[0].shipping_method == '',
          f"{instances[0].shipping_entity!r}/{instances[0].shipping_method!r}")

# uid 碰撞保护：uid 指向 A，但父/物料指向 B → 不得误写 A
builder_ab = TreeBuilder()
builder_ab.build_from_dataframe(pd.DataFrame({
    '子物料号': ['R', 'A', 'B'],
    '父物料号': ['', 'R', 'R'],
    '名称': ['根', 'A', 'B'],
    '数量': [1, 1, 1],
    '子物料净重': [1, 1, 1],
    'level': [0, 1, 1],
}))
node_a = [n for n in builder_ab.all_nodes if n.material_id == 'A'][0]
node_b = [n for n in builder_ab.all_nodes if n.material_id == 'B'][0]
node_a.shipping_entity = '99'
node_a.shipping_method = 'D'
with tempfile.TemporaryDirectory() as tmp:
    cfg = Path(tmp) / 'collision_cfg.xlsx'
    pd.DataFrame([{
        '父物料号': 'R', '物料号': 'B', '是否展开': '否',
        '发运主体': '02', '发运方式': 'C', '备注': '', 'uid': node_a.uid,
    }]).to_excel(cfg, index=False)
    builder_ab.load_config(str(cfg))
check('B7-3 uid 碰撞时 A 不被误写',
      node_a.shipping_entity == '99' and node_a.shipping_method == 'D',
      f"{node_a.shipping_entity!r}/{node_a.shipping_method!r}")
check('B7-3 按父/物料回退写入 B',
      node_b.shipping_entity == '02' and node_b.shipping_method == 'C',
      f"{node_b.shipping_entity!r}/{node_b.shipping_method!r}")
check('B7-3 uid 未命中但回退成功不告警',
      builder_ab.config_load_warnings == [],
      f"{builder_ab.config_load_warnings}")

# 旧格式（无 uid 列）按行序恢复，A6 行为不回归
builder_old = TreeBuilder()
builder_old.build_from_dataframe(df_two)
old_instances = [n for n in builder_old.all_nodes if n.material_id == 'C']
with tempfile.TemporaryDirectory() as tmp:
    cfg = Path(tmp) / 'old_cfg.xlsx'
    pd.DataFrame([
        {'父物料号': 'R', '物料号': 'C', '是否展开': '否',
         '发运主体': '01', '发运方式': 'A', '备注': ''},
        {'父物料号': 'R', '物料号': 'C', '是否展开': '否',
         '发运主体': '98', '发运方式': 'B', '备注': ''},
    ]).to_excel(cfg, index=False)
    builder_old.load_config(str(cfg))
check('B7-4 旧无 uid 文件按行序恢复两实例',
      old_instances[0].shipping_entity == '01'
      and old_instances[1].shipping_entity == '98',
      f"{[n.shipping_entity for n in old_instances]}")
check('B7-4 旧文件加载无告警',
      builder_old.config_load_warnings == [],
      f"{builder_old.config_load_warnings}")

# 两种匹配都失败才告警，且注明 uid 未命中
builder_warn = TreeBuilder()
builder_warn.build_from_dataframe(pd.DataFrame(bom_rows))
with tempfile.TemporaryDirectory() as tmp:
    cfg = Path(tmp) / 'warn_cfg.xlsx'
    pd.DataFrame([{
        '父物料号': 'R', '物料号': 'NOPE', '是否展开': '否',
        '发运主体': '01', '发运方式': 'A', '备注': '', 'uid': 999999999,
    }]).to_excel(cfg, index=False)
    builder_warn.load_config(str(cfg))
check('B7-5 两种匹配失败才告警',
      any('未匹配到节点' in w for w in builder_warn.config_load_warnings),
      f"{builder_warn.config_load_warnings}")
check('B7-5 告警注明 uid 未命中',
      any('uid=999999999' in w for w in builder_warn.config_load_warnings),
      f"{builder_warn.config_load_warnings}")

# A3 交叉：备注/主体/方式随配置保存，新树按父/物料回退恢复
df_a3 = pd.DataFrame({
    '子物料号': ['R', 'C'],
    '父物料号': ['', 'R'],
    '名称': ['根', '子'],
    '数量': [1, 2],
    '子物料净重': [1, 1],
    'level': [0, 1],
    '备注': ['', '测试备注'],
    '发运主体': ['', '98'],
    '发运方式': ['', 'B'],
})
builder_a3_src = TreeBuilder()
builder_a3_src.build_from_dataframe(df_a3)
with tempfile.TemporaryDirectory() as tmp:
    cfg = Path(tmp) / 'a3_cfg.xlsx'
    builder_a3_src.save_config(str(cfg))
    builder_a3_dst = TreeBuilder()
    builder_a3_dst.build_from_dataframe(df_a3)
    builder_a3_dst.load_config(str(cfg))
node_c = [n for n in builder_a3_dst.all_nodes if n.material_id == 'C'][0]
check('B7-6 新树回退恢复备注', node_c.remark == '测试备注', repr(node_c.remark))
check('B7-6 新树回退恢复主体/方式',
      node_c.shipping_entity == '98' and node_c.shipping_method == 'B',
      f"{node_c.shipping_entity!r}/{node_c.shipping_method!r}")


# ==================== B8 导入/加载事务化 ====================
print()
print("== B8 导入/加载失败保留旧状态 ==")

with tempfile.TemporaryDirectory() as tmp:
    valid_bom = Path(tmp) / 'valid.csv'
    write_bom(valid_bom, [
        (0, 'R', '', '根', 1, 1),
        (1, 'C', 'R', '子', 2, 1),
    ])
    bad_bom = Path(tmp) / 'bad.csv'
    write_bom(bad_bom, [
        (1, 'X', 'NOPE', '无根', 1, 1),
    ])

    def prepare_old_state(window):
        window._current_file = '旧BOM.xlsx'
        window._dirty = True
        window._undo_stack.append({'sentinel': 'old'})
        window._redo_stack.append({'sentinel': 'redo'})
        window.current_shipping_order = pd.DataFrame(
            [{'物料号': 'OLD', '发运主体': '01-机头', '总重(kg)': 99}])
        window._update_title()
        return {
            'builder': window.tree_builder,
            'current_file': window._current_file,
            'dirty': window._dirty,
            'undo': list(window._undo_stack),
            'redo': list(window._redo_stack),
            'order': window.current_shipping_order,
            'title': window.windowTitle(),
        }

    def assert_old_state(window, state, label):
        check(f'{label} 旧 tree_builder 引用不变',
              window.tree_builder is state['builder'])
        check(f'{label} 旧 _current_file 不变',
              window._current_file == state['current_file'],
              repr(window._current_file))
        check(f'{label} 旧 _dirty 不变', window._dirty is state['dirty'])
        check(f'{label} 旧撤销栈不变',
              window._undo_stack == state['undo'],
              f"{window._undo_stack}")
        check(f'{label} 旧恢复栈不变',
              window._redo_stack == state['redo'],
              f"{window._redo_stack}")
        check(f'{label} 旧发运单引用不变',
              window.current_shipping_order is state['order'])
        check(f'{label} 旧标题不变',
              window.windowTitle() == state['title'],
              repr(window.windowTitle()))

    # B8-1a 无根 BOM：解析后建树失败，旧状态完全保留
    w_no_root, _ = make_normal_window()
    state = prepare_old_state(w_no_root)
    dialog_log.clear()
    w_no_root._do_import_bom(str(bad_bom))
    check('B8-1a 无根导入明确报错',
          any(t == 'critical' and '找不到顶级节点' in txt
              for t, _, txt in dialog_log), f"{dialog_log}")
    assert_old_state(w_no_root, state, 'B8-1a')

    # B8-1b 模拟临时建树异常：旧状态完全保留
    w_build_fail, _ = make_normal_window()
    state = prepare_old_state(w_build_fail)
    orig_build = TreeBuilder.build_from_dataframe

    def _boom_build(self, df):
        raise RuntimeError('模拟建树失败')

    TreeBuilder.build_from_dataframe = _boom_build
    dialog_log.clear()
    try:
        w_build_fail._do_import_bom(str(valid_bom))
    finally:
        TreeBuilder.build_from_dataframe = orig_build
    check('B8-1b 建树失败明确报错',
          any(t == 'critical' and '模拟建树失败' in txt
              for t, _, txt in dialog_log), f"{dialog_log}")
    assert_old_state(w_build_fail, state, 'B8-1b')

    # B8-1c 模拟恢复进度节点异常：旧状态完全保留
    src_w, _ = make_normal_window()
    prog_file = save_progress_file(tmp, src_w.tree_builder.all_nodes,
                                   name='restore_fail.xlsx')
    w_restore_fail, _ = make_normal_window()
    state = prepare_old_state(w_restore_fail)
    orig_restore = ProgressFileManager.restore_nodes

    def _boom_restore(self, df, nodes):
        raise RuntimeError('模拟恢复失败')

    ProgressFileManager.restore_nodes = _boom_restore
    dialog_log.clear()
    try:
        question_queue[:] = [QMessageBox.No]  # 放弃当前进度，继续加载
        file_behavior['open'] = (str(prog_file), '')
        w_restore_fail.load_progress()
    finally:
        ProgressFileManager.restore_nodes = orig_restore
    check('B8-1c 恢复失败明确报错',
          any(t == 'critical' and '模拟恢复失败' in txt
              for t, _, txt in dialog_log), f"{dialog_log}")
    assert_old_state(w_restore_fail, state, 'B8-1c')

    # B2+B8：取消确认后即使文件有效也不加载；确认后建树失败仍保留旧树
    w_cancel_load, _ = make_normal_window()
    state = prepare_old_state(w_cancel_load)
    load_calls = []
    orig_load = ProgressFileManager.load
    ProgressFileManager.load = lambda self, path: load_calls.append(path)
    try:
        question_queue[:] = [QMessageBox.Cancel]
        file_behavior['open'] = (str(prog_file), '')
        w_cancel_load.load_progress()
    finally:
        ProgressFileManager.load = orig_load
    check('B8-2 取消确认后有效进度文件也不加载', load_calls == [])
    assert_old_state(w_cancel_load, state, 'B8-2')

    # 成功路径：导入后替换树、更新文件/dirty/撤销栈
    w_import_ok = MainWindow()
    dialog_log.clear()
    w_import_ok._do_import_bom(str(valid_bom))
    check('B8-3 成功导入后树已替换',
          w_import_ok.tree_builder.root is not None
          and w_import_ok.tree_builder.root.material_id == 'R')
    check('B8-3 成功导入后 _current_file 更新',
          w_import_ok._current_file == str(valid_bom),
          repr(w_import_ok._current_file))
    check('B8-3 成功导入后 dirty=True', w_import_ok._dirty is True)
    check('B8-3 成功导入后撤销/恢复栈为空',
          w_import_ok._undo_stack == [] and w_import_ok._redo_stack == [])
    check('B8-3 成功导入无错误弹窗',
          not any(t == 'critical' for t, _, _ in dialog_log), f"{dialog_log}")

    # 成功路径：加载进度后替换树、dirty=False、自动计算
    w_load_ok = MainWindow()
    dialog_log.clear()
    file_behavior['open'] = (str(prog_file), '')
    w_load_ok.load_progress()
    check('B8-4 成功加载后树已替换',
          w_load_ok.tree_builder.root is not None
          and w_load_ok.tree_builder.root.material_id == 'ROOT')
    check('B8-4 成功加载后 _current_file 更新',
          w_load_ok._current_file == str(prog_file),
          repr(w_load_ok._current_file))
    check('B8-4 成功加载后 dirty=False', w_load_ok._dirty is False)
    check('B8-4 成功加载后自动计算并显示预览',
          w_load_ok.current_shipping_order is not None
          and not w_load_ok.current_shipping_order.empty
          and w_load_ok.preview_group.isHidden() is False)
    check('B8-4 成功加载无错误弹窗',
          not any(t == 'critical' for t, _, _ in dialog_log), f"{dialog_log}")


print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(1 if failed else 0)
