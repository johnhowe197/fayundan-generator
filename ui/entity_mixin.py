"""
发运主体定义 UI Mixin

提供发运主体定义的查看、编辑、预设管理等界面功能
"""

from pathlib import Path

from PyQt5.QtWidgets import (QDialog, QTableWidget, QTableWidgetItem,
                             QHeaderView, QMessageBox, QFileDialog,
                             QComboBox, QLabel, QPushButton, QHBoxLayout,
                             QVBoxLayout, QGroupBox, QInputDialog)
from PyQt5.QtGui import QColor
from PyQt5.QtCore import Qt

from core.bom_parser import read_csv_any_encoding
from core.entity_config import EntityConfigManager
from core.exporter import sanitize_formula_text
from core.shipping_validation import entity_code_error
from utils.helpers import ensure_suffix


def _cell_text(value) -> str:
    """安全读取单元格文本：None/NaN/'nan'/'None'/'null'/空白 → 空字符串"""
    if value is None:
        return ''
    try:
        if value != value:  # NaN
            return ''
    except Exception:
        pass
    s = str(value).strip()
    return '' if s in ('', 'nan', 'NaN', 'None', 'null') else s


def _entity_code(value) -> str:
    """规范化发运主体代码：1.0/1 → '01'，'01' 保持，98 → '98'，非数字原样"""
    s = _cell_text(value)
    if not s:
        return ''
    # 数值型读入：1.0 → 1
    if s.endswith('.0'):
        head = s[:-2]
        if head.lstrip('+-').isdigit():
            s = head
    if s.isdigit():
        return s.zfill(2)
    return s


def _strip_formula_prefix(text):
    """剥离 sanitize_formula_text 导出时为防公式注入加的单个前导单引号

    仅当形如 '= / '+ / '- / '@（单引号 + 公式触发符）时剥离，
    避免误伤用户真实以单引号开头的文本。
    """
    if len(text) >= 2 and text[0] == "'" and text[1] in '=+-@':
        return text[1:]
    return text


def _duplicate_codes(codes):
    """返回重复出现的代码列表（保持首次重复出现的顺序，天然去重）"""
    seen = set()
    dups = []
    for code in codes:
        if code in seen:
            if code not in dups:
                dups.append(code)
        else:
            seen.add(code)
    return dups


def _collect_entity_rows(table):
    """从发运主体定义表格收集行并检测重复代码

    跳过代码为空的行。代码先经 _entity_code 规范化（1.0→01），
    因此规范化后重复（如 01 与 1.0）也会被判为重复。

    Args:
        table: QTableWidget，列为 代码/名称/说明

    Returns:
        (rows, duplicate_codes)：
        - rows: [(code, name, desc), ...]（保持表格行序）
        - duplicate_codes: 重复代码列表；无重复时为空列表
    """
    rows = []
    for row in range(table.rowCount()):
        code = _entity_code(table.item(row, 0).text() if table.item(row, 0) else '')
        if not code:
            continue
        name = _cell_text(table.item(row, 1).text() if table.item(row, 1) else '')
        desc = _cell_text(table.item(row, 2).text() if table.item(row, 2) else '')
        rows.append((code, name, desc))
    dups = _duplicate_codes([code for code, _, _ in rows])
    return rows, dups


class EntityMixin:
    """发运主体定义 UI Mixin"""

    def show_entity_definition(self):
        """显示发运主体定义对话框"""
        dialog = QDialog(self)
        dialog.setWindowTitle('发运主体定义')
        dialog.setFixedSize(700, 640)

        layout = QVBoxLayout()

        # 预设选择区域
        preset_group = QGroupBox("预设配置")
        preset_layout = QVBoxLayout()

        preset_row1 = QHBoxLayout()
        preset_label = QLabel('选择预设:')
        preset_row1.addWidget(preset_label)

        preset_combo = QComboBox()
        preset_combo.setMinimumWidth(200)

        entity_mgr = EntityConfigManager()

        # 配置读取失败提示（A8）：损坏/结构异常的文件已被备份并使用默认值，
        # 必须让用户知道，避免误以为配置正常而覆盖保存
        entity_mgr.load_definitions()
        def_error = entity_mgr.last_load_error
        entity_mgr.load_presets()
        preset_error = entity_mgr.last_load_error
        if def_error or preset_error:
            QMessageBox.warning(
                self, '配置读取警告',
                '\n\n'.join(e for e in (def_error, preset_error) if e))

        preset_names = entity_mgr.get_preset_names()
        preset_combo.addItems(preset_names)

        current_preset = entity_mgr.get_current_preset_name()
        index = preset_combo.findText(current_preset)
        if index >= 0:
            preset_combo.setCurrentIndex(index)

        preset_row1.addWidget(preset_combo)

        preset_combo.currentTextChanged.connect(lambda name: self._load_preset_to_table(name, table) if name else None)

        btn_save_preset = QPushButton('保存为预设')
        btn_save_preset.setStyleSheet("background-color: #2196F3; color: white;")
        btn_save_preset.clicked.connect(lambda: self._save_table_as_preset(preset_combo.currentText(), table, preset_combo))
        preset_row1.addWidget(btn_save_preset)

        preset_layout.addLayout(preset_row1)

        preset_row2 = QHBoxLayout()
        btn_new_preset = QPushButton('新建预设')
        btn_new_preset.clicked.connect(lambda: self._create_new_preset(preset_combo))
        preset_row2.addWidget(btn_new_preset)

        btn_delete_preset = QPushButton('删除预设')
        btn_delete_preset.clicked.connect(lambda: self._delete_preset(preset_combo))
        preset_row2.addWidget(btn_delete_preset)

        btn_reset_preset = QPushButton('重置预设')
        btn_reset_preset.clicked.connect(lambda: self._reset_presets(preset_combo))
        preset_row2.addWidget(btn_reset_preset)

        btn_set_current = QPushButton('置为当前')
        btn_set_current.setStyleSheet("background-color: #FF9800; color: white; font-weight: bold;")
        btn_set_current.setToolTip('将当前选择的预设设置为全局默认配置')
        btn_set_current.clicked.connect(lambda: self._set_current_preset(preset_combo.currentText()))
        preset_row2.addWidget(btn_set_current)

        preset_row2.addStretch()
        preset_layout.addLayout(preset_row2)

        preset_row3 = QHBoxLayout()
        btn_sync_builtin = QPushButton('同步内置预设')
        btn_sync_builtin.setToolTip('与安装包内置的新版预设无损合并（保留本地修改，冲突可另存副本）')
        btn_sync_builtin.clicked.connect(lambda: self._sync_builtin_presets(preset_combo, table))
        preset_row3.addWidget(btn_sync_builtin)

        btn_export_presets = QPushButton('导出预设包')
        btn_export_presets.setToolTip('导出全部发运预设为 JSON 包，便于备份或发给同事共享')
        btn_export_presets.clicked.connect(lambda: self._export_presets_bundle())
        preset_row3.addWidget(btn_export_presets)

        btn_import_presets = QPushButton('导入预设包（合并）')
        btn_import_presets.setToolTip('导入外部预设包并无损合并（不覆盖已修改项，冲突可选保留/副本/覆盖）')
        btn_import_presets.clicked.connect(lambda: self._import_presets_bundle(preset_combo, table))
        preset_row3.addWidget(btn_import_presets)

        preset_row3.addStretch()
        preset_layout.addLayout(preset_row3)

        preset_group.setLayout(preset_layout)
        layout.addWidget(preset_group)

        # 说明标签
        info_label = QLabel('发运主体定义列表（可编辑、新增、导出/导入模板）:')
        layout.addWidget(info_label)

        # 按钮栏
        btn_layout = QHBoxLayout()

        btn_add = QPushButton('新增行')
        btn_add.clicked.connect(lambda: self._add_entity_row(table))
        btn_layout.addWidget(btn_add)

        btn_delete = QPushButton('删除选中行')
        btn_delete.clicked.connect(lambda: self._delete_entity_row(table))
        btn_layout.addWidget(btn_delete)

        btn_move_up = QPushButton('↑ 上移')
        btn_move_up.setToolTip('将选中行上移一位')
        btn_move_up.clicked.connect(lambda: self._move_entity_row(table, -1))
        btn_layout.addWidget(btn_move_up)

        btn_move_down = QPushButton('↓ 下移')
        btn_move_down.setToolTip('将选中行下移一位')
        btn_move_down.clicked.connect(lambda: self._move_entity_row(table, 1))
        btn_layout.addWidget(btn_move_down)

        btn_layout.addStretch()

        btn_export = QPushButton('导出模板')
        btn_export.clicked.connect(lambda: self._export_entity_template(table))
        btn_layout.addWidget(btn_export)

        btn_import = QPushButton('导入模板')
        btn_import.clicked.connect(lambda: self._import_entity_template(table))
        btn_layout.addWidget(btn_import)

        btn_export_json = QPushButton('导出 JSON')
        btn_export_json.setToolTip('导出为与 config/entity_definition.json 同构的 JSON（备份/迁移/手工编辑）')
        btn_export_json.clicked.connect(lambda: self._export_entity_json(table))
        btn_layout.addWidget(btn_export_json)

        btn_import_json = QPushButton('导入 JSON')
        btn_import_json.setToolTip('从 JSON 导入发运主体定义')
        btn_import_json.clicked.connect(lambda: self._import_entity_json(table))
        btn_layout.addWidget(btn_import_json)

        layout.addLayout(btn_layout)

        # 表格
        table = QTableWidget()
        table.setColumnCount(3)
        table.setHorizontalHeaderLabels(['代码', '名称', '说明'])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setEditTriggers(QTableWidget.DoubleClicked | QTableWidget.SelectedClicked)

        # 表格初始内容应与下拉框（当前预设）一致：优先加载当前预设，
        # 无当前预设时回退到全局发运主体定义（修复：重开对话框时
        # 下拉框已是"转载机"但明细仍显示全局默认定义的"不同步"问题）
        preset = entity_mgr.get_preset(current_preset) if current_preset else None
        if preset:
            entities = [(code, name, '')
                        for code, name
                        in EntityConfigManager._ensure_locked_codes(preset.get('entities', {})).items()]
        else:
            entities = entity_mgr.load_definitions()

        def sort_key(item):
            code = item[0]
            if code == '00':
                return (2, 0)
            # 非数字代码（用户自定义）排在数字代码之后、'00'之前，
            # 避免 int(code) 对非数字抛 ValueError 导致对话框崩溃
            if str(code).isdigit():
                return (0, int(code))
            return (1, str(code))
        entities = sorted(entities, key=sort_key)

        locked_codes = EntityConfigManager.LOCKED_CODES

        table.setRowCount(len(entities))
        for i, (code, name, desc) in enumerate(entities):
            item_code = QTableWidgetItem(code)
            item_name = QTableWidgetItem(name)
            item_desc = QTableWidgetItem(desc)
            if code in locked_codes:
                for item in [item_code, item_name, item_desc]:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                    item.setBackground(QColor(240, 240, 240))
            table.setItem(i, 0, item_code)
            table.setItem(i, 1, item_name)
            table.setItem(i, 2, item_desc)

        layout.addWidget(table)

        # 底部按钮栏
        bottom_layout = QHBoxLayout()

        btn_close = QPushButton('关闭')
        btn_close.clicked.connect(dialog.close)
        bottom_layout.addWidget(btn_close)

        bottom_layout.addStretch()

        btn_save = QPushButton('保存')
        btn_save.setStyleSheet("background-color: #4CAF50; color: white; font-weight: bold;")
        btn_save.clicked.connect(lambda: self._save_entity_definition(table, dialog))
        bottom_layout.addWidget(btn_save)

        layout.addLayout(bottom_layout)

        dialog.setLayout(layout)
        dialog.exec_()

    def _load_entity_definitions(self):
        """从配置文件加载发运主体定义"""
        entity_mgr = EntityConfigManager()
        return entity_mgr.load_definitions()

    def _save_entity_definition(self, table, dialog):
        """保存发运主体定义"""
        try:
            entities, dups = _collect_entity_rows(table)

            # 唯一性拦截：新增行填入已存在（含锁定）代码时，若继续保存，
            # 靠后的新行会覆盖靠前的固定定义（表现为固定行名称被冲掉）。
            if dups:
                QMessageBox.warning(
                    self, '提示',
                    '以下发运主体代码重复，未保存（固定定义不会被覆盖）：\n'
                    f'{"、".join(dups)}\n\n请修改为唯一代码后再保存。')
                return

            # P2-03：代码本身不得含 '-'（与“代码-名称”显示形式冲突）
            bad = [entity_code_error(c) for c, _, _ in entities
                   if entity_code_error(c)]
            if bad:
                QMessageBox.warning(
                    self, '提示', '以下定义无法保存：\n' + '\n'.join(bad))
                return

            entity_mgr = EntityConfigManager()

            # 保存到全局定义文件。必须检查返回值：写入失败（如程序所在目录
            # 不可写）时绝不能谎报成功，否则用户看到"已保存"、重开程序后丢失
            if not entity_mgr.save_definitions(entities):
                QMessageBox.critical(self, '保存失败',
                    '发运主体定义未能写入磁盘！\n\n'
                    f'{entity_mgr.last_error}\n\n'
                    f'配置目录：{entity_mgr.config_dir}\n'
                    '请确认程序所在文件夹对当前用户可写（建议把整个程序文件夹'
                    '放到桌面或 D 盘等位置，勿放在 C:\\Program Files 等受保护目录），'
                    '处理后重新点击"保存"。详细信息见 error.log。')
                return

            # 同时更新当前预设（如果存在）
            current_preset = entity_mgr.get_current_preset_name()
            if current_preset:
                entities_dict = {code: name for code, name, desc in entities}
                if not entity_mgr.save_preset(current_preset, entities_dict):
                    QMessageBox.critical(self, '保存失败',
                        f'发运主体定义已保存，但预设 "{current_preset}" 写入失败！\n\n'
                        f'{entity_mgr.last_error}\n\n详细信息见 error.log。')
                    return

            # 更新实体名称映射缓存
            EntityConfigManager.update_entity_name_map(entities)

            # 更新全局实体映射
            self.entity_map = {}
            for code, name, desc in entities:
                self.entity_map[code] = f'{code}-{name}'

            # 刷新发运主体下拉框选项
            if hasattr(self, 'entity_delegate'):
                new_items = [''] + [self._get_entity_display_name(e) for e in self._get_all_entity_codes()]
                self.entity_delegate.items = new_items
                self.tree_widget.setItemDelegateForColumn(7, self.entity_delegate)

            self.refresh_tree(preserve_expand_state=True)

            QMessageBox.information(self, '成功', f'发运主体定义已保存！\n\n共 {len(entities)} 条记录')
            dialog.close()

        except Exception as e:
            QMessageBox.critical(self, '错误', f'保存失败:\n{str(e)}')

    def _load_preset_to_table(self, preset_name, table):
        """加载预设到表格"""
        try:
            entity_mgr = EntityConfigManager()
            preset = entity_mgr.get_preset(preset_name)

            if not preset:
                QMessageBox.warning(self, '警告', f'预设 "{preset_name}" 不存在！')
                return

            entities_dict = preset.get('entities', {})
            # 确保锁定代码存在（兼容旧配置文件）
            entities_dict = EntityConfigManager._ensure_locked_codes(entities_dict)

            table.setRowCount(0)

            locked_codes = EntityConfigManager.LOCKED_CODES

            def sort_key(item):
                code = item[0]
                if code == '00':
                    return (2, 0)
                # 非数字代码（用户自定义）排在数字代码之后、'00'之前，避免 int() 崩溃
                if str(code).isdigit():
                    return (0, int(code))
                return (1, str(code))

            sorted_entities = sorted(entities_dict.items(), key=sort_key)

            row = 0
            for code, name in sorted_entities:
                table.insertRow(row)
                item_code = QTableWidgetItem(code)
                item_name = QTableWidgetItem(name)
                item_desc = QTableWidgetItem('')
                if code in locked_codes:
                    for item in [item_code, item_name, item_desc]:
                        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                        item.setBackground(QColor(240, 240, 240))
                table.setItem(row, 0, item_code)
                table.setItem(row, 1, item_name)
                table.setItem(row, 2, item_desc)
                row += 1

            entity_mgr.set_current_preset(preset_name)

            QMessageBox.information(self, '成功', f'已加载预设 "{preset_name}"\n\n共 {row} 条记录')

        except Exception as e:
            QMessageBox.critical(self, '错误', f'加载预设失败:\n{str(e)}')

    def _save_table_as_preset(self, preset_name, table, preset_combo=None):
        """将表格保存为预设"""
        try:
            preset_name, ok = QInputDialog.getText(self, '保存预设',
                '请输入预设名称:', text=preset_name or '')
            if not ok:          # 用户主动取消：按惯例静默
                return
            preset_name = preset_name.strip()
            if not preset_name:  # 点了确定但名称为空：明确提示，避免"以为保存了"
                QMessageBox.warning(self, '警告', '预设名称不能为空！')
                return

            rows, dups = _collect_entity_rows(table)

            # 唯一性拦截：与「保存」一致，避免重复代码导致后行覆盖前行
            if dups:
                QMessageBox.warning(
                    self, '提示',
                    '以下发运主体代码重复，未保存（固定定义不会被覆盖）：\n'
                    f'{"、".join(dups)}\n\n请修改为唯一代码后再保存。')
                return

            entities_dict = {code: name for code, name, _ in rows}

            if not entities_dict:
                QMessageBox.warning(self, '警告', '表格中没有发运主体定义！')
                return

            # P2-03：代码本身不得含 '-'，避免保存不可用的配置
            bad = [entity_code_error(c) for c in entities_dict
                   if entity_code_error(c)]
            if bad:
                QMessageBox.warning(
                    self, '提示', '以下定义无法保存：\n' + '\n'.join(bad))
                return

            entity_mgr = EntityConfigManager()
            existing = entity_mgr.get_preset(preset_name)

            if existing:
                reply = QMessageBox.question(
                    self, '确认覆盖',
                    f'预设 "{preset_name}" 已存在，是否覆盖？',
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No
                )
                if reply != QMessageBox.Yes:
                    return

            if entity_mgr.save_preset(preset_name, entities_dict):
                if preset_combo:
                    preset_combo.blockSignals(True)
                    preset_combo.clear()
                    preset_combo.addItems(entity_mgr.get_preset_names())
                    preset_combo.setCurrentText(preset_name)
                    preset_combo.blockSignals(False)
                QMessageBox.information(self, '成功', f'已将当前配置保存为预设 "{preset_name}"')
            else:
                QMessageBox.critical(self, '错误',
                    f'保存预设失败！\n\n{entity_mgr.last_error}\n\n'
                    '请确认程序所在文件夹可写，详细信息见 error.log。')

        except Exception as e:
            QMessageBox.critical(self, '错误', f'保存预设失败:\n{str(e)}')

    def _create_new_preset(self, preset_combo):
        """创建新预设"""
        preset_name, ok = QInputDialog.getText(self, '创建新预设', '请输入新预设的名称:')
        if not ok:          # 用户主动取消：按惯例静默
            return
        preset_name = preset_name.strip()
        if not preset_name:  # 点了确定但名称为空：明确提示，避免"以为保存了"
            QMessageBox.warning(self, '警告', '预设名称不能为空！')
            return

        entity_mgr = EntityConfigManager()
        if entity_mgr.create_preset(preset_name):
            # 恢复 blockSignals 修复中被一并切断的"新建即激活"语义：
            # 新预设立即成为当前预设，随后"保存"才会把表格内容写入该预设
            if not entity_mgr.set_current_preset(preset_name):
                QMessageBox.warning(self, '警告',
                    f'预设已创建，但设为当前预设失败：{entity_mgr.last_error}')
            # blockSignals 防止刷新下拉时 currentTextChanged 触发
            # _load_preset_to_table 覆盖表格中未保存的编辑
            preset_combo.blockSignals(True)
            preset_combo.clear()
            preset_combo.addItems(entity_mgr.get_preset_names())
            preset_combo.setCurrentText(preset_name)
            preset_combo.blockSignals(False)
            QMessageBox.information(self, '成功',
                f'已创建新预设 "{preset_name}" 并设为当前预设。\n编辑表格后点击「保存」即可将内容写入该预设。')
        elif entity_mgr.get_preset(preset_name) is not None:
            QMessageBox.warning(self, '警告', f'预设 "{preset_name}" 已存在！')
        else:
            QMessageBox.critical(self, '错误',
                f'创建预设失败（未能写入磁盘）！\n\n{entity_mgr.last_error}\n\n'
                '请确认程序所在文件夹可写，详细信息见 error.log。')

    def _delete_preset(self, preset_combo):
        """删除预设"""
        preset_name = preset_combo.currentText()
        if not preset_name:
            QMessageBox.warning(self, '警告', '请先选择一个预设！')
            return

        entity_mgr = EntityConfigManager()
        preset_names = entity_mgr.get_preset_names()

        if len(preset_names) <= 1:
            QMessageBox.warning(self, '警告', '至少需要保留一个预设！')
            return

        reply = QMessageBox.question(
            self, '确认删除',
            f'确定要删除预设 "{preset_name}" 吗？',
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )

        if reply != QMessageBox.Yes:
            return

        if entity_mgr.delete_preset(preset_name):
            # blockSignals 防止刷新下拉时 currentTextChanged 触发
            # _load_preset_to_table 覆盖表格中未保存的编辑（删除后
            # setCurrentText 的名称可能已不在列表中，附带警告弹窗）
            preset_combo.blockSignals(True)
            preset_combo.clear()
            preset_combo.addItems(entity_mgr.get_preset_names())
            current = entity_mgr.get_current_preset_name()
            if current:
                preset_combo.setCurrentText(current)
            preset_combo.blockSignals(False)
            QMessageBox.information(self, '成功', f'已删除预设 "{preset_name}"')

    def _reset_presets(self, preset_combo):
        """重置预设到默认值"""
        reply = QMessageBox.question(
            self, '确认重置',
            '确定要将所有预设重置为默认值吗？此操作不可撤销！',
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )

        if reply != QMessageBox.Yes:
            return

        entity_mgr = EntityConfigManager()
        if entity_mgr.reset_presets():
            # blockSignals 防止刷新下拉时 currentTextChanged 触发
            # _load_preset_to_table 覆盖表格中未保存的编辑（重置后必须让
            # 下拉与文件一致，否则残留陈旧预设名，切换时会报"预设不存在"）
            preset_combo.blockSignals(True)
            preset_combo.clear()
            preset_combo.addItems(entity_mgr.get_preset_names())
            preset_combo.setCurrentText(entity_mgr.get_current_preset_name())
            preset_combo.blockSignals(False)
            QMessageBox.information(self, '成功', '已重置为默认预设配置')
        else:
            QMessageBox.critical(self, '错误', '重置失败！')

    def _set_current_preset(self, preset_name):
        """将指定预设设置为全局当前预设"""
        if not preset_name:
            QMessageBox.warning(self, '警告', '请先选择一个预设！')
            return

        entity_mgr = EntityConfigManager()
        if entity_mgr.set_current_preset(preset_name):
            QMessageBox.information(self, '成功',
                f'已将预设 "{preset_name}" 设置为全局当前配置。\n\n'
                f'后续新建节点将默认使用此预设的发运主体定义。')
        else:
            QMessageBox.critical(self, '错误', '设置失败！')

    @staticmethod
    def _format_merge_report(report: dict) -> str:
        """将预设合并报告格式化为可读的中文摘要"""
        lines = []
        added = report.get('added_presets') or []
        updated = report.get('updated_presets') or {}
        copied = report.get('copied_presets') or {}
        overwritten = report.get('overwritten_presets') or []
        conflicts = report.get('conflicts') or []

        if added:
            lines.append(f'• 新增预设（{len(added)} 套）：{"、".join(added)}')
        if updated:
            parts = [f'{k}（+{len(v)}项）' for k, v in updated.items()]
            lines.append(f'• 补齐缺失代码：{"、".join(parts)}')
        if copied:
            parts = [f'{k} → {v}' for k, v in copied.items()]
            lines.append(f'• 冲突预设另存副本：{"、".join(parts)}')
        if overwritten:
            lines.append(f'• 已覆盖同名预设：{"、".join(overwritten)}')
        if conflicts and not overwritten:
            lines.append(f'• 检测到 {len(conflicts)} 项名称与本地不同（已保留你的本地修改）')
        if not lines:
            lines.append('• 本地预设已是最新，无需变更。')
        return '\n'.join(lines)

    def _refresh_preset_combo_and_table(self, entity_mgr, preset_combo, table):
        """合并完成后刷新下拉框与当前表格显示（保持当前选中预设）"""
        selected = preset_combo.currentText()
        names = entity_mgr.get_preset_names()
        preset_combo.blockSignals(True)
        preset_combo.clear()
        preset_combo.addItems(names)
        target = selected if selected in names else entity_mgr.get_current_preset_name()
        if target in names:
            preset_combo.setCurrentText(target)
        preset_combo.blockSignals(False)
        if preset_combo.currentText():
            self._load_preset_to_table(preset_combo.currentText(), table)

    def _choose_preset_merge_mode(self, title: str, preview_report: dict, allow_overwrite: bool = False):
        """当存在名称冲突时弹出清晰选择，返回合并模式或 None（取消）"""
        conflicts = preview_report.get('conflicts') or []
        if not conflicts:
            return 'safe'

        samples = '\n'.join(
            f"  - [{c['preset']}] 代码 {c['code']}：本地「{c['local_name']}」 vs 新版「{c['incoming_name']}」"
            for c in conflicts[:6]
        )
        if len(conflicts) > 6:
            samples += f'\n  … 等共 {len(conflicts)} 项差异'

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle(title)
        box.setText(
            f'检测到 {len(conflicts)} 项发运主体名称与本地修改不同：\n\n'
            f'{samples}\n\n'
            '请选择合并方式（推荐“安全合并”，不会覆盖你改过的配置）：'
        )
        btn_safe = box.addButton('安全合并（保留本地）', QMessageBox.AcceptRole)
        btn_copy = box.addButton('冲突另存为副本', QMessageBox.ActionRole)
        btn_over = box.addButton('覆盖同名预设', QMessageBox.DestructiveRole) if allow_overwrite else None
        btn_cancel = box.addButton('取消', QMessageBox.RejectRole)
        box.setDefaultButton(btn_safe)
        box.setEscapeButton(btn_cancel)
        box.exec_()

        clicked = box.clickedButton()
        if clicked == btn_safe:
            return 'safe'
        if clicked == btn_copy:
            return 'copy_conflicts'
        if btn_over is not None and clicked == btn_over:
            return 'overwrite_matched'
        return None

    def _sync_builtin_presets(self, preset_combo, table):
        """手动同步内置预设（无损合并 / 冲突另存副本）"""
        entity_mgr = EntityConfigManager()
        preview, builtin_ver, err = entity_mgr.preview_builtin_preset_diff()
        if err or preview is None:
            QMessageBox.warning(self, '同步内置预设', err or '无法读取内置预设')
            return

        if not preview['changed'] and not preview['conflicts']:
            QMessageBox.information(
                self, '同步内置预设',
                f'当前本地预设已包含内置版本（v{builtin_ver}）的全部预设与代码，无需更新。')
            return

        mode = self._choose_preset_merge_mode(
            f'同步内置预设（v{builtin_ver}）', preview, allow_overwrite=True)
        if not mode:
            return

        report = entity_mgr.merge_builtin_presets(mode=mode, force=True)
        if not report.get('saved', True):
            QMessageBox.critical(
                self, '同步失败',
                f'保存合并后的预设失败：\n{report.get("error", "")}')
            return

        self._refresh_preset_combo_and_table(entity_mgr, preset_combo, table)
        QMessageBox.information(
            self, '同步完成',
            f'内置预设（v{builtin_ver}）同步完成：\n\n'
            f'{self._format_merge_report(report)}')

    def _export_presets_bundle(self):
        """导出全部发运预设为标准 JSON 预设包"""
        from PyQt5.QtWidgets import QFileDialog
        from utils.helpers import ensure_suffix

        file_path, _ = QFileDialog.getSaveFileName(
            self, '导出发运预设包', 'shipping_presets.json', 'JSON文件 (*.json)'
        )
        if not file_path:
            return
        try:
            file_path = ensure_suffix(file_path, '.json')
        except ValueError as e:
            QMessageBox.warning(self, '路径无效', str(e))
            return

        entity_mgr = EntityConfigManager()
        if entity_mgr.export_presets_bundle(file_path):
            QMessageBox.information(
                self, '导出成功',
                f'已将全部发运预设导出到：\n{file_path}\n\n'
                '可将此文件发给同事，通过“导入预设包（合并）”无损升级。')
        else:
            QMessageBox.critical(self, '导出失败', entity_mgr.last_error or '导出预设包失败！')

    def _import_presets_bundle(self, preset_combo, table):
        """导入外部预设包并无损合并到本地预设"""
        from PyQt5.QtWidgets import QFileDialog

        file_path, _ = QFileDialog.getOpenFileName(
            self, '导入发运预设包（合并）', '', 'JSON文件 (*.json);;所有文件 (*)'
        )
        if not file_path:
            return

        entity_mgr = EntityConfigManager()
        preview, err = entity_mgr.preview_import_presets_bundle(file_path)
        if err or preview is None:
            QMessageBox.warning(self, '导入失败', err or '无法读取预设包文件')
            return

        if not preview['changed'] and not preview['conflicts']:
            QMessageBox.information(
                self, '导入预设包',
                '该预设包中的所有预设与代码在本地均已存在且一致，无需合并。')
            return

        mode = self._choose_preset_merge_mode(
            '导入预设包（合并）', preview, allow_overwrite=True)
        if not mode:
            return

        ok, report, err = entity_mgr.import_presets_bundle(file_path, mode=mode)
        if not ok:
            QMessageBox.critical(self, '导入失败', err or '导入预设包失败！')
            return

        self._refresh_preset_combo_and_table(entity_mgr, preset_combo, table)
        QMessageBox.information(
            self, '合并导入成功',
            f'预设包已合并完成：\n\n{self._format_merge_report(report)}')

    def _move_entity_row(self, table, direction):
        """移动表格行"""
        current_row = table.currentRow()
        if current_row < 0:
            QMessageBox.warning(self, '警告', '请先选中一行！')
            return

        target_row = current_row + direction
        if target_row < 0 or target_row >= table.rowCount():
            return

        # 交换整格 item（takeItem 取出后放回对侧），而不是复制文本新建 item：
        # 新建 QTableWidgetItem 会丢失锁定行的“不可编辑/灰底”属性，导致
        # 固定定义被移动后变成可编辑（历史缺陷）。
        for col in range(table.columnCount()):
            current_item = table.takeItem(current_row, col)
            target_item = table.takeItem(target_row, col)
            if target_item is not None:
                table.setItem(current_row, col, target_item)
            if current_item is not None:
                table.setItem(target_row, col, current_item)

        table.selectRow(target_row)

    def _add_entity_row(self, table):
        """新增发运主体行"""
        row_count = table.rowCount()
        table.insertRow(row_count)
        table.setItem(row_count, 0, QTableWidgetItem(''))
        table.setItem(row_count, 1, QTableWidgetItem(''))
        table.setItem(row_count, 2, QTableWidgetItem(''))
        table.selectRow(row_count)

    def _delete_entity_row(self, table):
        """删除选中的行"""
        selected_rows = table.selectionModel().selectedRows()
        if not selected_rows:
            QMessageBox.warning(self, '警告', '请先选择要删除的行！')
            return

        locked_codes = EntityConfigManager.LOCKED_CODES

        entities_to_delete = []
        for index in selected_rows:
            code = table.item(index.row(), 0).text() if table.item(index.row(), 0) else ''
            if code in locked_codes:
                QMessageBox.warning(self, '警告', f'发运主体 {code} 是系统固定定义，不可删除！')
                return
            if code:
                entities_to_delete.append(code)

        # 检查是否有物料在使用
        used_entities = []
        for node in self.tree_builder.all_nodes:
            if node.shipping_entity:
                entity_code = node.shipping_entity.split('-')[0] if '-' in node.shipping_entity else node.shipping_entity
                if entity_code in entities_to_delete:
                    used_entities.append(f"{node.material_id} - {node.name}")

        if used_entities:
            msg = f"以下发运主体正在被物料使用，无法删除：\n\n"
            for entity_code in entities_to_delete:
                msg += f"• {entity_code}: 被 {len(used_entities)} 个物料使用\n"
            msg += f"\n正在使用的物料（前10个）：\n"
            for item in used_entities[:10]:
                msg += f"  • {item}\n"
            if len(used_entities) > 10:
                msg += f"  ... 还有 {len(used_entities) - 10} 个\n"
            QMessageBox.warning(self, '无法删除', msg)
            return

        reply = QMessageBox.question(
            self, '确认删除',
            f'确定要删除选中的 {len(selected_rows)} 行吗？',
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )

        if reply == QMessageBox.Yes:
            for index in sorted(selected_rows, reverse=True):
                table.removeRow(index.row())

    def _export_entity_template(self, table):
        """导出发运主体模板"""
        import pandas as pd

        file_path, selected_filter = QFileDialog.getSaveFileName(
            self, '导出发运主体模板', '发运主体模板.xlsx',
            'Excel文件 (*.xlsx);;CSV文件 (*.csv)'
        )

        if file_path:
            try:
                # C5：手输的可识别后缀优先（Q8），否则按当前筛选器补全/替换后缀；
                # 后缀计算与补全整体移入 try，病理路径走“导出失败”
                target_suffix = (
                    '.csv' if 'csv' in (selected_filter or '').lower() else '.xlsx')
                current_suffix = Path(file_path).suffix.lower()
                if current_suffix == '.csv':
                    target_suffix = '.csv'
                elif current_suffix in ('.xlsx', '.xls'):
                    target_suffix = '.xlsx'
                file_path = ensure_suffix(file_path, target_suffix)

                # 一次性收集原始文本（保留前导零/等号原文）
                rows = []
                for row in range(table.rowCount()):
                    code = table.item(row, 0).text() if table.item(row, 0) else ''
                    name = table.item(row, 1).text() if table.item(row, 1) else ''
                    desc = table.item(row, 2).text() if table.item(row, 2) else ''
                    rows.append((code, name, desc))

                if Path(file_path).suffix.lower() == '.csv':
                    # CSV：复用公式转义（= + - @ 开头加前导单引号）
                    data = [{'代码': sanitize_formula_text(code),
                             '名称': sanitize_formula_text(name),
                             '说明': sanitize_formula_text(desc)}
                            for code, name, desc in rows]
                    df = pd.DataFrame(data, columns=['代码', '名称', '说明'])
                    df.to_csv(file_path, index=False, encoding='utf-8-sig')
                else:
                    # Excel：openpyxl 直写并强制字符串类型，禁止公式识别；
                    # 不加前导单引号，与 B6 Excel 口径一致
                    from openpyxl import Workbook
                    wb = Workbook()
                    ws = wb.active
                    ws.title = '发运主体'
                    for col, header in enumerate(['代码', '名称', '说明'], 1):
                        cell = ws.cell(1, col)
                        cell.value = header
                        cell.data_type = 's'
                        cell.number_format = '@'
                    for r, (code, name, desc) in enumerate(rows, 2):
                        for col, value in enumerate((code, name, desc), 1):
                            cell = ws.cell(r, col)
                            cell.value = '' if value is None else str(value)
                            cell.data_type = 's'      # 关键：覆盖 openpyxl 的公式识别
                            cell.number_format = '@'
                    wb.save(str(file_path))

                QMessageBox.information(self, '成功', f'模板已导出到:\n{file_path}')
            except Exception as e:
                QMessageBox.critical(self, '错误', f'导出失败:\n{str(e)}')

    def _import_entity_template(self, table):
        """导入发运主体模板"""
        import pandas as pd

        file_path, _ = QFileDialog.getOpenFileName(
            self, '导入发运主体模板', '',
            'Excel文件 (*.xlsx *.xls);;CSV文件 (*.csv);;所有文件 (*.*)'
        )

        if file_path:
            try:
                # 代码列按字符串读取，避免 "01" 被读成整数 1 丢失前导零（A9）
                # C3：CSV 使用共享编码回退函数，兼容 ERP 的 GBK/GB18030 导出
                is_csv = Path(file_path).suffix.lower() == '.csv'
                if is_csv:
                    df = read_csv_any_encoding(file_path, dtype=str)
                else:
                    df = pd.read_excel(file_path, dtype=str)

                required_columns = ['代码', '名称', '说明']
                if not all(col in df.columns for col in required_columns):
                    if 'code' in df.columns and 'name' in df.columns:
                        df = df.rename(columns={'code': '代码', 'name': '名称', 'desc': '说明'})
                    else:
                        QMessageBox.warning(self, '警告', f'文件格式不正确！\n需要包含列: {required_columns}')
                        return

                # 先收集并校验，确认无误后再重建表格，避免中途失败把原内容清空
                skipped_codes = []
                imported_rows = []
                for _, row in df.iterrows():
                    code_raw = row.get('代码', '')
                    name_raw = row.get('名称', '')
                    desc_raw = row.get('说明', '')
                    if is_csv:
                        # CSV 导出会为公式触发符加前导单引号，导入时还原，
                        # 修复 = 开头文本 round-trip 变成 "'=..." 的缺陷
                        code_raw = _strip_formula_prefix(_cell_text(code_raw))
                        name_raw = _strip_formula_prefix(_cell_text(name_raw))
                        desc_raw = _strip_formula_prefix(_cell_text(desc_raw))
                    code = _entity_code(code_raw)
                    # 跳过代码为空的行，避免写入空代码或 'nan'
                    if not code:
                        continue
                    # P2-03：含 '-' 的代码保存后不可用，导入时跳过并累计提示
                    if entity_code_error(code):
                        skipped_codes.append(code)
                        continue
                    imported_rows.append((
                        code, _cell_text(name_raw), _cell_text(desc_raw)))

                self._apply_imported_entity_rows(
                    table, imported_rows, skipped_codes, '模板')
            except Exception as e:
                QMessageBox.critical(self, '错误', f'导入失败:\n{str(e)}')

    def _apply_imported_entity_rows(self, table, imported_rows,
                                    skipped_codes, source_label='模板'):
        """合并锁定代码并重建发运主体表格（Excel/CSV 与 JSON 导入共用）

        - 导入内容内部有重复代码：取消导入，保持表格原样；
        - 锁定代码强制使用系统默认名称/说明，缺失的补回；
        - 重建后恢复锁定行的“不可编辑 + 灰底”。

        Args:
            table: 目标 QTableWidget
            imported_rows: [(code, name, desc), ...]，code 已规范化、已过滤空/非法
            skipped_codes: 因含 '-' 被跳过的代码（仅用于提示）
            source_label: 提示文案里的来源名（如“模板”“JSON”）
        """
        dup_in_file = _duplicate_codes([c for c, _, _ in imported_rows])
        if dup_in_file:
            QMessageBox.warning(
                self, '提示',
                f'{source_label}中存在重复的发运主体代码，已取消导入：\n'
                + '、'.join(dup_in_file))
            return

        # 锁定代码强制使用系统默认定义（名称/说明不可被导入内容改写）
        locked_defs = [
            (c, n, d) for c, n, d in EntityConfigManager.DEFAULT_ENTITIES
            if c in EntityConfigManager.LOCKED_CODES]
        locked_map = {c: (c, n, d) for c, n, d in locked_defs}

        merged = []
        seen_locked = set()
        for code, name, desc in imported_rows:
            if code in locked_map:
                if code not in seen_locked:
                    merged.append(locked_map[code])
                    seen_locked.add(code)
            else:
                merged.append((code, name, desc))
        for code, name, desc in locked_defs:
            if code not in seen_locked:
                merged.append((code, name, desc))

        # 重建表格并恢复锁定保护（先按结果行数分配，再逐格写入）
        table.setRowCount(len(merged))
        for i, (code, name, desc) in enumerate(merged):
            item_code = QTableWidgetItem(code)
            item_name = QTableWidgetItem(name)
            item_desc = QTableWidgetItem(desc)
            if code in EntityConfigManager.LOCKED_CODES:
                for item in (item_code, item_name, item_desc):
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                    item.setBackground(QColor(240, 240, 240))
            table.setItem(i, 0, item_code)
            table.setItem(i, 1, item_name)
            table.setItem(i, 2, item_desc)

        if skipped_codes:
            QMessageBox.warning(
                self, '提示',
                '以下发运主体代码包含“-”，已跳过：\n'
                + '、'.join(skipped_codes))
        QMessageBox.information(self, '成功', f'已导入 {table.rowCount()} 条发运主体定义')

    def _export_entity_json(self, table):
        """导出发运主体定义为 JSON（与 config/entity_definition.json 同构）"""
        import json

        file_path, _ = QFileDialog.getSaveFileName(
            self, '导出发运主体定义(JSON)', '发运主体定义.json',
            'JSON文件 (*.json)')
        if not file_path:
            return

        try:
            file_path = ensure_suffix(file_path, '.json')
            rows = []
            for row in range(table.rowCount()):
                code = table.item(row, 0).text() if table.item(row, 0) else ''
                name = table.item(row, 1).text() if table.item(row, 1) else ''
                desc = table.item(row, 2).text() if table.item(row, 2) else ''
                rows.append([code, name, desc])
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(rows, f, ensure_ascii=False, indent=2)
            QMessageBox.information(
                self, '成功',
                f'已导出 JSON：\n{file_path}\n\n'
                '该文件与 config/entity_definition.json 同构，可直接用于备份/迁移。')
        except Exception as e:
            QMessageBox.critical(self, '错误', f'导出 JSON 失败:\n{str(e)}')

    def _import_entity_json(self, table):
        """从 JSON 导入发运主体定义

        支持三种结构：
        - [[code, name, desc], ...]                    （entity_definition.json 同构）
        - [{"代码"/"code":.., "名称"/"name":.., ...}, ...]
        - {"entities": {code: name, ...}}              （shipping_presets.json 的 entities）
        """
        import json

        file_path, _ = QFileDialog.getOpenFileName(
            self, '导入发运主体定义(JSON)', '',
            'JSON文件 (*.json);;所有文件 (*.*)')
        if not file_path:
            return

        try:
            with open(file_path, 'r', encoding='utf-8-sig') as f:
                data = json.load(f)

            skipped_codes = []
            imported_rows = []

            def add_row(code_raw, name_raw, desc_raw):
                code = _entity_code(code_raw)
                if not code:
                    return
                if entity_code_error(code):
                    skipped_codes.append(code)
                    return
                imported_rows.append(
                    (code, _cell_text(name_raw), _cell_text(desc_raw)))

            if isinstance(data, dict) and isinstance(data.get('entities'), dict):
                for code, name in data['entities'].items():
                    add_row(code, name, '')
            elif isinstance(data, list):
                for item in data:
                    if isinstance(item, (list, tuple)):
                        vals = list(item) + ['', '', '']
                        add_row(vals[0], vals[1], vals[2])
                    elif isinstance(item, dict):
                        add_row(
                            item.get('代码', item.get('code', '')),
                            item.get('名称', item.get('name', '')),
                            item.get('说明', item.get('desc', '')))
            else:
                QMessageBox.warning(
                    self, '警告',
                    'JSON 结构无法识别：需为列表，或含 entities 的对象。')
                return

            self._apply_imported_entity_rows(
                table, imported_rows, skipped_codes, 'JSON')
        except Exception as e:
            QMessageBox.critical(self, '错误', f'导入 JSON 失败:\n{str(e)}')
