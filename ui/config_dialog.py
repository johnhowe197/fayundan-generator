"""
配置对话框模块

用于编辑BOM节点的发运配置
"""

from PyQt5.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout,
                             QLabel, QLineEdit, QComboBox, QVBoxLayout,
                             QHBoxLayout, QGroupBox, QPushButton, QWidget,
                             QMessageBox)
from PyQt5.QtCore import Qt

from models.bom_node import BOMNode, get_entity_name
from core.entity_config import EntityConfigManager
from core.shipping_sort import normalize_entity_code, normalize_method_code
from core.shipping_validation import validate_config_values
from utils.helpers import format_quantity


class ConfigDialog(QDialog):
    """节点配置对话框"""

    def __init__(self, node: BOMNode, parent=None):
        super().__init__(parent)
        self.node = node
        self.init_ui()

    def init_ui(self):
        """初始化界面"""
        self.setWindowTitle(f'配置 - {self.node.material_id} {self.node.name}')
        self.setFixedSize(450, 400)

        # 主布局
        main_layout = QVBoxLayout()

        # 基本信息组
        info_group = QGroupBox("基本信息")
        info_layout = QFormLayout()

        # 物料号（只读）
        lbl_material = QLabel(self.node.material_id)
        lbl_material.setStyleSheet("font-weight: bold;")
        info_layout.addRow('物料号:', lbl_material)

        # 父物料号（只读）
        lbl_parent = QLabel(self.node.parent_id if self.node.parent_id else '(顶级节点)')
        info_layout.addRow('父物料号:', lbl_parent)

        # 名称（只读）
        lbl_name = QLabel(self.node.name)
        info_layout.addRow('名称:', lbl_name)

        # 数量信息（A4：空数量显示为空串，避免显示 nan）
        info_layout.addRow('自身数量:', QLabel(format_quantity(self.node.quantity)))
        info_layout.addRow('最终数量:', QLabel(format_quantity(self.node.final_quantity)))

        info_group.setLayout(info_layout)
        main_layout.addWidget(info_group)

        # 发运配置组
        config_group = QGroupBox("发运配置")
        config_layout = QFormLayout()

        # 是否展开
        self.combo_expand = QComboBox()
        self.combo_expand.addItems(['是', '否'])
        if self.node.expand_status in ('是', '否'):
            self.combo_expand.setCurrentText(self.node.expand_status)
        else:
            # 空/非法历史值也要显式呈现，避免默认“是”静默改写原值
            label = (f'{self.node.expand_status}（无效）'
                     if self.node.expand_status else '（未设置）')
            self.combo_expand.addItem(label)
            self.combo_expand.setCurrentText(label)
        self.combo_expand.currentTextChanged.connect(self.on_expand_changed)
        config_layout.addRow('是否展开:', self.combo_expand)

        # 发运主体：只允许已定义代码，历史未定义值显示为“未定义”并在确定时拦截
        self._entity_map = EntityConfigManager().get_entity_map()  # {code: "code-name"}
        self._allowed_entities = set(self._entity_map)
        self.combo_entity = QComboBox()
        self.combo_entity.setEditable(False)
        self.combo_entity.addItem('', '')
        for code in sorted(self._entity_map):
            self.combo_entity.addItem(self._entity_map[code], code)
        # C9：历史显示形态（如 01-机头）先规范化为纯代码再选中
        entity_value = normalize_entity_code(self.node.shipping_entity)
        idx = self.combo_entity.findData(entity_value)
        if idx < 0 and entity_value:
            self.combo_entity.addItem(
                f'{entity_value}-未定义', entity_value)
            idx = self.combo_entity.count() - 1
        self.combo_entity.setCurrentIndex(max(idx, 0))
        config_layout.addRow('发运主体:', self.combo_entity)

        # 发运方式
        self.combo_method = QComboBox()
        self.combo_method.addItem('', '')
        for code, label in (('A', 'A-散装'), ('B', 'B-打捆'),
                            ('C', 'C-装箱'), ('D', 'D-特殊')):
            self.combo_method.addItem(label, code)
        # C9：B-打捆 → B、b → B
        method_value = normalize_method_code(self.node.shipping_method)
        idx = self.combo_method.findData(method_value)
        if idx < 0 and method_value:
            self.combo_method.addItem(
                f'{method_value}-无效', method_value)
            idx = self.combo_method.count() - 1
        self.combo_method.setCurrentIndex(max(idx, 0))
        config_layout.addRow('发运方式:', self.combo_method)

        # 备注
        self.edit_remark = QLineEdit(self.node.remark)
        self.edit_remark.setPlaceholderText('可选备注信息')
        config_layout.addRow('备注:', self.edit_remark)

        config_group.setLayout(config_layout)
        main_layout.addWidget(config_group)

        # 快捷设置按钮
        quick_group = QGroupBox("快捷设置")
        quick_layout = QHBoxLayout()

        # 清空配置按钮
        btn_clear = QPushButton('清空配置')
        btn_clear.clicked.connect(self.clear_config)
        quick_layout.addWidget(btn_clear)

        quick_layout.addStretch()

        quick_group.setLayout(quick_layout)
        main_layout.addWidget(quick_group)

        # 按钮组
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        # 自定义按钮样式
        ok_button = buttons.button(QDialogButtonBox.Ok)
        ok_button.setText('确定')
        ok_button.setStyleSheet("background-color: #4CAF50; color: white; padding: 5px 20px;")

        cancel_button = buttons.button(QDialogButtonBox.Cancel)
        cancel_button.setText('取消')

        main_layout.addWidget(buttons)

        self.setLayout(main_layout)

        # 更新UI状态
        self.on_expand_changed(self.combo_expand.currentText())

    def on_expand_changed(self, text):
        """是否展开状态改变"""
        is_expand = (text == '是')

        # 如果选择"是"，禁用发运配置
        self.combo_entity.setEnabled(not is_expand)
        self.combo_method.setEnabled(not is_expand)
        self.edit_remark.setEnabled(not is_expand)

        # 如果选择"是"，清空发运配置（含备注，避免残留备注与节点语义不一致）
        if is_expand:
            self.combo_entity.setCurrentIndex(0)
            self.combo_method.setCurrentIndex(0)
            self.edit_remark.clear()

    def clear_config(self):
        """清空配置：叶子不能置“是”，统一置“否”"""
        target = '是' if self.node.children else '否'
        self.combo_expand.setCurrentText(target)
        self.combo_entity.setCurrentIndex(0)
        self.combo_method.setCurrentIndex(0)
        self.edit_remark.clear()

    def accept(self):
        """确认保存（先校验，通过后才写节点）"""
        expand = self.combo_expand.currentText()
        if expand == '是':
            entity, method, remark = '', '', ''
        else:
            entity = self.combo_entity.currentData() or ''
            # 方式统一大写，兼容历史小写值；非法值交由下方校验拦截
            method = self.combo_method.currentData() or ''
            remark = self.edit_remark.text()

        # C9：写入前规范化为纯代码（历史显示形态 01-机头 / B-打捆）
        entity = normalize_entity_code(entity)
        method = normalize_method_code(method)

        errors, _warnings = validate_config_values(
            expand, bool(self.node.children), entity, method, remark,
            allowed_entities=self._allowed_entities, require_complete=False)
        if errors:
            QMessageBox.warning(self, '配置无效', '\n'.join(errors))
            text = ' '.join(errors)
            if '是否展开' in text:
                self.combo_expand.setFocus()
            elif '发运主体' in text:
                self.combo_entity.setFocus()
            elif '发运方式' in text:
                self.combo_method.setFocus()
            return                       # 不写节点、不 calculate、不 accept

        # 更新节点配置
        self.node.expand_status = expand
        self.node.shipping_entity = entity
        self.node.shipping_method = method
        self.node.remark = remark

        # 重新计算最终数量
        self.node.calculate_final_quantity()

        super().accept()
