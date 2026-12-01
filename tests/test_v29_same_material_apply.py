# -*- coding: utf-8 -*-
"""v2.9 同物料批量套用回归测试

覆盖「套用到相同物料」：
- 按 物料号+图号+名称 全等匹配，跨组件命中
- 只写发运主体/方式/备注，绝不改动“是否展开”
- 跳过：有子件的中间装配件、名称/图号不同者、配置已一致者
- 模板不是有效发运单元时拒绝执行
- 一次套用 = 一个撤销点；无变化不压撤销栈

用法：python tests/test_v29_same_material_apply.py
"""
import os
import sys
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


from PyQt5.QtWidgets import QApplication, QMessageBox

app = QApplication.instance() or QApplication(sys.argv)

dialog_log = []
QMessageBox.information = (
    lambda parent, title, text, *a, **k:
    dialog_log.append(('information', title, text)) or QMessageBox.Ok)
QMessageBox.warning = (
    lambda parent, title, text, *a, **k:
    dialog_log.append(('warning', title, text)) or QMessageBox.Ok)

from ui.main_window import MainWindow
from models.bom_node import BOMNode


def make_window():
    """构造跨组件、含同物料实例的树

    ROOT(0,是)
    ├── COMP1(1,是)
    │   └── T1(2,否) CAB/D1/电缆槽      ← 模板
    ├── COMP2(1,是)
    │   └── T2(2,否) CAB/D1/电缆槽      ← 应被套用（跨组件）
    ├── ASSY(1,否)  CAB/D1/电缆槽 +子件  ← 有子件，应跳过
    │   └── AS1(2,否) Y
    └── T3(1,否)    CAB/D1/电缆槽A       ← 名称不同，不命中
    """
    w = MainWindow()
    root = BOMNode(material_id='ROOT', parent_id='', name='ROOT',
                   level=0, expand_status='是')
    comp1 = BOMNode(material_id='COMP1', parent_id='ROOT', name='组件1',
                    level=1, expand_status='是')
    t1 = BOMNode(material_id='CAB', parent_id='COMP1', drawing_no='D1',
                 name='电缆槽', level=2, expand_status='否')
    comp2 = BOMNode(material_id='COMP2', parent_id='ROOT', name='组件2',
                    level=1, expand_status='是')
    t2 = BOMNode(material_id='CAB', parent_id='COMP2', drawing_no='D1',
                 name='电缆槽', level=2, expand_status='否')
    assy = BOMNode(material_id='CAB', parent_id='ROOT', drawing_no='D1',
                   name='电缆槽', level=1, expand_status='否')
    as1 = BOMNode(material_id='Y', parent_id='CAB', name='子件',
                  level=2, expand_status='否')
    t3 = BOMNode(material_id='CAB', parent_id='ROOT', drawing_no='D1',
                 name='电缆槽A', level=1, expand_status='否')

    def link(parent, child):
        parent.children.append(child)
        child.parent = parent

    link(root, comp1)
    link(comp1, t1)
    link(root, comp2)
    link(comp2, t2)
    link(root, assy)
    link(assy, as1)
    link(root, t3)

    w.tree_builder.root = root
    w.tree_builder.all_nodes = [root, comp1, t1, comp2, t2, assy, as1, t3]
    w.refresh_tree()
    return w, {'root': root, 't1': t1, 't2': t2, 'assy': assy, 't3': t3}


def expand_snapshot(w):
    return {n.uid: n.expand_status for n in w.tree_builder.all_nodes}


# ============ 1. 跨组件套用 + 只改发运字段 ============
print("== 1. 跨组件套用发运字段，不改“是否展开” ==")
w, n = make_window()
template = n['t1']
template.shipping_entity = '98'
template.shipping_method = 'B'
template.remark = '捆1'
before_expand = expand_snapshot(w)
undo_before = len(w._undo_stack)

w.apply_to_same_material(template)

check('T2 主体被套用', n['t2'].shipping_entity == '98', n['t2'].shipping_entity)
check('T2 方式被套用', n['t2'].shipping_method == 'B', n['t2'].shipping_method)
check('T2 备注被套用', n['t2'].remark == '捆1', n['t2'].remark)
check('有子件的 ASSY 被跳过', n['assy'].shipping_entity == '', n['assy'].shipping_entity)
check('名称不同的 T3 未被命中', n['t3'].shipping_entity == '', n['t3'].shipping_entity)
check('模板 T1 不被改动',
      n['t1'].shipping_entity == '98' and n['t1'].remark == '捆1')
check('所有节点“是否展开”均未改变', expand_snapshot(w) == before_expand,
      f"{before_expand} -> {expand_snapshot(w)}")
check('产生且仅产生一个撤销点', len(w._undo_stack) == undo_before + 1,
      f"{undo_before} -> {len(w._undo_stack)}")

# ============ 2. 重复套用：已一致，无撤销点 ============
print()
print("== 2. 再次套用：配置已一致，不产生撤销点 ==")
undo_before = len(w._undo_stack)
w.apply_to_same_material(template)
check('无变化时不压撤销栈', len(w._undo_stack) == undo_before,
      f"{undo_before} -> {len(w._undo_stack)}")

# ============ 3. 无效模板拒绝执行 ============
print()
print("== 3. 模板不是有效发运单元时拒绝执行 ==")
w2, n2 = make_window()
undo_before = len(w2._undo_stack)
w2.apply_to_same_material(n2['t2'])  # t2 未设置发运配置
check('无效模板不压撤销栈', len(w2._undo_stack) == undo_before)
check('无效模板不改动任何节点',
      n2['t1'].shipping_entity == '' and n2['t2'].shipping_entity == '')


print()
print(f"总计: {passed + failed} 项, 通过 {passed}, 失败 {failed}")
sys.exit(1 if failed else 0)
