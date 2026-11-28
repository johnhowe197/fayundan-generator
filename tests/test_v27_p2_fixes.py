# -*- coding: utf-8 -*-
"""
v2.7.1 P2 治理回归测试

覆盖 _workspace/01_architect_plan.md 的 P2-01/02/03/04/06/07/08/10/11 修复：
- A. 入口一致性：normalize_method_code 收紧后各入口统一拒绝非法方式
- B. 显示形态规则锁定：`99-X` 仍按前缀 99 解析（Q2 不收紧）
- C. 含 '-' 主体代码：精确匹配优先、保存/预设/导入拦截
- D. 展开列：非法值恢复原值、不压撤销栈
- E. 加载进度：自动计算失败不再谎报“加载成功”
- F. 空数量：进度文件 round-trip 保留 NaN、错误信息中文化
- G. B8 元数据：刷新失败时当前文件/脏标记/标题仍一致
- H. 实体缓存：自定义 config_dir 不污染全局静态缓存
- I. 只读画刷与 CSV 净重数值口径

用法（无显示环境）：
    QT_QPA_PLATFORM=offscreen python -X utf8 tests/test_v27_p2_fixes.py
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
from PyQt5.QtWidgets import (QApplication, QMessageBox, QFileDialog,
                             QTableWidget, QTableWidgetItem)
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
from core.calculator import ShippingCalculator
from core.entity_config import EntityConfigManager
from core.exporter import ShippingExporter
from core.progress_config import ProgressFileManager
from core.shipping_sort import normalize_method_code
from core.shipping_validation import (entity_code_error, parse_entity_code,
                                      parse_method_code,
                                      validate_config_values)
from core.tree_builder import _parse_quantity, _parse_weight
from models.bom_node import BOMNode
from ui.config_dialog import ConfigDialog
from ui.main_window import MainWindow


# ============ 公共构造工具 ============

def make_node(mid, level, expand, parent=None, entity='', method='',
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


def make_simple_window(entity='01', method='A'):
    w = MainWindow()
    root = make_node('ROOT', 0, '是')
    leaf = make_node('LEAF', 1, '否', root, entity=entity, method=method)
    mount(w, root, [root, leaf])
    return w, root, leaf


def find_item_by_uid(w, uid):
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


def save_progress_file(path, nodes, project_info=None):
    ProgressFileManager().save(
        str(path), nodes, project_info or {'项目名称': 'P2测试'})


def _warning_texts():
    return [txt for kind, _, txt in dialog_log if kind == 'warning']


def _info_texts():
    return [txt for kind, _, txt in dialog_log if kind == 'information']


# ==================== A. 入口一致性（P2-01） ====================
print()
print("== A. 方式码收紧：normalize_method_code 与各入口一致 ==")

check("P2-01 normalize_method_code('Danger') 原样返回",
      normalize_method_code('Danger') == 'Danger',
      repr(normalize_method_code('Danger')))
check("P2-01 合法写法仍规范化（B-打捆/ a /X/空）",
      normalize_method_code('B-打捆') == 'B'
      and normalize_method_code(' a ') == 'A'
      and normalize_method_code('X') == 'X'
      and normalize_method_code('') == '',
      f"{normalize_method_code('B-打捆')!r}/"
      f"{normalize_method_code(' a ')!r}/"
      f"{normalize_method_code('X')!r}/"
      f"{normalize_method_code('')!r}")

errors_bad, _ = validate_config_values(
    '否', False, '01', 'Danger', '', allowed_entities={'01'})
errors_ok, _ = validate_config_values(
    '否', False, '01', 'B-打捆', '', allowed_entities={'01'})
check("P2-01 validate_config_values 拒绝 Danger、放行 B-打捆",
      any('无效' in e for e in errors_bad) and errors_ok == [],
      f"{errors_bad} / {errors_ok}")

w_a, root_a, leaf_a = make_simple_window()
dialog_log.clear()
before_method = leaf_a.shipping_method
w_a.set_node_method(leaf_a, 'Danger')
unchanged = leaf_a.shipping_method == before_method
warned = any('无效' in txt for txt in _warning_texts())
w_a.set_node_method(leaf_a, 'B-打捆')
check("P2-01 set_node_method 拒绝 Danger、接受 B-打捆",
      unchanged and warned and leaf_a.shipping_method == 'B',
      f"unchanged={unchanged}, warned={warned}, "
      f"now={leaf_a.shipping_method!r}")

node_bad = BOMNode(material_id='D1', parent_id='R', level=1, quantity=1,
                   expand_status='否', shipping_entity='01',
                   shipping_method='Danger')
dialog_log.clear()
dlg_bad = ConfigDialog(node_bad)
dlg_bad.accept()
bad_blocked = (node_bad.shipping_method == 'Danger'
               and any(kind == 'warning' for kind, _, _ in dialog_log))
node_ok = BOMNode(material_id='D2', parent_id='R', level=1, quantity=1,
                  expand_status='否', shipping_entity='01',
                  shipping_method='B-打捆')
dialog_log.clear()
dlg_ok = ConfigDialog(node_ok)
dlg_ok.accept()
ok_written = (node_ok.shipping_method == 'B'
              and not any(kind == 'warning' for kind, _, _ in dialog_log))
check("P2-01 ConfigDialog 拒绝 Danger、接受 B-打捆",
      bad_blocked and ok_written,
      f"bad_blocked={bad_blocked}, ok_written={ok_written}")

w_p, root_p, leaf_p = make_simple_window()
item_p = find_item_by_uid(w_p, leaf_p.uid)
item_p.setCheckState(0, Qt.Checked)
w_p._clipboard_config = {
    'expand_status': '否',
    'shipping_entity': '01-机头',
    'shipping_method': 'Danger',
    'remark': '',
}
undo_before = len(w_p._undo_stack)
dialog_log.clear()
w_p._paste_format_to_checked()
check("P2-01 粘贴 Danger 整批中止且不压栈",
      leaf_p.shipping_method == 'A'
      and leaf_p.shipping_entity == '01'
      and len(w_p._undo_stack) == undo_before
      and any('取消粘贴' in txt for txt in _warning_texts()),
      f"{leaf_p.shipping_entity!r}/{leaf_p.shipping_method!r}, "
      f"undo={len(w_p._undo_stack)}")

w_q, root_q, leaf_q = make_simple_window()
w_q.tree_widget.setCurrentItem(find_item_by_uid(w_q, leaf_q.uid))
dialog_log.clear()
w_q._quick_apply_entity('01', 'Danger')
check("P2-01 快捷设置拒绝 Danger 且 parse_method_code 严格",
      leaf_q.shipping_method == 'A'
      and any('无效' in txt for txt in _warning_texts())
      and parse_method_code('Danger') is None,
      f"{leaf_q.shipping_method!r}, {_warning_texts()}")


# ==================== B. 显示形态规则锁定（P2-02） ====================
print()
print("== B. 显示形态：代码-任意后缀按前缀解析 ==")

errors_99, _ = validate_config_values(
    '否', False, '99-X', 'A', '', allowed_entities={'99'})
check("P2-02 '99-X' 校验按前缀 99 放行",
      errors_99 == [], f"{errors_99}")

w_b, root_b, leaf_b = make_simple_window(entity='', method='')
w_b.set_node_entity(leaf_b, '99-X')
check("P2-02 set_node_entity('99-X') 写入 99",
      leaf_b.shipping_entity == '99', repr(leaf_b.shipping_entity))

check("P2-02 parse_entity_code('99-X') 回退前缀 99",
      parse_entity_code('99-X', {'99'}) == '99',
      repr(parse_entity_code('99-X', {'99'})))


# ==================== C. 含 '-' 主体代码（P2-03） ====================
print()
print("== C. 含 '-' 主体代码：精确优先与保存拦截 ==")

check("P2-03 parse_entity_code 精确匹配优先",
      parse_entity_code('A-1', {'A-1'}) == 'A-1',
      repr(parse_entity_code('A-1', {'A-1'})))
check("P2-03 '01-机头' 前缀回退保持不变",
      parse_entity_code('01-机头', {'01'}) == '01',
      repr(parse_entity_code('01-机头', {'01'})))
check("P2-03 entity_code_error 只拦截含 '-' 的代码",
      bool(entity_code_error('A-1'))
      and entity_code_error('01') == ''
      and entity_code_error('A1') == ''
      and entity_code_error('') == '',
      f"{entity_code_error('A-1')!r}")

w_c = MainWindow()
table_c = QTableWidget(2, 3)
table_c.setItem(0, 0, QTableWidgetItem('A-1'))
table_c.setItem(0, 1, QTableWidgetItem('自定义'))
table_c.setItem(0, 2, QTableWidgetItem(''))
table_c.setItem(1, 0, QTableWidgetItem('01'))
table_c.setItem(1, 1, QTableWidgetItem('机头'))
table_c.setItem(1, 2, QTableWidgetItem(''))


class _FakeDialog:
    closed = False

    def close(self):
        self.closed = True


fake_dialog = _FakeDialog()
save_calls = {'n': 0}
orig_save_definitions = EntityConfigManager.save_definitions


def _counting_save(self, entities):
    save_calls['n'] += 1
    return True


EntityConfigManager.save_definitions = _counting_save
dialog_log.clear()
try:
    w_c._save_entity_definition(table_c, fake_dialog)
finally:
    EntityConfigManager.save_definitions = orig_save_definitions
check("P2-03 含 '-' 定义保存被拦截（未写盘、未关闭）",
      save_calls['n'] == 0
      and not fake_dialog.closed
      and any('A-1' in txt for txt in _warning_texts()),
      f"calls={save_calls['n']}, closed={fake_dialog.closed}, "
      f"{_warning_texts()}")


# ==================== D. 展开列非法值（P2-04） ====================
print()
print("== D. 展开列：非法值恢复原值且不压撤销栈 ==")

w_d, root_d, leaf_d = make_simple_window()
item_d = find_item_by_uid(w_d, leaf_d.uid)
undo_d = len(w_d._undo_stack)
dialog_log.clear()
item_d.setText(6, 'X')
check("P2-04 列编辑 'X' 不生效、警告、不压栈",
      leaf_d.expand_status == '否'
      and len(w_d._undo_stack) == undo_d
      and any('必须为' in txt for txt in _warning_texts()),
      f"{leaf_d.expand_status!r}, undo={len(w_d._undo_stack)}")

dialog_log.clear()
item_d.setText(6, '')
check("P2-04 列编辑空串不生效、警告、不压栈",
      leaf_d.expand_status == '否'
      and len(w_d._undo_stack) == undo_d
      and any('必须为' in txt for txt in _warning_texts()),
      f"{leaf_d.expand_status!r}, undo={len(w_d._undo_stack)}")

dialog_log.clear()
w_d.set_node_expand(leaf_d, 'X')
w_d.set_node_expand(leaf_d, '')
check("P2-04 set_node_expand 非法值无修改并警告",
      leaf_d.expand_status == '否'
      and len(w_d._undo_stack) == undo_d
      and len(_warning_texts()) >= 2,
      f"{leaf_d.expand_status!r}, undo={len(w_d._undo_stack)}")

w_e = MainWindow()
root_e = make_node('ROOT', 0, '是')
child_e = make_node('CHILD', 1, '否', root_e)
mount(w_e, root_e, [root_e, child_e])
w_e.set_node_expand(root_e, '否')
no_ok = root_e.expand_status == '否'
w_e.set_node_expand(root_e, '是')
check("P2-04 合法“否/是”仍生效",
      no_ok and root_e.expand_status == '是',
      f"{no_ok}/{root_e.expand_status!r}")


# ==================== E. 加载进度不谎报成功（P2-06） ====================
print()
print("== E. 加载进度：自动计算失败不提示“加载成功” ==")

with tempfile.TemporaryDirectory() as tmp:
    progress_path = Path(tmp) / 'progress.xlsx'
    p_root = make_node('ROOT', 0, '是')
    p_leaf = make_node('LEAF', 1, '否', p_root, entity='01', method='A',
                       qty=2, weight=1)
    save_progress_file(progress_path, [p_root, p_leaf])

    orig_generate = ShippingCalculator.generate_shipping_order

    def _raise_generate(self):
        raise RuntimeError('测试注入的计算异常')

    ShippingCalculator.generate_shipping_order = _raise_generate
    file_behavior['open'] = (str(progress_path), '')
    dialog_log.clear()
    w_f = MainWindow()
    try:
        w_f.load_progress()
    finally:
        ShippingCalculator.generate_shipping_order = orig_generate
        file_behavior['open'] = ('', '')
    check("P2-06 计算失败时无“加载成功”、有“自动计算失败”",
          not any('加载成功' in txt for txt in _info_texts())
          and any('自动计算失败' in txt for txt in _warning_texts())
          and len(w_f.tree_builder.all_nodes) == 2
          and w_f.current_shipping_order is None,
          f"{_info_texts()} / {_warning_texts()}")

    file_behavior['open'] = (str(progress_path), '')
    dialog_log.clear()
    w_g = MainWindow()
    try:
        w_g.load_progress()
    finally:
        file_behavior['open'] = ('', '')
    check("P2-06 正常进度仍提示“加载成功”",
          any('加载成功' in txt for txt in _info_texts()),
          f"{_info_texts()}")


# ==================== F. 空数量 round-trip（P2-07） ====================
print()
print("== F. 空数量：NaN 保留与中文错误 ==")

try:
    _parse_quantity('abc')
    bad_qty_err = ''
except ValueError as e:
    bad_qty_err = str(e)
check("P2-07 _parse_quantity 空→NaN、数字→float、非法→中文",
      pd.isna(_parse_quantity(''))
      and _parse_quantity('2.5') == 2.5
      and '不是有效数字' in bad_qty_err,
      f"{_parse_quantity('')!r}, {bad_qty_err!r}")
check("P2-07 _parse_weight 空→0",
      _parse_weight('') == 0.0, repr(_parse_weight('')))

with tempfile.TemporaryDirectory() as tmp:
    nan_path = Path(tmp) / 'nan.xlsx'
    nan_node = BOMNode(material_id='R', parent_id='', level=0,
                       quantity=float('nan'), weight=1, expand_status='是')
    save_progress_file(nan_path, [nan_node])
    loaded = ProgressFileManager().load(str(nan_path))
    check("P2-07 进度文件回读保留数值列 NaN",
          loaded['dataframe']['数量'].isna().any(),
          f"{loaded['dataframe']['数量'].tolist()}")

with tempfile.TemporaryDirectory() as tmp:
    empty_qty_path = Path(tmp) / 'empty_qty.xlsx'
    eq_root = make_node('ROOT', 0, '是')
    eq_leaf = make_node('LEAF', 1, '否', eq_root, entity='01',
                        method='A', qty=float('nan'), weight=1)
    save_progress_file(empty_qty_path, [eq_root, eq_leaf])
    file_behavior['open'] = (str(empty_qty_path), '')
    dialog_log.clear()
    w_h = MainWindow()
    try:
        w_h.load_progress()
    finally:
        file_behavior['open'] = ('', '')
    all_texts = [txt for _, _, txt in dialog_log]
    check("P2-07 空数量加载无英文错误、有中文提示",
          not any('could not convert string to float' in txt
                  for txt in all_texts)
          and any('空数量' in txt or '自动计算失败' in txt
                  for txt in all_texts),
          f"{all_texts}")


# ==================== G. B8 元数据前置（P2-08） ====================
print()
print("== G. 刷新失败时当前文件/脏标记/标题保持一致 ==")

with tempfile.TemporaryDirectory() as tmp:
    bom_path = Path(tmp) / 'bom_p2.csv'
    pd.DataFrame([
        {'层号': 0, '子物料号': 'R', '父物料号': '', '名称': '根',
         '数量': 1, '子物料净重': 1},
        {'层号': 1, '子物料号': 'C', '父物料号': 'R', '名称': '子',
         '数量': 2, '子物料净重': 1},
    ]).to_csv(bom_path, index=False, encoding='utf-8-sig')

    w_i = MainWindow()

    def _raise_refresh(*args, **kwargs):
        raise RuntimeError('测试注入的刷新异常')

    w_i.refresh_tree = _raise_refresh
    dialog_log.clear()
    w_i._do_import_bom(str(bom_path))
    check("P2-08 导入刷新失败后元数据仍为新文件",
          w_i._current_file == str(bom_path)
          and w_i._dirty is True
          and bom_path.name in w_i.windowTitle(),
          f"{w_i._current_file!r}, dirty={w_i._dirty}, "
          f"title={w_i.windowTitle()!r}")

with tempfile.TemporaryDirectory() as tmp:
    progress_path = Path(tmp) / 'progress_meta.xlsx'
    m_root = make_node('ROOT', 0, '是')
    m_leaf = make_node('LEAF', 1, '否', m_root, entity='01', method='A')
    save_progress_file(progress_path, [m_root, m_leaf])

    w_j = MainWindow()
    w_j.refresh_tree = _raise_refresh
    file_behavior['open'] = (str(progress_path), '')
    dialog_log.clear()
    try:
        w_j.load_progress()
    finally:
        file_behavior['open'] = ('', '')
    check("P2-08 加载刷新失败后元数据仍为新文件",
          w_j._current_file == str(progress_path)
          and w_j._dirty is False
          and progress_path.name in w_j.windowTitle(),
          f"{w_j._current_file!r}, dirty={w_j._dirty}, "
          f"title={w_j.windowTitle()!r}")


# ==================== H. 实体缓存目录守卫（P2-11） ====================
print()
print("== H. 自定义 config_dir 不污染全局静态缓存 ==")

orig_cache = EntityConfigManager._cached_entity_map
orig_mtime = EntityConfigManager._cached_entity_map_mtime_ns
try:
    EntityConfigManager._cached_entity_map = {'01': '缓存值'}
    EntityConfigManager._cached_entity_map_mtime_ns = (
        EntityConfigManager._mtime_ns(
            EntityConfigManager._default_entity_file()))
    with tempfile.TemporaryDirectory() as tmp:
        custom_mgr = EntityConfigManager(config_dir=Path(tmp) / 'custom')
        custom_mgr.save_definitions([('CUSTOM-X', '自定义', '')])
    static_map = EntityConfigManager.get_static_entity_map()
    check("P2-11 自定义目录保存不写入全局缓存",
          'CUSTOM-X' not in static_map
          and static_map.get('01') == '缓存值',
          f"{static_map}")
finally:
    EntityConfigManager._cached_entity_map = orig_cache
    EntityConfigManager._cached_entity_map_mtime_ns = orig_mtime

with tempfile.TemporaryDirectory() as tmp:
    tmp_dir = Path(tmp)
    (tmp_dir / 'config').mkdir(parents=True)
    orig_writable = helpers.get_writable_app_dir
    helpers.get_writable_app_dir = lambda: tmp_dir
    EntityConfigManager._cached_entity_map = None
    EntityConfigManager._cached_entity_map_mtime_ns = None
    try:
        default_mgr = EntityConfigManager()
        save_ok = default_mgr.save_definitions([('01', '默认保存', '')])
        static_map = EntityConfigManager.get_static_entity_map()
        check("P2-11 默认目录保存仍正常更新缓存",
              save_ok and static_map.get('01') == '默认保存',
              f"save_ok={save_ok}, {static_map}")
    finally:
        helpers.get_writable_app_dir = orig_writable
        EntityConfigManager._cached_entity_map = None
        EntityConfigManager._cached_entity_map_mtime_ns = None


# ==================== I. 只读画刷与 CSV 净重 ====================
print()
print("== I. 共享画刷只读、CSV 净重数值正确 ==")

w_k, root_k, leaf_k = make_simple_window(entity='01', method='A')
leaf_item_k = find_item_by_uid(w_k, leaf_k.uid)
brush = leaf_item_k.data(0, Qt.BackgroundRole)
check("P2-10 树项背景仍返回有效共享画刷（不断言身份）",
      brush is not None
      and brush.style() != Qt.NoBrush
      and brush.color().isValid(),
      f"{brush!r}")

leaf_k.quantity = 2
leaf_k.weight = 3
leaf_k.calculate_final_quantity()
calc_ok = w_k.calculate(silent=True)
with tempfile.TemporaryDirectory() as tmp:
    csv_path = Path(tmp) / 'order.csv'
    ShippingExporter().export_to_csv(w_k.current_shipping_order, str(csv_path))
    exported = pd.read_csv(csv_path)
    row = exported[exported['物料号'] == 'LEAF'].iloc[0]
    check("P2-09/10 CSV 净重数值仍正确（不锁定 3 vs 3.0 文本）",
          calc_ok and abs(float(row['净重']) - 3) < 1e-9,
          f"calc_ok={calc_ok}, 净重={row['净重']!r}")


# ==================== 汇总 ====================
print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(1 if failed else 0)
