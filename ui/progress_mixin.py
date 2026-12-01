"""
进度管理 Mixin

提供工作进度的保存、加载与发运配置加载/保存功能
"""

from pathlib import Path
from PyQt5.QtWidgets import QFileDialog, QMessageBox

from core.progress_config import ProgressFileManager
from core.tree_builder import TreeBuilder
from utils.helpers import ensure_suffix


class ProgressMixin:
    """进度管理 Mixin"""

    def _update_title(self):
        """更新窗口标题"""
        if self._current_file:
            fname = Path(self._current_file).name
            suffix = ' *未保存' if self._dirty else ''
            self.setWindowTitle(f'发运单生成器 - {fname}{suffix}')
        else:
            self.setWindowTitle('发运单生成器')

    def _confirm_unsaved(self, action_text: str, title: str = '确认操作') -> bool:
        """替换当前数据集前确认是否保存当前进度（B2）

        Returns:
            True: 继续执行；False: 用户取消
        """
        if not self.tree_builder.all_nodes:
            return True

        reply = QMessageBox.question(
            self, title,
            f'{action_text}将覆盖当前所有发运配置！\n\n'
            f'是否先保存当前工作进度，再{action_text}？\n\n'
            f'点击"是"：保存当前进度 → {action_text}\n'
            '点击"否"：放弃当前进度，直接继续\n'
            '点击"取消"：取消本次操作',
            QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
            QMessageBox.Yes
        )
        if reply == QMessageBox.Yes:
            if self.save_progress():
                return True
            reply2 = QMessageBox.question(
                self, f'继续{action_text}',
                f'工作进度未保存，是否继续{action_text}？\n（当前配置将丢失）',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            return reply2 == QMessageBox.Yes
        return reply != QMessageBox.Cancel

    def import_bom_data(self):
        """导入BOM数据（导入前自动保存当前工作进度）"""
        file_path, _ = QFileDialog.getOpenFileName(
            self, '选择BOM数据文件', '',
            'Excel文件 (*.xlsx *.xls);;CSV文件 (*.csv);*;所有文件 (*.*)'
        )

        if file_path:
            if not self._confirm_unsaved('导入新BOM', title='确认导入'):
                return
            self._do_import_bom(file_path)

    def _show_structure_warning(self, issues):
        """显示 BOM 结构问题（A2-1）：前 10 条，提醒用户存在未挂载节点"""
        if not issues:
            return
        detail = '\n'.join(f'• {item}' for item in issues[:10])
        if len(issues) > 10:
            detail += f'\n… 还有 {len(issues) - 10} 条'
        QMessageBox.warning(
            self, 'BOM结构警告',
            'BOM树结构存在以下问题，相关节点不会参与发运单计算：\n\n'
            f'{detail}\n\n'
            '请检查ERP导出的层级/父物料号是否正确。')

    def _show_placeholder_warning(self, cells):
        """提示 ERP 导出的 "####" 占位符单元格（值不可读，已按空值处理）"""
        if not cells:
            return
        lines = [f'• 第{row}行「{column}」= {value!r}' for row, column, value in cells[:10]]
        if len(cells) > 10:
            lines.append(f'… 还有 {len(cells) - 10} 条')
        QMessageBox.warning(
            self, '数值占位符提示',
            '检测到 ERP 导出的 "####" 占位符（单元格值不可读）：\n\n'
            + '\n'.join(lines) +
            '\n\n已按空值处理：净重按 0、数量保留为空（计算时会提示）。'
            '请人工核对对应行并在 ERP 中确认真实数值。')

    def _do_import_bom(self, file_path):
        """执行BOM导入（B8：临时建树，全部成功后再整体替换）"""
        committed = False
        try:
            from core.bom_parser import BOMParser

            with self._busy('正在导入BOM数据...'):
                # ---- 阶段一：在临时对象上完成所有可能失败的数据操作 ----
                parser = BOMParser()
                df = parser.parse(file_path)
                placeholder_cells = list(parser.placeholder_cells)

                temp_builder = TreeBuilder()
                temp_builder.build_from_dataframe(df)   # 无根/循环引用等在此抛错
                issues = temp_builder.validate_structure()

                # ---- 阶段二：整体替换（提交） ----
                self.tree_builder = temp_builder
                committed = True
                self.current_shipping_order = None
                self._clear_undo_redo()   # 清空撤销/恢复栈并失效旧发运单
                # P2-08：元数据在 refresh_tree 之前写入；即使刷新抛错，
                # 已整体替换的树与“当前文件/未保存/标题”仍保持一致
                self._current_file = file_path
                self._dirty = True
                self._update_title()
                self.refresh_tree()
                self.update_status_bar()

            if issues:
                self._show_structure_warning(issues)
            if placeholder_cells:
                self._show_placeholder_warning(placeholder_cells)
            self.statusBar().showMessage(f'BOM数据导入成功: {file_path}')
            QMessageBox.information(self, '成功', f'BOM数据导入成功！\n\n'
                                    f'总节点数: {len(self.tree_builder.all_nodes)}')
        except Exception as e:
            if committed:
                self.statusBar().showMessage('BOM已导入，但界面刷新失败')
                QMessageBox.critical(
                    self, '错误',
                    f'BOM数据已导入，但界面刷新失败:\n{str(e)}')
            else:
                self.statusBar().showMessage('导入失败')
                QMessageBox.critical(self, '错误', f'BOM数据导入失败:\n{str(e)}')

    def save_progress(self):
        """保存工作进度

        Returns:
            bool: 保存成功返回 True；无数据、用户取消或保存失败返回 False
        """
        if not self.tree_builder.all_nodes:
            QMessageBox.warning(self, '警告', '没有可保存的数据！')
            return False

        # 构造无 I/O；默认目录按需创建，失败不影响用户保存到其他可写路径
        progress_mgr = ProgressFileManager()
        if hasattr(self, '_last_progress_path') and self._last_progress_path:
            candidate = Path(self._last_progress_path)
        else:
            project_id = self.tree_builder.project_id or '未命名项目'
            if progress_mgr.ensure_progress_dir():
                default_name = str(
                    progress_mgr.progress_dir / f'{project_id}_工作进度.xlsx')
            else:
                # 默认目录不可写：只给裸文件名，由用户在对话框中选择可写位置
                default_name = f'{project_id}_工作进度.xlsx'

            file_path, _ = QFileDialog.getSaveFileName(
                self, '保存工作进度', default_name,
                'Excel文件 (*.xlsx)'
            )
            if not file_path:
                return False  # 用户取消保存
            # B5：先保存在局部变量，只有写盘成功后才缓存到 _last_progress_path
            candidate = Path(file_path)

        try:
            # C5：无论来自缓存路径还是对话框，进度文件统一为 .xlsx
            # （旧 .xls 缓存路径会在本次保存时迁移为 .xlsx）；
            # 病理路径在此抛 ValueError，走“保存失败”且不缓存路径
            candidate = Path(ensure_suffix(str(candidate), '.xlsx'))

            project_info = {
                '项目名称': self.edit_project_name.text() if hasattr(self, 'edit_project_name') else '',
                '项目图号': self.edit_project_drawing.text() if hasattr(self, 'edit_project_drawing') else '',
                '施工号': self.edit_project_construction.text() if hasattr(self, 'edit_project_construction') else '',
                '制作': self.edit_maker.text() if hasattr(self, 'edit_maker') else '',
                '审核': self.edit_reviewer.text() if hasattr(self, 'edit_reviewer') else '',
            }

            total, visible, hidden = progress_mgr.save(
                str(candidate),
                self.tree_builder.all_nodes,
                project_info,
                hidden_checker=lambda n: self._is_node_hidden(n)
            )

            # 写盘成功后才缓存路径；异常路径不缓存（B5）
            self._last_progress_path = candidate
            self.statusBar().showMessage(f'进度已保存: {candidate}')
            self._dirty = False
            self._update_title()
            QMessageBox.information(self, '成功',
                f'工作进度保存成功！\n\n文件: {candidate}\n\n'
                f'总物料数: {total} 个\n'
                f'可见节点: {visible} 个\n'
                f'已隐藏节点: {hidden} 个')
            return True
        except Exception as e:
            self.statusBar().showMessage('保存失败')
            QMessageBox.critical(self, '错误', f'保存失败:\n{str(e)}')
            return False

    def load_progress(self):
        """加载工作进度"""
        # 默认加载目录指向可写应用目录（打包后为 EXE 所在目录/progress）
        from utils.helpers import get_writable_app_dir
        progress_dir = str(get_writable_app_dir() / 'progress')
        file_path, _ = QFileDialog.getOpenFileName(
            self, '加载工作进度', progress_dir,
            'Excel文件 (*.xlsx *.xls);;所有文件 (*.*)'
        )

        if file_path:
            if not self._confirm_unsaved('加载工作进度', title='确认加载'):
                return

            committed = False
            try:
                # ---- 阶段一：读取 + 临时建树 + 恢复节点配置 ----
                progress_mgr = ProgressFileManager()
                result = progress_mgr.load(file_path)
                df = result['dataframe']
                project_info = result['project_info']

                temp_builder = TreeBuilder()
                temp_builder.build_from_dataframe(df)
                issues = temp_builder.validate_structure()
                progress_mgr.restore_nodes(df, temp_builder.all_nodes)

                # ---- 阶段二：提交 ----
                self.tree_builder = temp_builder
                committed = True
                self.current_shipping_order = None
                self._clear_undo_redo()

                # 恢复项目信息
                if project_info:
                    if hasattr(self, 'edit_project_name'):
                        self.edit_project_name.setText(str(project_info.get('项目名称', '')))
                    if hasattr(self, 'edit_project_drawing'):
                        self.edit_project_drawing.setText(str(project_info.get('项目图号', '')))
                    if hasattr(self, 'edit_project_construction'):
                        self.edit_project_construction.setText(str(project_info.get('施工号', '')))
                    if hasattr(self, 'edit_maker'):
                        self.edit_maker.setText(str(project_info.get('制作', '')))
                    if hasattr(self, 'edit_reviewer'):
                        self.edit_reviewer.setText(str(project_info.get('审核', '')))

                # P2-08：元数据在 refresh_tree 之前写入；即使刷新抛错，
                # 已提交的树与“当前文件/未保存/标题”仍保持一致
                self._last_progress_path = Path(file_path)
                self._current_file = file_path
                self._dirty = False
                self._update_title()
                # 加载进度前 tree_builder 已在 240 行整体替换，旧树 item 携带的是旧 BOMNode；
                # uid 全局单调递增、不会复用，保留旧展开状态必然零命中，直接跳过
                self.refresh_tree(preserve_expand_state=False)
                self._restore_expand_state()

                # 加载后静默重算并恢复右侧预览，使界面与保存前一致；
                # 结构异常时不自动计算，避免在用户确认前产出可能漏项的结果
                calc_failed = False
                if not issues:
                    calc_ok = self.calculate(silent=True)
                    if (calc_ok and self.current_shipping_order is not None
                            and not self.current_shipping_order.empty):
                        self.refresh_table()
                        self.preview_group.setVisible(True)
                    elif not calc_ok:
                        # P2-06：数据已加载但结果不可用，不得再提示“加载成功”
                        calc_failed = True

                self.update_status_bar()

                if issues:
                    self._show_structure_warning(issues)
                if calc_failed:
                    self.statusBar().showMessage('进度已加载，但自动计算失败')
                    QMessageBox.warning(
                        self, '提示',
                        '工作进度已加载，但自动计算失败。\n'
                        '请检查BOM数据（如空数量）后手动计算。')
                else:
                    self.statusBar().showMessage(f'进度已加载: {file_path}')
                    QMessageBox.information(self, '成功',
                        f'工作进度加载成功！\n\n文件: {file_path}\n\n'
                        f'共加载 {len(self.tree_builder.all_nodes)} 条物料数据')
            except Exception as e:
                if committed:
                    self.statusBar().showMessage('进度已加载，但界面刷新/自动计算失败')
                    QMessageBox.critical(
                        self, '错误',
                        f'工作进度已加载，但界面刷新/自动计算失败:\n{str(e)}')
                else:
                    self.statusBar().showMessage('加载失败')
                    QMessageBox.critical(self, '错误', f'加载失败:\n{str(e)}')

    def save_config(self):
        """保存发运配置"""
        if not self.tree_builder.all_nodes:
            QMessageBox.warning(self, '警告', '没有可保存的配置！')
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self, '保存发运配置', '发运配置.xlsx',
            'Excel文件 (*.xlsx);;CSV文件 (*.csv)'
        )

        if file_path:
            try:
                self.tree_builder.save_config(file_path)
                self.statusBar().showMessage(f'配置已保存: {file_path}')
                QMessageBox.information(self, '成功', f'配置保存成功！\n\n文件: {file_path}')
            except Exception as e:
                self.statusBar().showMessage('保存失败')
                QMessageBox.critical(self, '错误', f'保存失败:\n{str(e)}')

    def load_config(self):
        """加载发运配置"""
        if not self.tree_builder.all_nodes:
            QMessageBox.warning(self, '警告', '请先导入BOM数据！')
            return

        file_path, _ = QFileDialog.getOpenFileName(
            self, '加载发运配置', '',
            'Excel文件 (*.xlsx *.xls);;CSV文件 (*.csv);;所有文件 (*.*)'
        )

        if file_path:
            try:
                reply = QMessageBox.question(
                    self, '确认加载',
                    '加载配置将覆盖当前配置，是否继续？',
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No
                )

                if reply == QMessageBox.Yes:
                    self.tree_builder.load_config(file_path)
                    if self.tree_builder.config_load_warnings:
                        QMessageBox.warning(
                            self, '配置匹配提示',
                            '以下配置行未匹配到节点：\n'
                            + '\n'.join(f'• {w}' for w in self.tree_builder.config_load_warnings[:10]))
                    self.refresh_tree()
                    self._invalidate_shipping_order(message=True)
                    self.update_status_bar()
                    self.statusBar().showMessage(f'配置已加载: {file_path}')
                    QMessageBox.information(self, '成功', f'配置加载成功！\n\n文件: {file_path}')
            except Exception as e:
                self.statusBar().showMessage('加载失败')
                QMessageBox.critical(self, '错误', f'加载失败:\n{str(e)}')
