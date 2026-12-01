"""
树结构操作 Mixin

提供 BOM 树结构的显示、刷新、展开/折叠等操作
"""

from PyQt5.QtWidgets import QTreeWidgetItem, QTreeWidget
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush, QColor, QPalette

from models.bom_node import BOMNode, ExpandStatus
from utils.helpers import format_quantity


# C7：整行背景共享画刷（按行保存，绘制时通过 BackgroundRole 返回）。
# 这些画刷对象被所有树项共享，只读：调用方不得原地修改返回的画刷（P2-10）。
_SHIPPING_BG = QBrush(QColor(76, 175, 80))
_BOUNDARY_BG = QBrush(QColor(253, 246, 227))
_DEFAULT_BG = QBrush(QColor(255, 255, 255))


class _TreeItem(QTreeWidgetItem):
    """按行携带背景色的树项（C7）

    Qt 只能按列 setBackground；对 11 列 × 全量节点逐个写入会产生数万次
    样式写入。这里把整行背景保存在 Python 属性中，视图查询
    data(column, Qt.BackgroundRole) 时返回同一画刷，实现整行背景。
    """

    def __init__(self):
        super().__init__()
        self._row_background = None

    def set_row_background(self, brush) -> bool:
        """设置整行背景，返回背景是否发生变化"""
        changed = self._row_background is not brush
        self._row_background = brush
        return changed

    def data(self, column, role):
        # P2-10：返回的是模块级共享画刷（只读），调用方不得原地修改
        if role == Qt.BackgroundRole and self._row_background is not None:
            return self._row_background
        return super().data(column, role)


class TreeMixin:
    """树结构操作 Mixin"""

    def refresh_tree(self, preserve_expand_state=True):
        """
        刷新树结构显示

        Args:
            preserve_expand_state: 是否保留展开状态
        """
        # 记录当前展开状态（以节点稳定 uid 为键，避免同物料号多实例互相串位）
        expanded_nodes = set()
        if preserve_expand_state:
            def collect_expanded(item):
                if item.isExpanded():
                    node = item.data(1, Qt.UserRole)
                    if node:
                        expanded_nodes.add(node.uid)
                for i in range(item.childCount()):
                    collect_expanded(item.child(i))

            for i in range(self.tree_widget.topLevelItemCount()):
                collect_expanded(self.tree_widget.topLevelItem(i))

        self.tree_widget.clear()

        # B7：clear() 销毁全部 QTreeWidgetItem，锚点必须同步重置，
        # 否则刷新后 Shift 点击会引用已销毁的 C++ 对象
        self.last_clicked_item = None

        # 构建树时断开信号，避免每个setText触发on_item_changed导致卡顿
        try:
            self.tree_widget.itemChanged.disconnect()
        except TypeError:
            pass

        # 建树与恢复展开放入 try/finally：即使中途异常也确保信号重连，
        # 否则 itemChanged 永久断开、所有列编辑静默失效（下次 refresh 自愈）
        try:
            if self.tree_builder.root:
                self._add_tree_item(self.tree_widget, self.tree_builder.root)

                # 恢复展开状态
                if preserve_expand_state and expanded_nodes:
                    def restore_expanded(item):
                        node = item.data(1, Qt.UserRole)
                        if node and node.uid in expanded_nodes:
                            item.setExpanded(True)
                        for i in range(item.childCount()):
                            restore_expanded(item.child(i))

                    for i in range(self.tree_widget.topLevelItemCount()):
                        restore_expanded(self.tree_widget.topLevelItem(i))
                else:
                    # 默认折叠所有节点，只展开顶级节点
                    self.tree_widget.collapseAll()
                    self.tree_widget.expandToDepth(0)
        finally:
            # 重连前先带 TypeError 守卫 disconnect，防止重复连接导致
            # on_item_changed 双触发、_save_state 泛洪撤销栈
            try:
                self.tree_widget.itemChanged.disconnect()
            except TypeError:
                pass
            self.tree_widget.itemChanged.connect(self.on_item_changed)

    def _add_tree_item(self, parent, node: BOMNode):
        """
        递归添加树节点

        Args:
            parent: 父节点（QTreeWidget 或 QTreeWidgetItem）
            node: BOM 节点
        """
        item = _TreeItem()

        # 设置标志：可编辑、可勾选（备注列支持双击编辑）
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEditable)
        item.setCheckState(0, Qt.Unchecked)

        # 设置列数据（列0是复选框）
        item.setText(1, node.material_id)
        item.setText(2, node.name)
        item.setText(3, node.drawing_no)
        item.setText(4, node.specification)
        # 数量安全格式化：整数不带 .0，空数量（NaN）显示为空串而非崩溃（A4）
        item.setText(5, format_quantity(node.quantity))
        item.setText(6, node.expand_status)
        # 发运主体/发运方式/备注
        item.setText(7, self._get_entity_display_name(node.shipping_entity) if node.shipping_entity else '')
        item.setText(8, self._get_method_display_name(node.shipping_method) if node.shipping_method else '')
        item.setText(9, node.remark if node.remark else '')

        # 设置列flag：可启用、可选中、可勾选、可编辑
        base_flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable | Qt.ItemIsEditable
        item.setFlags(base_flags)

        # 存储节点引用
        item.setData(1, Qt.UserRole, node)

        # 添加到父节点
        if isinstance(parent, QTreeWidget):
            parent.addTopLevelItem(item)
        else:
            parent.addChild(item)

        # 状态显示 + 背景色（添加到树之后，确保parent正确）
        self._update_item_style(item, node)

        # 检查是否有祖先节点设置了"是否展开=否"
        if self._is_node_hidden(node):
            item.setHidden(True)

        # 递归添加子节点
        for child in node.children:
            self._add_tree_item(item, child)

        # 如果"是否展开=否"且不是顶级节点，隐藏展开箭头和所有子节点
        if node.expand_status == '否' and node.level > 0:
            item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)
            self._hide_children(item)

    def _update_item_style(self, item, node) -> bool:
        """
        更新节点的背景色和状态显示

        C7：不再逐列 setBackground，整行背景通过 _TreeItem 的
        BackgroundRole 数据角色返回；仅当文案变化时写状态列。

        Args:
            item: 树节点项
            node: BOM 节点

        Returns:
            整行背景是否发生变化（供调用方决定是否重绘）
        """
        if node.is_shipping_unit:
            status = "发运单元"
            bg = _SHIPPING_BG
        elif node.expand_status == ExpandStatus.NO:
            status = "边界节点"
            bg = _BOUNDARY_BG
        else:
            status = "展开节点"
            bg = _DEFAULT_BG

        # 正常树构建路径全部为 _TreeItem；外部/测试手工构造的普通树项
        # 没有行背景接口时只更新状态文案，不逐列写背景（保持 C7 零写入）
        set_row_background = getattr(item, 'set_row_background', None)
        changed = set_row_background(bg) if set_row_background else False
        if item.text(10) != status:
            item.setText(10, status)
        return changed

    def _is_node_hidden(self, node):
        """
        检查节点是否被隐藏（祖先节点expand_status='否'）

        Args:
            node: BOM 节点

        Returns:
            是否被隐藏
        """
        current = node
        while current.parent:
            if current.parent.expand_status == '否':
                return True
            current = current.parent
        return False

    def _hide_children(self, item):
        """
        隐藏所有子节点

        Args:
            item: 树节点项
        """
        for i in range(item.childCount()):
            child = item.child(i)
            child.setHidden(True)
            # 禁用子节点的编辑和勾选
            child.setFlags(child.flags() & ~Qt.ItemIsEditable & ~Qt.ItemIsUserCheckable)
            self._hide_children(child)

    def _show_children(self, item, recursive=True):
        """
        显示子节点（边界感知）

        Args:
            item: 树节点项
            recursive: 是否递归显示

        边界感知（B9-1）：若某个子节点自身 expand_status='否'，则只恢复该
        子节点本身的可见/可编辑状态，并继续隐藏其所有后代，不再向下展开；
        避免重新展开父节点时把"否"边界之后的深层节点全部暴露或全部遗留隐藏。
        """
        # 恢复展开箭头
        item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        for i in range(item.childCount()):
            child = item.child(i)
            child.setHidden(False)
            # 恢复子节点的交互（包括可编辑）
            base_flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable | Qt.ItemIsEditable
            child.setFlags(base_flags)

            child_node = child.data(1, Qt.UserRole)
            if child_node is not None and child_node.expand_status == '否':
                # 边界节点本身可见/可编辑，但其后代保持隐藏且不可编辑
                if child_node.level > 0:
                    child.setChildIndicatorPolicy(
                        QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)
                self._hide_children(child)
            elif recursive:
                self._show_children(child, recursive=True)

    def _has_children_with_config(self, node):
        """
        检查是否有子孙节点已维护发运配置或展开状态为是

        Args:
            node: BOM 节点

        Returns:
            是否有子孙节点有配置
        """
        for child in node.children:
            if child.shipping_entity or child.shipping_method or child.remark or child.expand_status == '是':
                return True
            if self._has_children_with_config(child):
                return True
        return False

    def _clear_children_config(self, node):
        """
        递归清除所有子孙节点的发运配置和展开状态

        Args:
            node: BOM 节点
        """
        for child in node.children:
            child.shipping_entity = ''
            child.shipping_method = ''
            child.remark = ''
            child.expand_status = '否'
            self._clear_children_config(child)

    def _update_children_display(self, item, _refresh=True):
        """
        递归更新所有子节点的显示

        C7：汇总整行背景变化，在顶层调用一次 viewport().update()，
        避免每层重复重绘，也避免旧背景残留。

        Args:
            item: 树节点项
            _refresh: 是否由本层负责最终重绘（递归内部传 False）

        Returns:
            是否有子节点的整行背景发生变化
        """
        changed = False
        for i in range(item.childCount()):
            child = item.child(i)
            node = child.data(1, Qt.UserRole)
            if node:
                child.setText(7, self._get_entity_display_name(node.shipping_entity) if node.shipping_entity else '')
                child.setText(8, self._get_method_display_name(node.shipping_method) if node.shipping_method else '')
                child.setText(9, node.remark if node.remark else '')
                child.setText(6, node.expand_status)
                if self._update_item_style(child, node):
                    changed = True
                if self._update_children_display(child, _refresh=False):
                    changed = True
        if _refresh and changed:
            self.tree_widget.viewport().update()
        return changed

    def _restore_expand_state(self):
        """恢复树的展开状态：让所有“是否展开=是”的节点可见并展开。

        不能像旧实现那样只在“是”节点上递归：数据中可能存在“祖先否、自身是”
        的组合，祖先为“否”时 _add_tree_item/_hide_children 会隐藏整条后代链，
        若遇到“否”就停止递归，这些“是”节点将永远不会被访问。
        """
        for i in range(self.tree_widget.topLevelItemCount()):
            self._restore_item_expand(self.tree_widget.topLevelItem(i))

    def _restore_item_expand(self, item):
        """递归恢复单个“是”节点；对“否”节点只继续向下查找，不展开其子件。"""
        node = item.data(1, Qt.UserRole)
        if node and node.expand_status == '是':
            # 祖先可能是“否”边界：先把到本节点的路径逐级暴露，否则仍被隐藏
            self._reveal_path_to_item(item)
            # 叶子节点没有子件，避免出现空的展开箭头
            if item.childCount() > 0:
                self._show_children(item)
                self.tree_widget.expandItem(item)

        # 无论当前节点是“是”还是“否”都要继续递归，
        # 才能找到“祖先否、自身是”的节点
        for i in range(item.childCount()):
            self._restore_item_expand(item.child(i))

    def _reveal_path_to_item(self, item):
        """沿祖先链逐级暴露 item 的可见路径。

        与 _show_children 的区别：本函数只恢复“路径上的节点”，不调用
        _show_children(父项)，避免把“否”边界下用户本意隐藏的兄弟节点一并暴露。
        可见性 = 路径节点 setHidden(False) + 祖先 setChildIndicatorPolicy(ShowIndicator)
        并 expandItem，使路径子项真正显示出来。
        """
        chain = []
        cur = item
        while cur is not None:
            chain.append(cur)
            cur = cur.parent()

        # 自顶向下：先保证父项可见、可展开，再处理路径子项
        for cur in reversed(chain):
            cur.setHidden(False)
            # 祖先为“否”时 _hide_children 曾清除可编辑/可勾选标志，一并恢复
            cur.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable |
                         Qt.ItemIsUserCheckable | Qt.ItemIsEditable)
            parent = cur.parent()
            if parent is not None:
                parent.setChildIndicatorPolicy(
                    QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
                self.tree_widget.expandItem(parent)

    def expand_all_children(self, item):
        """
        展开所有子节点

        Args:
            item: 树节点项
        """
        def expand_recursive(item):
            item.setExpanded(True)
            for i in range(item.childCount()):
                expand_recursive(item.child(i))
        expand_recursive(item)

    def collapse_all_children(self, item):
        """
        折叠所有子节点

        Args:
            item: 树节点项
        """
        def collapse_recursive(item):
            for i in range(item.childCount()):
                collapse_recursive(item.child(i))
            item.setExpanded(False)
        collapse_recursive(item)

    def _update_item_remark(self, item, target_node, text):
        """
        递归查找并更新节点的备注显示

        Args:
            item: 树节点项
            target_node: 目标 BOM 节点
            text: 新的备注文本

        Returns:
            是否找到并更新
        """
        node = item.data(1, Qt.UserRole)
        if node and node is target_node:
            item.setText(9, text)
            return True
        for i in range(item.childCount()):
            if self._update_item_remark(item.child(i), target_node, text):
                return True
        return False

    def _uncheck_ancestors(self, item):
        """
        取消指定节点所有祖先的勾选状态

        规则：勾选子节点后，父节点自动取消勾选，避免批量操作时冲突

        Args:
            item: 树节点项
        """
        parent = item.parent()
        while parent:
            if parent.checkState(0) == Qt.Checked:
                parent.setCheckState(0, Qt.Unchecked)
            parent = parent.parent()
